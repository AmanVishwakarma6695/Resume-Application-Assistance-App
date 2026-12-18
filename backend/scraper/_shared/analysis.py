"""Shared inline-analysis helpers: body exclusion + salary + work-arrangement + location extraction."""
import logging
from backend.analyzer.salary_extractor import apply_salary_to_job
from backend.analyzer.work_arrangement import apply_arrangement_to_job
from backend.analyzer.location import apply_location_to_job
from backend.scraper._shared.filters import check_body_exclusions

logger = logging.getLogger("jobnavigator.scraper.analysis")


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
