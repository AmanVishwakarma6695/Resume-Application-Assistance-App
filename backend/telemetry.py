"""Opt-in anonymous telemetry collector & reporter (respects JN_TELEMETRY=off)."""
import os
import uuid
from datetime import datetime, timezone

import httpx

from backend.accounts.context import unscoped
from backend.accounts.settings import get_install_setting, put_setting
from backend.models.db import Job, JobRun, SessionLocal
from backend.version import APP_VERSION

UMAMI_ENDPOINT = os.getenv("JN_TELEMETRY_URL", "https://umami.jobnavigator.local/api/send")


def telemetry_disabled() -> bool:
    return os.getenv("JN_TELEMETRY", "").strip().lower() in ("0", "off", "false", "no")


def build_telemetry_payload(db) -> dict:
    """Build strictly anonymous aggregate usage/health payload (zero PII, zero keys, zero job titles)."""
    with unscoped():
        install_id = get_install_setting(db, "telemetry_install_id", "")
        if not install_id:
            install_id = str(uuid.uuid4())
            put_setting(db, "telemetry_install_id", install_id)
        level = get_install_setting(db, "telemetry_level", "off") or "off"
        total_jobs = db.query(Job).count()
        total_runs = db.query(JobRun).count()
        failed_runs = db.query(JobRun).filter(JobRun.status == "failed").count()

    return {
        "install_id": install_id,
        "level": level,
        "version": APP_VERSION,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "metrics": {
            "total_jobs": total_jobs,
            "total_runs": total_runs,
            "failed_runs": failed_runs,
        },
    }


async def send_telemetry(db=None) -> dict:
    if telemetry_disabled():
        return {"status": "disabled_by_env"}
    owns_db = db is None
    if owns_db:
        db = SessionLocal()
    try:
        level = get_install_setting(db, "telemetry_level", "off") or "off"
        if level == "off":
            return {"status": "opted_out"}
        payload = build_telemetry_payload(db)
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(UMAMI_ENDPOINT, json=payload)
            if resp.status_code < 400:
                put_setting(db, "telemetry_last_sent_at", datetime.now(timezone.utc).isoformat())
                return {"status": "sent", "payload": payload}
            return {"status": "rejected", "http_status": resp.status_code}
        except httpx.HTTPError as exc:
            return {"status": "error", "detail": str(exc)}
    finally:
        if owns_db:
            db.close()
