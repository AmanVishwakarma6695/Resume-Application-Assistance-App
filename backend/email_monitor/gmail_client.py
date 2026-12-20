"""Gmail monitor: OAuth2 token refresh, message polling, and application reply classification."""
import base64
import json
import logging
import os
import re
from urllib.parse import urlencode

import httpx

logger = logging.getLogger("jobnavigator.gmail")

GMAIL_CLIENT_ID = os.getenv("GMAIL_CLIENT_ID", "")
GMAIL_CLIENT_SECRET = os.getenv("GMAIL_CLIENT_SECRET", "")
GMAIL_REFRESH_TOKEN = os.getenv("GMAIL_REFRESH_TOKEN", "")

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
_MAX_PROCESSED = 500


def _resolve_oauth_creds(db=None):
    client_id = GMAIL_CLIENT_ID or os.getenv("GMAIL_CLIENT_ID", "")
    client_secret = GMAIL_CLIENT_SECRET or os.getenv("GMAIL_CLIENT_SECRET", "")
    refresh_token = GMAIL_REFRESH_TOKEN or os.getenv("GMAIL_REFRESH_TOKEN", "")
    if not refresh_token and db is not None:
        from backend.accounts.settings import get_setting
        refresh_token = get_setting(db, "gmail_refresh_token", "") or ""
    return client_id, client_secret, refresh_token


def build_auth_url(redirect_uri: str, state: str = "") -> str:
    """Build the Google OAuth2 consent URL for gmail.readonly."""
    client_id, _, _ = _resolve_oauth_creds()
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "https://www.googleapis.com/auth/gmail.readonly",
        "access_type": "offline",
        "prompt": "consent",
    }
    if state:
        params["state"] = state
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"


async def exchange_code(code: str, redirect_uri: str) -> dict:
    """Exchange an OAuth2 authorization code for tokens."""
    client_id, client_secret, _ = _resolve_oauth_creds()
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(_TOKEN_URL, data={
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        })
    if resp.status_code >= 400:
        raise ValueError(f"OAuth token exchange failed ({resp.status_code})")
    return resp.json()


async def _get_access_token() -> str:
    client_id, client_secret, refresh_token = _resolve_oauth_creds()
    if not refresh_token:
        from backend.models.db import SessionLocal
        s = SessionLocal()
        try:
            _, _, refresh_token = _resolve_oauth_creds(s)
        finally:
            s.close()
    if not refresh_token:
        return ""
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(_TOKEN_URL, data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        })
    if resp.status_code >= 400:
        logger.warning("Gmail access token refresh failed with HTTP %s", resp.status_code)
        return ""
    return str((resp.json() or {}).get("access_token") or "")


def _load_processed_ids(db=None, *args, **kwargs) -> set:
    if db is None:
        return set()
    from backend.accounts.settings import get_setting
    raw = get_setting(db, "gmail_processed_ids", "[]")
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        return set(data) if isinstance(data, list) else set()
    except (TypeError, ValueError):
        return set()


def _save_processed_ids(db, ids: list[str]) -> None:
    if db is None:
        return
    from backend.accounts.settings import put_setting
    put_setting(db, "gmail_processed_ids", json.dumps(ids[-_MAX_PROCESSED:]))


def _company_tokens(company):
    return [token.casefold() for token in re.findall(r"[A-Za-z0-9]+", str(company or "")) if len(token) >= 4]


def _email_matches_company(company, from_header, subject, body, sender_domain):
    tokens = _company_tokens(company)
    if not tokens:
        return False
    sender = str(from_header or "").casefold()
    domain = str(sender_domain or "").casefold()
    body_l = str(body or "").casefold()
    subject_l = str(subject or "").casefold()
    if any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", sender) for token in tokens):
        return True
    if any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", domain) for token in tokens):
        return True
    if any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", subject_l) for token in tokens):
        return True
    return any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", body_l) for token in tokens)


def _match_email_to_application(db, from_header, subject, body, sender_domain):
    from backend.models.db import Application
    for app in db.query(Application).filter(Application.status.notin_(("rejected", "withdrawn"))).all():
        company = getattr(getattr(app, "job", None), "company", "")
        if _email_matches_company(company, from_header, subject, body, sender_domain):
            return app
    return None


def _apply_llm_result_to_app(db, app, result, body, subject):
    from backend.models.db import record_transition
    app.last_email_snippet = str(body or "")[:1000]
    app.last_email_subject = str(subject or "")[:500]
    new_status = str((result or {}).get("status") or "no_change").strip().lower()
    ranks = {"no_change": -1, "applied": 0, "screening": 1, "interview": 3, "offer": 4, "rejected": 99}
    current = str(getattr(app, "status", "") or "").lower()
    if new_status in ranks and ranks[new_status] > ranks.get(current, -1):
        record_transition(app, new_status, "email")
    db.commit()


def _decode_body(payload: dict) -> str:
    if not isinstance(payload, dict):
        return ""
    body_data = (payload.get("body") or {}).get("data")
    if body_data:
        try:
            padded = body_data + "=" * (-len(body_data) % 4)
            return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8", errors="ignore")
        except Exception:
            pass
    for part in payload.get("parts") or []:
        if part.get("mimeType") in ("text/plain", "text/html"):
            text = _decode_body(part)
            if text:
                return text
    return ""


def _keyword_classify(subject: str, body: str) -> dict:
    text = f"{subject}\n{body}".lower()
    if any(w in text for w in ("unfortunately", "not moving forward", "other candidates", "regret to inform", "position has been filled")):
        return {"status": "rejected", "confidence": 0.8}
    if any(w in text for w in ("offer letter", "pleased to offer", "extend an offer")):
        return {"status": "offer", "confidence": 0.8}
    if any(w in text for w in ("schedule an interview", "interview invitation", "technical interview", "meet with the team")):
        return {"status": "interview", "confidence": 0.75}
    if any(w in text for w in ("recruiter screen", "phone screen", "introductory call", "quick chat")):
        return {"status": "screening", "confidence": 0.7}
    return {"status": "no_change", "confidence": 0.5}


async def _classify_reply(subject: str, body: str, company: str, db=None) -> dict:
    from backend.accounts.settings import get_setting
    enabled = (get_setting(db, "email_llm_enabled", "true") if db is not None else "true") != "false"
    if enabled:
        try:
            from backend.analyzer.llm_client import call_llm
            from backend.analyzer.model_json import parse_model_json
            system = (
                "Classify a job-application email reply into JSON with keys: "
                "status (one of: no_change, screening, interview, offer, rejected) and confidence (0..1)."
            )
            prompt = f"Company: {company}\nSubject: {subject}\nBody:\n{body[:2500]}"
            resp = await call_llm(prompt, system, max_tokens=200)
            parsed = parse_model_json(resp["text"])
            if isinstance(parsed, dict) and parsed.get("status"):
                return parsed
        except Exception:
            pass
    return _keyword_classify(subject, body)


async def check_emails():
    """Poll Gmail for recent replies, classify them, and update matching Applications."""
    from backend.models.db import SessionLocal
    from backend.activity import log_activity

    db = SessionLocal()
    try:
        token = await _get_access_token()
        if not token:
            return None
        processed = _load_processed_ids(db)
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(timeout=20) as client:
            list_resp = await client.get(
                f"{_GMAIL_API}/messages",
                headers=headers,
                params={"q": "in:inbox newer_than:7d", "maxResults": 25},
            )
            if list_resp.status_code >= 400:
                logger.warning("Gmail messages.list failed with HTTP %s", list_resp.status_code)
                return None
            messages = (list_resp.json() or {}).get("messages") or []
            replies = 0
            new_ids = list(processed)
            for item in messages:
                msg_id = item.get("id")
                if not msg_id or msg_id in processed:
                    continue
                msg_resp = await client.get(f"{_GMAIL_API}/messages/{msg_id}", headers=headers, params={"format": "full"})
                if msg_resp.status_code >= 400:
                    continue
                payload = (msg_resp.json() or {}).get("payload") or {}
                hdrs = {h.get("name", "").lower(): h.get("value", "") for h in (payload.get("headers") or [])}
                from_hdr = hdrs.get("from", "")
                subject = hdrs.get("subject", "")
                domain_m = re.search(r"@([A-Za-z0-9.-]+)", from_hdr)
                sender_domain = domain_m.group(1) if domain_m else ""
                body = _decode_body(payload)
                app = _match_email_to_application(db, from_hdr, subject, body, sender_domain)
                if app is not None:
                    company = getattr(getattr(app, "job", None), "company", "")
                    result = await _classify_reply(subject, body, company, db=db)
                    _apply_llm_result_to_app(db, app, result, body, subject)
                    replies += 1
                new_ids.append(msg_id)
            if len(new_ids) != len(processed):
                _save_processed_ids(db, new_ids)
            if replies:
                log_activity("email", f"Classified {replies} email repl{'y' if replies == 1 else 'ies'}", db=db)
            return {"messages": len(messages), "replies": replies}
    finally:
        db.close()
