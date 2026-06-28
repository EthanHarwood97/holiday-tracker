import json
import logging
import random
import re
from urllib.parse import quote

from tracker.config import Config
from tracker.database import get_db
from tracker.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class BookingScraper(BaseScraper):
    site_name = "booking"

    def scrape(self, location: str = ""):
        if not self.config.search_dates:
            logger.warning("No search dates configured, skipping Booking.com")
            return

        location = location or "Cornwall"
        check_in = self.config.search_dates.check_in
        check_out = self.config.search_dates.check_out
        guests = self.config.guests

        search_url = (
            f"https://www.booking.com/searchresults.html"
            f"?ss={quote(location)}&checkin={check_in}&checkout={check_out}"
            f"&group_adults={guests}&no_rooms=1"
            f"&selected_currency=GBP&lang=en-gb"
        )

        logger.info(f"[Booking] Searching: {search_url}")

        try:
            response = self._cffi_get(search_url)
            if response.status_code != 200:
                logger.error(f"[Booking] HTTP {response.status_code}")
                return
            html = response.text
        except Exception as e:
            logger.error(f"[Booking] Request failed: {e}, falling back to Playwright")
            html = self._scrape_with_playwright(search_url)

        if not html:
            return

        listings = self._parse_results(html)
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
            logger.info(f"[Booking] Logged {self.new_snapshots} snapshots")
        finally:
            db.close()

    def _scrape_with_playwright(self, url: str) -> str:
        self.rate_limiter.wait()
        context = self._new_context()
        page = context.new_page()
        with page:
            page.goto(url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(5000 + int(random.random() * 5000))
            html = page.content()
        context.close()
        return html

    def _parse_results(self, html: str) -> list[dict]:
        results = []

        property_cards = re.findall(
            r'data-testid="property-card"[^>]*>(.*?)(?=data-testid="property-card"|$)',
            html, re.DOTALL,
        )

        if not property_cards:
            property_cards = [html]

        for i, card_html in enumerate(property_cards[:20]):
            name_match = re.search(r'data-testid="title"[^>]*>([^<]+)', card_html)
            if not name_match:
                name_match = re.search(r'class="[^"]*property-name[^"]*"[^>]*>([^<]+)', card_html)

            price_match = re.search(r'data-testid="price-and-discounted-price"[^>]*>.*?([\d,\.]+)', card_html)
            if not price_match:
                price_match = re.search(r'class="[^"]*price[^"]*"[^>]*>.*?([\d,\.]+)', card_html)

            url_match = re.search(r'href="(/hotel/[^"]+)"', card_html)

            if not name_match or not price_match:
                continue

            name = name_match.group(1).strip()
            price_str = price_match.group(1).replace(",", "")
            try:
                price_total = float(price_str)
            except ValueError:
                continue

            url = ""
            if url_match:
                url = "https://www.booking.com" + url_match.group(1)

            check_in_date = self.config.search_dates.check_in
            check_out_date = self.config.search_dates.check_out
            nights = 1
            try:
                from datetime import date
                d1 = date.fromisoformat(check_in_date)
                d2 = date.fromisoformat(check_out_date)
                nights = (d2 - d1).days
            except Exception:
                pass
            price_nightly = price_total / max(nights, 1) if price_total else None

            results.append({
                "name": name[:500],
                "url": url,
                "price_nightly": round(price_nightly, 2) if price_nightly else None,
                "price_total": price_total,
                "currency": "GBP",
            })

        logger.info(f"[Booking] Parsed {len(results)} listings")
        return results
