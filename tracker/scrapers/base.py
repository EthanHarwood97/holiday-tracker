import hashlib
import json
import logging
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from curl_cffi import requests as cffi_requests
from playwright.sync_api import sync_playwright
from sqlalchemy.orm import Session

from tracker.config import Config
from tracker.database import get_db, init_db
from tracker.models import (
    Accommodation,
    Flight,
    FlightPriceSnapshot,
    PriceSnapshot,
)

logger = logging.getLogger(__name__)


class RateLimiter:
    def __init__(self, min_delay: int = 15, max_delay: int = 60):
        self.min_delay = min_delay
        self.max_delay = max_delay
        self._last_request: float = 0

    def wait(self):
        elapsed = time.time() - self._last_request
        if elapsed < self.min_delay:
            time.sleep(self.min_delay - elapsed)
        jitter = random.uniform(0, self.max_delay - self.min_delay)
        time.sleep(jitter)
        self._last_request = time.time()

    def backoff(self, attempt: int, base: int = 120):
        delay = base * (2 ** attempt)
        logger.warning(f"Backing off for {delay}s (attempt {attempt})")
        time.sleep(delay)


class SessionStore:
    def __init__(self, session_dir: str):
        self.session_dir = Path(session_dir)
        self.session_dir.mkdir(parents=True, exist_ok=True)

    def _key(self, site: str) -> Path:
        return self.session_dir / f"{site}_session.json"

    def save(self, site: str, data: dict):
        path = self._key(site)
        data["_saved_at"] = datetime.now(timezone.utc).isoformat()
        path.write_text(json.dumps(data, indent=2))

    def load(self, site: str) -> dict | None:
        path = self._key(site)
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            saved = data.get("_saved_at", "")
            if saved:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(saved)
                if age.total_seconds() > 86400:
                    logger.info(f"Session for {site} is >24h old, discarding")
                    return None
            return data
        except (json.JSONDecodeError, OSError):
            return None


class BaseScraper:
    site_name: str = "base"

    def __init__(self, config: Config):
        self.config = config
        self.rate_limiter = RateLimiter(
            min_delay=config.scraper.request_delay_min,
            max_delay=config.scraper.request_delay_max,
        )
        self.session_store = SessionStore(config.scraper.session_dir)
        self.results: list[dict] = []
        self.errors: int = 0
        self.new_snapshots: int = 0
        self.new_listings: int = 0
        self._playwright = None
        self._browser = None

    def _get_browser(self):
        if self._browser is None:
            self._playwright = sync_playwright().start()
            session_data = self.session_store.load(self.site_name) or {}
            browser_context = session_data.get("browser", {})
            self._browser = self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--disable-blink-features=AutomationControlled",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ],
            )
        return self._browser

    def _new_context(self):
        browser = self._get_browser()
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/126.0.0.0 Safari/537.36"
            ),
            locale="en-GB",
            timezone_id="Europe/London",
        )
        try:
            context.add_init_script(
                """
                Object.defineProperty(navigator, 'webdriver', {get: () => false});
                window.chrome = {runtime: {}};
                const originalQuery = window.navigator.permissions.query;
                window.navigator.permissions.query = (parameters) => (
                    parameters.name === 'notifications' ?
                    Promise.resolve({state: Notification.permission}) :
                    originalQuery(parameters)
                );
                Object.defineProperty(navigator, 'plugins', {
                    get: () => [1, 2, 3, 4, 5]
                });
                Object.defineProperty(navigator, 'languages', {
                    get: () => ['en-GB', 'en']
                });
                """
            )
        except Exception:
            pass
        return context

    def _cffi_session(self):
        session = cffi_requests.Session()
        session.timeout = 30
        session.headers.update({
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-GB,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "Cache-Control": "no-cache",
        })
        return session

    def _cffi_get(self, url: str, **kwargs) -> cffi_requests.Response:
        session = self._cffi_session()
        self.rate_limiter.wait()
        return session.get(url, **kwargs)

    def _should_log_snapshot(self, db: Session, accommodation_id: int, price_total: float | None) -> bool:
        latest = (
            db.query(PriceSnapshot)
            .filter(PriceSnapshot.accommodation_id == accommodation_id)
            .order_by(PriceSnapshot.scraped_at.desc())
            .first()
        )
        if latest is None:
            return True
        if latest.price_total == price_total or latest.price_nightly == price_total:
            hours_ago = (datetime.now(timezone.utc) - latest.scraped_at).total_seconds() / 3600
            return hours_ago > 24
        return True

    def _should_log_flight_snapshot(self, db: Session, flight_id: int, price: float | None) -> bool:
        latest = (
            db.query(FlightPriceSnapshot)
            .filter(FlightPriceSnapshot.flight_id == flight_id)
            .order_by(FlightPriceSnapshot.scraped_at.desc())
            .first()
        )
        if latest is None:
            return True
        if latest.price == price:
            hours_ago = (datetime.now(timezone.utc) - latest.scraped_at).total_seconds() / 3600
            return hours_ago > 24
        return True

    def _get_or_create_accommodation(self, db: Session, name: str, site: str, url: str, location: str) -> Accommodation:
        existing = (
            db.query(Accommodation)
            .filter(Accommodation.url == url)
            .first()
        )
        if existing:
            return existing
        acc = Accommodation(
            name=name,
            site=site,
            url=url,
            location=location,
            check_in=self.config.search_dates.check_in if self.config.search_dates else "unknown",
            check_out=self.config.search_dates.check_out if self.config.search_dates else "unknown",
            guests=self.config.guests,
        )
        db.add(acc)
        db.flush()
        self.new_listings += 1
        return acc

    def _get_or_create_flight(self, db: Session, origin: str, destination: str, depart_date: str, return_date: str) -> Flight:
        existing = (
            db.query(Flight)
            .filter(
                Flight.origin == origin,
                Flight.destination == destination,
                Flight.depart_date == depart_date,
                Flight.return_date == return_date,
            )
            .first()
        )
        if existing:
            return existing
        flight = Flight(
            origin=origin,
            destination=destination,
            depart_date=depart_date,
            return_date=return_date,
            passengers=self.config.guests,
            site=self.site_name,
        )
        db.add(flight)
        db.flush()
        self.new_listings += 1
        return flight

    def _log_price(self, db: Session, accommodation: Accommodation, price_nightly: float | None, price_total: float | None, currency: str = "GBP"):
        if not self._should_log_snapshot(db, accommodation.id, price_total or price_nightly):
            return
        snapshot = PriceSnapshot(
            accommodation_id=accommodation.id,
            price_nightly=price_nightly,
            price_total=price_total,
            currency=currency,
            available=True,
        )
        db.add(snapshot)
        self.new_snapshots += 1

    def _log_flight_price(self, db: Session, flight: Flight, price: float, currency: str = "GBP", airline: str = "", stops: int = 0):
        if not self._should_log_flight_snapshot(db, flight.id, price):
            return
        snapshot = FlightPriceSnapshot(
            flight_id=flight.id,
            price=price,
            currency=currency,
            airline=airline,
            stops=stops,
        )
        db.add(snapshot)
        self.new_snapshots += 1

    def scrape(self, location: str = ""):
        raise NotImplementedError

    def close(self):
        if self._browser:
            self._browser.close()
        if self._playwright:
            self._playwright.stop()

    def run(self, location: str = ""):
        try:
            self.scrape(location or self.config.locations[0].name if self.config.locations else "")
        except Exception as e:
            logger.error(f"[{self.site_name}] Scrape failed: {e}")
            self.errors += 1
        finally:
            self.close()


class ScraperManager:
    def __init__(self, config: Config):
        self.config = config
        self.scrapers: dict[str, type[BaseScraper]] = {}

    def add_scraper(self, scraper_cls: type[BaseScraper]):
        self.scrapers[scraper_cls.site_name] = scraper_cls

    def run_all(self, location_filter: str | None = None):
        results = {}
        db = get_db()
        try:
            for name, scraper_cls in self.scrapers.items():
                logger.info(f"Running scraper: {name}")
                scraper = scraper_cls(self.config)
                try:
                    scraper.scrape(location_filter or (self.config.locations[0].name if self.config.locations else ""))
                    db.commit()
                    results[name] = {
                        "snapshots": scraper.new_snapshots,
                        "new_listings": scraper.new_listings,
                        "errors": scraper.errors,
                    }
                except Exception as e:
                    db.rollback()
                    logger.error(f"[{name}] Scraper failed: {e}")
                    results[name] = {
                        "snapshots": 0,
                        "new_listings": 0,
                        "errors": 1,
                    }
                finally:
                    scraper.close()
        finally:
            db.close()
        return results
