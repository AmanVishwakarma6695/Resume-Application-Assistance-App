"""LinkedIn session file paths (single-user)."""
import os
import uuid
from typing import Optional

LI_ACCOUNTS_ROOT = "/root/.linkedin_api/accounts"
LI_EXTENSION_OWNER = "/root/.linkedin_api/li_cookies.json"
LI_PERSONAL_OWNER = "/root/.linkedin_api/linkedin_cookies.json"
LI_PERSONAL_LEGACY = "/tmp/linkedin_cookies.json"
LI_PIN_OWNER = "/tmp/li_pin.txt"
CODEX_ACCOUNTS_ROOT = "/root/.codex/accounts"
AGY_ACCOUNTS_ROOT = "/root/.gemini/accounts"
CLAUDE_ACCOUNTS_ROOT = "/root/.claude/accounts"


def account_roots():
    """Per-account credential/session roots shared by account cleanup."""
    return (LI_ACCOUNTS_ROOT, CODEX_ACCOUNTS_ROOT, AGY_ACCOUNTS_ROOT, CLAUDE_ACCOUNTS_ROOT)


def cli_account_roots():
    """CLI roots that may need a deletion tombstone before a runner exits."""
    return (CODEX_ACCOUNTS_ROOT, AGY_ACCOUNTS_ROOT, CLAUDE_ACCOUNTS_ROOT)


def member_pin_file(account_id):
    return os.path.join(os.path.dirname(LI_PIN_OWNER), f"li_pin_{account_id}.txt")


def session_member(db=None) -> Optional[uuid.UUID]:
    from backend.accounts.settings import member_account
    if db is not None:
        return member_account(db)
    from backend.accounts.context import current_account, owner_id_for_session
    current = current_account.get()
    if current is None:
        return None
    from backend.models.db import SessionLocal
    session = SessionLocal()
    try:
        owner = owner_id_for_session(session)
        return None if owner is not None and current == owner else current
    finally:
        session.close()


def linkedin_shared_from_owner(db=None) -> bool:
    close = False
    if db is None:
        from backend.models.db import SessionLocal
        db = SessionLocal()
        close = True
    from backend.accounts.settings import section_mode, INHERIT
    member = session_member(db)
    try:
        return bool(member is not None and section_mode(db, member, "linkedin") == INHERIT)
    finally:
        if close:
            db.close()


def _member_path(root, member, filename):
    return os.path.join(root, "..", "accounts", str(member), filename) if root.endswith("accounts") else os.path.join(root, str(member), filename)


def linkedin_extension_cookies(db=None) -> str:
    member = session_member(db)
    if member is None or linkedin_shared_from_owner(db):
        return LI_EXTENSION_OWNER
    return os.path.join(LI_ACCOUNTS_ROOT, str(member), "li_cookies.json")


def linkedin_personal_cookies(db=None) -> str:
    member = session_member(db)
    if member is not None and not linkedin_shared_from_owner(db):
        return os.path.join(LI_ACCOUNTS_ROOT, str(member), "linkedin_cookies.json")
    if not os.path.exists(LI_PERSONAL_OWNER) and os.path.exists(LI_PERSONAL_LEGACY):
        try:
            import shutil
            os.makedirs(os.path.dirname(LI_PERSONAL_OWNER), exist_ok=True)
            shutil.move(LI_PERSONAL_LEGACY, LI_PERSONAL_OWNER)
        except OSError:
            return LI_PERSONAL_LEGACY
    return LI_PERSONAL_OWNER


def linkedin_pin_file(db=None) -> str:
    member = session_member(db)
    if member is None or linkedin_shared_from_owner(db):
        return LI_PIN_OWNER
    return os.path.join(os.path.dirname(LI_PIN_OWNER), f"li_pin_{member}.txt")
