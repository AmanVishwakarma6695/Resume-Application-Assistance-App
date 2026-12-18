"""Minimal LLM cost helper (single Gemini provider)."""
from typing import Optional

PRICING: dict[str, dict[str, dict]] = {}
FREE_PROVIDERS: set[str] = set()


def get_pricing(provider: str, model: str) -> Optional[dict]:
    return PRICING.get(provider, {}).get(model)


def calc_cost(
    provider: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
) -> float:
    p = get_pricing(provider, model)
    if not p:
        return 0.0
    return (
        input_tokens * p["input_per_mtok"] / 1_000_000
        + output_tokens * p["output_per_mtok"] / 1_000_000
    )
