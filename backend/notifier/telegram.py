"""Telegram notifications, daily digest, account linking, and inline callback handling."""
import html
import logging
import os
import secrets
import time
from datetime import datetime, timedelta, timezone

import httpx

logger = logging.getLogger("jobnavigator.telegram")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
STRONG_MATCH_SQL = "COALESCE(best_cv_score, 0) >= :threshold"

# One-time /start <code> linking tokens: code -> (account_id, expires_at_epoch)
_LINK_CODES: dict[str, tuple[str, float]] = {}


def _bot_token(db=None) -> str:
    if db is not None:
        from backend.accounts.settings import get_setting
        if get_setting(db, "telegram_bot_mode", "household") == "own":
            own = get_setting(db, "telegram_bot_token", "") or ""
            if own:
                return own
    return TELEGRAM_BOT_TOKEN or os.getenv("TELEGRAM_BOT_TOKEN", "")


def _is_enabled(db=None) -> bool:
    return bool(_bot_token(db))


def _get_chat_id(db=None) -> str:
    if db is not None:
        from backend.accounts.settings import get_setting
        return get_setting(db, "telegram_chat_id", "") or ""
    from backend.models.db import SessionLocal
    from backend.accounts.settings import get_setting
    session = SessionLocal()
    try:
        return get_setting(session, "telegram_chat_id", "") or ""
    finally:
        session.close()


def create_link_code(account_id: str, ttl_seconds: int = 600) -> str:
    """Issue a one-time `/start <code>` linking token for an account."""
    now = time.time()
    expired = [k for k, (_, exp) in _LINK_CODES.items() if exp <= now]
    for k in expired:
        _LINK_CODES.pop(k, None)
    code = secrets.token_hex(4)
    _LINK_CODES[code] = (account_id, now + ttl_seconds)
    return code


async def _send_message(chat_id, text, parse_mode="HTML", reply_markup=None, token=None):
    tok = token or TELEGRAM_BOT_TOKEN
    if not tok or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{tok}/sendMessage" if token else f"{BASE_URL}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": parse_mode}
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(url, json=payload)
        return response.status_code == 200 and bool(response.json().get("ok"))
    except (httpx.HTTPError, ConnectionError, TimeoutError, OSError, ValueError):
        return False


async def send_job_alert(data):
    job = data.get("job") if isinstance(data, dict) else None
    title = html.escape(str(getattr(job, "title", "New job") or "New job"))
    company = html.escape(str(getattr(job, "company", "") or ""))
    score = getattr(job, "best_cv_score", None)
    job_id = str(getattr(job, "id", "") or "")
    lines = [f"<b>{title}</b>" + (f" — {company}" if company else "")]
    if score is not None:
        lines.append(f"Score: <b>{int(round(score))}%</b>")
    url = getattr(job, "url", None)
    if url:
        lines.append(html.escape(str(url)))
    markup = None
    if job_id:
        markup = {
            "inline_keyboard": [[
                {"text": "Save", "callback_data": f"save:{job_id}"},
                {"text": "Skip", "callback_data": f"skip:{job_id}"},
                {"text": "Applied", "callback_data": f"applied:{job_id}"},
            ]]
        }
    return await _send_message(_get_chat_id(), "\n".join(lines), reply_markup=markup)


async def send_test_message():
    """Send a test message using the active account's Telegram configuration."""
    from backend.models.db import SessionLocal
    db = SessionLocal()
    try:
        chat_id = _get_chat_id(db)
        token = _bot_token(db)
        if not token or not chat_id:
            raise RuntimeError("Telegram bot token or chat_id is not configured")
        ok = await _send_message(chat_id, "JobNavigator Telegram test message.", token=token)
        if not ok:
            raise RuntimeError("Telegram test message failed")
        return {"ok": True}
    finally:
        db.close()


async def send_digest():
    """Send a daily digest of top new jobs and upcoming interviews for the current account."""
    from backend.models.db import SessionLocal, Job, Interview
    from backend.accounts.settings import get_setting

    db = SessionLocal()
    try:
        token = _bot_token(db)
        chat_id = _get_chat_id(db)
        if not token or not chat_id:
            return False
        if get_setting(db, "telegram_enabled", "true") == "false":
            return False
        since = datetime.now(timezone.utc) - timedelta(days=1)
        top_jobs = (
            db.query(Job)
            .filter(Job.status == "new", Job.created_at >= since)
            .order_by(Job.best_cv_score.desc().nullslast())
            .limit(5)
            .all()
        )
        upcoming = (
            db.query(Interview)
            .filter(Interview.scheduled_at >= datetime.now(timezone.utc))
            .order_by(Interview.scheduled_at.asc())
            .limit(3)
            .all()
        )
        parts = ["<b>Daily Job Digest</b>"]
        if top_jobs:
            parts.append("\n<b>Top new matches:</b>")
            for j in top_jobs:
                score_txt = f" ({int(round(j.best_cv_score))}%)" if j.best_cv_score is not None else ""
                parts.append(f"• {html.escape(j.title)} — {html.escape(j.company)}{score_txt}")
        else:
            parts.append("No new matches in the last 24h.")
        if upcoming:
            parts.append("\n<b>Upcoming interviews:</b>")
            for iv in upcoming:
                parts.append(f"• {html.escape(iv.round_name or 'Interview')} ({iv.scheduled_at.strftime('%b %d %H:%M')})")
        return await _send_message(chat_id, "\n".join(parts), token=token)
    finally:
        db.close()


async def handle_callback(callback_query: dict, db=None):
    """Handle Telegram inline button callbacks (`save:<id>`, `skip:<id>`, `applied:<id>`)."""
    if not isinstance(callback_query, dict):
        return None
    data = str(callback_query.get("data") or "")
    if ":" not in data:
        return None
    action, job_id = data.split(":", 1)
    if action not in ("save", "skip", "applied") or not job_id:
        return None

    from backend.models.db import SessionLocal, Job, Application, record_transition
    owns_db = db is None
    if owns_db:
        db = SessionLocal()
    try:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            return {"ok": False, "reason": "job_not_found"}
        if action == "skip":
            job.status = "skipped"
        elif action == "save":
            job.status = "saved"
        elif action == "applied":
            job.status = "applied"
            existing = db.query(Application).filter(Application.job_id == job.id).first()
            if not existing:
                app = Application(job_id=job.id, status="applied")
                db.add(app)
                db.flush()
                record_transition(app, "applied", "telegram")
        db.commit()
        cb_id = callback_query.get("id")
        tok = _bot_token(db)
        if cb_id and tok:
            try:
                async with httpx.AsyncClient(timeout=10) as client:
                    await client.post(
                        f"https://api.telegram.org/bot{tok}/answerCallbackQuery",
                        json={"callback_query_id": cb_id, "text": f"Marked {action}"},
                    )
            except httpx.HTTPError:
                pass
        return {"ok": True, "action": action, "job_id": job_id}
    finally:
        if owns_db:
            db.close()


async def handle_update(update: dict, db=None):
    """Process a Telegram webhook Update (supports `/start <code>` linking and inline callbacks)."""
    if not isinstance(update, dict):
        return {"ok": False}
    if "callback_query" in update:
        return await handle_callback(update["callback_query"], db=db) or {"ok": False}
    msg = update.get("message") or {}
    text = str(msg.get("text") or "").strip()
    chat_id = str((msg.get("chat") or {}).get("id") or "")
    if text.startswith("/start ") and chat_id:
        code = text.split(" ", 1)[1].strip()
        entry = _LINK_CODES.pop(code, None)
        if entry and entry[1] > time.time():
            account_id = entry[0]
            from backend.accounts.context import use_account
            from backend.accounts.settings import put_setting
            from backend.models.db import SessionLocal
            owns_db = db is None
            if owns_db:
                db = SessionLocal()
            try:
                with use_account(account_id):
                    put_setting(db, "telegram_chat_id", chat_id)
                    put_setting(db, "telegram_enabled", "true")
                await _send_message(chat_id, "Linked this chat to your JobNavigator account.")
                return {"ok": True, "linked": account_id}
            finally:
                if owns_db:
                    db.close()
    return {"ok": True}
