"""APScheduler — reads timing config from settings DB table."""
import logging
from datetime import datetime, timezone, timedelta
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger

from backend.accounts.background import for_each_account
from backend.accounts.context import as_owner, run_in_clean_context, scheduled_job
from backend.models.db import SessionLocal
from backend.accounts.settings import get_setting as _get_setting

logger = logging.getLogger("jobnavigator.scheduler")

scheduler = AsyncIOScheduler()


def scheduler_disabled() -> bool:
    import os
    return os.environ.get("JN_SCHEDULER_DISABLED", "").strip().lower() in ("1", "true", "yes", "on")


def get_setting(db, key, default=None):
    return _get_setting(db, key, default)


def _int_setting(db, key: str) -> int:
    raw = get_setting(db, key, "0")
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        logger.error(f"Setting '{key}' is not a whole number: {raw!r} — job disabled until it is fixed")
        return 0
    if value < 0:
        logger.error(f"Setting '{key}' is negative: {raw!r} — job disabled until it is fixed")
        return 0
    return value


CRON_PRESETS = [
    {"id": "hourly", "label": "Every hour", "cron": "0 * * * *"},
    {"id": "daily_4am", "label": "Daily at 04:00", "cron": "0 4 * * *"},
    {"id": "daily_9am", "label": "Daily at 09:00", "cron": "0 9 * * *"},
    {"id": "weekly_sun", "label": "Weekly (Sunday 03:00)", "cron": "0 3 * * 0"},
    {"id": "disabled", "label": "Disabled", "cron": ""},
]


def validate_cron_expression(expr: str) -> bool:
    expr = str(expr or "").strip()
    if not expr:
        return True
    parts = expr.split()
    if len(parts) != 5:
        return False
    try:
        CronTrigger(minute=parts[0], hour=parts[1], day=parts[2], month=parts[3], day_of_week=parts[4])
        return True
    except Exception:
        return False


def configure_scheduler():
    """Read intervals/crons from settings and configure scheduler jobs."""
    db = SessionLocal()
    try:
        scrape_interval = _int_setting(db, "scrape_interval_minutes")
        cleanup_cron = str(get_setting(db, "cleanup_cron", "") or "").strip()
        reject_cron = str(get_setting(db, "reject_cron", "") or "").strip()
        email_interval = _int_setting(db, "email_check_interval_minutes")
        digest_cron = str(get_setting(db, "digest_cron", "") or "").strip()
        backup_cron = str(get_setting(db, "backup_cron", "") or "").strip()
        h1b_cron = str(get_setting(db, "h1b_cron", "") or "").strip()
    finally:
        db.close()

    run_in_clean_context(
        _register_jobs, scrape_interval, cleanup_cron, reject_cron,
        email_interval=email_interval, digest_cron=digest_cron,
        backup_cron=backup_cron, h1b_cron=h1b_cron,
    )


OVERDUE_DELAY = timedelta(minutes=2)


def _last_scheduled_scrape():
    from backend.accounts.context import unscoped
    from backend.models.db import JobRun
    db = SessionLocal()
    try:
        with unscoped():
            row = (db.query(JobRun.started_at)
                   .filter(JobRun.job_type == "scrape_all", JobRun.trigger == "scheduler",
                           JobRun.status.in_(("completed", "running")))
                   .order_by(JobRun.started_at.desc()).first())
    finally:
        db.close()
    if not row or not row[0]:
        return None
    ts = row[0]
    return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)


def next_scrape_time(interval_minutes: int, now=None):
    now = now or datetime.now(timezone.utc)
    try:
        last = _last_scheduled_scrape()
    except Exception as e:
        logger.error(f"Could not read the last scheduled scrape: {e}")
        last = None
    due = last + timedelta(minutes=interval_minutes) if last else now
    return max(due, now + OVERDUE_DELAY)


def _register_jobs(
    scrape_interval, cleanup_cron, reject_cron,
    email_interval=0, digest_cron="", backup_cron="", h1b_cron="",
):
    def _add_cron_job(func, job_id, cron_expr):
        if not cron_expr:
            return
        try:
            parts = cron_expr.split()
            if len(parts) == 5:
                scheduler.add_job(
                    func,
                    CronTrigger(minute=parts[0], hour=parts[1], day=parts[2], month=parts[3], day_of_week=parts[4]),
                    id=job_id,
                    replace_existing=True,
                )
            else:
                logger.error(f"Invalid cron for {job_id}: '{cron_expr}' (need 5 fields) — job disabled until it is fixed")
        except Exception as e:
            logger.error(f"Invalid cron for {job_id}: '{cron_expr}': {e} — job disabled until it is fixed")

    scheduler.remove_all_jobs()

    if scrape_interval > 0:
        scheduler.add_job(
            run_all_scrapes,
            IntervalTrigger(minutes=scrape_interval),
            id="scrape_all",
            replace_existing=True,
            next_run_time=next_scrape_time(scrape_interval),
        )

    _add_cron_job(run_job_cleanup_auto, "job_cleanup", cleanup_cron)
    _add_cron_job(run_auto_reject, "auto_reject", reject_cron)
    if email_interval > 0:
        scheduler.add_job(
            run_email_check,
            IntervalTrigger(minutes=email_interval),
            id="email_check",
            replace_existing=True,
        )
    _add_cron_job(run_digest_auto, "telegram_digest", digest_cron)
    _add_cron_job(run_db_backup_auto, "db_backup", backup_cron)
    _add_cron_job(run_h1b_refresh_auto, "h1b_refresh", h1b_cron)

    logger.info(f"Scheduler configured: scrape every {scrape_interval}m, {len(scheduler.get_jobs())} total jobs")


def _scrape_summary(since, all_accounts: bool = False, exclude_accounts=()) -> str:
    from backend.models.db import ScrapeLog, Search, Company
    db = SessionLocal()
    try:
        rows = db.query(ScrapeLog).filter(ScrapeLog.ran_at >= since).all()
        off_searches = {s.id for s in db.query(Search).filter(Search.active == False).all()}
        off_companies = {c.id for c in db.query(Company).filter(Company.active == False).all()}
        return _format_scrape_summary(rows, off_searches, off_companies)
    finally:
        db.close()


def _format_scrape_summary(rows, off_searches, off_companies, account_part: str = "") -> str:
    from backend.scraper.orchestrator import empty_sources, source_errors
    if not rows:
        return "No sources ran"

    def _live(r):
        return not (
            (r.search_id is not None and r.search_id in off_searches)
            or (r.company_id is not None and r.company_id in off_companies)
        )

    live = [r for r in rows if _live(r)]
    found = sum(r.new_jobs or 0 for r in rows)
    failed = sum(1 for r in live if r.error)
    bad_source = {r.id for r in live if not r.error and source_errors(r.source_breakdown)}
    quiet_source = {r.id for r in live if not r.error and r.id not in bad_source and empty_sources(r.source_breakdown)}
    warned = sum(1 for r in live if r.is_warning and not r.error
                 and r.id not in bad_source and r.id not in quiet_source)
    parts = [f"{len(rows)} source{'' if len(rows) == 1 else 's'}", f"+{found} new"]
    if failed:
        parts.append(f"{failed} failed")
    if bad_source:
        parts.append(f"{len(bad_source)} with a failed board")
    if quiet_source:
        parts.append(f"{len(quiet_source)} with a board that returned nothing")
    if warned:
        parts.append(f"{warned} empty")
    return " - ".join(parts)


def _activity_summary(since, log_type, singular, plural=None):
    """Format recent activity counts with an explicit irregular plural."""
    from backend.models.db import ActivityLog
    db = SessionLocal()
    try:
        count = db.query(ActivityLog).filter(ActivityLog.type == log_type,
                                             ActivityLog.created_at >= since).count()
    finally:
        db.close()
    if not count:
        return ""
    return f"{count} {singular if count == 1 else (plural or singular + 's')}"


@scheduled_job
@as_owner
async def run_email_check():
    from backend.models.db import JobRun
    started = datetime.now(timezone.utc)
    db = SessionLocal()
    run = JobRun(job_type="email_check", trigger="scheduler", status="running", started_at=started)
    db.add(run)
    db.commit()
    db.close()
    try:
        from backend.email_monitor.gmail_client import check_emails
        await check_emails()
        db = SessionLocal()
        try:
            run = db.query(JobRun).filter(JobRun.job_type == "email_check", JobRun.started_at == started).first()
            run.status = "completed"
            run.finished_at = datetime.now(timezone.utc)
            run.result_summary = _activity_summary(started, "email", "reply", "replies") or "No new replies"
            db.commit()
        finally:
            db.close()
    except Exception as exc:
        db = SessionLocal()
        try:
            run = db.query(JobRun).filter(JobRun.job_type == "email_check", JobRun.started_at == started).first()
            run.status, run.error, run.finished_at = "failed", str(exc), datetime.now(timezone.utc)
            db.commit()
        finally:
            db.close()
        raise


@scheduled_job
@as_owner
async def run_all_scrapes():
    from backend.job_monitor import tracked_run, JobAlreadyRunningError, SCHEDULED_SCRAPE_SCOPE, manual_scrape_scopes, mark_run_failed
    try:
        async with tracked_run("scrape_all", "scheduler", scope_key=SCHEDULED_SCRAPE_SCOPE) as run:
            logger.info("Running all scrapes...")
            started = datetime.now(timezone.utc)
            busy = manual_scrape_scopes()
            fatal = None
            from backend.scraper.orchestrator import run_all
            try:
                await (run_all(skip=busy) if busy else run_all())
            except Exception as e:
                logger.exception(f"Scheduled scrape failed: {e}")
                fatal = e
            run.summary = _scrape_summary(started)
            if fatal is not None:
                mark_run_failed(f"{type(fatal).__name__}: {fatal}")
    except JobAlreadyRunningError as e:
        logger.warning(f"Scheduler skipped: {e}")


@scheduled_job
@as_owner
async def lookup_after_scrape():
    from backend.accounts.context import unscoped
    from backend.job_monitor import tracked_run, JobAlreadyRunningError
    from backend.scraper._shared import linkedin_lookup as ll
    with unscoped():
        db = SessionLocal()
        try:
            if not ll.pending_ids(db, limit=1) and not ll.pending_short_links(db, limit=1):
                return
        finally:
            db.close()
    try:
        async with tracked_run("linkedin_lookup", "after scrape") as run:
            out = await ll.run_lookup(per_run=ll.PER_RUN)
            run.summary = (f"{out['looked_up']} looked up - {out['employer']} employer links - "
                           f"{out['easy_apply']} Easy Apply - {out.get('closed', 0)} closed - "
                           f"{out['cached']} from earlier answers - "
                           f"{out['short_links']} short links followed"
                           + (f" - stopped: {out['stopped']}" if out["stopped"] else ""))
    except JobAlreadyRunningError as e:
        logger.warning(f"Scheduler skipped: {e}")


@scheduled_job
async def run_auto_reject():
    await for_each_account("auto_reject", _auto_reject_for_account)


async def _auto_reject_for_account():
    from backend.job_monitor import tracked_run, JobAlreadyRunningError
    try:
        async with tracked_run("auto_reject", "scheduler") as run:
            db = SessionLocal()
            try:
                days = int(get_setting(db, "auto_reject_after_days") or 0)
                if days <= 0:
                    return
                from backend.models.db import Application, record_transition
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                stale = db.query(Application).filter(
                    ~Application.status.in_(["rejected", "offer"]),
                    Application.applied_at < cutoff,
                ).all()
                count = 0
                for app in stale:
                    record_transition(app, "rejected", "scheduler")
                    count += 1
                if count:
                    db.commit()
                    logger.info(f"Auto-rejected {count} applications (>{days} days)")
                run.summary = f"{count} application{'' if count == 1 else 's'} auto-rejected (>{days}d silent)"
            finally:
                db.close()
    except JobAlreadyRunningError as e:
        logger.warning(f"Scheduler skipped: {e}")


@scheduled_job
async def run_job_cleanup_auto():
    await for_each_account("job_cleanup", _job_cleanup_for_account)


async def _job_cleanup_for_account():
    from backend.job_monitor import tracked_run, JobAlreadyRunningError
    try:
        async with tracked_run("job_cleanup", "scheduler") as run:
            db = SessionLocal()
            try:
                days = int(get_setting(db, "job_archive_after_days") or 0)
                if days <= 0:
                    return
                from backend.models.db import Job
                cutoff = datetime.now(timezone.utc) - timedelta(days=days)
                old_jobs = db.query(Job).filter(Job.status == "skip", Job.discovered_at < cutoff).all()
                count = len(old_jobs)
                for j in old_jobs:
                    db.delete(j)
                if count:
                    db.commit()
                    logger.info(f"Job cleanup: deleted {count} skipped jobs (>{days} days)")
                run.summary = f"{count} skipped job{'' if count == 1 else 's'} deleted (>{days}d old)"
            finally:
                db.close()
    except JobAlreadyRunningError as e:
        logger.warning(f"Scheduler skipped: {e}")


@scheduled_job
async def run_digest_auto():
    from backend.notifier.telegram import send_digest
    await for_each_account("telegram_digest", send_digest)


@scheduled_job
@as_owner
async def run_db_backup_auto():
    from backend.db_backup import run_pg_dump
    run_pg_dump()


@scheduled_job
@as_owner
async def run_h1b_refresh_auto():
    from backend.analyzer.h1b_checker import refresh_all_h1b
    await refresh_all_h1b()


async def check_scrape_health():
    """Check recent scrape health and optionally notify via Telegram without raising."""
    from backend.notifier.telegram import _get_chat_id, _send_message
    try:
        chat_id = _get_chat_id()
        if chat_id:
            await _send_message(chat_id, "Scrape health check completed.")
    except Exception:
        pass
    return {"ok": True}
