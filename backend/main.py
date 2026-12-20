"""FastAPI entry point for JS."""
import logging
from contextlib import asynccontextmanager, nullcontext
from typing import Annotated, Optional

from fastapi import Depends, FastAPI, Query, Request, HTTPException
from fastapi.responses import JSONResponse
from starlette.responses import Response as _Response
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from backend.models.db import create_tables, SessionLocal, JobRun
from backend.accounts.settings import get_install_setting, install_row, put_setting
from backend.seed import run_seeds
from backend.config import INITIAL_API_KEY
from backend.job_monitor import launch_background, JobAlreadyRunningError, get_all_running, is_running, _get_running_by_job_type, cleanup_stale_runs, sanitize_run_error

from backend.api.routes_settings import router as settings_router
from backend.api.routes_jobs import router as jobs_router
from backend.api.routes_applications import router as applications_router
from backend.api.routes_companies import router as companies_router
from backend.api.routes_searches import router as searches_router
from backend.api.routes_resumes import router as resumes_router
from backend.api.routes_persona import router as persona_router
from backend.api.routes_cover_letters import router as cover_letters_router
from backend.api.routes_linkedin import router as linkedin_router
from backend.api.routes_updates import router as updates_router
from backend.api.routes_autofill import router as autofill_router
from backend.api.routes_llm import router as llm_router
from backend.api.routes_generate_batch import router as generate_batch_router
from backend.api.routes_accounts import router as accounts_router
from backend.api.routes_gmail import router as gmail_router
from backend.api.routes_telegram import router as telegram_router
from backend.api.routes_tracer import public_router as tracer_public_router, api_router as tracer_api_router
from backend.scraper._shared.link_kinds import job_link

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("jobnavigator")

# httpx logs every request URL at INFO, and the Telegram API carries the bot token in
# the path — so each alert wrote the token into the container log in cleartext
# (R4-T5-03). The app logs its own outcomes for every outbound call it cares about.
for _noisy in ("httpx", "httpcore"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: create tables, seed data, start scheduler."""
    logger.info("Starting JS backend...")
    # First, so the line is in the log even if the migration below fails: code
    # pulled without pulling or rebuilding the image runs in the old image.
    from backend.image_check import log_image_status
    log_image_status()
    from backend.models.db import lock_timeout_exempt
    with lock_timeout_exempt():
        create_tables()
        run_seeds()

    # Set initial API key if dashboard_api_key is empty
    db = SessionLocal()
    try:
        setting = install_row(db, "dashboard_api_key")
        if setting and not setting.value:
            setting.value = INITIAL_API_KEY
            db.commit()
    finally:
        db.close()

    # Clean up stale job runs from previous process (every account's: system code)
    from backend.accounts.context import unscoped
    with unscoped():
        cleanup_stale_runs()

    # Start scheduler
    from backend.scheduler import scheduler, configure_scheduler, scheduler_disabled
    if scheduler_disabled():
        # QA F9 / T2-01: JN_SCHEDULER_DISABLED=1 for throwaway/staging copies of real data.
        logger.warning("JN_SCHEDULER_DISABLED is set: the scheduler is NOT started "
                       "(no scrapes, email checks, digests or backups run).")
    else:
        configure_scheduler()
        # The LinkedIn employer-link lookup runs after every scrape, not on a clock.
        from backend.job_monitor import on_scrape_finished
        from backend.scheduler import lookup_after_scrape
        on_scrape_finished(lookup_after_scrape)
        # QA F4 / R1-01: the scheduler's timers capture the context of whoever wakes it.
        from backend.accounts.context import run_in_clean_context
        run_in_clean_context(scheduler.start)
        logger.info("Database initialized, seeded, scheduler started.")

    run_mcp = mcp_server.endpoint.run if mcp_server else nullcontext
    async with run_mcp():
        yield

    if scheduler.running:
        scheduler.shutdown()
    logger.info("Shutting down JS backend...")


OPENAPI_TAGS = [
    {"name": "triggers", "description": "Manual trigger endpoints - run scrapes, analysis, etc. on demand"},
    {"name": "scheduler", "description": "View scheduled jobs"},
    {"name": "stats", "description": "Aggregate statistics and scrape history"},
    {"name": "settings", "description": "Global settings (key-value store)"},
    {"name": "searches", "description": "Search configurations for job scraping"},
    {"name": "companies", "description": "Company management - scrape URLs, Resume selection, filters"},
    {"name": "jobs", "description": "Job listings discovered by scrapers"},
    {"name": "applications", "description": "Job applications tracked by Chrome extension and dashboard"},
    {"name": "monitor", "description": "Job execution monitoring — active runs, run history"},
    {"name": "system", "description": "Health check and system info"},
]

from backend.version import APP_VERSION  # noqa: E402 — released version (major.minor); Settings and /health

app = FastAPI(
    title="JS API",
    version=APP_VERSION,
    description=(
        "Personal job hunt automation system. Scrapes job boards and career pages, "
        "scores jobs against resumes with Gemini API.\n\n"
        "**Auth:** Pass `X-API-Key` header with dashboard API key. "
        "Health, docs, and OpenAPI endpoints skip auth."
    ),
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)

# CORS — allow dashboard frontend (configurable via ALLOWED_ORIGINS env var)
import os as _os_cors
_allowed_origins = _os_cors.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost,http://localhost:3000,http://localhost:80"
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _allowed_origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── DB pool saturation → 503, fast ───────────────────────────────────────────
# The engine's pool_timeout is short (5 s) so a drained pool fails instead of
# hanging. Both surfaces of that failure answer the same way: a 503 with
# Retry-After, never a 30 s stall or a stack trace.
from sqlalchemy.exc import TimeoutError as _PoolTimeout


def _pool_busy_response() -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "Database is busy, retry shortly"},
        headers={"Retry-After": "5"},
    )


# ── API Key auth middleware ──────────────────────────────────────────────────
# MT-10: install password (X-API-Key header or jn_session cookie), then the account
# (signed X-Account-Token header, else the signed jn_account cookie, else the owner when
# the install has one account, else 401 account_required; a bad token is 401
# invalid_account_token). The rules, the cookie and the token format are documented in
# backend/accounts/auth.py.
import hmac as _hmac_mw
from backend.accounts.context import owner_context, owner_unlocked, use_account, is_unscoped
from backend.accounts import auth as acct_auth

# Paths that NEVER require auth (exact or prefix match)
_PUBLIC_PREFIXES = ("/health", "/docs", "/openapi.json", "/redoc", "/api/auth/set-session", "/api/auth/verify", "/api/auth/logout", "/cv", "/api/telegram/webhook", "/api/gmail/callback")
_ACCOUNT_OPTIONAL = ("/api/auth/me", "/api/auth/accounts", "/api/auth/switch", "/api/auth/verify-pin")


def _account_required_response(detail: str, clear_cookie: bool = False) -> JSONResponse:
    headers = {acct_auth.AUTH_HEADER: "account"} if detail == acct_auth.ACCOUNT_REQUIRED else None
    resp = JSONResponse(status_code=401, content={"detail": detail}, headers=headers)
    if clear_cookie:
        # QA F3 / R2-03: a stale jn_account (removed account, changed PIN) is dropped.
        acct_auth.clear_account_cookie(resp)
    return resp


def _secret_eq(given, expected) -> bool:
    """Constant-time compare that never raises: `hmac.compare_digest(str, str)` raises
    TypeError on non-ASCII text (a latin-1 header or cookie byte, QA F3 / R2-07), so both
    sides are compared as UTF-8 bytes; anything that is not a string is not the secret."""
    if not isinstance(given, str) or not isinstance(expected, str):
        return False
    return _hmac_mw.compare_digest(given.encode("utf-8", "surrogatepass"),
                                   expected.encode("utf-8", "surrogatepass"))


@app.middleware("http")
async def api_key_auth(request: Request, call_next):
    return await _api_key_auth(request, call_next)


async def _as_owner(request: Request, call_next):
    with owner_context():
        return await call_next(request)


async def _api_key_auth(request: Request, call_next):
    path = request.url.path

    # Let CORS preflight requests pass through so CORSMiddleware can respond
    if request.method == "OPTIONS":
        return await _as_owner(request, call_next)

    # Public endpoints (they resolve their own rows: tracer tokens are looked up unscoped)
    if any(path == p or path.startswith(p + "/") or path == p.rstrip("/") for p in _PUBLIC_PREFIXES):
        return await _as_owner(request, call_next)
    # docs subpaths
    if path.startswith("/docs"):
        return await _as_owner(request, call_next)
    # A signed link (`?link=`) opens one method and path as one account, with no key.
    link = request.query_params.get(acct_auth.LINK_PARAM)
    if link:
        early, acc = await run_in_threadpool(_signed_link_sync, request.method, path, link)
        if early is not None:
            return early
        request.state.account_id = acc["id"]
        request.state.owner_unlocked_until = 0
        request.state.owner_unlock_id = None
        with use_account(acc["id"]):
            return await call_next(request)

    # Accept either X-API-Key header (API clients, extension) OR jn_session cookie (browser)
    header_key = request.headers.get("X-API-Key", "")
    api_key = header_key or request.cookies.get("jn_session", "")

    # QA F4 / R1-11: the key check, the account lookup and the last-active write are
    # blocking DB calls; they run in the threadpool (which copies the context), so a
    # slow DB or a pool wait stalls this request only, not the event loop.
    early, res = await run_in_threadpool(
        _authenticate_sync, path, api_key,
        request.headers.get(acct_auth.TOKEN_HEADER, ""),
        request.cookies.get(acct_auth.COOKIE_NAME, ""))
    if early is not None:
        return early

    optional = path in _ACCOUNT_OPTIONAL
    if res is not None and res.error and not (optional and res.error == acct_auth.ACCOUNT_REQUIRED):
        return _account_required_response(res.error, clear_cookie=res.clear_cookie)
    if res is None or res.account is None:
        request.state.account_id = None
        request.state.owner_unlocked_until = 0
        request.state.owner_unlock_id = None
        return await _as_owner(request, call_next)
    request.state.account_id = res.account["id"]
    request.state.owner_unlocked_until = res.unlocked_until
    request.state.owner_unlock_id = res.unlock_id
    acc_id = str(res.account["id"])
    changed = _account_changed_response(request, path, res.account, acc_id)
    if changed is not None:
        return changed
    unlocked = bool(res.unlocked_until) and res.unlocked_until > acct_auth._now()
    with use_account(res.account["id"]), owner_unlocked(unlocked):
        resp = await call_next(request)
    resp.headers[acct_auth.ACCOUNT_HEADER] = acc_id
    return resp


# QA F7 / R6-01: writes from a tab that still shows another account. The switch itself
# (and the PIN check before it) is how a tab changes account, so it is never refused.
_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_EXPECT_EXEMPT = ("/api/auth/switch", "/api/auth/verify-pin", "/api/auth/logout")


def _account_changed_response(request: Request, path: str, account: dict, acc_id: str):
    """409 `account_changed` when a write names an expected account that is not the one
    this request resolved to; None otherwise (no header, a read, or the switch)."""
    if request.method not in _WRITE_METHODS or path in _EXPECT_EXEMPT:
        return None
    expected = request.headers.get(acct_auth.EXPECTED_ACCOUNT_HEADER, "").strip().lower()
    if not expected or expected == acc_id.lower():
        return None
    logger.info("refused a %s %s from a tab loaded for another account", request.method, path)
    return JSONResponse(
        status_code=409,
        content={"detail": acct_auth.ACCOUNT_CHANGED,
                 "account": {"id": acc_id, "name": account.get("name") or ""}},
        headers={acct_auth.ACCOUNT_HEADER: acc_id})


def _signed_link_sync(method: str, path: str, link: str):
    """(early response or None, account) for a `?link=` request. Runs in the threadpool."""
    db = SessionLocal()
    try:
        acc = acct_auth.account_from_link_token(db, link, method, path)
    except _PoolTimeout:
        logger.warning("DB pool exhausted while checking a signed link for %s", path)
        return _pool_busy_response(), None
    finally:
        db.close()
    if acc is None:
        return JSONResponse(status_code=401, content={"detail": "invalid_link"}), None
    return None, acc


def _authenticate_sync(path: str, api_key: str, token: str, cookie: str):
    """(early response or None, account resolution or None). Runs in the threadpool."""
    # A middleware runs outside FastAPI's exception handlers, so a pool timeout
    # here would surface as a bare connection error, not a status code. The
    # connection is acquired lazily by the query, not by SessionLocal().
    db = SessionLocal()
    try:
        try:
            expected = get_install_setting(db, "dashboard_api_key", INITIAL_API_KEY)
        except _PoolTimeout:
            logger.warning("DB pool exhausted while authenticating %s", path)
            return _pool_busy_response(), None
        # First-run: no key configured → allow everything
        if not expected:
            # WARNING-level so operators see this in logs when they shouldn't (e.g.,
            # dashboard_api_key setting cleared by a botched DB restore).
            logger.warning(
                "api key BYPASS (first-run mode): path=%s — dashboard_api_key setting is empty",
                path,
            )
        else:
            # Key configured → require match (timing-safe compare)
            if not api_key:
                return JSONResponse(status_code=401, content={"detail": "API key required"}), None
            if not _secret_eq(api_key, expected):
                return JSONResponse(status_code=401, content={"detail": "Invalid API key"}), None

        # Tests that drive the app on their own throwaway engine run unscoped (system
        # context); production requests never arrive unscoped.
        if is_unscoped():
            return None, None
        try:
            # QA F1 (R2-01): the signed X-Account-Token, else the jn_account cookie,
            # else the one-account owner. A bare X-Account header is never read.
            res = acct_auth.resolve_request(db, token, cookie)
        except _PoolTimeout:
            logger.warning("DB pool exhausted while resolving the account for %s", path)
            return _pool_busy_response(), None
        if res is not None and res.account is not None:
            # MT-11: at most one UPDATE per account per minute (in-memory throttle).
            acct_auth.touch_last_active(db, res.account["id"])
        return None, res
    finally:
        db.close()


# ── Auth endpoints (cookie session) ──────────────────────────────────────────
import hmac as _hmac
import time as _time
from fastapi import Response as _Response

# ── Brute-force throttle for the two unauthenticated auth endpoints ──────────
# They answered 401 at ~276 req/s with no delay and no lockout (R4-T5-06). In-memory
# per-IP failure counter: N failures inside the window → 429 + Retry-After; a
# successful verify clears the bucket. Process-local by design (single-user app,
# one backend process) — a restart forgives everything, which is fine.
_AUTH_FAIL_LIMIT = 10
_AUTH_FAIL_WINDOW = 60.0
_auth_failures: dict[str, list[float]] = {}


def _auth_client_ip(request: Request) -> str:
    """Caller IP. Through Caddy every browser request has the proxy's IP as the peer,
    so prefer the forwarded client address — otherwise one LAN attacker would lock
    out the dashboard itself."""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        first = fwd.split(",")[0].strip()
        if first:
            return first
    return request.client.host if request.client else "unknown"


def _auth_throttle(request: Request) -> None:
    """Raise 429 with Retry-After while this IP is over the failure budget."""
    ip = _auth_client_ip(request)
    now = _time.monotonic()
    hits = [t for t in _auth_failures.get(ip, []) if now - t < _AUTH_FAIL_WINDOW]
    if hits:
        _auth_failures[ip] = hits
    else:
        _auth_failures.pop(ip, None)
    if len(hits) >= _AUTH_FAIL_LIMIT:
        retry_after = max(1, int(_AUTH_FAIL_WINDOW - (now - hits[0])) + 1)
        logger.warning("auth throttle: %s locked out for %ss", ip, retry_after)
        raise HTTPException(
            status_code=429, detail="Too many failed attempts",
            headers={"Retry-After": str(retry_after)},
        )


def _auth_record_failure(request: Request) -> None:
    _auth_failures.setdefault(_auth_client_ip(request), []).append(_time.monotonic())


def _auth_clear_failures(request: Request) -> None:
    _auth_failures.pop(_auth_client_ip(request), None)


def _reset_auth_throttle() -> None:
    """Drop every bucket (tests, and a manual unlock)."""
    _auth_failures.clear()


@app.post("/api/auth/verify", tags=["auth"], summary="Verify an API key without setting a session")
async def verify_api_key(body: dict, request: Request):
    """Validate API key. Returns 200 {ok: true} on match, 401 otherwise, 429 after too many failures from one IP."""
    _auth_throttle(request)
    # hmac.compare_digest() raises TypeError on a non-string, and this endpoint is
    # unauthenticated — anything that is not a string is simply not the key
    # (R4-T1-24).
    api_key = (body or {}).get("api_key", "")
    if not isinstance(api_key, str):
        api_key = ""
    db = SessionLocal()
    try:
        expected = get_install_setting(db, "dashboard_api_key", INITIAL_API_KEY)
        if not expected:
            return {"ok": True, "first_run": True}
        if not api_key or not _secret_eq(api_key, expected):
            _auth_record_failure(request)
            raise HTTPException(status_code=401, detail="Invalid API key")
        _auth_clear_failures(request)
        return {"ok": True, "first_run": False}
    finally:
        db.close()


@app.post("/api/auth/set-session", tags=["auth"], summary="Set session cookie from API key")
async def set_session(body: dict, response: _Response, request: Request):
    """Verify API key and set httpOnly jn_session cookie (also sent on iframe/download requests); 429 after too many failures from one IP."""
    _auth_throttle(request)
    # hmac.compare_digest() raises TypeError on a non-string, and this endpoint is
    # unauthenticated — anything that is not a string is simply not the key
    # (R4-T1-24).
    api_key = (body or {}).get("api_key", "")
    if not isinstance(api_key, str):
        api_key = ""
    db = SessionLocal()
    try:
        expected = get_install_setting(db, "dashboard_api_key", INITIAL_API_KEY)
        if expected and (not api_key or not _secret_eq(api_key, expected)):
            _auth_record_failure(request)
            raise HTTPException(status_code=401, detail="Invalid API key")
        _auth_clear_failures(request)
        # First-run (no key configured) is OK - set cookie to empty, middleware will allow
        cookie_value = api_key or ""
        response.set_cookie(
            key="jn_session",
            value=cookie_value,
            httponly=True,
            samesite="strict",
            max_age=60 * 60 * 24 * 30,  # 30 days
            secure=False,  # set True when deployed over HTTPS
        )
        return {"ok": True}
    finally:
        db.close()


@app.post("/api/auth/logout", tags=["auth"], summary="Clear session cookie")
async def logout(request: Request, response: _Response):
    """Clear the install session cookie and this browser's account cookie (ending its owner unlock)."""
    _revoke_cookie_unlock(request)
    response.delete_cookie(key="jn_session", samesite="strict", httponly=True)
    acct_auth.clear_account_cookie(response)
    return {"ok": True}


# ── Accounts: picker, switch, owner unlock (MT-10) ───────────────────────────
from datetime import datetime as _dt_auth, timezone as _tz_auth


def _switch_denied(e: "acct_auth.SwitchDenied") -> JSONResponse:
    content = {"detail": e.detail}
    if e.tries_left is not None:
        content["tries_left"] = e.tries_left
    headers = {"Retry-After": str(e.retry_after)} if e.retry_after else None
    return JSONResponse(status_code=e.status, content=content, headers=headers)


def _epoch_iso(ts) -> Optional[str]:
    return _dt_auth.fromtimestamp(ts, _tz_auth.utc).isoformat() if ts else None


def _revoke_cookie_unlock(request: Request) -> None:
    """QA F3 / R2-06: end the owner unlock carried by this browser's jn_account cookie
    (Lock, switching away, logout), so a copy of the old value no longer unlocks."""
    value = request.cookies.get(acct_auth.COOKIE_NAME)
    if not value:
        return
    db = SessionLocal()
    try:
        acct_auth.revoke_cookie_unlock(db, value)
    finally:
        db.close()


@app.get("/api/auth/me", tags=["auth"], summary="The active user account")
def auth_me(request: Request):
    from backend.accounts.context import current_account
    db = SessionLocal()
    try:
        accounts = acct_auth.load_accounts(db)
        # With multiple accounts, a missing or stale browser cookie must return
        # to the picker; silently falling back to the owner would make a deleted
        # account's old cookie appear to still work.
        if (len(accounts) > 1 or request.cookies.get(acct_auth.COOKIE_NAME)) \
                and not getattr(request.state, "account_id", None):
            response = _account_required_response(acct_auth.ACCOUNT_REQUIRED, clear_cookie=True)
            return response
        acc = acct_auth._find(accounts, current_account.get()) or acct_auth._owner_of(accounts)
        if acc is None:
            raise HTTPException(status_code=404, detail="No account")
        owner = acct_auth._owner_of(accounts)
        until = getattr(request.state, "owner_unlocked_until", 0) or 0
        return {"account": acct_auth.public_account(acc), "accounts_count": len(accounts),
                "owner_has_pin": bool(owner and owner["pin_hash"]),
                "owner_unlocked_until": _epoch_iso(until) if until > acct_auth._now() else None}
    finally:
        db.close()


@app.get("/api/auth/accounts", tags=["auth"], summary="Accounts for the picker")
def auth_accounts():
    db = SessionLocal()
    try:
        return [acct_auth.public_account(a) for a in acct_auth.load_accounts(db)]
    finally:
        db.close()


@app.post("/api/auth/switch", tags=["auth"], summary="Switch this browser to an account")
def auth_switch(body: dict, request: Request, response: _Response):
    body = body or {}
    pin = body.get("pin")
    if pin is not None and not isinstance(pin, str):
        pin = str(pin)
    db = SessionLocal()
    try:
        accounts = acct_auth.load_accounts(db)
        target = acct_auth._find(accounts, body.get("account_id"))
        if target is None:
            raise HTTPException(status_code=404, detail="Account not found")
        try:
            how = acct_auth.check_switch(accounts, target, pin, client=_auth_client_ip(request))
        except acct_auth.SwitchDenied as e:
            return _switch_denied(e)
        acct_auth.revoke_cookie_unlock(db, request.cookies.get(acct_auth.COOKIE_NAME))
        acct_auth.touch_last_active(db, target["id"], force=True)
        acct_auth.set_account_cookie(response, db, target)
        return {"ok": True, "via": how, "account": acct_auth.public_account(target)}
    finally:
        db.close()


@app.post("/api/auth/verify-pin", tags=["auth"], summary="Verify an account PIN")
def auth_verify_pin(body: dict, request: Request):
    body = body or {}
    pin = body.get("pin")
    if pin is not None and not isinstance(pin, str):
        pin = str(pin)
    db = SessionLocal()
    try:
        accounts = acct_auth.load_accounts(db)
        target = acct_auth._find(accounts, body.get("account_id"))
        if target is None:
            raise HTTPException(status_code=404, detail="Account not found")
        try:
            how = acct_auth.check_switch(accounts, target, pin, client=_auth_client_ip(request))
        except acct_auth.SwitchDenied as e:
            return _switch_denied(e)
        return {"ok": True, "via": how, "account": acct_auth.public_account(target),
                "token": acct_auth.make_api_token(db, target)}
    finally:
        db.close()


@app.post("/api/auth/verify-owner-pin", tags=["auth"])
def auth_verify_owner_pin(body: dict, request: Request, response: _Response):
    """Grant the current browser a short-lived owner-unlock capability."""
    account_id = getattr(request.state, "account_id", None)
    if not account_id:
        raise HTTPException(status_code=401, detail=acct_auth.ACCOUNT_REQUIRED)
    pin = (body or {}).get("pin")
    if pin is not None and not isinstance(pin, str):
        pin = str(pin)
    db = SessionLocal()
    try:
        accounts = acct_auth.load_accounts(db)
        try:
            acct_auth.check_owner_pin(accounts, pin, client=_auth_client_ip(request))
        except acct_auth.SwitchDenied as exc:
            return _switch_denied(exc)
        # Cookies carry the unlock expiry as an integer epoch; use that same
        # value in the response so /auth/me is byte-for-byte consistent.
        until = int(acct_auth._now() + 15 * 60)
        unlock_id = acct_auth.grant_unlock(until)
        current = acct_auth._find(accounts, account_id)
        if current is None:
            raise HTTPException(status_code=401, detail=acct_auth.ACCOUNT_REQUIRED)
        acct_auth.set_account_cookie(response, db, current, unlocked_until=until,
                                     unlock_id=unlock_id)
        return {"ok": True, "unlocked_until": _epoch_iso(until)}
    finally:
        db.close()


@app.post("/api/db/backup", tags=["triggers"], status_code=202)
async def trigger_database_backup(_: None = Depends(acct_auth.require_owner)):
    """Start an install-wide database backup without blocking the request."""
    async def _do():
        try:
            from backend.db_backup import run_pg_dump
            return run_pg_dump()
        except ModuleNotFoundError:
            # Some deployments provide the backup adapter as an optional module.
            return {"status": "backup_adapter_unavailable"}

    run_id = launch_background("db_backup", _do, trigger="manual")
    return {"run_id": run_id, "status": "running"}


@app.post("/api/h1b/refresh", tags=["triggers"], status_code=202)
async def trigger_h1b_refresh(_: None = Depends(acct_auth.require_owner)):
    """Refresh the install-wide H-1B cache in the background."""
    async def _do():
        from backend.analyzer import h1b_checker
        refresh = getattr(h1b_checker, "refresh_all_h1b", None)
        return await refresh() if refresh is not None else {"status": "no_refresh_required"}

    run_id = launch_background("h1b_refresh", _do, trigger="manual")
    return {"run_id": run_id, "status": "running"}


def _link_account(db, request: Request) -> dict:
    """The account dict of this request, for a signed link (409 before the accounts exist)."""
    acc = acct_auth._find(acct_auth.cached_accounts(db), getattr(request.state, "account_id", None))
    if acc is None:
        raise HTTPException(status_code=409, detail="no_account")
    return acc


def _signed_path(db, account: dict, method: str, path: str) -> dict:
    token = acct_auth.make_link_token(db, account, method, path)
    return {"path": f"{path}?{acct_auth.LINK_PARAM}={token}", "expires_in": acct_auth.LINK_MAX_AGE}


@app.post("/api/auth/download-link", tags=["auth"], summary="A five-minute link to one PDF")
def auth_download_link(body: dict, request: Request):
    """Body {resume_id} or {cover_letter_id}: a document of the current account (else 404). Returns {path, expires_in}: the document's PDF path with a signed `?link=` token. A GET of that path needs no X-API-Key and no account; the link opens only that PDF, for 5 minutes, and a PIN change ends it (backend/accounts/auth.py, "Signed link")."""
    from backend.accounts.owned import get_owned_or_404
    from backend.models.db import CoverLetter, Resume
    pdf_paths = {"resume_id": (Resume, "/api/resumes/{}/pdf"),
                 "cover_letter_id": (CoverLetter, "/api/cover-letters/{}/pdf")}
    given = [key for key in pdf_paths if (body or {}).get(key)]
    if len(given) != 1:
        raise HTTPException(status_code=400, detail="Give one of resume_id, cover_letter_id")
    model, template = pdf_paths[given[0]]
    db = SessionLocal()
    try:
        acc = _link_account(db, request)
        row = get_owned_or_404(db, model, body[given[0]])
        return _signed_path(db, acc, "GET", template.format(row.id))
    finally:
        db.close()


_UPLOAD_PATHS = {"resume": "/api/resumes/import-pdf", "persona": "/api/persona/import"}


@app.post("/api/auth/upload-link", tags=["auth"], summary="A five-minute link to send one PDF résumé")
def auth_upload_link(body: dict, request: Request):
    """Body {target}: `resume` (POST /api/resumes/import-pdf: a new base résumé) or `persona` (POST /api/persona/import: replaces the Persona's contact and résumé content). Returns {path, expires_in}: that path with a signed `?link=` token. A multipart POST of that path with the PDF as `file` needs no X-API-Key and no account; the link allows only that POST, for 5 minutes, and a PIN change ends it."""
    target = (body or {}).get("target")
    path = _UPLOAD_PATHS.get(target) if isinstance(target, str) else None
    if path is None:
        raise HTTPException(status_code=400, detail="target must be resume or persona")
    db = SessionLocal()
    try:
        return _signed_path(db, _link_account(db, request), "POST", path)
    finally:
        db.close()


# ── Routes ───────────────────────────────────────────────────────────────────
app.include_router(settings_router, prefix="/api")
app.include_router(jobs_router, prefix="/api")
app.include_router(applications_router, prefix="/api")
app.include_router(companies_router, prefix="/api")
app.include_router(searches_router, prefix="/api")
app.include_router(resumes_router, prefix="/api")
app.include_router(persona_router, prefix="/api")
app.include_router(cover_letters_router, prefix="/api")
app.include_router(linkedin_router, prefix="/api")
app.include_router(updates_router, prefix="/api")
app.include_router(autofill_router, prefix="/api")
app.include_router(llm_router, prefix="/api")
app.include_router(generate_batch_router, prefix="/api")
app.include_router(accounts_router, prefix="/api")
app.include_router(gmail_router, prefix="/api")
app.include_router(telegram_router, prefix="/api")
app.include_router(tracer_api_router, prefix="/api")
app.include_router(tracer_public_router)


@app.get("/api/db/backups", tags=["triggers"])
def get_database_backups(_: None = Depends(acct_auth.require_owner)):
    from backend.db_backup import list_backups
    return {"backups": list_backups()}


@app.get("/api/telemetry/preview", tags=["settings"])
def preview_telemetry(_: None = Depends(acct_auth.require_owner)):
    from backend.telemetry import build_telemetry_payload, telemetry_disabled
    db = SessionLocal()
    try:
        return {"disabled_by_env": telemetry_disabled(), "payload": build_telemetry_payload(db)}
    finally:
        db.close()


@app.post("/api/telemetry/send", tags=["triggers"])
async def trigger_telemetry_send(_: None = Depends(acct_auth.require_owner)):
    from backend.telemetry import send_telemetry
    return await send_telemetry()


@app.get("/api/scheduler/presets", tags=["scheduler"])
def get_scheduler_presets():
    from backend.scheduler import CRON_PRESETS
    return {
        "presets": CRON_PRESETS,
        "fields": [
            {"name": "minute", "range": "0-59"},
            {"name": "hour", "range": "0-23"},
            {"name": "day", "range": "1-31"},
            {"name": "month", "range": "1-12"},
            {"name": "day_of_week", "range": "0-6 (Sun=0)"},
        ],
    }

# MCP is optional at import time so a stale image without the SDK still starts,
# but when available it is mounted behind the same authentication middleware.
try:
    from backend import mcp_server
except ImportError as _mcp_err:
    mcp_server = None
    logger.warning("MCP server is off: %s", _mcp_err)
else:
    app.add_route(mcp_server.PATH, mcp_server.endpoint, include_in_schema=False)


# A malformed UUID in a path (/api/jobs/abc) makes Postgres raise DataError deep in
# the query; without this every id route answers 500 instead of 404.
from sqlalchemy.exc import DataError as _SADataError


@app.exception_handler(_SADataError)
async def _bad_uuid_to_404(request: Request, exc: _SADataError):
    if "invalid input syntax for type uuid" in str(exc.orig or exc):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    logger.exception("Database DataError on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.exception_handler(_PoolTimeout)
async def _pool_timeout_to_503(request: Request, exc: _PoolTimeout):
    """A handler that could not get a connection answers 503, not 500."""
    logger.warning("DB pool exhausted on %s %s", request.method, request.url.path)
    return _pool_busy_response()


@app.get("/health", tags=["system"], summary="Health check")
def health_check():
    """Returns OK if the backend is running.

    Deliberately touches no database: it is the one endpoint that must answer
    while the pool is drained, and it is in _PUBLIC_PREFIXES so the auth
    middleware's settings read is skipped too.

    `image_outdated` is true when the image's packages (or build stamp) do not
    match the mounted code; `image_message` then says what differs and how to fix
    it. Computed once per process (image_check.py).
    """
    from backend.image_check import image_status
    status = image_status()
    return {
        "status": "ok", "service": "JS", "version": APP_VERSION,
        "image_outdated": status["image_outdated"],
        "image_message": status["image_message"],
        "image_details": status["image_details"],
    }


# ── Trigger endpoints (non-blocking, return 202) ────────────────────────────
@app.post("/api/scrape/run-all", tags=["triggers"], summary="Run all scrapes", status_code=202)
async def trigger_all_scrapes():
    """Run all active keyword searches + all active Playwright career page scrapes.
    Returns immediately with a run_id. Check progress via /api/monitor/active.
    """
    async def _do():
        from datetime import datetime as _dt, timezone as _tz
        from backend.scheduler import _scrape_summary
        started = _dt.now(_tz.utc)
        from backend.scraper.orchestrator import run_all as run_all_searches
        from backend.accounts.context import current_account
        outcome = await run_all_searches(force=True, account_ids=[current_account.get()]) or {}
        summary = _scrape_summary(started)
        skipped = ((outcome.get("companies") or {}).get("skipped")) or []
        if skipped:
            shown = ", ".join(f"{s['name']} ({s['reason']})" for s in skipped[:4])
            if len(skipped) > 4:
                shown += f", +{len(skipped) - 4} more"
            summary += f" - {len(skipped)} skipped: {shown}"
        return summary

    try:
        run_id = launch_background("scrape_all", _do, trigger="manual")
        return {"run_id": run_id, "status": "running"}
    except JobAlreadyRunningError as e:
        logger.info("Duplicate trigger rejected for job_type=%s: %s", e.job_type, e)
        from backend.job_monitor import scheduled_scrape_conflict_response
        return scheduled_scrape_conflict_response(e)


@app.post("/api/analyze/{job_id}", tags=["triggers"], summary="Analyze a single job", status_code=202)
async def trigger_analysis(job_id: str, depth: str = "full", body: dict = None):
    """Re-run resume scoring for a specific job. depth: 'light' or 'full' (default)."""
    import uuid as _uuid
    # uuid.UUID(job_id) used to be evaluated inside the launch_background(...)
    # call, so a malformed id raised ValueError instead of answering the way
    # every other id route does (R4-T1-23).
    try:
        target_job_uuid = _uuid.UUID(job_id)
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(status_code=404, detail="Not found")

    # JobRun.target_job_id is a FK to jobs.id, so a well-formed id for a job that does
    # not exist raised ForeignKeyViolation inside launch_background — a bare 500 plus a
    # full INSERT traceback in the log (R4-T5-09). Look it up first, like
    # /api/scrape/company/{id} does.
    from backend.models.db import Job as _Job
    cv_ids = (body or {}).get("cv_ids")
    db = SessionLocal()
    try:
        job_row = db.query(_Job).filter(_Job.id == target_job_uuid).first()
        if not job_row:
            raise HTTPException(status_code=404, detail="Job not found")
        # cv_ids is a filter, not a reference: _cv_texts_for_ids loads them through the
        # scoped session, so an id that is unknown or another account's scores nothing.
        # Names the run will write into cv_scores, resolved while the session is open.
        try:
            from backend.analyzer.cv_scorer import resolve_score_resume_names
            resume_names = resolve_score_resume_names(db, job=job_row, cv_ids=cv_ids)
        except Exception:
            resume_names = []
    finally:
        db.close()

    async def _do():
        from backend.analyzer.cv_scorer import score_single_job
        # Forwarded so the run's summary reaches JobRun.result_summary.
        return await score_single_job(job_id, cv_ids=cv_ids, depth=depth)

    # Include cv_ids in scope_key so scoring the same job with different CVs doesn't conflict
    scope = f"{job_id}:{','.join(sorted(cv_ids))}" if cv_ids else job_id
    try:
        run_id = launch_background(
            "analyze_job", _do, trigger="manual", scope_key=scope,
            target_job_id=target_job_uuid,
            meta={"resume_names": resume_names, "depth": depth},
        )
        return {"run_id": run_id, "status": "running", "job_id": job_id}
    except JobAlreadyRunningError as e:
        logger.info("Duplicate trigger rejected for job_type=%s", e.job_type)
        return JSONResponse(
            status_code=409,
            content={"detail": f"{e.job_type} is already running"},
        )


@app.post("/api/db/cleanup", tags=["triggers"], summary="Database cleanup", status_code=202)
async def trigger_job_cleanup():
    """Delete old skipped/ignored jobs. Returns immediately with a run_id."""
    async def _do():
        from backend.models.db import Job
        from datetime import timedelta, timezone as tz
        from datetime import datetime as dt
        from backend.scheduler import get_setting
        db = SessionLocal()
        try:
            archive_days = int(get_setting(db, "job_archive_after_days", "0"))
            if archive_days <= 0:
                return "Disabled (job_archive_after_days = 0)"
            cutoff = dt.now(tz.utc) - timedelta(days=archive_days)
            old_skipped = db.query(Job).filter(Job.status == "skip", Job.discovered_at < cutoff).all()
            count = len(old_skipped)
            for job in old_skipped:
                db.delete(job)
            db.commit()
            from backend.activity import log_activity
            log_activity("scrape", f"Job cleanup: deleted {count} old skipped jobs (>{archive_days} days)")
            return f"{count} skipped job{'' if count == 1 else 's'} deleted (>{archive_days}d old)"
        finally:
            db.close()

    try:
        run_id = launch_background("job_cleanup", _do, trigger="manual")
        return {"run_id": run_id, "status": "running"}
    except JobAlreadyRunningError as e:
        logger.info("Duplicate trigger rejected for job_type=%s", e.job_type)
        return JSONResponse(
            status_code=409,
            content={"detail": f"{e.job_type} is already running"},
        )


@app.post("/api/auto-reject/run", tags=["triggers"], summary="Run auto-reject now", status_code=202)
async def trigger_auto_reject():
    """Run auto-reject on stale applications. Returns immediately with a run_id."""
    async def _do():
        from backend.models.db import Application, record_transition
        from backend.scheduler import get_setting
        from datetime import timedelta, timezone as tz
        from datetime import datetime as dt
        db = SessionLocal()
        try:
            days = int(get_setting(db, "auto_reject_after_days", "0"))
            if days <= 0:
                return "Disabled (auto_reject_after_days = 0)"
            cutoff = dt.now(tz.utc) - timedelta(days=days)
            keep = ["rejected", "offer"]
            stale = db.query(Application).filter(
                ~Application.status.in_(keep),
                Application.applied_at < cutoff,
            ).all()
            count = 0
            for app in stale:
                record_transition(app, "rejected", "scheduler")
                count += 1
            if count:
                db.commit()
            return f"{count} application{'' if count == 1 else 's'} auto-rejected (>{days}d silent)"
        finally:
            db.close()

    try:
        run_id = launch_background("auto_reject", _do, trigger="manual")
        return {"run_id": run_id, "status": "running"}
    except JobAlreadyRunningError as e:
        logger.info("Duplicate trigger rejected for job_type=%s", e.job_type)
        return JSONResponse(
            status_code=409,
            content={"detail": f"{e.job_type} is already running"},
        )


@app.post("/api/jobs/backfill-descriptions", tags=["triggers"], summary="Fetch descriptions for jobs missing them", status_code=202)
async def trigger_backfill_descriptions():
    """Fetch job descriptions for new/saved/applied jobs that have a URL but no description."""
    async def _do():
        from backend.models.db import Job
        from backend.scraper.ats._descriptions import _fetch_job_description
        from backend.analyzer.salary_extractor import apply_salary_to_job
        db = SessionLocal()
        try:
            jobs = db.query(Job).filter(
                # "applied" is in the set because a hand-logged job (Log application)
                # lands there directly and needs the same repair.
                Job.status.in_(["new", "saved", "applied"]),
                Job.url != None,
                (Job.description == None) | (Job.description == ""),
            ).order_by(Job.discovered_at.desc()).limit(50).all()

            logger.info(f"Backfill descriptions: {len(jobs)} jobs to process")
            import asyncio
            count = 0
            for job in jobs:
                try:
                    desc = await _fetch_job_description(job_link(job))
                    if desc and len(desc) > 50:
                        job.description = desc
                        apply_salary_to_job(job)
                        from backend.analyzer.work_arrangement import apply_arrangement_to_job
                        apply_arrangement_to_job(job)
                        count += 1
                        db.commit()
                        logger.info(f"Backfilled description for '{job.title}' ({len(desc)} chars)")
                except Exception as e:
                    logger.warning(f"Failed to fetch description for '{job.title}': {e}")
                await asyncio.sleep(1)

            logger.info(f"Backfill descriptions: done, {count}/{len(jobs)} updated")
        finally:
            db.close()

    try:
        run_id = launch_background("backfill_descriptions", _do, trigger="manual")
        return {"run_id": run_id, "status": "running"}
    except JobAlreadyRunningError as e:
        logger.info("Duplicate trigger rejected for job_type=%s", e.job_type)
        return JSONResponse(
            status_code=409,
            content={"detail": f"{e.job_type} is already running"},
        )


@app.post("/api/scrape/company/{company_id}", tags=["triggers"], summary="Scrape a single company", status_code=202)
async def trigger_company_scrape(company_id: str):
    """Run Playwright career page scrape for one company. Returns immediately with a run_id."""
    from backend.models.db import Company
    db = SessionLocal()
    try:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            raise HTTPException(status_code=404, detail="Company not found")
        company_name = company.name
    finally:
        db.close()

    async def _do():
        from backend.models.db import Company as C
        from backend.scraper.sources.company_pages import (
            scrape_single_career_page, record_company_scrape_log,
        )
        db2 = SessionLocal()
        try:
            c = db2.query(C).filter(C.id == company_id).first()
            if c:
                result = await scrape_single_career_page(c)
                if result and result.get("deleted"):
                    return f"{company_name} - deleted during the run, nothing saved"
                import uuid as _uuid
                record_company_scrape_log(c.id, c.name, result or {}, db=db2, run_id=_uuid.uuid4())
                if result:
                    return f"{company_name} - {result.get('jobs_found', 0)} seen, +{result.get('new_jobs', 0)} new"
        finally:
            db2.close()

    try:
        run_id = launch_background(
            "company_scrape", _do, trigger="manual",
            scope_key=company_id, company_id=company_id,
            meta={"company": company_name},
        )
        return {"run_id": run_id, "status": "running", "company": company_name}
    except JobAlreadyRunningError as e:
        logger.info("Duplicate trigger rejected for job_type=%s: %s", e.job_type, e)
        from backend.job_monitor import scheduled_scrape_conflict_response
        return scheduled_scrape_conflict_response(e)


_OWNER_ONLY_SCHEDULES = frozenset()
_HIDDEN_SCHEDULES = frozenset()

SCHEDULE_NAMES = {
    "scrape_all": "Scrape all searches & companies",
    "job_cleanup": "Clean up stale skipped jobs",
    "auto_reject": "Auto-reject stale applications",
    "email_check": "Check Gmail for application replies",
    "telegram_digest": "Send daily Telegram digest",
    "db_backup": "Back up PostgreSQL database",
    "h1b_refresh": "Refresh H-1B visa cache",
}


@app.get("/api/scheduler/jobs", tags=["scheduler"], summary="List scheduled jobs")
def get_scheduler_jobs(overrides: bool = True):
    from backend.scheduler import scheduler
    from backend.models.db import Company

    job_map = {
        "scrape_all": ("/scrape/run-all", "scrape_all"),
        "job_cleanup": ("/db/cleanup", "job_cleanup"),
        "auto_reject": ("/auto-reject/run", "auto_reject"),
    }

    jobs = scheduler.get_jobs()
    result = []
    for job in jobs:
        if job.id in _HIDDEN_SCHEDULES:
            continue
        trigger = job.trigger
        if hasattr(trigger, 'interval'):
            schedule = f"Every {int(trigger.interval.total_seconds() / 60)} min"
        elif hasattr(trigger, 'fields'):
            fields = {f.name: str(f) for f in trigger.fields}
            minute = fields.get('minute', '*')
            hour = fields.get('hour', '*')
            day = fields.get('day', '*')
            month = fields.get('month', '*')
            dow = fields.get('day_of_week', '*')
            schedule = f"{minute} {hour} {day} {month} {dow}"
        else:
            schedule = str(trigger)

        trigger_url, job_type = job_map.get(job.id, (None, None))
        running_info = _get_running_by_job_type(job_type) if job_type else None

        result.append({
            "id": job.id,
            "name": SCHEDULE_NAMES.get(job.id, job.name or job.id),
            "schedule": schedule,
            "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
            "pending": job.pending,
            "trigger_url": trigger_url,
            "running": running_info,
            # QA F7 / T7-02: the trigger is `require_owner` (403 for a member that has
            # not unlocked the owner sections); the Stats table hides Run now then
            "owner_only": job.id in _OWNER_ONLY_SCHEDULES,
        })

    if not overrides:
        return result

    # Per-search and per-company custom scrape intervals
    db = SessionLocal()
    try:
        from backend.models.db import Search
        searches = db.query(Search).filter(
            Search.active == True,
            Search.run_interval_minutes != None,
            Search.run_interval_minutes > 0,
        ).all()
        for s in searches:
            next_run = None
            if s.last_run_at:
                from datetime import timedelta
                next_run = (s.last_run_at + timedelta(minutes=s.run_interval_minutes)).isoformat()
            result.append({
                "id": f"search_{s.id}",
                "name": f"Search: {s.name}",
                "schedule": f"Every {s.run_interval_minutes} min (search override)",
                "next_run": next_run,
                "pending": False,
                "trigger_url": f"/searches/{s.id}/run",
                "running": None,
            })

        companies = db.query(Company).filter(
            Company.active == True,
            Company.scrape_interval_minutes != None,
        ).all()
        for c in companies:
            next_run = None
            if c.last_scraped_at:
                from datetime import timedelta
                next_run = (c.last_scraped_at + timedelta(minutes=c.scrape_interval_minutes)).isoformat()
            company_running = is_running("company_scrape", str(c.id))
            running_info = None
            if company_running:
                from datetime import datetime, timezone
                elapsed = (datetime.now(timezone.utc) - company_running.started_at).total_seconds()
                running_info = {"run_id": str(company_running.run_id), "elapsed_seconds": round(elapsed, 1),
                                "waiting": company_running.waiting}
            result.append({
                "id": f"company_{c.id}",
                "name": f"Scrape: {c.name}",
                "schedule": f"Every {c.scrape_interval_minutes} min (company override)",
                "next_run": next_run,
                "pending": False,
                "trigger_url": f"/scrape/company/{c.id}",
                "running": running_info,
            })
    finally:
        db.close()

    return result


# ── Monitor endpoints ────────────────────────────────────────────────────────
@app.get("/api/monitor/active", tags=["monitor"], summary="Currently running jobs")
def get_active_jobs():
    """Return the current account's running jobs with elapsed time in seconds (MT-6;
    get_all_running(all_accounts=True) is the hook for an owner "every account" view)."""
    return get_all_running()


@app.get("/api/monitor/in-flight", tags=["monitor"], summary="Per-job active operations")
def get_in_flight(job_ids: str = None, detail: bool = False):
    """Return {job_id: [job_types]} for running ops tagged with target_job_id (scheduler-level ops like scrape_all have none, so are omitted); optional job_ids filters by comma-separated UUIDs, and detail=1 returns [{job_type, meta}] entries instead of bare job types."""
    import backend.job_monitor as mon

    wanted: set[str] | None = None
    if job_ids:
        wanted = {s.strip() for s in job_ids.split(",") if s.strip()}

    result: dict[str, list] = {}
    for r in mon.visible_running():   # the current account's runs only (MT-6)
        if r.target_job_id is None:
            continue
        key = str(r.target_job_id)
        if wanted is not None and key not in wanted:
            continue
        entry = {"job_type": r.job_type, "meta": r.meta} if detail else r.job_type
        result.setdefault(key, []).append(entry)

    return result


@app.get("/api/monitor/finished", tags=["monitor"], summary="Recently finished per-job runs")
def get_finished(job_ids: str = None, since: str = None,
                 limit: Annotated[int, Query(ge=0, le=1000)] = 200):
    """Return recently finished (completed/failed) runs for the given jobs, so the dashboard can resolve OK/NOK for an op that just left /monitor/in-flight from the run's actual status rather than job fields."""
    import uuid as _uuid
    from datetime import datetime as _dt, timezone as _tz

    wanted = None
    if job_ids:
        wanted = []
        for s in job_ids.split(","):
            s = s.strip()
            if not s:
                continue
            try:
                wanted.append(_uuid.UUID(s))
            except ValueError:
                continue
        if not wanted:
            return []

    # `since` is epoch milliseconds (URL-safe; avoids the '+' in ISO offsets
    # decoding to a space in a query string). Runs finished at/after it are kept.
    since_dt = None
    if since:
        try:
            since_dt = _dt.fromtimestamp(int(since) / 1000, tz=_tz.utc)
        except (ValueError, TypeError, OverflowError):
            since_dt = None

    def _aware(dt):
        # Normalize so naive (SQLite) and aware (Postgres) values compare cleanly.
        return dt.replace(tzinfo=_tz.utc) if dt.tzinfo is None else dt

    db = SessionLocal()
    try:
        q = db.query(JobRun).filter(
            JobRun.status.in_(("completed", "failed")),
            JobRun.target_job_id.isnot(None),
        )
        if wanted is not None:
            q = q.filter(JobRun.target_job_id.in_(wanted))
        runs = q.order_by(JobRun.finished_at.desc()).limit(limit).all()
        return [
            {
                "target_job_id": str(r.target_job_id),
                "job_type": r.job_type,
                "status": r.status,
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            }
            for r in runs
            if since_dt is None or (r.finished_at is not None and _aware(r.finished_at) >= since_dt)
        ]
    finally:
        db.close()


@app.get("/api/monitor/history", tags=["monitor"], summary="Run history")
def get_run_history(limit: Annotated[int, Query(ge=0, le=1000)] = 30, offset: int = 0,
                    job_type: str = None, status: str = None):
    """Return recent job run history, newest first.

    `offset` skips that many rows so the dashboard can page ("Load more").
    """
    db = SessionLocal()
    try:
        q = db.query(JobRun)
        if job_type:
            q = q.filter(JobRun.job_type == job_type)
        if status:
            q = q.filter(JobRun.status == status)
        q = q.order_by(JobRun.started_at.desc())
        member = _member_viewer(db)
        if member is None or (job_type and job_type != "scrape_all"):
            runs = q.offset(max(0, offset)).limit(limit).all()
            return [_run_dict(r) for r in runs]
        # QA V-03: a member also sees the install-level scheduled scrape_all runs (the
        # owner's rows), which ingest into every account — merged by start time.
        upto = max(0, offset) + limit
        own = q.limit(upto).all()
        shared = _install_scrape_runs(db, member, status=status, limit=upto)
        runs = sorted(own + shared, key=lambda r: _utc_ts(r.started_at), reverse=True)
        runs = runs[max(0, offset):upto]
        shared_ids = {r.id for r in shared}
        views = _member_views(db, [r for r in runs if r.id in shared_ids])
        return [views.get(r.id) or _run_dict(r) for r in runs]
    finally:
        db.close()


def _run_dict(r) -> dict:
    return {
        "id": str(r.id),
        "job_type": r.job_type,
        "trigger": r.trigger,
        "status": r.status,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "duration_seconds": r.duration_seconds,
        "result_summary": r.result_summary,
        "error": sanitize_run_error(r.error),
        "meta": r.meta,
    }


def _utc_ts(ts):
    from datetime import datetime as _d, timezone as _tz
    if ts is None:
        return _d.min.replace(tzinfo=_tz.utc)
    return ts.replace(tzinfo=_tz.utc) if ts.tzinfo is None else ts


def _member_viewer(db):
    """The caller's account when it is a member (None for the owner / no accounts)."""
    from backend.accounts.settings import member_account
    try:
        return member_account(db)
    except Exception:
        return None


# Message a member sees instead of a failed scheduled run's error, which may name
# other accounts (the owner sees the full text).
INSTALL_RUN_FAILED = "The scheduled scrape failed — details are in the owner's Run history"


def _install_scrape_runs(db, member, status=None, limit=30, run_id=None) -> list:
    """The owner's scheduled scrape_all runs (install-level since MT-8: one fetch, ingest
    into every subscribing account) started after `member` was created, newest first.
    Read unscoped; the caller turns each into the member's view (_member_views)."""
    from backend.accounts.context import unscoped, owner_account_id
    from backend.models.db import Account
    owner = owner_account_id()
    if owner is None:
        return []
    with unscoped():
        acc = db.query(Account).filter(Account.id == member).first()
        q = db.query(JobRun).filter(JobRun.account_id == owner,
                                    JobRun.job_type == "scrape_all",
                                    JobRun.trigger == "scheduler")
        if acc is not None and acc.created_at is not None:
            q = q.filter(JobRun.started_at >= acc.created_at)
        if status:
            q = q.filter(JobRun.status == status)
        if run_id is not None:
            q = q.filter(JobRun.id == run_id)
        runs = q.order_by(JobRun.started_at.desc()).limit(limit).all()
        for r in runs:
            db.expunge(r)   # read-only snapshots: never flushed back under the member
    return runs


def _member_views(db, runs) -> dict:
    """id → the member's view of install-level scheduled runs: timing and status kept,
    the summary rebuilt from the member's OWN ScrapeLog rows in the run's window, the
    error replaced by a generic line, meta dropped. Nothing of another account."""
    if not runs:
        return {}
    try:
        from backend.scheduler import own_scrape_summaries
        lines = own_scrape_summaries(db, [(r.started_at, r.finished_at) for r in runs])
    except Exception:
        logger.exception("member run summary failed")
        lines = ["Summary unavailable"] * len(runs)
    out = {}
    for r, line in zip(runs, lines):
        d = _run_dict(r)
        d["result_summary"] = None if r.status == "running" else line
        d["error"] = INSTALL_RUN_FAILED if (r.status == "failed" or r.error) else None
        d["meta"] = {"install_run": True}
        out[r.id] = d
    return out


@app.get("/api/monitor/run/{run_id}", tags=["monitor"], summary="Single run details")
def get_run_detail(run_id: str):
    """Return details for a single job run."""
    db = SessionLocal()
    try:
        r = db.query(JobRun).filter(JobRun.id == run_id).first()
        if r:
            return _run_dict(r)
        member = _member_viewer(db)
        if member is not None:
            # QA V-03: a member may open an install-level scheduled run (its own part).
            shared = _install_scrape_runs(db, member, limit=1, run_id=run_id)
            if shared:
                return _member_views(db, shared)[shared[0].id]
        raise HTTPException(status_code=404, detail="Run not found")
    finally:
        db.close()


@app.get("/api/activity-log", tags=["scheduler"], summary="Activity log")
def get_activity_log(
    limit: Annotated[int, Query(ge=0, le=1000)] = 50,
    offset: int = 0,
    type: str = None,
    company: str = None,
):
    """Recent activity log entries, optionally filtered by exact `type` and case-insensitive `company` substring, paginated with limit/offset."""
    from backend.models.db import ActivityLog
    db = SessionLocal()
    try:
        q = db.query(ActivityLog)
        if type:
            q = q.filter(ActivityLog.type == type)
        if company:
            q = q.filter(ActivityLog.company.ilike(f"%{company}%"))
        logs = q.order_by(ActivityLog.created_at.desc()).offset(max(0, offset)).limit(limit).all()
        return [
            {
                "id": str(log.id),
                "type": log.type,
                "message": log.message,
                "company": log.company,
                "details": log.details,
                "created_at": log.created_at.isoformat() if log.created_at else None,
            }
            for log in logs
        ]
    finally:
        db.close()


@app.get("/api/scrape-log", tags=["stats"], summary="Scrape log history")
def get_scrape_log(
    limit: Annotated[int, Query(ge=0, le=1000)] = 50,
    errors_only: bool = False,
    warnings_only: bool = False,
):
    """Raw scrape run history with per-search/company details, including per-board `source_breakdown`; optionally filtered to errored or 0-result (warning) runs."""
    from backend.models.db import ScrapeLog
    db = SessionLocal()
    try:
        q = db.query(ScrapeLog)
        if errors_only:
            q = q.filter(ScrapeLog.error != None)
        elif warnings_only:
            q = q.filter(ScrapeLog.is_warning == True)
        logs = q.order_by(ScrapeLog.ran_at.desc()).limit(limit).all()
        return [
            {
                "id": str(log.id),
                "search_id": str(log.search_id) if log.search_id else None,
                "company_id": str(log.company_id) if log.company_id else None,
                "source": log.source,
                "jobs_found": log.jobs_found,
                "new_jobs": log.new_jobs,
                "error": log.error,
                "is_warning": log.is_warning,
                "duration_seconds": log.duration_seconds,
                # Per-board {seen, new, error?} — without it a run whose ZipRecruiter
                # leg 403'd is indistinguishable here from a clean one.
                "source_breakdown": log.source_breakdown or None,
                "ran_at": log.ran_at.isoformat() if log.ran_at else None,
            }
            for log in logs
        ]
    finally:
        db.close()


@app.get("/api/stats/timeline", tags=["stats"], summary="Job discovery timeline")
def get_stats_timeline(days: Annotated[int, Query(le=3650)] = 30):
    """Daily job counts for the last N days.

    Only the upper bound is enforced: `days <= 0` is a legal "everything from now
    on" window that returns an empty series, while an absurd value overflowed
    `timedelta` and escaped as a bare 500 (R4-T1-08).
    """
    from backend.models.db import Job
    from sqlalchemy import func
    from datetime import datetime, timedelta, timezone

    db = SessionLocal()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        # date() instead of CAST(... AS DATE): the same day on Postgres, and SQLite
        # (tests) answers it too, so the leak harness can judge this route (MT-6).
        day = func.date(Job.discovered_at)
        rows = db.query(
            day.label("date"),
            func.count().label("total"),
            func.count().filter(Job.status == "new").label("new"),
            func.count().filter(Job.status == "saved").label("saved"),
            func.count().filter(Job.status == "applied").label("applied"),
            func.count().filter(Job.status == "skip").label("skipped"),
            # 'ignored' = auto-filtered (title/body/H-1B), saved only for dedup — never shown in the feed.
            func.count().filter(Job.status == "ignored").label("filtered"),
        ).filter(Job.discovered_at >= cutoff).group_by(day).order_by(day).all()
        return [{
            "date": str(r.date), "total": r.total,
            "new": r.new, "saved": r.saved, "applied": r.applied,
            "skipped": r.skipped, "filtered": r.filtered,
        } for r in rows]
    finally:
        db.close()


@app.get("/api/stats/funnel", tags=["stats"], summary="Application stage funnel counts")
def get_stats_funnel():
    from backend.models.db import Application, Job
    from sqlalchemy import func
    db = SessionLocal()
    try:
        saved_jobs = db.query(func.count(Job.id)).filter(Job.status.in_(("saved", "applied"))).scalar() or 0
        rows = db.query(Application.status, func.count(Application.id)).group_by(Application.status).all()
        counts = {s: c for s, c in rows}
        stages = [
            {"stage": "saved", "count": saved_jobs},
            {"stage": "applied", "count": counts.get("applied", 0)},
            {"stage": "screening", "count": counts.get("screening", 0)},
            {"stage": "interview", "count": counts.get("interview", 0)},
            {"stage": "offer", "count": counts.get("offer", 0)},
            {"stage": "rejected", "count": counts.get("rejected", 0)},
        ]
        return {"stages": stages}
    finally:
        db.close()


@app.get("/api/stats/sankey", tags=["stats"], summary="Application status transition Sankey graph")
def get_stats_sankey():
    from backend.models.db import Application
    from collections import Counter
    db = SessionLocal()
    try:
        rows = db.query(Application).all()
        edges = Counter()
        node_names = set()
        for app in rows:
            for item in (app.status_transitions or []):
                if not isinstance(item, dict):
                    continue
                src = item.get("from") or item.get("from_status") or "created"
                dst = item.get("to") or item.get("to_status") or item.get("status")
                if not dst:
                    continue
                edges[(src, dst)] += 1
                node_names.add(src)
                node_names.add(dst)
        nodes = [{"name": n} for n in sorted(node_names)]
        idx = {n["name"]: i for i, n in enumerate(nodes)}
        links = [{"source": idx[s], "target": idx[d], "value": v} for (s, d), v in sorted(edges.items())]
        return {"nodes": nodes, "links": links}
    finally:
        db.close()


@app.get("/api/health/entities", tags=["stats"], summary="Companies/searches needing attention")
def get_failing_entities(window: Annotated[int, Query(ge=1, le=100)] = 3):
    """Active companies/searches whose last `window` scrapes all errored or returned 0 results (a likely broken/moved ATS or dead URL); acknowledged warnings drop out until a newer run fails again.

    `window` must be at least 1: `window=0` made `all([])` true and reported every
    active company and search as broken, and a negative one reached `LIMIT -1`
    (R4-T1-10).
    """
    from backend.models.db import ScrapeLog, Company, Search, is_acknowledged
    from backend.scraper.orchestrator import empty_sources, source_errors, source_label
    db = SessionLocal()
    try:
        def _reason(entity_col, entity_id, acknowledged_at=None):
            recent = (db.query(ScrapeLog).filter(entity_col == entity_id)
                      .order_by(ScrapeLog.ran_at.desc()).limit(window).all())
            # Acknowledging reads healthy until something *newer* than the
            # acknowledgement goes wrong (compared against the newest run, not "now").
            if recent and is_acknowledged(recent[0].ran_at, acknowledged_at):
                return None
            # One configured board refusing the request is worth flagging on its
            # own, since the other boards can mask it entirely.
            if recent:
                failed = source_errors(recent[0].source_breakdown)
                if failed:
                    return " · ".join(
                        f"{source_label(k)} failed ({e})" for k, e in failed
                    ) + " on the last run"
            if len(recent) < window or not all(r.error or r.is_warning for r in recent):
                return None
            err = next((r.error for r in recent if r.error), None)
            if err:
                return err[:160]
            # is_warning also covers "one board returned nothing while the others
            # worked". Two outcomes:
            #  - a board quiet on every run in the window: name it;
            #  - every other case: the original sentence. It can be false about
            #    a run that found jobs while a board stayed quiet on some runs
            #    only. The user accepts that cost and keeps this wording.
            per_run = [set(empty_sources(r.source_breakdown)) for r in recent]
            always_quiet = sorted(set.intersection(*per_run)) if per_run else []
            if always_quiet:
                return " · ".join(f"{source_label(k)} returned nothing" for k in always_quiet) \
                       + f" in the last {window} scrapes"
            return f"No results in the last {window} scrapes"

        # Paused/inactive entities are excluded on purpose (their last-run state
        # is history, not an open problem) but still show up muted in the row.
        companies = []
        for c in db.query(Company).filter(Company.active == True).all():
            reason = _reason(ScrapeLog.company_id, c.id, c.warning_acknowledged_at)
            if reason:
                companies.append({"id": str(c.id), "name": c.name, "reason": reason})

        searches = []
        for s in db.query(Search).filter(Search.active == True).all():
            reason = _reason(ScrapeLog.search_id, s.id, s.warning_acknowledged_at)
            if reason:
                searches.append({"id": str(s.id), "name": s.name, "reason": reason})

        return {"companies": companies, "searches": searches,
                "count": len(companies) + len(searches)}
    finally:
        db.close()


@app.get("/api/stats", tags=["stats"], summary="Dashboard statistics")
def get_stats():
    """Aggregate counts: total jobs, new jobs, saved jobs, total applications, and application status breakdown."""
    from backend.models.db import Job, Application
    from sqlalchemy import func
    db = SessionLocal()
    try:
        total_jobs = db.query(Job).count()
        new_jobs = db.query(Job).filter(Job.status == "new").count()
        saved_jobs = db.query(Job).filter(Job.status == "saved").count()
        total_apps = db.query(Application).count()

        status_counts = {}
        for status, count in db.query(Application.status, func.count()).group_by(Application.status).all():
            status_counts[status] = count

        return {
            "total_jobs": total_jobs,
            "new_jobs": new_jobs,
            "saved_jobs": saved_jobs,
            "total_applications": total_apps,
            "application_statuses": status_counts,
        }
    finally:
        db.close()
