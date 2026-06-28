import json
import logging
import random
from urllib.parse import quote

from tracker.config import Config
from tracker.database import get_db
from tracker.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class AirbnbScraper(BaseScraper):
    site_name = "airbnb"

    EXPLORE_URL = "https://www.airbnb.com/api/v2/explore_tabs"

    def scrape(self, location: str = ""):
        if not self.config.search_dates:
            logger.warning("No search dates configured, skipping Airbnb")
            return

        location = location or "Cornwall"
        check_in = self.config.search_dates.check_in
        check_out = self.config.search_dates.check_out
        guests = self.config.guests

        params = {
            "query": f"{location}, UK",
            "checkin": check_in,
            "checkout": check_out,
            "adults": str(guests),
            "items_per_page": "20",
            "key": "d306zoyjsyarp7ifhu67rjxn52tv0t20",
            "locale": "en-GB",
            "currency": "GBP",
            "_format": "for_explore_search_web",
            "version": "1.8.4",
        }

        logger.info(f"[Airbnb] Searching: {location}, {check_in} to {check_out}")

        try:
            response = self._cffi_get(
                self.EXPLORE_URL,
                params=params,
                headers={
                    "X-Airbnb-API-Key": "d306zoyjsyarp7ifhu67rjxn52tv0t20",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                },
            )
            if response.status_code != 200:
                logger.error(f"[Airbnb] HTTP {response.status_code}: {response.text[:200]}")
                return
            data = response.json()
        except Exception as e:
            logger.error(f"[Airbnb] API request failed: {e}")
            return

        listings = self._parse_explore_response(data, location)

        db = get_db()
        try:
            for listing in listings:
                acc = self._get_or_create_accommodation(
                    db, listing["name"], self.site_name, listing["url"], location
                )
                self._log_price(
                    db, acc,
                    listing.get("price_nightly"),
                    listing.get("price_total"),
                    listing.get("currency", "GBP"),
                )
            db.commit()
            logger.info(f"[Airbnb] Logged {self.new_snapshots} snapshots")
        finally:
            db.close()

    def _parse_explore_response(self, data: dict, location: str) -> list[dict]:
        results = []

        try:
            sections = data.get("explore_tabs", [{}])[0].get("sections", [])
        except (IndexError, KeyError, TypeError):
            logger.warning("[Airbnb] Unexpected response structure")
            return results

        for section in sections:
            listings = section.get("listings", [])
            for item in listings:
                listing = item.get("listing", item)
                pricing = item.get("pricing_quote", {})

                name = listing.get("name", "Unknown")
                listing_id = listing.get("id", "")
                url = f"https://www.airbnb.com/rooms/{listing_id}" if listing_id else ""

                nightly_price = None
                total_price = None
                currency = "GBP"

                rate = pricing.get("rate", {})
                if rate:
                    nightly_price = rate.get("amount")
                    currency = rate.get("currency", "GBP")

                price_total_obj = pricing.get("price", {})
                if price_total_obj:
                    total_price = price_total_obj.get("total", {}).get("amount")

                if not nightly_price and not total_price:
                    continue

                results.append({
                    "name": name[:500],
                    "url": url,
                    "price_nightly": round(float(nightly_price), 2) if nightly_price else None,
                    "price_total": round(float(total_price), 2) if total_price else None,
                    "currency": currency,
                })

        logger.info(f"[Airbnb] Parsed {len(results)} listings")
        return results
