"""
Hybrid complexity classifier — three layers:
  1. Heuristic  (~0ms, free)     — high-confidence fast paths
  2. Embedding  (~5ms, free)     — similarity to labeled examples
  3. Haiku call (~300ms, ~$0.0001) — fallback for uncertain queries

Layers are tried in order; the first one with confidence >= threshold wins.
"""
import re
import logging
from dataclasses import dataclass
from typing import Tuple, List, Optional

import anthropic

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Model IDs
# ---------------------------------------------------------------------------
HAIKU  = "claude-haiku-4-5-20251001"
SONNET = "claude-sonnet-4-6"
OPUS   = "claude-opus-4-7"

# ---------------------------------------------------------------------------
# Heuristic signal patterns
# ---------------------------------------------------------------------------
_HAIKU_RE = re.compile(
    r'\b(what is|what are|who is|who was|when did|where is|define|translate|'
    r'format|convert|list|spell|capitalize|count|fix typo|fix grammar|'
    r'fix spelling|rephrase|reword|summarize this)\b',
    re.IGNORECASE,
)

_OPUS_RE = re.compile(
    r'\b(design a|architect|audit|refactor entire|analyze tradeoffs|'
    r'compare tradeoffs|comprehensive review|security review|'
    r'vulnerability assessment|overhaul|in-depth analysis|'
    r'production.ready|end.to.end)\b',
    re.IGNORECASE,
)

_COMPLEXITY_BUMP = re.compile(
    r'\b(carefully|thoroughly|step by step|in depth|comprehensive|'
    r'detailed analysis|consider all|edge cases|exhaustive|nuanced)\b',
    re.IGNORECASE,
)

_CODE_BLOCK_RE   = re.compile(r'```|\n {4}\S')
_MULTI_PART_RE   = re.compile(r'(first[,\s]|then[,\s]|finally[,\s]|step \d|\b\d+\.\s)', re.IGNORECASE)

# Queries that need reasoning even if they're short
_REASONING_RE = re.compile(
    r'\b(explain|how does|how do|how to|why does|why do|describe how|'
    r'implement|debug|compare|what are the differences|how should|'
    r'best practice|best way|optimize|what is the difference)\b',
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# Reference examples for embedding-based classification
# ---------------------------------------------------------------------------
_EXAMPLES: dict = {
    HAIKU: [
        "what is the capital of France",
        "translate hello to Spanish",
        "fix the typo in this sentence",
        "format this JSON",
        "who is the CEO of Apple",
        "what does REST stand for",
        "convert 100 USD to EUR",
        "list the planets in the solar system",
    ],
    SONNET: [
        "explain how async/await works in Python",
        "debug this function that is returning wrong results",
        "write a unit test for this class",
        "what are the SOLID principles and why do they matter",
        "compare SQL vs NoSQL databases",
        "explain the CAP theorem with examples",
        "how does garbage collection work in Java",
        "review this code for logic errors",
    ],
    OPUS: [
        "design a distributed caching system for high availability",
        "audit this authentication flow for security vulnerabilities",
        "analyze the tradeoffs between microservices and monolithic architecture",
        "refactor the entire payment processing module",
        "design a real-time event streaming system",
        "comprehensive security review of this API",
        "architect a multi-tenant SaaS platform",
    ],
}

# Lazy-loaded embedding model and precomputed reference vectors
_embedding_model = None
_reference_vectors: Optional[List[Tuple]] = None  # [(embedding, label), ...]


def _get_embedding_model():
    global _embedding_model
    if _embedding_model is None:
        try:
            from sentence_transformers import SentenceTransformer
            _embedding_model = SentenceTransformer("all-MiniLM-L6-v2")
            logger.info("Embedding model loaded: all-MiniLM-L6-v2")
        except ImportError:
            logger.warning("sentence-transformers not installed — embedding layer disabled")
            _embedding_model = False  # sentinel: tried but unavailable
    return _embedding_model if _embedding_model is not False else None


def _get_reference_vectors():
    global _reference_vectors
    if _reference_vectors is not None:
        return _reference_vectors
    model = _get_embedding_model()
    if model is None:
        return []
    _reference_vectors = []
    for label, texts in _EXAMPLES.items():
        for text in texts:
            _reference_vectors.append((model.encode(text), label))
    return _reference_vectors


# ---------------------------------------------------------------------------
# Signal extraction
# ---------------------------------------------------------------------------
@dataclass
class QuerySignals:
    token_count: int
    has_code: bool
    has_multi_part: bool
    has_complexity_bump: bool
    has_reasoning: bool
    haiku_match: bool
    opus_match: bool


def _extract_signals(query: str) -> QuerySignals:
    return QuerySignals(
        token_count=len(query.split()),
        has_code=bool(_CODE_BLOCK_RE.search(query)),
        has_multi_part=bool(_MULTI_PART_RE.search(query)),
        has_complexity_bump=bool(_COMPLEXITY_BUMP.search(query)),
        has_reasoning=bool(_REASONING_RE.search(query)),
        haiku_match=bool(_HAIKU_RE.search(query)),
        opus_match=bool(_OPUS_RE.search(query)),
    )


# ---------------------------------------------------------------------------
# Layer 1: heuristic
# ---------------------------------------------------------------------------
def _heuristic_classify(signals: QuerySignals) -> Tuple[str, float]:
    """Returns (model_id, confidence 0–1)."""

    # Strong Opus signals
    if signals.opus_match:
        return OPUS, 0.92
    if signals.token_count > 2000:
        return OPUS, 0.88

    # Strong Haiku signals — only when no reasoning, no complexity modifiers, no code
    if signals.haiku_match and not signals.has_code and not signals.has_complexity_bump and not signals.has_reasoning:
        confidence = 0.90 if signals.token_count < 200 else 0.75
        return HAIKU, confidence

    # Very short, no code, no bumps, no reasoning language → probably trivial
    if signals.token_count < 20 and not signals.has_code and not signals.has_complexity_bump and not signals.has_reasoning:
        return HAIKU, 0.80

    # Long or structurally complex → Sonnet minimum
    if signals.token_count > 500 or (signals.has_code and signals.has_multi_part):
        return SONNET, 0.82

    # Explicit complexity language bumps up
    if signals.has_complexity_bump:
        return SONNET, 0.78

    # Default: uncertain Sonnet
    return SONNET, 0.60


# ---------------------------------------------------------------------------
# Layer 2: embedding similarity
# ---------------------------------------------------------------------------
def _embedding_classify(query: str, threshold: float = 0.90) -> Tuple[str, float]:
    """Returns (model_id, best_similarity). Returns (SONNET, 0.0) if unavailable."""
    try:
        import numpy as np
    except ImportError:
        return SONNET, 0.0

    model = _get_embedding_model()
    if model is None:
        return SONNET, 0.0

    refs = _get_reference_vectors()
    if not refs:
        return SONNET, 0.0

    q_emb = model.encode(query)
    q_norm = q_emb / (np.linalg.norm(q_emb) + 1e-9)

    best_sim, best_label = 0.0, SONNET
    for ref_emb, label in refs:
        r_norm = ref_emb / (np.linalg.norm(ref_emb) + 1e-9)
        sim = float(np.dot(q_norm, r_norm))
        if sim > best_sim:
            best_sim, best_label = sim, label

    return best_label, best_sim


# ---------------------------------------------------------------------------
# Layer 3: Haiku self-classification
# ---------------------------------------------------------------------------
_CLASSIFIER_PROMPT = """\
Classify this query into one tier. Reply with ONLY one word: SIMPLE, MODERATE, or COMPLEX.

SIMPLE   — factual lookups, translation, formatting, single-fact questions, trivial rewrites
MODERATE — reasoning, code tasks, multi-step explanations, debugging, analysis
COMPLEX  — system design, deep tradeoffs, security audits, long-form generation, ambiguous judgment

Query: {query}"""

_LABEL_TO_MODEL = {"SIMPLE": HAIKU, "MODERATE": SONNET, "COMPLEX": OPUS}


def _haiku_classify(query: str, client: anthropic.Anthropic) -> str:
    response = client.messages.create(
        model=HAIKU,
        max_tokens=10,
        messages=[{"role": "user", "content": _CLASSIFIER_PROMPT.format(query=query[:1500])}],
    )
    label = response.content[0].text.strip().upper()
    model = _LABEL_TO_MODEL.get(label)
    if model:
        return model
    # Unexpected output — extract first word and try again
    first_word = label.split()[0] if label else ""
    return _LABEL_TO_MODEL.get(first_word, SONNET)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------
def classify(
    query: str,
    client: anthropic.Anthropic,
    heuristic_threshold: float = 0.85,
    embedding_threshold: float = 0.90,
    use_haiku_fallback: bool = True,
) -> Tuple[str, str]:
    """
    Returns (model_id, classifier_path).
    classifier_path: "heuristic" | "embedding" | "haiku"
    """
    signals = _extract_signals(query)

    # Layer 1
    tier, confidence = _heuristic_classify(signals)
    if confidence >= heuristic_threshold:
        logger.debug(f"Classifier: heuristic → {tier} (conf={confidence:.2f})")
        return tier, "heuristic"

    # Layer 2
    emb_tier, emb_sim = _embedding_classify(query, threshold=embedding_threshold)
    if emb_sim >= embedding_threshold:
        logger.debug(f"Classifier: embedding → {emb_tier} (sim={emb_sim:.3f})")
        return emb_tier, "embedding"

    # Layer 3
    if use_haiku_fallback:
        try:
            haiku_tier = _haiku_classify(query, client)
            logger.debug(f"Classifier: haiku → {haiku_tier}")
            return haiku_tier, "haiku"
        except Exception as e:
            logger.warning(f"Haiku classifier failed: {e}")

    # Best guess from heuristics
    logger.debug(f"Classifier: heuristic fallback → {tier}")
    return tier, "heuristic"
