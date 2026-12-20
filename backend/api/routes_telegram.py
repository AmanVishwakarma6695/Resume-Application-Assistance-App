"""Telegram linking, webhook, and test/digest endpoints."""
import hmac
import os
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from backend.accounts.settings import get_setting
from backend.models.db import get_db
from backend.notifier import telegram

router = APIRouter(prefix="/telegram", tags=["integrations"])


@router.post("/link-code")
def issue_link_code(request: Request):
    account_id = getattr(request.state, "account_id", None)
    if not account_id:
        raise HTTPException(status_code=409, detail="no_account")
    return {"code": telegram.create_link_code(account_id), "expires_in": 600}


@router.post("/test", status_code=202)
async def test_telegram():
    from backend.job_monitor import launch_background

    async def _do():
        return await telegram.send_test_message()

    run_id = launch_background("telegram_test", _do, trigger="manual")
    return {"run_id": run_id, "status": "running"}


@router.post("/digest")
async def trigger_digest():
    ok = await telegram.send_digest()
    return {"ok": ok}


@router.post("/webhook")
async def telegram_webhook(
    request: Request,
    x_telegram_bot_api_secret_token: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
):
    expected = (
        os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
        or get_setting(db, "telegram_webhook_secret", "")
        or get_setting(db, "telegram_own_webhook_secret", "")
    )
    if expected and not hmac.compare_digest(x_telegram_bot_api_secret_token or "", expected):
        raise HTTPException(status_code=403, detail="Invalid Telegram webhook secret")
    body = await request.json()
    return await telegram.handle_update(body, db=db)
