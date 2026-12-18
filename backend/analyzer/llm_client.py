"""Single-provider LLM client (Gemini API ready)."""
import asyncio
import logging
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar

from backend.accounts.settings import get_setting
from backend.models.db import SessionLocal

logger = logging.getLogger("jobnavigator.llm")

DEFAULT_PROVIDER = "gemini"
DEFAULT_MODEL = "gemini-2.5-flash"
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
REASONING_EFFORTS: dict[str, tuple[str, ...]] = {}

_llm_feature: ContextVar[str] = ContextVar("jn_llm_feature", default="")


class NonRetryableLLMError(RuntimeError):
    """Raised when an LLM call cannot succeed on retry (missing key, invalid config)."""


@contextmanager
def llm_feature(name: str):
    """Mark calls in this block as made for `name`."""
    token = _llm_feature.set(name)
    try:
        yield
    finally:
        _llm_feature.reset(token)


def _get_setting(db, key: str, default: str = "") -> str:
    return get_setting(db, key) or default


def provider_api_key(db, provider: str = DEFAULT_PROVIDER) -> str:
    """Return the configured Gemini API key from DB settings."""
    return (_get_setting(db, "gemini_api_key", "") or "").strip()


def _resolve_gemini_key(api_key: str) -> str:
    key = (api_key or os.getenv("GEMINI_API_KEY", "")).strip()
    if not key:
        raise NonRetryableLLMError(
            "No Gemini API key configured — set one in Settings > AI or GEMINI_API_KEY in .env."
        )
    return key


def resolve_llm_config(feature: str = "", db=None) -> dict:
    """Resolve the single Gemini provider/model/api_key configuration."""
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        model = (_get_setting(db, "llm_model", "") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        return {
            "provider": DEFAULT_PROVIDER,
            "model": model,
            "api_key": provider_api_key(db, DEFAULT_PROVIDER),
            "effort": "",
        }
    finally:
        if own_db:
            db.close()


async def _dispatch(
    provider: str,
    model: str,
    api_key: str,
    prompt: str,
    system: str,
    max_tokens: int,
    cached_prefix: str | None = None,
    effort: str = "",
) -> dict:
    from openai import AsyncOpenAI

    key = _resolve_gemini_key(api_key)
    combined = f"{cached_prefix}\n\n{prompt}" if cached_prefix else prompt
    client = AsyncOpenAI(api_key=key, base_url=GEMINI_OPENAI_BASE_URL)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": combined})

    resp = await client.chat.completions.create(
        model=model or DEFAULT_MODEL,
        messages=messages,
        max_tokens=max_tokens,
    )
    text = (resp.choices[0].message.content or "").strip() if resp.choices else ""
    usage = getattr(resp, "usage", None)
    return {
        "text": text,
        "usage": {
            "input_tokens": getattr(usage, "prompt_tokens", 0) or 0,
            "output_tokens": getattr(usage, "completion_tokens", 0) or 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        },
    }


async def call_llm(
    prompt: str,
    system: str,
    max_tokens: int = 1200,
    cached_prefix: str | None = None,
    provider: str | None = None,
    model: str | None = None,
    api_key: str | None = None,
    effort: str | None = None,
) -> dict:
    """Call the configured Gemini model with exponential backoff on transient failures."""
    max_attempts = 4
    backoff_base = 2

    cfg = resolve_llm_config()
    chosen_model = model or cfg["model"]
    chosen_key = cfg["api_key"] if api_key is None else api_key

    last_err = None
    for attempt in range(1, max_attempts + 1):
        try:
            logger.info("LLM call: provider=%s, model=%s, attempt=%d/%d", DEFAULT_PROVIDER, chosen_model, attempt, max_attempts)
            res = await _dispatch(DEFAULT_PROVIDER, chosen_model, chosen_key, prompt, system, max_tokens, cached_prefix=cached_prefix)
            return {**res, "provider": DEFAULT_PROVIDER, "model": chosen_model}
        except Exception as e:
            last_err = e
            if isinstance(e, NonRetryableLLMError):
                logger.warning("LLM call failed (non-retryable): %s", e)
                raise
            if attempt < max_attempts:
                wait = backoff_base ** attempt
                logger.warning("LLM attempt %d/%d failed: %s, retrying in %ds", attempt, max_attempts, e, wait)
                await asyncio.sleep(wait)
            else:
                logger.warning("LLM exhausted %d attempts: %s", max_attempts, e)
    raise last_err


async def call_cv_tailor_llm(prompt: str, system: str, max_tokens: int = 3000) -> dict:
    with llm_feature("cv_tailor"):
        return await call_llm(prompt, system, max_tokens=max_tokens)


async def call_cover_letter_llm(
    prompt: str,
    system: str,
    max_tokens: int = 1500,
    cached_prefix: str | None = None,
) -> dict:
    with llm_feature("cover_letter"):
        return await call_llm(prompt, system, max_tokens=max_tokens, cached_prefix=cached_prefix)


async def call_autofill_llm(
    prompt: str,
    system: str,
    max_tokens: int = 400,
    cached_prefix: str | None = None,
) -> dict:
    with llm_feature("autofill"):
        return await call_llm(prompt, system, max_tokens=max_tokens, cached_prefix=cached_prefix)


async def call_autofill_llm_stream(
    prompt: str,
    system: str,
    max_tokens: int = 400,
    cached_prefix: str | None = None,
):
    """Stream autofill completion chunks from Gemini."""
    from openai import AsyncOpenAI

    cfg = resolve_llm_config("autofill")
    key = _resolve_gemini_key(cfg["api_key"])
    combined = f"{cached_prefix}\n\n{prompt}" if cached_prefix else prompt
    client = AsyncOpenAI(api_key=key, base_url=GEMINI_OPENAI_BASE_URL)
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": combined})
    stream = await client.chat.completions.create(
        model=cfg["model"],
        messages=messages,
        max_tokens=max_tokens,
        stream=True,
    )
    async for chunk in stream:
        delta = chunk.choices[0].delta.content if chunk.choices else None
        if delta:
            yield delta
