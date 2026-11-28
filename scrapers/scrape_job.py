"""
Single entry point for a full scraping run, shared by the admin panel and the scheduler.

Every run is recorded in the `scrape_runs` table. A PostgreSQL advisory lock makes
sure a manual run and a scheduled run never scrape (and write) at the same time.
"""

import logging
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import text

from config.settings import Settings
from scrapers.scraper_manager import ScraperManager
from utils.db_handler import DatabaseHandler

logger = logging.getLogger(__name__)

# Arbitrary key shared by every process that scrapes; must stay constant.
SCRAPE_LOCK_KEY = 727_274_101


@dataclass
class ScrapeResult:
    """Outcome of a scraping run."""

    status: str  # "success", "failed" or "skipped" (another run holds the lock)
    saved_count: int = 0
    error: str | None = None


def run_scrape_job(
    trigger: str,
    experience_levels: str,
    sources: list[str] | None = None,
    db: DatabaseHandler | None = None,
) -> ScrapeResult:
    """
    Scrape the selected sources for the given levels and save the results.

    Args:
        trigger (str): "auto" (scheduler/cron), "manual" (admin panel) or "local"
            (the TheProtocol notebook run from a home machine).
        experience_levels (str): Comma-separated levels, e.g. "junior,mid,senior".
        sources (list[str] | None): Scrapers to run; None takes `Settings.SCRAPE_SOURCES`
            (empty means all sources).
        db (DatabaseHandler | None): Target database; None uses `Settings.DATABASE_URL`.

    Returns:
        ScrapeResult: Status of the run; "skipped" if another run is in progress.
    """
    if sources is None:
        sources = [s.strip() for s in Settings.SCRAPE_SOURCES.split(",") if s.strip()]
    db = db or DatabaseHandler()
    db.create_tables()

    # The lock lives as long as this connection, so keep it open for the whole run.
    # Autocommit keeps it "idle" rather than "idle in transaction" while the scrape runs,
    # so servers/poolers that cut long-open transactions leave it alone.
    with db.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as lock_conn:
        acquired = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": SCRAPE_LOCK_KEY}
        ).scalar()
        if not acquired:
            logger.info("Scrape (%s) skipped: another run is in progress", trigger)
            return ScrapeResult(status="skipped")

        run_id = db.start_scrape_run(trigger, experience_levels)
        logger.info("Scrape run %s started (%s, levels=%s)", run_id, trigger, experience_levels)
        try:
            jobs = ScraperManager().run_all(experience_levels=experience_levels, sources=sources)
            saved = db.save_jobs(jobs) if jobs else 0
            db.finish_scrape_run(run_id, "success", saved_count=saved)
            logger.info("Scrape run %s finished: %s postings saved", run_id, saved)
            # Only prune after a successful run, so a broken scrape never wipes the data.
            if saved and Settings.SCRAPE_RETENTION_DAYS > 0:
                pruned = db.delete_stale_jobs(timedelta(days=Settings.SCRAPE_RETENTION_DAYS))
                logger.info(
                    "Pruned %s postings not seen for %s days",
                    pruned,
                    Settings.SCRAPE_RETENTION_DAYS,
                )
            return ScrapeResult(status="success", saved_count=saved)
        except Exception as e:
            db.finish_scrape_run(run_id, "failed", error=str(e))
            logger.exception("Scrape run %s failed", run_id)
            return ScrapeResult(status="failed", error=str(e))
        finally:
            try:
                lock_conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": SCRAPE_LOCK_KEY})
            except Exception:
                # The lock dies with its connection anyway (e.g. a server-side idle timeout).
                logger.warning("Could not release the scrape lock explicitly", exc_info=True)
