"""PostgreSQL backup runner (`pg_dump`) with retention pruning."""
import glob
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from backend.config import DATABASE_URL


def _find_pg_dump() -> str:
    found = shutil.which("pg_dump")
    if found:
        return found
    for pattern in (
        r"C:\Program Files\PostgreSQL\*\bin\pg_dump.exe",
        "/usr/bin/pg_dump",
        "/usr/local/bin/pg_dump",
    ):
        hits = sorted(glob.glob(pattern), reverse=True)
        if hits:
            return hits[0]
    return ""


def _strip_pg17_transaction_timeout(sql_text: str) -> str:
    return "\n".join(
        line for line in sql_text.splitlines()
        if not line.strip().startswith("SET transaction_timeout")
    ) + ("\n" if sql_text.endswith("\n") else "")


def list_backups(backup_dir: str = "backups") -> list[dict]:
    root = Path(backup_dir)
    if not root.exists():
        return []
    files = sorted(root.glob("jobnavigator_*.sql"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [
        {
            "file": p.name,
            "path": str(p),
            "size_bytes": p.stat().st_size,
            "created_at": datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc).isoformat(),
        }
        for p in files
    ]


def run_pg_dump(backup_dir: str = "backups", keep: int = 5, db_url: str = "") -> dict:
    """Run `pg_dump` to `backups/jobnavigator_<timestamp>.sql` and keep the newest `keep` files."""
    url = db_url or DATABASE_URL
    if not url.startswith("postgresql"):
        return {"status": "skipped_non_postgres"}
    pg_dump = _find_pg_dump()
    if not pg_dump:
        return {"status": "pg_dump_not_found"}

    root = Path(backup_dir)
    root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = root / f"jobnavigator_{stamp}.sql"

    proc = subprocess.run(
        [pg_dump, "--no-owner", "--no-acl", url],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if proc.returncode != 0:
        return {"status": "error", "detail": (proc.stderr or "pg_dump failed").strip()[:500]}

    cleaned = _strip_pg17_transaction_timeout(proc.stdout)
    dest.write_text(cleaned, encoding="utf-8")

    existing = sorted(root.glob("jobnavigator_*.sql"), key=lambda p: p.stat().st_mtime, reverse=True)
    pruned = 0
    for old in existing[max(1, keep):]:
        try:
            old.unlink()
            pruned += 1
        except OSError:
            pass

    return {
        "status": "ok",
        "file": dest.name,
        "path": str(dest),
        "size_bytes": dest.stat().st_size,
        "pruned": pruned,
    }
