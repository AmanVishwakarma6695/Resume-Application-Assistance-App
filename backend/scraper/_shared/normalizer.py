"""Agent 4 — Job Normalization, 4-Stage Deduplication & Idempotent DB Persistence."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.exc import IntegrityError

from backend.analyzer.work_arrangement import HYBRID, ONSITE, REMOTE, _STRUCTURED


def _normalize_arrangement(val: str | None) -> str | None:
    if not val:
        return None
    low = str(val).strip().lower()
    if low in _STRUCTURED:
        return _STRUCTURED[low]
    if "remote" in low:
        return REMOTE
    if "hybrid" in low:
        return HYBRID
    if "onsite" in low or "on-site" in low or "on site" in low:
        return ONSITE
    return None
from backend.models.db import Job, get_existing_external_ids
from backend.scraper._shared.dedup import make_content_hash, make_external_id

_WS_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[^a-z0-9 ]+")
_CORP_SUFFIX_RE = re.compile(r"\b(inc|llc|ltd|corp|corporation|pvt|private|limited|gmbh|co)\b", re.I)


def _norm_text(val: str) -> str:
    return _WS_RE.sub(" ", _PUNCT_RE.sub(" ", str(val or "").lower())).strip()


def _norm_company(val: str) -> str:
    cleaned = _CORP_SUFFIX_RE.sub("", str(val or "").lower())
    return _WS_RE.sub(" ", _PUNCT_RE.sub(" ", cleaned)).strip()


def _parse_dt(val) -> Optional[datetime]:
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    if not val:
        return None
    s = str(val).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@dataclass
class NormalizedJob:
    title: str
    company: str
    url: str
    source: str
    location: str = ""
    country: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    currency: Optional[str] = None
    employment_type: Optional[str] = None
    work_arrangement: Optional[str] = None
    experience_level: Optional[str] = None
    skills: list[str] = field(default_factory=list)
    description: str = ""
    posted_at: Optional[datetime] = None
    apply_url: Optional[str] = None
    source_job_id: Optional[str] = None
    external_id: str = ""
    content_hash: str = ""
    alternate_urls: list[str] = field(default_factory=list)


def normalize_raw_job(raw: dict, default_source: str = "discovery") -> Optional[NormalizedJob]:
    """Standardize a raw connector dict into a NormalizedJob; returns None if invalid (missing title or URL)."""
    if not isinstance(raw, dict):
        return None
    title = _WS_RE.sub(" ", str(raw.get("title") or "").strip())
    url = str(raw.get("url") or raw.get("apply_url") or "").strip()
    if not title or not url or not url.lower().startswith(("http://", "https://")):
        return None

    company = _WS_RE.sub(" ", str(raw.get("company") or "Unknown").strip()) or "Unknown"
    source = str(raw.get("source") or default_source).strip() or default_source
    location = _WS_RE.sub(" ", str(raw.get("location") or "").strip())
    description = str(raw.get("description") or "").strip()
    apply_url = str(raw.get("apply_url") or "").strip() or None
    source_job_id = str(raw.get("source_job_id") or raw.get("id") or "").strip() or None

    arr = _normalize_arrangement(raw.get("work_arrangement") or raw.get("arrangement"))
    if arr is None:
        loc_low = location.lower()
        if "remote" in loc_low:
            arr = REMOTE
        elif "hybrid" in loc_low:
            arr = HYBRID
        elif location:
            arr = ONSITE

    sal_min = raw.get("salary_min")
    sal_max = raw.get("salary_max")
    try:
        sal_min = int(sal_min) if sal_min is not None else None
    except (TypeError, ValueError):
        sal_min = None
    try:
        sal_max = int(sal_max) if sal_max is not None else None
    except (TypeError, ValueError):
        sal_max = None

    ext_id = make_external_id(company, title, url)
    chash = make_content_hash(company, title)
    posted = _parse_dt(raw.get("posted") or raw.get("posted_at") or raw.get("date_posted"))

    return NormalizedJob(
        title=title[:300],
        company=company[:200],
        url=url,
        source=source,
        location=location[:200],
        country=raw.get("country"),
        salary_min=sal_min,
        salary_max=sal_max,
        currency=raw.get("currency"),
        employment_type=raw.get("employment_type") or raw.get("job_type"),
        work_arrangement=arr,
        experience_level=raw.get("experience_level"),
        skills=[str(s).strip() for s in (raw.get("skills") or []) if str(s).strip()],
        description=description,
        posted_at=posted,
        apply_url=apply_url,
        source_job_id=source_job_id,
        external_id=ext_id,
        content_hash=chash,
    )


def _merge_provenance(keeper: NormalizedJob, dup: NormalizedJob) -> None:
    for candidate in (dup.url, dup.apply_url):
        if candidate and candidate != keeper.url and candidate not in keeper.alternate_urls:
            keeper.alternate_urls.append(candidate)
    if len(dup.description) > len(keeper.description):
        keeper.description = dup.description
    if not keeper.salary_min and dup.salary_min:
        keeper.salary_min = dup.salary_min
        keeper.salary_max = dup.salary_max
    if not keeper.location and dup.location:
        keeper.location = dup.location
    if not keeper.apply_url and dup.apply_url:
        keeper.apply_url = dup.apply_url


def deduplicate_jobs(items: list[NormalizedJob]) -> tuple[list[NormalizedJob], int]:
    """4-stage deduplication preserving source provenance:
    1) (source, source_job_id)
    2) canonical external_id (URL)
    3) normalized (company, title, location)
    4) fuzzy title+company similarity (>= 0.90) for cross-source duplicates.
    """
    unique: list[NormalizedJob] = []
    by_src_id: dict[tuple[str, str], NormalizedJob] = {}
    by_ext_id: dict[str, NormalizedJob] = {}
    by_triple: dict[tuple[str, str, str], NormalizedJob] = {}
    by_company: dict[str, list[NormalizedJob]] = {}
    dups = 0

    for job in items:
        match: Optional[NormalizedJob] = None

        # Stage 1: source-specific job ID
        if job.source_job_id:
            match = by_src_id.get((job.source, job.source_job_id))

        # Stage 2: canonical URL hash
        if match is None:
            match = by_ext_id.get(job.external_id)

        # Stage 3: normalized (company, title, location)
        comp_key = _norm_company(job.company)
        title_key = _norm_text(job.title)
        loc_key = _norm_text(job.location)
        if match is None and comp_key and title_key:
            match = by_triple.get((comp_key, title_key, loc_key))

        # Stage 4: cross-source similarity within the same company & compatible location
        if match is None and comp_key and title_key:
            for existing in by_company.get(comp_key, ()):
                ex_loc = _norm_text(existing.location)
                if loc_key and ex_loc and loc_key != ex_loc:
                    continue
                ratio = difflib.SequenceMatcher(None, title_key, _norm_text(existing.title)).ratio()
                if ratio >= 0.90:
                    match = existing
                    break

        if match is not None:
            _merge_provenance(match, job)
            dups += 1
            continue

        unique.append(job)
        if job.source_job_id:
            by_src_id[(job.source, job.source_job_id)] = job
        by_ext_id[job.external_id] = job
        if comp_key and title_key:
            by_triple[(comp_key, title_key, loc_key)] = job
            by_company.setdefault(comp_key, []).append(job)

    return unique, dups


def persist_normalized_jobs(db, jobs: list[NormalizedJob], *, search_id=None) -> tuple[list[str], int]:
    """Idempotently store NormalizedJobs into PostgreSQL/SQLite; returns (stored_ids, dup_skipped)."""
    existing_ext = get_existing_external_ids(db)
    stored_ids: list[str] = []
    skipped_dups = 0
    now = datetime.now(timezone.utc)

    for nj in jobs:
        if nj.external_id in existing_ext:
            row = db.query(Job).filter(Job.external_id == nj.external_id).first()
            if row is not None:
                if nj.description and len(nj.description) > len(row.description or ""):
                    row.description = nj.description
                stored_ids.append(str(row.id))
            skipped_dups += 1
            continue

        job = Job(
            external_id=nj.external_id,
            content_hash=nj.content_hash,
            title=nj.title,
            company=nj.company,
            location=nj.location or None,
            url=nj.url,
            apply_url=nj.apply_url,
            source=nj.source,
            search_id=search_id,
            description=nj.description or None,
            salary_min=nj.salary_min,
            salary_max=nj.salary_max,
            arr_remote=True if nj.work_arrangement == REMOTE else None,
            arr_hybrid=True if nj.work_arrangement == HYBRID else None,
            arr_onsite=True if nj.work_arrangement == ONSITE else None,
            remote=True if nj.work_arrangement == REMOTE else None,
            discovered_at=now,
            status="new",
        )
        try:
            with db.begin_nested():
                db.add(job)
                db.flush()
            existing_ext.add(nj.external_id)
            stored_ids.append(str(job.id))
        except IntegrityError:
            skipped_dups += 1

    db.commit()
    return stored_ids, skipped_dups
