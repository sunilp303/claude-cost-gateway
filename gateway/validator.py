"""
Quality validator — inspects a completed response and decides whether to escalate
to the next model tier.
"""
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

HAIKU  = "claude-haiku-4-5-20251001"
SONNET = "claude-sonnet-4-6"
OPUS   = "claude-opus-4-7"

_TIER_ORDER = [HAIKU, SONNET, OPUS]

_UNCERTAINTY_PHRASES = [
    "i'm not sure", "i am not sure",
    "i don't know", "i do not know",
    "i cannot", "i can't",
    "i don't have", "i do not have",
    "i'm unable", "i am unable",
    "not certain", "unclear to me",
    "beyond my", "outside my knowledge",
    "i lack the",
]

_HEDGE_RE = re.compile(
    r"\b(perhaps|possibly|might be|may be|could be|potentially|"
    r"not sure|it seems|it appears|allegedly|roughly|approximately|"
    r"i think|i believe|i suspect)\b",
    re.IGNORECASE,
)


def _count_hedges(text: str) -> int:
    return len(_HEDGE_RE.findall(text))


def should_escalate(response_text: str, stop_reason: str, current_model: str) -> bool:
    """Return True if the response quality suggests we should retry with a stronger model."""
    if current_model not in _TIER_ORDER:
        return False
    if _TIER_ORDER.index(current_model) >= len(_TIER_ORDER) - 1:
        return False  # already at top

    # Truncated response
    if stop_reason == "max_tokens":
        logger.debug("Escalation trigger: max_tokens (truncated)")
        return True

    text_lower = response_text.lower()

    # Explicit uncertainty
    if any(phrase in text_lower for phrase in _UNCERTAINTY_PHRASES):
        logger.debug("Escalation trigger: uncertainty phrase detected")
        return True

    # Excessive hedging
    hedge_count = _count_hedges(response_text)
    if hedge_count > 5:
        logger.debug(f"Escalation trigger: {hedge_count} hedge phrases")
        return True

    return False


def next_tier(current_model: str) -> Optional[str]:
    try:
        idx = _TIER_ORDER.index(current_model)
        if idx < len(_TIER_ORDER) - 1:
            return _TIER_ORDER[idx + 1]
    except ValueError:
        pass
    return None
