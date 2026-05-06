import os
import logging
from contextlib import asynccontextmanager
from typing import List, Optional

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .router import GatewayRouter
from .metrics import MetricsStore
from .dashboard import dashboard_html

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)

# Module-level singletons (initialised in lifespan)
_metrics: MetricsStore = MetricsStore()
_router: Optional[GatewayRouter] = None


# ---------------------------------------------------------------------------
# Config loading
# ---------------------------------------------------------------------------
def _load_config() -> dict:
    config_path = os.environ.get("CONFIG_PATH", "config.yaml")
    cfg: dict = {}
    try:
        with open(config_path) as f:
            cfg = yaml.safe_load(f) or {}
    except FileNotFoundError:
        logger.warning(f"Config file '{config_path}' not found — using env vars only")

    # Environment variable overrides
    if os.environ.get("ANTHROPIC_API_KEY"):
        cfg["anthropic_api_key"] = os.environ["ANTHROPIC_API_KEY"]
    if os.environ.get("REDIS_URL"):
        cfg.setdefault("cache", {})["redis_url"] = os.environ["REDIS_URL"]

    return cfg


# ---------------------------------------------------------------------------
# App lifespan
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _router
    config = _load_config()
    if not config.get("anthropic_api_key"):
        raise RuntimeError("ANTHROPIC_API_KEY must be set (env var or config.yaml)")
    _router = GatewayRouter(config, _metrics)
    logger.info("Gateway ready")
    yield
    logger.info("Gateway stopped")


app = FastAPI(
    title="Claude LLM Gateway",
    version="1.0.0",
    description="Intelligent routing / caching layer for Claude APIs",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------
class Message(BaseModel):
    role: str
    content: str


class MessagesRequest(BaseModel):
    model: Optional[str] = None       # ignored — gateway decides
    messages: List[Message]
    system: Optional[str] = None
    max_tokens: int = 1024
    temperature: Optional[float] = None
    stream: bool = False


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.post("/v1/messages")
def create_message(req: MessagesRequest):
    """Drop-in replacement for the Anthropic Messages API."""
    if _router is None:
        raise HTTPException(status_code=503, detail="Gateway not ready")
    if req.stream:
        raise HTTPException(status_code=400, detail="Streaming is not supported yet")

    messages = [m.model_dump() for m in req.messages]
    kwargs = {}
    if req.temperature is not None:
        kwargs["temperature"] = req.temperature

    try:
        response_data, decision = _router.route(
            messages=messages,
            system=req.system,
            max_tokens=req.max_tokens,
            **kwargs,
        )
    except Exception as e:
        logger.exception("Routing error")
        raise HTTPException(status_code=500, detail=str(e))

    return JSONResponse(
        content=response_data,
        headers={
            "X-Gateway-Model":      decision.routed_to,
            "X-Gateway-Cache":      decision.cache_type,
            "X-Gateway-Saved-USD":  f"{decision.saved_usd:.6f}",
            "X-Gateway-Classifier": decision.classifier_path,
            "X-Gateway-Query-ID":   decision.query_id,
        },
    )


@app.get("/v1/metrics")
def get_metrics():
    """Aggregated cost and routing statistics."""
    return _metrics.summary()


@app.get("/v1/metrics/recent")
def get_recent_decisions(n: int = 50):
    """Last N routing decisions — useful for debugging."""
    return _metrics.recent(n)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    """Rich HTML metrics dashboard."""
    return dashboard_html()
