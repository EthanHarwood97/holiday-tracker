import logging
import time

from apscheduler.schedulers.background import BackgroundScheduler

from tracker.config import Config
from tracker.database import init_db
from tracker.scrapers.airbnb import AirbnbScraper
from tracker.scrapers.base import ScraperManager
from tracker.scrapers.booking import BookingScraper
from tracker.scrapers.expedia import ExpediaScraper
from tracker.scrapers.flights import FlightScraper

logger = logging.getLogger(__name__)


def start_scheduler(config: Config):
    scheduler = BackgroundScheduler()

    manager = ScraperManager(config)

    for acc in config.accommodations:
        if not acc.enabled:
            continue
        if acc.site == "booking":
            manager.add_scraper(BookingScraper)
        elif acc.site == "airbnb":
            manager.add_scraper(AirbnbScraper)
        elif acc.site == "expedia":
            manager.add_scraper(ExpediaScraper)

    if config.flights and config.flights.enabled:
        manager.add_scraper(FlightScraper)

    def run_all():
        logger.info("Scheduler: Running all scrapers...")
        results = manager.run_all()
        total = sum(r.get("snapshots", 0) for r in results.values())
        errors = sum(r.get("errors", 0) for r in results.values())
        logger.info(f"Scheduler: {total} snapshots, {errors} errors")

    scheduler.add_job(
        run_all,
        trigger="interval",
        hours=12,
        id="scrape_all",
        next_run_time=None,
    )

    scheduler.start()
    logger.info("Scheduler started. Running every 12 hours.")

    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        scheduler.shutdown()
        logger.info("Scheduler stopped.")
