"""LLM helper endpoints — Gemini model catalog & effort configuration."""
from fastapi import APIRouter

router = APIRouter(prefix="/llm", tags=["settings"])

GEMINI_MODELS = [
    {"id": "gemini-2.5-flash", "name": "Gemini 2.5 Flash"},
    {"id": "gemini-2.5-pro", "name": "Gemini 2.5 Pro"},
    {"id": "gemini-2.0-flash", "name": "Gemini 2.0 Flash"},
]


@router.get("/efforts")
async def list_efforts():
    return {"efforts": {}}


@router.get("/models")
async def list_models(provider: str = "gemini"):
    return {"models": GEMINI_MODELS, "cached": False, "builtin": True}
