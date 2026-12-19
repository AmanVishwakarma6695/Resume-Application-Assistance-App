"""LLM helper endpoints — Gemini model catalog & effort configuration."""
from fastapi import APIRouter, HTTPException
from backend.models.db import SessionLocal
from backend.analyzer.llm_client import provider_api_key

router = APIRouter(prefix="/llm", tags=["settings"])

GEMINI_MODELS = [
    {"id": "gemini-3.5-flash-lite", "name": "Gemini 3.5 Flash Lite"},
    {"id": "gemini-flash-latest", "name": "Gemini Flash Latest"},
    {"id": "gemini-3.1-flash-lite", "name": "Gemini 3.1 Flash Lite"},
    {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash"},
]


def _resolve_key(db, provider: str) -> str:
    return provider_api_key(db, provider)


async def _fetch_anthropic(key: str):
    return [{"id": "claude-sonnet-4-6", "name": "Claude Sonnet 4.6"}]


@router.get("/efforts")
async def list_efforts():
    return {"efforts": {}}


@router.get("/runners")
async def list_runners():
    """Compatibility endpoint used by the MCP read-only runner tool."""
    return {"runners": []}


@router.get("/models")
async def list_models(provider: str = "gemini"):
    db = SessionLocal()
    try:
        key = _resolve_key(db, provider)
    finally:
        db.close()
    if provider == "gemini":
        return {"models": GEMINI_MODELS, "cached": False, "builtin": True}
    if provider == "claude_api":
        if not key:
            raise HTTPException(400, "No API key for Claude API — set it in Settings › Models")
        return {"models": await _fetch_anthropic(key), "cached": False, "builtin": False}
    if provider in ("openai", "openrouter", "opencode_go") and not key:
        raise HTTPException(400, "No API key for selected provider — set it in Settings › Models")
    return {"models": [], "cached": False, "builtin": True}
