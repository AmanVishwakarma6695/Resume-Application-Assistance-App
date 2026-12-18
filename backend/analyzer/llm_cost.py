"""Provider/model pricing used by LLM observability."""
from typing import Optional

def _p(inp, out, read=None, write=None):
    return {"input_per_mtok": inp, "output_per_mtok": out,
            "cache_read_per_mtok": read if read is not None else inp * .1,
            "cache_write_per_mtok": write if write is not None else inp * 1.25}

PRICING = {"claude_api": {
    "claude-sonnet-4-6": _p(3, 15, .30, 3.75),
    "claude-sonnet-5": _p(2, 10),
    "claude-opus-5": _p(5, 25, .50, 6.25),
    "claude-opus-4-8": _p(5, 25, .50, 6.25),
    "claude-opus-4-7": _p(5, 25, .50, 6.25),
    "claude-opus-4-6": _p(5, 25, .50, 6.25),
    "claude-fable-5": _p(10, 50),
    "claude-haiku-4-5": _p(1, 5),
    "claude-haiku-4-5-20251001": _p(1, 5),
}}
FREE_PROVIDERS = {"claude_code", "codex_cli", "antigravity_cli", "opencode_go", "ollama", "lmstudio"}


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
    return (input_tokens * p["input_per_mtok"]
            + output_tokens * p["output_per_mtok"]
            + cache_read_tokens * p.get("cache_read_per_mtok", 0)
            + cache_write_tokens * p.get("cache_write_per_mtok", 0)) / 1_000_000
