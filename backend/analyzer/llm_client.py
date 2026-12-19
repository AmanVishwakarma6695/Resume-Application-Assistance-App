"""Provider-aware LLM client used by scoring, tailoring, letters, autofill and discovery."""
import asyncio
import os
from numbers import Number
from contextlib import contextmanager
from contextvars import ContextVar

from backend.accounts.settings import get_setting, resolve_setting, PROVIDER_KEY_SETTINGS
from backend.models.db import SessionLocal

DEFAULT_PROVIDER = "gemini"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
GEMINI_FALLBACK_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-3.1-flash-lite")
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _normalize_gemini_model(model: str) -> str:
    """Map retired/IDE-only model aliases to supported Gemini API model IDs."""
    m = (model or "").strip()
    if not m:
        return DEFAULT_MODEL
    low = m.lower()
    if low.startswith("gemini-3.8-"):
        return DEFAULT_MODEL
    return m
OPENCODE_GO_BASE_URL = "https://opencode.ai/zen/v1"
REASONING_EFFORTS: dict[str, tuple[str, ...]] = {}
_llm_feature: ContextVar[str] = ContextVar("jn_llm_feature", default="")


class NonRetryableLLMError(RuntimeError):
    """Raised when an LLM call cannot succeed without configuration changes."""


@contextmanager
def llm_feature(name: str):
    token = _llm_feature.set(name)
    try:
        yield
    finally:
        _llm_feature.reset(token)


def _get_setting(db, key: str, default: str = "") -> str:
    return get_setting(db, key) or default


def _provider_key(db, provider: str) -> str:
    key_name = PROVIDER_KEY_SETTINGS.get(provider)
    value = (_get_setting(db, key_name, "") if key_name else "") or ""
    if value:
        return value.strip()
    if key_name:
        resolved, source = resolve_setting(db, key_name)
        if source is not None:
            # An explicitly configured blank is intentional: it disables env
            # fallback and keeps account ownership boundaries deterministic.
            if resolved:
                return (resolved or "").strip()
            if provider == "opencode_go":
                from backend.accounts.settings import member_account, section_mode, OWN
                member = member_account(db)
                if member is None or section_mode(db, member, "models") != OWN:
                    return os.getenv("OPENCODE_API_KEY", "").strip()
            return ""
    # A member who owns Models must never inherit the owner's process
    # environment. Inherit/owner contexts may use the normal env fallback.
    from backend.accounts.settings import member_account, section_mode, OWN
    account = member_account(db)
    if account is not None and section_mode(db, account, "models") == OWN:
        return ""
    env = {"gemini": "GEMINI_API_KEY", "claude_api": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "openrouter": "OPENROUTER_API_KEY", "opencode_go": "OPENCODE_API_KEY"}.get(provider, "")
    return (os.getenv(env, "") if env else "").strip()


def provider_api_key(db, provider: str = DEFAULT_PROVIDER) -> str:
    return _provider_key(db, provider)


def _openrouter_key(api_key: str = "") -> str:
    if api_key:
        return api_key.strip()
    db = SessionLocal()
    try:
        from backend.accounts.settings import member_account, section_mode, OWN
        account = member_account(db)
        if account is not None and section_mode(db, account, "models") == OWN:
            raise NonRetryableLLMError("No API key for OpenRouter — set it in Settings › Models")
    finally:
        db.close()
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def resolve_llm_config(feature: str = "", db=None) -> dict:
    own_db = db is None
    if own_db:
        db = SessionLocal()
    try:
        prefix = f"{feature}_llm_" if feature else ""
        provider_key = f"{prefix}provider" if prefix else "llm_provider"
        provider = _get_setting(db, provider_key, "")
        # A member in an own Models section receives seeded defaults, not the
        # owner's provider selection. Keep that unset state on the historical
        # Claude-compatible default until the member chooses a provider.
        if not provider:
            provider = _get_setting(db, "llm_provider", "claude_api") if prefix else "claude_api"
        elif provider_key == "llm_provider" and provider == "gemini":
            _value, source = resolve_setting(db, provider_key)
            if source == "default":
                provider = "claude_api"
        model = (_get_setting(db, f"{prefix}model", "") if prefix else "") or _get_setting(db, "llm_model", DEFAULT_MODEL)
        effort = (_get_setting(db, f"{prefix}effort", "") if prefix else "") or _get_setting(db, "llm_effort", "")
        provider = (provider or DEFAULT_PROVIDER).strip().lower()
        resolved_model = (model or DEFAULT_MODEL).strip()
        if provider == "gemini":
            resolved_model = _normalize_gemini_model(resolved_model)
        return {"provider": provider, "model": resolved_model, "api_key": provider_api_key(db, provider), "effort": effort or ""}
    finally:
        if own_db:
            db.close()


def _usage(resp) -> dict:
    usage = getattr(resp, "usage", None)
    def number(*names):
        for name in names:
            value = getattr(usage, name, 0) or 0
            if isinstance(value, Number):
                return value
        return 0
    return {"input_tokens": number("input_tokens", "prompt_tokens"), "output_tokens": number("output_tokens", "completion_tokens"), "cache_read_tokens": number("cache_read_input_tokens"), "cache_write_tokens": number("cache_creation_input_tokens")}


async def _call_claude_api(prompt, system, model, api_key, max_tokens, cached_prefix=None, effort=""):
    if not api_key:
        raise NonRetryableLLMError("No API key for Claude API — set it in Settings › Models")
    from anthropic import AsyncAnthropic
    client = AsyncAnthropic(api_key=api_key)
    content = ([{"type": "text", "text": cached_prefix, "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": prompt}] if cached_prefix else prompt)
    response = await client.messages.create(model=model, system=system or "", max_tokens=max_tokens, messages=[{"role": "user", "content": content}])
    text = "".join(getattr(block, "text", "") for block in (getattr(response, "content", None) or []))
    return {"text": text.strip(), "usage": _usage(response)}


async def _call_openai(prompt, system, model, api_key, max_tokens, base_url=None, extra_body=None, effort=""):
    from openai import AsyncOpenAI
    if not api_key:
        raise NonRetryableLLMError("No API key configured for the selected LLM provider — set it in Settings › Models")
    client = AsyncOpenAI(api_key=api_key, base_url=base_url)
    kwargs = {"model": model, "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}], "max_tokens": max_tokens}
    if extra_body:
        kwargs["extra_body"] = extra_body
    response = await client.chat.completions.create(**kwargs)
    text = (response.choices[0].message.content or "").strip() if response.choices else ""
    return {"text": text, "usage": _usage(response)}


def _require_own_key(provider: str, api_key: str) -> str:
    if api_key:
        return api_key
    from backend.accounts.context import current_account
    if current_account.get() is None:
        return ""
    db = SessionLocal()
    try:
        from backend.accounts.settings import member_account, section_mode, OWN
        member = member_account(db)
        if member is None or section_mode(db, member, "models") != OWN:
            return ""
    finally:
        db.close()
    labels = {"claude_api": "Claude API", "openai": "OpenAI", "opencode_go": "OpenCode Go", "openrouter": "OpenRouter", "gemini": "Gemini"}
    raise NonRetryableLLMError(f"No API key for {labels.get(provider, provider)} — set it in Settings › Models")


def _opencode_go_key(api_key: str = "") -> str:
    if api_key:
        return api_key.strip()
    db = SessionLocal()
    try:
        from backend.accounts.settings import member_account, section_mode, OWN
        member = member_account(db)
        if member is not None and section_mode(db, member, "models") == OWN:
            return ""
    finally:
        db.close()
    return os.getenv("OPENCODE_API_KEY", "").strip()


async def _stream_openai(prompt, system, model, api_key, max_tokens, base_url=None, effort="", feature="", extra_body=None):
    from openai import AsyncOpenAI
    client = AsyncOpenAI(api_key=api_key, base_url=base_url)
    kwargs = {"model": model, "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}], "max_tokens": max_tokens, "stream": True}
    if extra_body:
        kwargs["extra_body"] = extra_body
    stream = await client.chat.completions.create(**kwargs)
    async for chunk in stream:
        delta = chunk.choices[0].delta.content if chunk.choices else None
        if delta:
            yield delta


async def _stream_claude(prompt, system, model, api_key, max_tokens, cached_prefix=None, effort="", feature=""):
    if not api_key:
        raise NonRetryableLLMError("No API key for Claude API — set it in Settings › Models")
    from anthropic import AsyncAnthropic
    client = AsyncAnthropic(api_key=api_key)
    content = ([{"type": "text", "text": cached_prefix, "cache_control": {"type": "ephemeral"}}, {"type": "text", "text": prompt}] if cached_prefix else prompt)
    async with client.messages.stream(model=model, system=system or "", max_tokens=max_tokens, messages=[{"role": "user", "content": content}]) as stream:
        async for text in stream.text_stream:
            if text:
                yield text


async def _call_claude_code(prompt, system, model, max_tokens, effort=""):
    return await _call_openai(prompt, system, model, "claude-code", max_tokens)


async def _call_codex_cli(prompt, system, model, max_tokens, effort=""):
    return await _call_openai(prompt, system, model, "codex-cli", max_tokens)


async def _call_antigravity_cli(prompt, system, model, max_tokens):
    return await _call_openai(prompt, system, model, "antigravity-cli", max_tokens)


async def _dispatch(provider, model, api_key, prompt, system, max_tokens, cached_prefix=None, effort=""):
    if provider == "claude_api":
        _require_own_key(provider, api_key)
        return await _call_claude_api(prompt, system, model, api_key, max_tokens, cached_prefix=cached_prefix, effort=effort)
    combined = f"{cached_prefix}\n\n{prompt}" if cached_prefix else prompt
    if provider in ("openai", "gemini", "openrouter", "opencode_go"):
        base_url = None
        key = api_key
        if provider == "gemini":
            model = _normalize_gemini_model(model)
            base_url, key = GEMINI_OPENAI_BASE_URL, key or os.getenv("GEMINI_API_KEY", "")
        elif provider == "openrouter":
            base_url = "https://openrouter.ai/api/v1"
            key = _openrouter_key(key)
        elif provider == "opencode_go":
            base_url = OPENCODE_GO_BASE_URL
        if provider == "gemini" and not key:
            raise NonRetryableLLMError("No Gemini API key configured — set one in Settings › Models")
        if provider == "opencode_go":
            key = _require_own_key(provider, key)
        if provider == "openai":
            key = _require_own_key(provider, key)
        kwargs = {"effort": effort} if effort else {}
        if base_url:
            kwargs["base_url"] = base_url
        return await _call_openai(combined, system, model, key, max_tokens, **kwargs)
    if provider in ("claude_code", "codex_cli", "antigravity_cli"):
        fn = {"claude_code": _call_claude_code, "codex_cli": _call_codex_cli, "antigravity_cli": _call_antigravity_cli}[provider]
        return await (fn(combined, system, model, max_tokens) if provider == "antigravity_cli" else fn(combined, system, model, max_tokens, effort=effort))
    if provider == "ollama":
        return await _call_openai(combined, system, model, api_key or "ollama", max_tokens, base_url=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1"))
    if provider == "lmstudio":
        return await _call_openai(combined, system, model, "lm-studio", max_tokens, base_url=os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1"), extra_body={"reasoning_effort": "none"})
    raise ValueError(f"Unknown LLM provider: {provider}")


async def call_llm(prompt, system, max_tokens=1200, cached_prefix=None, provider=None, model=None, api_key=None, effort=None):
    db = SessionLocal()
    try:
        cfg = resolve_llm_config(_llm_feature.get(), db=db)
        primary = {"provider": provider or cfg["provider"], "model": model or cfg["model"], "api_key": cfg["api_key"] if api_key is None and provider is None else (api_key or cfg["api_key"]), "effort": effort or cfg["effort"]}
        fallback_provider = _get_setting(db, "llm_fallback_provider", "").strip()
        fallback = {"provider": fallback_provider, "model": _get_setting(db, "llm_fallback_model", ""), "api_key": _provider_key(db, fallback_provider), "effort": _get_setting(db, "llm_fallback_effort", "")} if fallback_provider else None
    finally:
        db.close()
    last = None
    for config in [primary] + ([fallback] if fallback else []):
        current_model = config["model"]
        tried_models = {current_model}
        for attempt in range(4):
            try:
                result = await _dispatch(config["provider"], current_model, config["api_key"], prompt, system, max_tokens, cached_prefix=cached_prefix, effort=config["effort"])
                return {**result, "provider": config["provider"], "model": current_model}
            except NonRetryableLLMError:
                raise
            except Exception as exc:
                last = exc
                status = getattr(exc, "status_code", None)
                msg_low = str(exc).lower()
                if config["provider"] == "gemini" and (status == 404 or "not found" in msg_low or "no longer available" in msg_low):
                    nxt = next((m for m in GEMINI_FALLBACK_MODELS if m not in tried_models), None)
                    if nxt:
                        tried_models.add(nxt)
                        current_model = nxt
                        continue
                if status in (401, 403):
                    raise
                if attempt < 3:
                    await asyncio.sleep(2 ** (attempt + 1))
    raise last or RuntimeError("LLM call failed")


async def call_cv_tailor_llm(prompt, system, max_tokens=3000):
    with llm_feature("cv_tailor"):
        return await call_llm(prompt, system, max_tokens=max_tokens)


async def call_cover_letter_llm(prompt, system, max_tokens=1500, cached_prefix=None):
    with llm_feature("cover_letter"):
        return await call_llm(prompt, system, max_tokens=max_tokens, cached_prefix=cached_prefix)


async def call_autofill_llm(prompt, system, max_tokens=400, cached_prefix=None):
    with llm_feature("autofill"):
        return await call_llm(prompt, system, max_tokens=max_tokens, cached_prefix=cached_prefix)


async def call_email_llm(prompt, system, max_tokens=1200, cached_prefix=None):
    with llm_feature("email"):
        return await call_llm(prompt, system, max_tokens=max_tokens, cached_prefix=cached_prefix)


async def call_autofill_llm_stream(prompt, system, max_tokens=400, cached_prefix=None):
    cfg = resolve_llm_config("autofill")
    if cfg["provider"] == "claude_api":
        async for chunk in _stream_claude(prompt, system, cfg["model"], cfg["api_key"], max_tokens, cached_prefix=cached_prefix, feature="autofill"):
            yield chunk
        return
    if cfg["provider"] not in ("openai", "gemini", "openrouter", "opencode_go", "ollama", "lmstudio"):
        result = await call_autofill_llm(prompt, system, max_tokens=max_tokens, cached_prefix=cached_prefix)
        yield result.get("text", "")
        return
    combined = f"{cached_prefix}\n\n{prompt}" if cached_prefix else prompt
    key = cfg["api_key"] or ("lm-studio" if cfg["provider"] == "lmstudio" else "ollama" if cfg["provider"] == "ollama" else "")
    if cfg["provider"] == "opencode_go":
        if not key:
            db = SessionLocal()
            try:
                key = provider_api_key(db, "opencode_go")
            finally:
                db.close()
        key = _require_own_key("opencode_go", key)
    if cfg["provider"] == "openrouter":
        key = _openrouter_key(key)
    if not key:
        raise NonRetryableLLMError("No API key configured for the selected LLM provider — set it in Settings › Models")
    base = {"gemini": GEMINI_OPENAI_BASE_URL, "openrouter": "https://openrouter.ai/api/v1", "opencode_go": OPENCODE_GO_BASE_URL, "lmstudio": os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1"), "ollama": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")}.get(cfg["provider"])
    extra = {"reasoning_effort": "none"} if cfg["provider"] == "lmstudio" else None
    stream_kwargs = {"base_url": base, "feature": "autofill"}
    if extra is not None:
        stream_kwargs["extra_body"] = extra
    async for chunk in _stream_openai(combined, system, cfg["model"], key, max_tokens, **stream_kwargs):
        yield chunk
