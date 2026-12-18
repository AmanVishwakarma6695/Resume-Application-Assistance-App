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

    # Install-level system work (stays install-level per MT-7)
    ("GET", "/api/scheduler/jobs"): "the one process-wide APScheduler",
    ("POST", "/api/db/backup"): "pg_dump of the whole install (owner/system)",
    ("POST", "/api/h1b/refresh"): "install-wide visa cache refresh",
}
