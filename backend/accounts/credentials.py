"""LinkedIn session file paths (single-user)."""
import os
import uuid
from typing import Optional

LI_ACCOUNTS_ROOT = "/root/.linkedin_api/accounts"
LI_EXTENSION_OWNER = "/root/.linkedin_api/li_cookies.json"
LI_PERSONAL_OWNER = "/root/.linkedin_api/linkedin_cookies.json"
LI_PERSONAL_LEGACY = "/tmp/linkedin_cookies.json"
LI_PIN_OWNER = "/tmp/li_pin.txt"


def session_member(db=None) -> Optional[uuid.UUID]:
    return None


def linkedin_shared_from_owner(db=None) -> bool:
    return False


def linkedin_extension_cookies(db=None) -> str:
    return LI_EXTENSION_OWNER


def linkedin_personal_cookies(db=None) -> str:
    if not os.path.exists(LI_PERSONAL_OWNER) and os.path.exists(LI_PERSONAL_LEGACY):
        try:
            import shutil
            os.makedirs(os.path.dirname(LI_PERSONAL_OWNER), exist_ok=True)
            shutil.move(LI_PERSONAL_LEGACY, LI_PERSONAL_OWNER)
        except OSError:
            return LI_PERSONAL_LEGACY
    return LI_PERSONAL_OWNER


def linkedin_pin_file(db=None) -> str:
    return LI_PIN_OWNER
