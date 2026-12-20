"""LLM helper endpoints — live model catalog, effort presets, and CLI runner status."""
import os
import shutil

import httpx
from fastapi import APIRouter, HTTPException

from backend.accounts.settings import get_setting
from backend.analyzer.llm_client import OPENCODE_GO_BASE_URL, provider_api_key
from backend.models.db import SessionLocal

router = APIRouter(prefix="/llm", tags=["settings"])

GEMINI_MODELS = [
    {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite"},
    {"id": "gemini-flash-latest", "name": "Gemini Flash Latest"},
    {"id": "gemini-3.1-flash-lite", "name": "Gemini 3.1 Flash Lite"},
    {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash"},
]

_ANTHROPIC_FALLBACK = [
    {"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6"},
    {"id": "claude-opus-4-6", "name": "Claude Opus 4.6"},
    {"id": "claude-haiku-4-5", "name": "Claude Haiku 4.5"},
]

_EFFORTS = {
    "claude_api": ["low", "medium", "high"],
    "claude_code": ["low", "medium", "high"],
    "openai": ["low", "medium", "high"],
    "codex_cli": ["low", "medium", "high"],
    "gemini": ["low", "medium", "high"],
}


def _resolve_key(db, provider: str) -> str:
    return provider_api_key(db, provider)


async def _fetch_anthropic(key: str):
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
            )
        if resp.status_code == 200:
            items = (resp.json() or {}).get("data") or []
            if items:
                return [{"id": m["id"], "name": m.get("display_name") or m["id"]} for m in items if m.get("id")]
    except httpx.HTTPError:
        pass
    return list(_ANTHROPIC_FALLBACK)


async def _fetch_openai_compat(base_url: str, key: str = "") -> list[dict]:
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{base_url.rstrip('/')}/models", headers=headers)
        if resp.status_code == 200:
            items = (resp.json() or {}).get("data") or []
            return [{"id": m["id"], "name": m.get("name") or m["id"]} for m in items if m.get("id")]
    except httpx.HTTPError:
        pass
    return []


async def _fetch_ollama(base_url: str) -> list[dict]:
    root = base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[:-3]
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(f"{root}/api/tags")
        if resp.status_code == 200:
            items = (resp.json() or {}).get("models") or []
            return [{"id": m["name"], "name": m["name"]} for m in items if m.get("name")]
    except httpx.HTTPError:
        pass
    return []


@router.get("/efforts")
async def list_efforts():
    return {"efforts": _EFFORTS}


@router.get("/runners")
async def list_runners():
    """Report availability of subscription CLI runners (Claude Code, Codex, Antigravity)."""
    runners = []
    for key, binary, label in (
        ("claude_code", "claude", "Claude Code"),
        ("codex_cli", "codex", "Codex CLI"),
        ("antigravity_cli", "agy", "Antigravity CLI"),
    ):
        path = shutil.which(binary)
        runners.append({"id": key, "label": label, "binary": binary, "installed": bool(path), "path": path or ""})
    return {"runners": runners, "manager_url": os.getenv("JN_RUNNER_MANAGER_URL", "")}


@router.get("/models")
async def list_models(provider: str = "gemini"):
    db = SessionLocal()
    try:
        key = _resolve_key(db, provider)
        ollama_url = get_setting(db, "ollama_base_url", "") or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        lmstudio_url = get_setting(db, "lmstudio_base_url", "") or os.getenv("LMSTUDIO_BASE_URL", "http://localhost:1234/v1")
    finally:
        db.close()

    if provider == "gemini":
        return {"models": GEMINI_MODELS, "cached": False, "builtin": True}
    if provider == "claude_api":
        if not key:
            raise HTTPException(400, "No API key for Claude API — set it in Settings › Models")
        return {"models": await _fetch_anthropic(key), "cached": False, "builtin": False}
    if provider == "openai":
        if not key:
            raise HTTPException(400, "No API key for selected provider — set it in Settings › Models")
        return {"models": await _fetch_openai_compat("https://api.openai.com/v1", key), "cached": False, "builtin": False}
    if provider == "openrouter":
        if not key:
            raise HTTPException(400, "No API key for selected provider — set it in Settings › Models")
        return {"models": await _fetch_openai_compat("https://openrouter.ai/api/v1", key), "cached": False, "builtin": False}
    if provider == "opencode_go":
        if not key:
            raise HTTPException(400, "No API key for selected provider — set it in Settings › Models")
        return {"models": await _fetch_openai_compat(OPENCODE_GO_BASE_URL, key), "cached": False, "builtin": False}
    if provider == "ollama":
        return {"models": await _fetch_ollama(ollama_url), "cached": False, "builtin": False}
    if provider == "lmstudio":
        base = lmstudio_url.rstrip("/")
        if not base.endswith("/v1"):
            base = f"{base}/v1"
        return {"models": await _fetch_openai_compat(base), "cached": False, "builtin": False}
    return {"models": [], "cached": False, "builtin": True}
