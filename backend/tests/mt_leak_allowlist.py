"""Routes the MT-3 leak harness (test_mt_leaks.py) does not call, because they are
install-wide by design or act on install-level state outside the database.

Key: (METHOD, path template exactly as FastAPI registers it). Value: one-line reason.
A stale entry (route renamed or removed) fails `test_allowlist_entries_exist`.
Do not park a route here because it leaks: mark it in KNOWN_LEAKS in test_mt_leaks.py.
"""

ALLOWLIST: dict[tuple[str, str], str] = {
    # Install password and liveness
    ("POST", "/api/auth/verify"): "install password check (no account involved)",
    ("POST", "/api/auth/set-session"): "install password session cookie (no account involved)",
    ("POST", "/api/auth/logout"): "clears this browser's session + account cookies",
    # MT-10 account selection: covered by test_mt_auth.py
    ("GET", "/api/auth/accounts"): "the picker lists every account (id, name, colour, role, has_pin) by design",
    ("POST", "/api/auth/switch"): "switches this browser's own cookie; PIN rules in test_mt_auth.py",
    ("POST", "/api/auth/verify-pin"): "checks a PIN, sets no cookie, changes nothing, returns that account's API token (MT-18, QA F1); test_mt_extension.py",
    ("GET", "/api/auth/me"): "the caller's own account; test_mt_auth.py",
    ("POST", "/api/auth/verify-owner-pin"): "re-signs the caller's own cookie; test_mt_auth.py",
    ("GET", "/health"): "liveness probe, no user data",
    ("GET", "/api/accounts"): "lists every account by design (member: names/colours only); test_mt_accounts_api.py",
    ("PATCH", "/api/accounts/{account_id}"): "owner renames / resets PINs of other accounts by design; member->other 403 in test_mt_accounts_api.py",
    ("DELETE", "/api/accounts/{account_id}"): "owner removes a member by design (typed name, backup first); member 403 in test_mt_accounts_api.py",
    ("GET", "/api/accounts/{account_id}/export"): "owner exports any account by design; member->other 403 in test_mt_accounts_api.py",
    ("POST", "/api/accounts/{account_id}/api-token"): "the caller's own account only (owner->member and member->owner 403); test_mt_auth.py, test_qa_r2_01.py",

    # Install-level system work (stays install-level per MT-7)
    ("GET", "/api/scheduler/jobs"): "the one process-wide APScheduler",
    ("GET", "/api/scheduler/presets"): "static cron preset metadata (no user data)",
    ("POST", "/api/db/backup"): "pg_dump of the whole install (owner/system)",
    ("GET", "/api/db/backups"): "lists install-wide backup files (owner/system)",
    ("POST", "/api/h1b/refresh"): "install-wide visa cache refresh",
    ("GET", "/api/telemetry/preview"): "install-wide anonymous telemetry preview (owner/system)",
    ("POST", "/api/telemetry/send"): "install-wide anonymous telemetry dispatch (owner/system)",
    # Public webhooks / OAuth callbacks / tracer redirects
    ("GET", "/cv/{token}"): "public tracer link redirect looked up unscoped by token",
    ("GET", "/api/gmail/callback"): "Google OAuth2 redirect callback",
    ("POST", "/api/telegram/webhook"): "public Telegram bot webhook verified by secret header",
}
