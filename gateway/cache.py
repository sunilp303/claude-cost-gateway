"""
Two-layer cache:
  ExactCache    — SHA-256 keyed, optional Redis backend, in-memory fallback
  SemanticCache — embedding similarity, in-memory, uses sentence-transformers
  CacheLayer    — composes both and exposes a single get/set interface
"""
import hashlib
import json
import time
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

try:
    import redis as _redis_lib
    _REDIS_AVAILABLE = True
except ImportError:
    _REDIS_AVAILABLE = False

try:
    from sentence_transformers import SentenceTransformer as _ST
    import numpy as _np
    _EMBED_AVAILABLE = True
except ImportError:
    _EMBED_AVAILABLE = False


# ---------------------------------------------------------------------------
# Cache key helpers
# ---------------------------------------------------------------------------
def make_cache_key(system: Optional[str], messages: list) -> str:
    payload = json.dumps({"system": system, "messages": messages}, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Exact cache
# ---------------------------------------------------------------------------
@dataclass
class _CacheEntry:
    response: Any
    timestamp: float = field(default_factory=time.time)
    hits: int = 0


class ExactCache:
    def __init__(self, ttl_seconds: int = 86_400, redis_url: Optional[str] = None):
        self._ttl = ttl_seconds
        self._mem: Dict[str, _CacheEntry] = {}
        self._redis = None

        if redis_url and _REDIS_AVAILABLE:
            try:
                self._redis = _redis_lib.from_url(redis_url, decode_responses=True)
                self._redis.ping()
                logger.info("Exact cache: Redis connected")
            except Exception as e:
                logger.warning(f"Redis unavailable, using in-memory exact cache: {e}")

    def get(self, key: str) -> Optional[Any]:
        if self._redis:
            raw = self._redis.get(f"gw:exact:{key}")
            if raw:
                return json.loads(raw)

        entry = self._mem.get(key)
        if entry and (time.time() - entry.timestamp) < self._ttl:
            entry.hits += 1
            return entry.response
        return None

    def set(self, key: str, response: Any) -> None:
        serialized = json.dumps(response)

        if self._redis:
            self._redis.setex(f"gw:exact:{key}", self._ttl, serialized)

        self._mem[key] = _CacheEntry(response=response)
        self._evict()

    def _evict(self) -> None:
        if len(self._mem) > 10_000:
            cutoff = time.time() - self._ttl
            self._mem = {k: v for k, v in self._mem.items() if v.timestamp > cutoff}


# ---------------------------------------------------------------------------
# Semantic cache
# ---------------------------------------------------------------------------
class SemanticCache:
    def __init__(
        self,
        similarity_threshold: float = 0.95,
        ttl_seconds: int = 604_800,
        model_name: str = "all-MiniLM-L6-v2",
    ):
        self._threshold = similarity_threshold
        self._ttl = ttl_seconds
        self._model = None
        self._entries: List[Tuple[Any, Any, float]] = []  # (embedding, response, timestamp)

        if _EMBED_AVAILABLE:
            try:
                self._model = _ST(model_name)
                logger.info(f"Semantic cache: loaded embedding model '{model_name}'")
            except Exception as e:
                logger.warning(f"Could not load embedding model: {e}")

    @property
    def available(self) -> bool:
        return self._model is not None

    def get(self, query: str) -> Optional[Any]:
        if not self.available or not self._entries:
            return None

        q_emb = self._model.encode(query)
        q_norm = q_emb / (_np.linalg.norm(q_emb) + 1e-9)
        now = time.time()

        best_sim, best_resp = 0.0, None
        for emb, response, ts in self._entries:
            if (now - ts) > self._ttl:
                continue
            r_norm = emb / (_np.linalg.norm(emb) + 1e-9)
            sim = float(_np.dot(q_norm, r_norm))
            if sim > best_sim:
                best_sim, best_resp = sim, response

        if best_sim >= self._threshold:
            logger.debug(f"Semantic cache hit (similarity={best_sim:.3f})")
            return best_resp
        return None

    def set(self, query: str, response: Any) -> None:
        if not self.available:
            return
        emb = self._model.encode(query)
        self._entries.append((emb, response, time.time()))
        self._evict()

    def _evict(self) -> None:
        if len(self._entries) > 5_000:
            cutoff = time.time() - self._ttl
            self._entries = [(e, r, t) for e, r, t in self._entries if t > cutoff]


# ---------------------------------------------------------------------------
# Composite layer
# ---------------------------------------------------------------------------
class CacheLayer:
    def __init__(self, config: dict):
        self.exact = ExactCache(
            ttl_seconds=config.get("exact_ttl", 86_400),
            redis_url=config.get("redis_url"),
        )
        self.semantic = (
            SemanticCache(
                similarity_threshold=config.get("semantic_threshold", 0.95),
                ttl_seconds=config.get("semantic_ttl", 604_800),
                model_name=config.get("embedding_model", "all-MiniLM-L6-v2"),
            )
            if config.get("use_semantic_cache", True)
            else None
        )

    def get(self, key: str, query: str) -> Tuple[Optional[Any], str]:
        """Returns (response | None, cache_type). cache_type: 'none'|'exact'|'semantic'"""
        hit = self.exact.get(key)
        if hit is not None:
            return hit, "exact"

        if self.semantic:
            hit = self.semantic.get(query)
            if hit is not None:
                return hit, "semantic"

        return None, "none"

    def set(self, key: str, query: str, response: Any) -> None:
        self.exact.set(key, response)
        if self.semantic:
            self.semantic.set(query, response)
