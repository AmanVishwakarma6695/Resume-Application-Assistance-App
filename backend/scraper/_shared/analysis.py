"""Shared inline-analysis helpers: body exclusion + salary + work-arrangement + location extraction."""
import logging
from datetime import datetime, timedelta, timezone
from backend.analyzer.salary_extractor import apply_salary_to_job
from backend.analyzer.work_arrangement import apply_arrangement_to_job
from backend.analyzer.location import apply_location_to_job
from backend.scraper._shared.filters import check_body_exclusions

logger = logging.getLogger("jobnavigator.scraper.analysis")


async def prefetch_h1b(companies) -> None:
    """Warm the company H-1B cache once per company before ingest writes jobs.

    Sources pass a loose company list here.  Deduplication is case-insensitive;
    existing fresh cache rows and unknown/blank names are skipped.  A lookup
    failure is isolated to that company so scraping can continue.
    """
    from backend.analyzer import h1b_checker
    from backend.accounts.context import unscoped
    from backend.models.db import SessionLocal, Company, VisaCache

    names = {}
    for value in companies or []:
        name = str(value or "").strip()
        if name:
            names.setdefault(name.casefold(), name)
    if not names:
        return
    db = SessionLocal()
    try:
        with unscoped():
            for key, name in names.items():
                row = db.query(VisaCache).filter(
                    VisaCache.name_key == key, VisaCache.country == "US"
                ).first()
                fetched = row.fetched_at if row else None
                if fetched and fetched.tzinfo is None:
                    fetched = fetched.replace(tzinfo=timezone.utc)
                if row and fetched and fetched >= datetime.now(timezone.utc) - timedelta(days=180):
                    continue
                company = db.query(Company).filter(Company.name.ilike(name)).first()
                slug = getattr(company, "h1b_slug", None) if company else None
                try:
                    data = await h1b_checker.fetch_company_h1b_data(name, h1b_slug=slug)
                    data = data or {}
                    if row is None:
                        row = VisaCache(name_key=key, country="US", display_name=name)
                        db.add(row)
                    row.lca_count = data.get("lca_count", 0)
                    row.approval_rate = data.get("approval_rate", 0)
                    row.median_salary = data.get("median_salary", 0)
                    row.has_data = bool(row.lca_count)
                    row.fetched_at = datetime.now(timezone.utc)
                    db.commit()
                except Exception as exc:
                    db.rollback()
                    logger.warning("H-1B prefetch failed for %s: %s", name, exc)
    finally:
        db.close()


async def analyze_inline(job, db=None, arrangement=None, phrases=None) -> None:
    """Run body exclusion check + salary + work-arrangement + location extraction inline on a Job."""
    if db is not None or phrases is not None:
        try:
            check_body_exclusions(job, db, phrases=phrases)
        except Exception as e:
            logger.warning(
                "analyze_inline: body exclusion check failed for %s: %s",
                getattr(job, "id", "?"), e,
            )

    try:
        apply_salary_to_job(job)
    except Exception as e:
        logger.warning(
            "analyze_inline: salary extraction failed for %s: %s",
            getattr(job, "id", "?"), e,
        )

    try:
        apply_arrangement_to_job(job, structured=arrangement)
    except Exception as e:
        logger.warning(
            "analyze_inline: arrangement extraction failed for %s: %s",
            getattr(job, "id", "?"), e,
        )

    try:
        apply_location_to_job(job)
    except Exception as e:
        logger.warning(
            "analyze_inline: location parsing failed for %s: %s",
            getattr(job, "id", "?"), e,
        )
