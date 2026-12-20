"""Agent 3 — Multi-Source Parallel Job Discovery Engine (`JobSearchOrchestrator`)."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm.attributes import flag_modified

from backend.accounts.context import unscoped, use_account
from backend.analyzer.search_planner import SearchPlan, plan_job_search
from backend.countries import DEFAULT_COUNTRY
from backend.models.db import Company, Job, Search, SearchSession, SessionLocal
from backend.scraper._shared.normalizer import (
    NormalizedJob,
    deduplicate_jobs,
    normalize_raw_job,
    persist_normalized_jobs,
)

logger = logging.getLogger("jobnavigator.discovery_engine")

_CREATIVE_HINTS = ("design", "illustrator", "animator", "art ", "artist", "ui/ux", "ux ", "ui ", "creative", "3d", "motion")
_SOURCE_TIMEOUTS = {
    "himalayas": 25.0,
    "freehire": 25.0,
    "trulyremote": 25.0,
    "creative": 30.0,
    "eluta": 25.0,
    "company_ats": 10.0,
    "jobspy": 90.0,
}
# Operational sources supported by interactive multi-source discovery.
AVAILABLE_SOURCES = tuple(_SOURCE_TIMEOUTS.keys())


def select_sources(plan: SearchPlan, requested: Optional[list[str]] = None) -> list[str]:
    """Choose suitable operational connectors based on explicit selection and SearchPlan intent."""
    if requested:
        chosen = [s for s in requested if s in AVAILABLE_SOURCES]
        if chosen:
            return chosen

    selected = [s for s in AVAILABLE_SOURCES if s not in ("creative", "eluta")]
    low_role = f"{plan.primary_role} {' '.join(plan.related_roles)}".lower()
    if any(h in low_role for h in _CREATIVE_HINTS):
        selected.append("creative")
    locs_low = " ".join(plan.locations).lower()
    if "canada" in locs_low or re.search(r"\b(toronto|vancouver|montreal|ottawa|calgary|ca)\b", locs_low):
        selected.append("eluta")
    return selected


def _has_word(hay: str, token: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(token)}(?!\w)", hay))


def _matches_any_query(title: str, desc: str, queries: list[str]) -> bool:
    hay = f"{title} {desc[:600]}".lower()
    for q in queries:
        tokens = [t for t in re.split(r"[\s/,_-]+", q.lower().strip()) if len(t) >= 2]
        if tokens and all(_has_word(hay, t) for t in tokens):
            return True
    return False


_GENERIC_TITLE_WORDS = frozenset({
    "engineer", "developer", "programmer", "architect", "scientist", "researcher",
    "analyst", "specialist", "manager", "lead", "director", "associate", "staff",
    "senior", "junior", "principal", "intern", "consultant", "remote", "full", "stack",
})


def _is_relevant_to_plan(title: str, desc: str, plan: SearchPlan, original_query: str) -> bool:
    """Word-boundary relevance gate so off-topic board results (e.g. Sales Support) are rejected."""
    title_low = (title or "").lower()
    if not title_low:
        return False
    hay = f"{title_low} {(desc or '')[:1200].lower()}"
    # Require at least one domain-specific term (from query/roles/skills) in the job title itself.
    domain_terms: set[str] = set()
    for phrase in (original_query, plan.primary_role, *(plan.related_roles or []), *(plan.query_variations or []), *(plan.skills or [])):
        for tok in re.split(r"[\s/,_-]+", (phrase or "").lower().strip()):
            if len(tok) >= 2 and tok not in _GENERIC_TITLE_WORDS:
                domain_terms.add(tok)
    if domain_terms and not any(_has_word(title_low, tok) for tok in domain_terms):
        return False
    candidates = [
        original_query,
        plan.primary_role,
        *(plan.related_roles or []),
        *(plan.query_variations or []),
    ]
    for cand in candidates:
        tokens = [t for t in re.split(r"[\s/,_-]+", (cand or "").lower().strip()) if len(t) >= 2]
        if tokens and all(_has_word(hay, t) for t in tokens):
            return True
    for skill in (plan.skills or []):
        tokens = [t for t in re.split(r"[\s/,_-]+", (skill or "").lower().strip()) if len(t) >= 2]
        if tokens and all(_has_word(title_low, t) for t in tokens):
            return True
    return False


async def _fetch_himalayas(queries: list[str], max_pages: int, results_wanted: int, country: str) -> tuple[list[dict], int]:
    from backend.scraper.sources import himalayas
    from backend.scraper._shared.job_boards import UA

    rows: list[dict] = []
    pages_fetched = 0
    async with __import__("httpx").AsyncClient(timeout=15, headers={"User-Agent": UA}) as client:
        for q in queries[:3]:
            s = Search(name="himalayas", search_term=q, country=country or "")
            for page in range(1, max(1, min(max_pages, 5)) + 1):
                params = {"q": q, "sort": "recent", "page": page}
                resp = await client.get(himalayas._SEARCH, params=params)
                pages_fetched += 1
                if resp.status_code >= 400:
                    break
                jobs = (resp.json() or {}).get("jobs") or []
                for j in jobs:
                    r = himalayas._row(j)
                    r["source"] = "himalayas"
                    r["source_job_id"] = str(j.get("guid") or j.get("id") or "")
                    rows.append(r)
                if len(jobs) < 20 or len(rows) >= results_wanted * 2:
                    break
    return rows, pages_fetched


async def _fetch_freehire(queries: list[str], max_pages: int, results_wanted: int) -> tuple[list[dict], int]:
    from backend.scraper.sources import freehire
    from backend.scraper._shared.job_boards import UA

    rows: list[dict] = []
    pages_fetched = 0
    async with __import__("httpx").AsyncClient(timeout=15, headers={"User-Agent": UA}) as client:
        for q in queries[:3]:
            for page in range(1, max(1, min(max_pages, 4)) + 1):
                resp = await client.get(
                    "https://freehire.me/api/v1/jobs/search",
                    params={"q": q, "page": page, "limit": min(50, max(20, results_wanted))},
                )
                pages_fetched += 1
                if resp.status_code >= 400:
                    break
                data = resp.json() or {}
                items = data.get("jobs") or data.get("data") or []
                for j in items:
                    r = freehire._row(j) if hasattr(freehire, "_row") else {
                        "title": j.get("title") or "",
                        "company": j.get("company") or j.get("company_name") or "",
                        "url": j.get("apply_url") or j.get("url") or "",
                        "location": j.get("location") or "",
                        "description": j.get("description") or "",
                    }
                    r["source"] = "freehire"
                    r["source_job_id"] = str(j.get("id") or "")
                    rows.append(r)
                if not items or len(rows) >= results_wanted * 2:
                    break
    return rows, pages_fetched


async def _fetch_trulyremote(queries: list[str], max_pages: int, results_wanted: int) -> tuple[list[dict], int]:
    from backend.scraper.sources import trulyremote
    from backend.scraper._shared.job_boards import UA

    rows: list[dict] = []
    async with __import__("httpx").AsyncClient(timeout=15, headers={"User-Agent": trulyremote._UA}) as client:
        resp = await client.get(trulyremote.ROSTER_URL)
        if resp.status_code >= 400:
            return [], 1
        entries = trulyremote._parse_roster(resp.text) if hasattr(trulyremote, "_parse_roster") else []
        for entry in entries:
            title = entry.get("title") or ""
            desc = entry.get("description") or ""
            if _matches_any_query(title, desc, queries):
                entry["source"] = "trulyremote"
                rows.append(entry)
                if len(rows) >= results_wanted:
                    break
    return rows, 1


async def _fetch_creative(queries: list[str], results_wanted: int) -> tuple[list[dict], int]:
    from backend.scraper.sources import creative
    from backend.scraper._shared.job_boards import UA

    rows: list[dict] = []
    pages = 0
    async with __import__("httpx").AsyncClient(timeout=15, headers={"User-Agent": UA}) as client:
        for q in queries[:2]:
            s = Search(name="creative", search_term=q)
            for name, board in creative.BOARDS.items():
                try:
                    batch = await board.listing(client, s, min(25, results_wanted))
                    pages += 1
                    for r in batch:
                        r["source"] = name
                        rows.append(r)
                except Exception:
                    continue
    return rows, pages


async def _fetch_eluta(queries: list[str], results_wanted: int) -> tuple[list[dict], int]:
    from backend.scraper.sources import eluta
    from backend.scraper._shared.job_boards import UA

    rows: list[dict] = []
    pages = 0
    async with __import__("httpx").AsyncClient(timeout=15, headers={"User-Agent": UA}) as client:
        for q in queries[:2]:
            s = Search(name="eluta", search_term=q)
            try:
                batch = await eluta._list(client, s, min(30, results_wanted))
                pages += 1
                for r in batch:
                    r["source"] = "eluta"
                    rows.append(r)
            except Exception:
                continue
    return rows, pages


async def _fetch_jobspy(
    queries: list[str],
    location: str,
    country: str,
    remote_only: bool,
    results_wanted: int,
    hours_old: int,
) -> tuple[list[dict], int]:
    import pandas as pd
    from jobspy import scrape_jobs

    # Exclude google (GOOGLE_BLOCKED) and zip_recruiter (403/307) by default for reliability.
    boards = ["indeed", "linkedin", "naukri", "glassdoor"]
    rows: list[dict] = []
    pages = 0

    def _one(term: str):
        return scrape_jobs(
            site_name=boards,
            search_term=term,
            location=location or "",
            results_wanted=min(50, max(15, results_wanted)),
            hours_old=hours_old,
            country_indeed=country or DEFAULT_COUNTRY,
            is_remote=remote_only,
        )

    for q in queries[:3]:
        df = await asyncio.to_thread(_one, q)
        pages += len(boards)
        if df is None or df.empty:
            continue
        for _, rec in df.iterrows():
            url = str(rec.get("job_url") or rec.get("job_url_direct") or "").strip()
            if not url or url == "nan":
                continue
            sal_min = rec.get("min_amount")
            sal_max = rec.get("max_amount")
            rows.append({
                "title": "" if pd.isna(rec.get("title")) else str(rec.get("title")),
                "company": "" if pd.isna(rec.get("company")) else str(rec.get("company")),
                "location": "" if pd.isna(rec.get("location")) else str(rec.get("location")),
                "url": url,
                "apply_url": None if pd.isna(rec.get("job_url_direct")) else str(rec.get("job_url_direct")),
                "description": "" if pd.isna(rec.get("description")) else str(rec.get("description")),
                "source": str(rec.get("site") or "jobspy"),
                "source_job_id": "" if pd.isna(rec.get("id")) else str(rec.get("id")),
                "salary_min": None if pd.isna(sal_min) else int(float(sal_min)),
                "salary_max": None if pd.isna(sal_max) else int(float(sal_max)),
                "work_arrangement": "remote" if bool(rec.get("is_remote")) else None,
                "posted_at": None if pd.isna(rec.get("date_posted")) else str(rec.get("date_posted")),
            })
    return rows, pages


def _match_tracked_company_jobs(db, queries: list[str]) -> tuple[list[dict], int]:
    """Check existing active Company ATS jobs in DB that match any expanded query."""
    matched: list[dict] = []
    companies = {c.name.lower() for c in db.query(Company).filter(Company.active == True).all() if c.name}
    if not companies:
        return [], 0
    for j in db.query(Job).order_by(Job.discovered_at.desc()).limit(400).all():
        if (j.company or "").lower() not in companies:
            continue
        if _matches_any_query(j.title or "", j.description or "", queries):
            matched.append({
                "title": j.title,
                "company": j.company,
                "location": j.location or "",
                "url": j.url,
                "apply_url": j.apply_url,
                "description": j.description or "",
                "source": j.source or "company_ats",
                "source_job_id": str(j.id),
            })
    return matched, 1


class JobSearchOrchestrator:
    """Coordinates LLM query planning, parallel multi-source discovery, normalization, dedup, and storage."""

    def __init__(self, concurrency: int = 4):
        self._sem = asyncio.Semaphore(max(1, concurrency))

    async def run_session(
        self,
        session_id: str,
        account_id: Optional[str],
        query: str,
        *,
        sources: Optional[list[str]] = None,
        max_pages: int = 3,
        results_wanted: int = 30,
        hours_old: int = 72,
        location: str = "",
        country: str = DEFAULT_COUNTRY,
        remote_only: bool = False,
        user_context: Optional[dict] = None,
        precomputed_plan: Optional[SearchPlan] = None,
    ) -> dict:
        ctx = use_account(account_id) if account_id is not None else unscoped()
        with ctx:
            plan = precomputed_plan or await plan_job_search(query, user_context=user_context)
            chosen_sources = select_sources(plan, requested=sources)
            queries = plan.query_variations or [query]
            eff_loc = location or (", ".join(plan.locations) if plan.locations else "")
            eff_remote = remote_only or (plan.remote_preference == "remote")

            db = SessionLocal()
            try:
                sess = db.query(SearchSession).filter(SearchSession.id == session_id).first()
                if sess:
                    sess.status = "RUNNING"
                    sess.search_plan = plan.model_dump()
                    sess.expanded_queries = queries
                    sess.selected_sources = chosen_sources
                    sess.source_progress = {
                        s: {"status": "pending", "fetched": 0, "pages": 0, "error": None}
                        for s in chosen_sources
                    }
                    flag_modified(sess, "source_progress")
                    db.commit()
            finally:
                db.close()

            all_raw: list[dict] = []
            errors: list[dict] = []
            failed_count = 0

            async def _run_one(src: str):
                nonlocal failed_count
                async with self._sem:
                    # Check cancellation before starting connector
                    db_chk = SessionLocal()
                    try:
                        s_row = db_chk.query(SearchSession).filter(SearchSession.id == session_id).first()
                        if s_row and s_row.cancelled:
                            return
                        if s_row:
                            prog = dict(s_row.source_progress or {})
                            prog[src] = {"status": "running", "fetched": 0, "pages": 0, "error": None}
                            s_row.source_progress = prog
                            flag_modified(s_row, "source_progress")
                            db_chk.commit()
                    finally:
                        db_chk.close()

                    timeout = _SOURCE_TIMEOUTS.get(src, 30.0)
                    last_exc = None
                    fetched_rows: list[dict] = []
                    pages = 0
                    for attempt in range(2):
                        try:
                            if src == "himalayas":
                                fetched_rows, pages = await asyncio.wait_for(
                                    _fetch_himalayas(queries, max_pages, results_wanted, country), timeout=timeout
                                )
                            elif src == "freehire":
                                fetched_rows, pages = await asyncio.wait_for(
                                    _fetch_freehire(queries, max_pages, results_wanted), timeout=timeout
                                )
                            elif src == "trulyremote":
                                fetched_rows, pages = await asyncio.wait_for(
                                    _fetch_trulyremote(queries, max_pages, results_wanted), timeout=timeout
                                )
                            elif src == "creative":
                                fetched_rows, pages = await asyncio.wait_for(
                                    _fetch_creative(queries, results_wanted), timeout=timeout
                                )
                            elif src == "eluta":
                                fetched_rows, pages = await asyncio.wait_for(
                                    _fetch_eluta(queries, results_wanted), timeout=timeout
                                )
                            elif src == "jobspy":
                                fetched_rows, pages = await asyncio.wait_for(
                                    _fetch_jobspy(queries, eff_loc, country, eff_remote, results_wanted, hours_old),
                                    timeout=timeout,
                                )
                            elif src == "company_ats":
                                db_c = SessionLocal()
                                try:
                                    fetched_rows, pages = _match_tracked_company_jobs(db_c, queries)
                                finally:
                                    db_c.close()
                            last_exc = None
                            break
                        except Exception as exc:
                            last_exc = exc
                            if attempt == 0:
                                await asyncio.sleep(1.0)

                    db_upd = SessionLocal()
                    try:
                        s_row = db_upd.query(SearchSession).filter(SearchSession.id == session_id).first()
                        prog = dict((s_row.source_progress if s_row else None) or {})
                        if last_exc is not None:
                            failed_count += 1
                            err_msg = f"{type(last_exc).__name__}: {last_exc}"
                            errors.append({"source": src, "error": err_msg})
                            prog[src] = {"status": "error", "fetched": 0, "pages": pages, "error": err_msg[:300]}
                        else:
                            all_raw.extend(fetched_rows)
                            prog[src] = {"status": "completed", "fetched": len(fetched_rows), "pages": pages, "error": None}
                        if s_row:
                            s_row.source_progress = prog
                            s_row.total_fetched = len(all_raw)
                            s_row.failed_connector_count = failed_count
                            s_row.error_details = errors
                            flag_modified(s_row, "source_progress")
                            flag_modified(s_row, "error_details")
                            db_upd.commit()
                    finally:
                        db_upd.close()

            await asyncio.gather(*(_run_one(s) for s in chosen_sources))

            normalized: list[NormalizedJob] = []
            rejected = 0
            for raw in all_raw:
                nj = normalize_raw_job(raw)
                if nj is None or not _is_relevant_to_plan(nj.title, nj.description, plan, query):
                    rejected += 1
                else:
                    normalized.append(nj)

            unique_jobs, in_mem_dups = deduplicate_jobs(normalized)

            db_fin = SessionLocal()
            try:
                stored_ids, db_dups = persist_normalized_jobs(db_fin, unique_jobs)
                from backend.api.routes_jobs import invalidate_resume_match_cache
                invalidate_resume_match_cache()

                sess = db_fin.query(SearchSession).filter(SearchSession.id == session_id).first()
                total_dups = in_mem_dups + db_dups
                if sess:
                    if sess.cancelled:
                        sess.status = "CANCELLED"
                    elif failed_count == len(chosen_sources) and len(stored_ids) == 0:
                        sess.status = "FAILED"
                    elif failed_count > 0:
                        sess.status = "PARTIAL"
                    else:
                        sess.status = "COMPLETED"
                    sess.completed_at = datetime.now(timezone.utc)
                    sess.total_discovered = len(all_raw)
                    sess.total_fetched = len(all_raw)
                    sess.total_normalized = len(normalized)
                    sess.duplicates_removed = total_dups
                    sess.total_stored = len(stored_ids)
                    sess.rejected_count = rejected
                    sess.failed_connector_count = failed_count
                    sess.error_details = errors
                    sess.job_ids = stored_ids
                    db_fin.commit()
                return {
                    "search_id": str(session_id),
                    "status": sess.status if sess else "COMPLETED",
                    "expanded_queries": queries,
                    "selected_sources": chosen_sources,
                    "total_discovered": len(all_raw),
                    "total_normalized": len(normalized),
                    "duplicates_removed": total_dups,
                    "total_stored": len(stored_ids),
                    "rejected_count": rejected,
                    "failed_connector_count": failed_count,
                    "job_ids": stored_ids,
                }
            finally:
                db_fin.close()
