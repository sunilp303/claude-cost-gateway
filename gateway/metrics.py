import time
import uuid
import logging
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

# USD per 1M tokens — pricing as of May 2026
COST_TABLE = {
    "claude-haiku-4-5-20251001": {"input": 1.00,  "output": 5.00},
    "claude-sonnet-4-6":         {"input": 3.00,  "output": 15.00},
    "claude-opus-4-7":           {"input": 5.00,  "output": 25.00},
}

BASELINE_MODEL = "claude-opus-4-7"  # what the org would have used without the gateway


def compute_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    rates = COST_TABLE.get(model, COST_TABLE[BASELINE_MODEL])
    return (input_tokens * rates["input"] + output_tokens * rates["output"]) / 1_000_000


def compute_savings(actual_model: str, input_tokens: int, output_tokens: int) -> float:
    actual = compute_cost(actual_model, input_tokens, output_tokens)
    baseline = compute_cost(BASELINE_MODEL, input_tokens, output_tokens)
    return max(0.0, baseline - actual)


@dataclass
class RouteDecision:
    query_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    routed_to: str = ""
    would_have_been: str = BASELINE_MODEL
    input_tokens: int = 0
    output_tokens: int = 0
    actual_cost_usd: float = 0.0
    saved_usd: float = 0.0
    escalated: bool = False
    escalation_count: int = 0
    cache_hit: bool = False
    cache_type: str = "none"    # "none" | "exact" | "semantic"
    classifier_path: str = ""   # "heuristic" | "haiku" | "n/a"
    timestamp: float = field(default_factory=time.time)


class MetricsStore:
    def __init__(self, max_entries: int = 10_000):
        self._decisions: List[RouteDecision] = []
        self._max = max_entries

    def record(self, decision: RouteDecision) -> None:
        self._decisions.append(decision)
        if len(self._decisions) > self._max:
            self._decisions = self._decisions[-self._max:]

    def summary(self) -> Dict[str, Any]:
        decisions = self._decisions
        if not decisions:
            return {"total_requests": 0}

        total = len(decisions)
        cache_hits = sum(1 for d in decisions if d.cache_hit)
        escalations = sum(1 for d in decisions if d.escalated)
        total_cost = sum(d.actual_cost_usd for d in decisions)
        total_saved = sum(d.saved_usd for d in decisions)

        model_counts: Dict[str, int] = {}
        for d in decisions:
            model_counts[d.routed_to] = model_counts.get(d.routed_to, 0) + 1

        classifier_paths: Dict[str, int] = {}
        for d in decisions:
            if not d.cache_hit:
                p = d.classifier_path or "unknown"
                classifier_paths[p] = classifier_paths.get(p, 0) + 1

        cache_breakdown = {
            "total": cache_hits,
            "exact": sum(1 for d in decisions if d.cache_type == "exact"),
            "semantic": sum(1 for d in decisions if d.cache_type == "semantic"),
        }

        gross = total_cost + total_saved
        return {
            "total_requests": total,
            "cache_hit_rate": round(cache_hits / total, 3),
            "cache_hits": cache_breakdown,
            "escalation_rate": round(escalations / total, 3),
            "total_cost_usd": round(total_cost, 6),
            "total_saved_usd": round(total_saved, 6),
            "savings_rate": round(total_saved / gross, 3) if gross > 0 else 0,
            "model_distribution": {k: round(v / total, 3) for k, v in model_counts.items()},
            "classifier_paths": classifier_paths,
        }

    def recent(self, n: int = 50) -> List[Dict]:
        return [asdict(d) for d in self._decisions[-n:]]
