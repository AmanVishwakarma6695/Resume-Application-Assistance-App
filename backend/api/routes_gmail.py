"""Gmail OAuth2 and manual polling endpoints."""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from backend.accounts.settings import get_setting, put_setting
from backend.email_monitor import gmail_client
from backend.models.db import get_db

router = APIRouter(prefix="/gmail", tags=["integrations"])


def _redirect_uri(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    return f"{base}/api/gmail/callback"


@router.get("/status")
def gmail_status(db: Session = Depends(get_db)):
    cid, csec, tok = gmail_client._resolve_oauth_creds(db)
    return {
        "configured": bool(cid and csec),
        "connected": bool(tok),
        "status": get_setting(db, "gmail_token_status", "disconnected" if not tok else "connected"),
    }


@router.get("/auth-url")
def gmail_auth_url(request: Request, db: Session = Depends(get_db)):
    cid, csec, _ = gmail_client._resolve_oauth_creds(db)
    if not cid or not csec:
        raise HTTPException(status_code=503, detail="GMAIL_CLIENT_ID and GMAIL_CLIENT_SECRET are not configured")
    return {"url": gmail_client.build_auth_url(_redirect_uri(request))}


@router.get("/callback")
async def gmail_callback(
    request: Request,
    code: str = Query(...),
    db: Session = Depends(get_db),
):
    try:
        tokens = await gmail_client.exchange_code(code, _redirect_uri(request))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    refresh = tokens.get("refresh_token")
    if refresh:
        put_setting(db, "gmail_refresh_token", refresh)
        put_setting(db, "gmail_token_status", "connected")
    return {"connected": bool(refresh or gmail_client._resolve_oauth_creds(db)[2])}


@router.post("/disconnect")
def gmail_disconnect(db: Session = Depends(get_db)):
    put_setting(db, "gmail_refresh_token", "")
    put_setting(db, "gmail_token_status", "disconnected")
    return {"connected": False}


@router.post("/check")
async def gmail_check_now():
    result = await gmail_client.check_emails()
    return result or {"messages": 0, "replies": 0}
