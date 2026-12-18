"""Gmail monitor boundary and application matching helpers.

The scheduler imports this module even when Gmail is not configured. Returning
an empty result keeps the scheduled job safe on installations that use no email
integration; configured deployments can replace this implementation with the
OAuth client without changing scheduler contracts.
"""
import re
import httpx

GMAIL_CLIENT_ID = ""
GMAIL_CLIENT_SECRET = ""
GMAIL_REFRESH_TOKEN = ""


async def _get_access_token():
    return ""


def _load_processed_ids(*args, **kwargs):
    return set()


def _company_tokens(company):
    return [token.casefold() for token in re.findall(r"[A-Za-z0-9]+", str(company or "")) if len(token) >= 4]


def _email_matches_company(company, from_header, subject, body, sender_domain):
    tokens = _company_tokens(company)
    if not tokens:
        return False
    sender = str(from_header or "").casefold()
    domain = str(sender_domain or "").casefold()
    subject = str(subject or "").casefold()
    body = str(body or "").casefold()
    if any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", sender) for token in tokens):
        return True
    if any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", domain) for token in tokens):
        return True
    return any(re.search(r"(?<![a-z0-9])" + re.escape(token) + r"(?![a-z0-9])", body) for token in tokens)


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


async def check_emails():
    token = await _get_access_token()
    if not token:
        return {"messages": 0, "replies": 0}
    _load_processed_ids()
    return {"messages": 0, "replies": 0}
