"""H-1B company evidence and job-description screening.

The cache is deliberately the source of truth for callers. Network lookups are
bounded and only refresh stale or missing company data.
"""
import json
import logging
import re
import statistics
import time
from datetime import datetime, timezone, timedelta

import httpx
from bs4 import BeautifulSoup
from sqlalchemy import func, case

from backend.models.db import VisaCache, utcnow
from backend.accounts.settings import get_setting

logger = logging.getLogger("jobnavigator.h1b")


class H1bRateLimited(RuntimeError):
    pass


class _LiveBudget:
    MAX_RATE_STRIKES = 3
    MAX_LOOKUPS = 30
    WINDOW_SECONDS = 3600

    def __init__(self):
        self.start = time.monotonic()
        self.strikes = 0
        self.lookups = 0

    def _reset(self):
        if time.monotonic() - self.start >= self.WINDOW_SECONDS:
            self.start = time.monotonic()
            self.strikes = 0
            self.lookups = 0

    def allow(self):
        self._reset()
        return self.strikes < self.MAX_RATE_STRIKES and self.lookups < self.MAX_LOOKUPS

    def note_lookup(self):
        self._reset()
        self.lookups += 1

    def note_rate_limit(self):
        self._reset()
        self.strikes += 1


_budget = _LiveBudget()


def scan_jd_for_h1b_flags(description, phrases):
    text = str(description or "")
    lowered = text.casefold()
    for phrase in phrases or []:
        needle = str(phrase or "").strip()
        if not needle:
            continue
        pos = lowered.find(needle.casefold())
        if pos >= 0:
            start = max(0, pos - 100)
            end = min(len(text), pos + len(needle) + 160)
            return {"jd_flag": True, "jd_snippet": text[start:end].strip()}
    return {"jd_flag": False, "jd_snippet": None}


def determine_h1b_verdict(lca_count, jd_flag):
    if jd_flag:
        return "unlikely"
    count = int(lca_count or 0)
    if count > 50:
        return "likely"
    if count >= 10:
        return "possible"
    if count > 0:
        return "unlikely"
    return "unknown"


def _data_or_empty(data):
    data = data or {}
    count = int(data.get("lca_count") or 0)
    return {"lca_count": count, "approval_rate": float(data.get("approval_rate") or 0),
            "median_salary": int(data.get("median_salary") or 0)}


async def _fetch_h1bdata(name):
    url = "https://h1bdata.info/index.php?em=" + httpx.URL(name).raw_path.decode(errors="ignore")
    async with httpx.AsyncClient(timeout=20, follow_redirects=True) as client:
        response = await client.get(url)
    if response.status_code in (403, 429):
        raise H1bRateLimited(f"h1bdata returned {response.status_code}")
    if response.status_code >= 400:
        return {"lca_count": 0, "approval_rate": 0, "median_salary": 0}
    soup = BeautifulSoup(response.text, "html.parser")
    salaries = []
    rows = 0
    for tr in soup.select("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.select("td")]
        if len(cells) < 3:
            continue
        rows += 1
        for cell in cells:
            numbers = re.findall(r"\$?([0-9]{2,3}(?:,[0-9]{3})+|[0-9]{5,6})", cell)
            for number in numbers:
                value = int(number.replace(",", ""))
                if 20000 <= value <= 1000000:
                    salaries.append(value)
                    break
    return {"lca_count": rows, "approval_rate": 0.0,
            "median_salary": int(statistics.median(salaries)) if salaries else 0}


async def _fetch_myvisajobs(name, h1b_slug=None):
    """Fetch H-1B LCA summary for a company from MyVisaJobs (with SSRF-safe GET)."""
    from urllib.parse import quote_plus
    from backend.scraper._shared.url_safety import safe_get, UnsafeURLError

    slug = (h1b_slug or "").strip() or re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    if not slug:
        return {"lca_count": 0, "approval_rate": 0, "median_salary": 0}
    url = f"https://www.myvisajobs.com/Search_Visa_Sponsor.aspx?N={quote_plus(str(name or '').strip())}"
    try:
        response = await safe_get(url, timeout=12, headers={"User-Agent": "Mozilla/5.0"})
    except (UnsafeURLError, httpx.HTTPError):
        return {"lca_count": 0, "approval_rate": 0, "median_salary": 0}
    if response.status_code == 429:
        raise H1bRateLimited("rate limited by myvisajobs")
    if response.status_code >= 400:
        return {"lca_count": 0, "approval_rate": 0, "median_salary": 0}
    soup = BeautifulSoup(response.text, "html.parser")
    salaries = []
    rows = 0
    for tr in soup.select("table tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.select("td")]
        if len(cells) < 3:
            continue
        rows += 1
        for cell in cells:
            for number in re.findall(r"\$?([0-9]{2,3}(?:,[0-9]{3})+|[0-9]{5,6})", cell):
                value = int(number.replace(",", ""))
                if 20000 <= value <= 1000000:
                    salaries.append(value)
                    break
    return {
        "lca_count": rows,
        "approval_rate": 0.0,
        "median_salary": int(statistics.median(salaries)) if salaries else 0,
    }


async def refresh_all_h1b(db=None):
    """Refresh stale VisaCache rows for active companies across the install."""
    from backend.models.db import Company, SessionLocal
    from backend.accounts.context import unscoped

    owns_db = db is None
    if owns_db:
        db = SessionLocal()
    refreshed = 0
    errors = 0
    try:
        with unscoped():
            names = sorted({
                c.name.strip()
                for c in db.query(Company).filter(Company.active == True).all()
                if c.name and c.name.strip()
            })
        for name in names:
            try:
                await resolve_company_h1b(db, name, allow_live=True, force=True)
                refreshed += 1
            except H1bRateLimited:
                errors += 1
                break
            except Exception:
                errors += 1
        return {"status": "ok", "refreshed": refreshed, "errors": errors}
    finally:
        if owns_db:
            db.close()


async def fetch_company_h1b_data(name, h1b_slug=None):
    try:
        primary = _data_or_empty(await _fetch_myvisajobs(name, h1b_slug=h1b_slug))
    except H1bRateLimited:
        primary = None
    if primary and primary["lca_count"]:
        return primary
    fallback = _data_or_empty(await _fetch_h1bdata(name))
    return fallback if fallback["lca_count"] or not primary else primary


async def resolve_company_h1b(db, company_name, h1b_slug=None, allow_live=True, force=False):
    name = str(company_name or "").strip()
    if not name:
        return None
    # Never suspend on a live lookup while the caller owns an uncommitted
    # transaction: another ingest may need the same cache key.
    from backend.models.db import has_uncommitted_writes
    if has_uncommitted_writes(db):
        allow_live = False
    key = name.casefold()
    row = db.query(VisaCache).filter(VisaCache.name_key == key, VisaCache.country == "US").first()
    fetched = row.fetched_at if row else None
    if fetched and fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=timezone.utc)
    fresh = bool(fetched and fetched >= utcnow() - timedelta(days=180))
    if row and fresh and not force:
        return {"lca_count": row.lca_count or 0, "approval_rate": row.approval_rate or 0,
                "median_salary": row.median_salary or 0, "has_data": bool(row.has_data)}
    if not allow_live or not _budget.allow():
        return None if row is None else {"lca_count": row.lca_count or 0, "approval_rate": row.approval_rate or 0,
                                         "median_salary": row.median_salary or 0, "has_data": bool(row.has_data)}
    _budget.note_lookup()
    try:
        data = _data_or_empty(await fetch_company_h1b_data(name, h1b_slug=h1b_slug))
    except H1bRateLimited as exc:
        _budget.note_rate_limit()
        logger.warning("H-1B lookup rate limited for %s: %s", name, exc)
        return None if row is None else {"lca_count": row.lca_count or 0, "approval_rate": row.approval_rate or 0,
                                         "median_salary": row.median_salary or 0, "has_data": bool(row.has_data)}
    return _store_h1b(key, name, h1b_slug, data)


async def check_job_h1b(job, db, company_lookup=None, phrases=None):
    phrases_value = phrases
    if phrases_value is None:
        phrases_value = get_setting(db, "body_exclusion_phrases", "[]") or "[]"
    try:
        phrases = json.loads(phrases_value) if isinstance(phrases_value, str) else phrases_value
    except (ValueError, TypeError):
        phrases = []
    scan = scan_jd_for_h1b_flags(getattr(job, "description", ""), phrases)
    company = getattr(job, "company", "") or ""
    evidence = await resolve_company_h1b(db, company, allow_live=True)
    count = evidence.get("lca_count", 0) if evidence else 0
    job.h1b_company_lca_count = count
    job.h1b_company_approval_rate = evidence.get("approval_rate", 0) if evidence else None
    job.h1b_jd_flag = scan["jd_flag"]
    job.h1b_jd_snippet = scan["jd_snippet"]
    job.h1b_verdict = determine_h1b_verdict(count, scan["jd_flag"])
    job._h1b_median = evidence.get("median_salary", 0) if evidence else 0
    return job


def _store_h1b(name_key, display_name, slug, data):
    """Short, committed cache upsert used by ingest prefetches and tests."""
    from backend.models.db import SessionLocal
    db = SessionLocal()
    try:
        row = db.query(VisaCache).filter(VisaCache.name_key == name_key,
                                         VisaCache.country == "US").first()
        if row is None:
            row = VisaCache(name_key=name_key, country="US")
            db.add(row)
        row.display_name = display_name
        if slug:
            row.slug = slug
        incoming = data or {}
        count = int(incoming.get("lca_count") or 0)
        if count or not row.has_data:
            row.lca_count = count
            row.approval_rate = incoming.get("approval_rate", 0)
            row.median_salary = incoming.get("median_salary", 0)
            row.has_data = bool(count)
        row.fetched_at = utcnow()
        db.commit()
        return {"lca_count": row.lca_count or 0, "approval_rate": row.approval_rate or 0,
                "median_salary": row.median_salary or 0, "has_data": bool(row.has_data)}
    finally:
        db.close()


def _upsert_statement(dialect, name_key, display_name, slug, data):
    from sqlalchemy.dialects.postgresql import insert
    values = {"name_key": name_key, "country": "US", "display_name": display_name,
              "lca_count": data.get("lca_count", 0), "approval_rate": data.get("approval_rate", 0),
              "median_salary": data.get("median_salary", 0), "has_data": bool(data.get("lca_count")),
              "fetched_at": utcnow()}
    stmt = insert(VisaCache).values(**values)
    excluded = stmt.excluded
    return stmt.on_conflict_do_update(index_elements=["name_key", "country"], set_={
        "display_name": excluded.display_name,
        "lca_count": case((excluded.lca_count > 0, excluded.lca_count), else_=VisaCache.lca_count),
        "approval_rate": case((excluded.lca_count > 0, excluded.approval_rate), else_=VisaCache.approval_rate),
        "median_salary": case((excluded.lca_count > 0, excluded.median_salary), else_=VisaCache.median_salary),
        "has_data": case((excluded.lca_count > 0, True), else_=VisaCache.has_data),
        "fetched_at": excluded.fetched_at,
    })
