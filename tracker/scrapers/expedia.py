import logging
import random
import re
import time
from urllib.parse import quote

from tracker.config import Config
from tracker.database import get_db
from tracker.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class ExpediaScraper(BaseScraper):
    site_name = "expedia"

    def scrape(self, location: str = ""):
        if not self.config.search_dates:
            logger.warning("No search dates configured, skipping Expedia")
            return

        location = location or "Cornwall"
        check_in = self.config.search_dates.check_in
        check_out = self.config.search_dates.check_out
        guests = self.config.guests

        search_url = (
            f"https://www.expedia.co.uk/Hotel-Search"
            f"?destination={quote(location + ', United Kingdom')}"
            f"&startDate={check_in}&endDate={check_out}"
            f"&adults={guests}"
            f"&regionId=0"
        )

        logger.info(f"[Expedia] Searching: {search_url}")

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
            logger.info(f"[Expedia] Logged {self.new_snapshots} snapshots")
        finally:
            db.close()

    def _scrape_with_playwright(self, url: str) -> str:
        self.rate_limiter.wait()
        context = self._new_context()
        page = context.new_page()
        html = ""
        with page:
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=90000)
                page.wait_for_timeout(8000 + int(random.random() * 7000))
                for _ in range(3):
                    page.evaluate("window.scrollBy(0, 800)")
                    page.wait_for_timeout(1500 + int(random.random() * 1000))
                html = page.content()
            except Exception as e:
                logger.error(f"[Expedia] Playwright error: {e}")
        context.close()
        return html

    def _parse_results(self, html: str) -> list[dict]:
        results = []

        hotel_cards = re.findall(
            r'data-stid="property-listing"[^>]*>(.*?)(?=data-stid="property-listing"|</ul>|$)',
            html, re.DOTALL,
        )

        if not hotel_cards:
            hotel_cards = re.findall(
                r'<div[^>]*class="[^"]*uitk-card[^"]*"[^>]*>(.*?)(?=<div[^>]*class="[^"]*uitk-card[^"]*")',
                html, re.DOTALL,
            )

        if not hotel_cards:
            hotel_cards = [html]

        for card_html in hotel_cards[:20]:
            name_match = re.search(r'<h3[^>]*>([^<]+)</h3>', card_html)
            if not name_match:
                name_match = re.search(r'data-stid="content-hotel-title"[^>]*>([^<]+)', card_html)

            price_match = re.search(r'data-test-id="price-summary"[^>]*>.*?([\d,\.]+)', card_html)
            if not price_match:
                price_match = re.search(r'(?:total|price)[^>]*>[\s]*.?(\d+[\d,\.]*).?[\s]*<', card_html, re.IGNORECASE)

            url_match = re.search(r'href="(/[^"]*Hotel-Information[^"]*)"', card_html)

            if not name_match:
                continue

            name = name_match.group(1).strip()
            price_total = None
            if price_match:
                try:
                    price_total = float(price_match.group(1).replace(",", ""))
                except ValueError:
                    pass

            url = ""
            if url_match:
                url = "https://www.expedia.co.uk" + url_match.group(1)

            results.append({
                "name": name[:500],
                "url": url,
                "price_nightly": None,
                "price_total": price_total,
                "currency": "GBP",
            })

        logger.info(f"[Expedia] Parsed {len(results)} listings")
        return results
