"""Telegram notification boundary with safe no-op behavior when unconfigured."""
import os
import httpx

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
STRONG_MATCH_SQL = "COALESCE(best_cv_score, 0) >= :threshold"


def _is_enabled():
    return bool(TELEGRAM_BOT_TOKEN)


def _get_chat_id():
    from backend.models.db import SessionLocal
    from backend.accounts.settings import get_setting
    db = SessionLocal()
    try:
        return get_setting(db, "telegram_chat_id", "")
    finally:
        db.close()


async def _send_message(chat_id, text, parse_mode="HTML"):
    if not TELEGRAM_BOT_TOKEN or not chat_id:
        return False
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(f"{BASE_URL}/sendMessage", json={"chat_id": chat_id, "text": text, "parse_mode": parse_mode})
        return response.status_code == 200 and bool(response.json().get("ok"))
    except (httpx.HTTPError, ValueError):
        return False


async def send_job_alert(data):
    job = data.get("job") if isinstance(data, dict) else None
    title = getattr(job, "title", "New job")
    company = getattr(job, "company", "")
    return await _send_message(_get_chat_id(), f"{title} — {company}")


async def send_digest():
    return False


async def handle_callback(*args, **kwargs):
    return None
