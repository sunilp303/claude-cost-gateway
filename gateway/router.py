"""
GatewayRouter — wires together cache, classifier, API calls, and escalation.
"""
import json
import logging
from typing import Any, Optional, Tuple

import anthropic

from .cache import CacheLayer, make_cache_key
from .classifier import classify
from .validator import should_escalate, next_tier
from .metrics import RouteDecision, MetricsStore, compute_cost, compute_savings

logger = logging.getLogger(__name__)

_MAX_ESCALATIONS = 2


class GatewayRouter:
    def __init__(self, config: dict, metrics: MetricsStore):
        self._config = config
        self._metrics = metrics
        self._client = anthropic.Anthropic(api_key=config["anthropic_api_key"])
        self._cache = CacheLayer(config.get("cache", {}))

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------
    def route(
        self,
        messages: list,
        system: Optional[str],
        max_tokens: int,
        **kwargs,
    ) -> Tuple[dict, RouteDecision]:
        decision = RouteDecision()

        user_query = _extract_user_text(messages)
        cache_key = make_cache_key(system, messages)

        # ---- Cache check ------------------------------------------------
        cached, cache_type = self._cache.get(cache_key, user_query)
        if cached is not None:
            decision.cache_hit = True
            decision.cache_type = cache_type
            decision.classifier_path = "n/a"
            decision.routed_to = cached.get("model", "cached")
            usage = cached.get("usage") or {}
            decision.input_tokens = usage.get("input_tokens", 0)
            decision.output_tokens = usage.get("output_tokens", 0)
            decision.actual_cost_usd = 0.0
            decision.saved_usd = compute_cost(
                decision.would_have_been, decision.input_tokens, decision.output_tokens
            )
            self._metrics.record(decision)
            logger.info(f"[{decision.query_id}] Cache hit ({cache_type})")
            return cached, decision

        # ---- Classify ---------------------------------------------------
        model, classifier_path = classify(
            user_query,
            self._client,
            use_haiku_fallback=self._config.get("use_haiku_classifier", True),
        )
        decision.classifier_path = classifier_path
        logger.info(f"[{decision.query_id}] Classified → {model} via {classifier_path}")

        # ---- API call with escalation -----------------------------------
        response_data, escalation_count = self._call_with_escalation(
            model, messages, system, max_tokens, **kwargs
        )

        final_model = response_data.get("model", model)
        usage = response_data.get("usage") or {}
        decision.routed_to = final_model
        decision.input_tokens = usage.get("input_tokens", 0)
        decision.output_tokens = usage.get("output_tokens", 0)
        decision.actual_cost_usd = compute_cost(
            final_model, decision.input_tokens, decision.output_tokens
        )
        decision.saved_usd = compute_savings(
            final_model, decision.input_tokens, decision.output_tokens
        )
        decision.escalated = escalation_count > 0
        decision.escalation_count = escalation_count

        logger.info(
            f"[{decision.query_id}] Routed to {final_model} | "
            f"cost=${decision.actual_cost_usd:.6f} | saved=${decision.saved_usd:.6f} | "
            f"escalations={escalation_count}"
        )

        # ---- Cache store ------------------------------------------------
        self._cache.set(cache_key, user_query, response_data)

        self._metrics.record(decision)
        return response_data, decision

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _call_with_escalation(
        self,
        model: str,
        messages: list,
        system: Optional[str],
        max_tokens: int,
        escalation_count: int = 0,
        **kwargs,
    ) -> Tuple[dict, int]:
        response_data = self._call_api(model, messages, system, max_tokens, **kwargs)

        response_text = _extract_text(response_data)
        stop_reason = response_data.get("stop_reason", "end_turn")

        if escalation_count < _MAX_ESCALATIONS and should_escalate(response_text, stop_reason, model):
            higher = next_tier(model)
            if higher:
                logger.info(f"Escalating {model} → {higher} (count={escalation_count + 1})")
                return self._call_with_escalation(
                    higher, messages, system, max_tokens,
                    escalation_count=escalation_count + 1,
                    **kwargs,
                )

        return response_data, escalation_count

    def _call_api(
        self,
        model: str,
        messages: list,
        system: Optional[str],
        max_tokens: int,
        **kwargs,
    ) -> dict:
        params: dict = {"model": model, "messages": messages, "max_tokens": max_tokens}
        if system:
            params["system"] = system
        # Pass through extra params (temperature, etc.) but strip unsupported ones
        for k, v in kwargs.items():
            if k not in ("stream",):
                params[k] = v

        response = self._client.messages.create(**params)
        return json.loads(response.model_dump_json())


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _extract_user_text(messages: list) -> str:
    parts = []
    for m in messages:
        if m.get("role") != "user":
            continue
        content = m.get("content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(block["text"])
    return " ".join(parts)


def _extract_text(response_data: dict) -> str:
    parts = []
    for block in response_data.get("content", []):
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block["text"])
    return " ".join(parts)
