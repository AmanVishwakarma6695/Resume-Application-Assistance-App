"""Tracer link redirect and click-analytics endpoints."""
import hashlib
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from backend.accounts.context import unscoped
from backend.models.db import Resume, TracerClickEvent, TracerLink, get_db

public_router = APIRouter(tags=["tracer"])
api_router = APIRouter(tags=["tracer"])

_BOT_TOKENS = ("bot", "crawler", "spider", "slurp", "headless", "curl", "python-requests", "httpx", "wget")


def _parse_ua(ua: str) -> tuple[str, str, str, bool]:
    low = (ua or "").lower()
    is_bot = any(tok in low for tok in _BOT_TOKENS)
    if "mobile" in low or "iphone" in low or "android" in low:
        device = "mobile"
    elif "tablet" in low or "ipad" in low:
        device = "tablet"
    elif low:
        device = "desktop"
    else:
        device = "unknown"

    if "edg/" in low:
        family = "Edge"
    elif "chrome/" in low:
        family = "Chrome"
    elif "firefox/" in low:
        family = "Firefox"
    elif "safari/" in low:
        family = "Safari"
    else:
        family = "unknown"

    if "windows" in low:
        os_family = "Windows"
    elif "mac os" in low or "macintosh" in low:
        os_family = "macOS"
    elif "android" in low:
        os_family = "Android"
    elif "iphone" in low or "ipad" in low:
        os_family = "iOS"
    elif "linux" in low:
        os_family = "Linux"
    else:
        os_family = "unknown"

    return device, family, os_family, is_bot


def record_and_resolve(token: str, request: Request, db: Session) -> str:
    """Look up an active TracerLink unscoped, record a TracerClickEvent, and return destination_url."""
    with unscoped():
        link = db.query(TracerLink).filter(TracerLink.token == token, TracerLink.is_active == True).first()
        if not link:
            raise HTTPException(status_code=404, detail="Tracer link not found")
        dest = str(link.destination_url or "").strip()
        if not dest.lower().startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Invalid tracer destination")

        ua = request.headers.get("user-agent", "")
        device, ua_family, os_family, is_bot = _parse_ua(ua)
        ref = request.headers.get("referer") or ""
        ref_host = urlparse(ref).hostname if ref else None
        client_host = request.client.host if request.client else ""
        ip_hash = hashlib.sha256(client_host.encode("utf-8")).hexdigest()[:16] if client_host else None

        ev = TracerClickEvent(
            tracer_link_id=link.id,
            device_type=device,
            ua_family=ua_family,
            os_family=os_family,
            referrer_host=ref_host,
            ip_hash=ip_hash,
            is_likely_bot=is_bot,
        )
        db.add(ev)
        db.commit()
        return dest


@public_router.get("/cv/{token}")
def redirect_tracer(token: str, request: Request, db: Session = Depends(get_db)):
    """Public tracer link redirect: records click and 302-redirects to destination_url."""
    dest = record_and_resolve(token, request, db)
    return RedirectResponse(url=dest, status_code=302)


@api_router.get("/resumes/{resume_id}/tracer-stats")
def get_resume_tracer_stats(resume_id: str, db: Session = Depends(get_db)):
    """Return tracer link click counts and recent events for an owned resume."""
    resume = db.query(Resume).filter(Resume.id == resume_id).first()
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")
    links = db.query(TracerLink).filter(TracerLink.resume_id == resume.id).all()
    items = []
    total_clicks = 0
    for ln in links:
        events = (
            db.query(TracerClickEvent)
            .filter(TracerClickEvent.tracer_link_id == ln.id)
            .order_by(TracerClickEvent.clicked_at.desc())
            .limit(50)
            .all()
        )
        clicks = len(events)
        total_clicks += clicks
        items.append({
            "token": ln.token,
            "source_label": ln.source_label,
            "destination_url": ln.destination_url,
            "is_active": ln.is_active,
            "clicks": clicks,
            "events": [
                {
                    "clicked_at": ev.clicked_at.isoformat() if ev.clicked_at else None,
                    "device_type": ev.device_type,
                    "ua_family": ev.ua_family,
                    "os_family": ev.os_family,
                    "referrer_host": ev.referrer_host,
                    "is_likely_bot": ev.is_likely_bot,
                }
                for ev in events
            ],
        })
    return {"resume_id": str(resume.id), "total_clicks": total_clicks, "links": items}
