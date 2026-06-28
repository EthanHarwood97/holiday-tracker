import logging
import os
import random
import re
import time
from datetime import date, timedelta
from typing import Optional

from tracker.config import Config
from tracker.database import get_db
from tracker.scrapers.base import BaseScraper

logger = logging.getLogger(__name__)


class FlightScraper(BaseScraper):
    site_name = "flights"

    AMADEUS_API_KEY = os.getenv("AMADEUS_API_KEY", "")
    AMADEUS_API_SECRET = os.getenv("AMADEUS_API_SECRET", "")
    AMADEUS_AUTH_URL = "https://test.api.amadeus.com/v1/security/oauth2/token"
    AMADEUS_FLIGHT_OFFERS = "https://test.api.amadeus.com/v2/shopping/flight-offers"

    def scrape(self, location: str = ""):
        if not self.config.flights or not self.config.flights.routes:
            logger.warning("No flight routes configured, skipping")
            return

        for route in self.config.flights.routes:
            if self.AMADEUS_API_KEY and self.AMADEUS_API_SECRET:
                self._scrape_amadeus(route)
            else:
                logger.info("[Flights] No Amadeus API key configured, using Google Flights")
                self._scrape_google_flights(route)

    def _get_amadeus_token(self) -> Optional[str]:
        try:
            response = self._cffi_get(
                self.AMADEUS_AUTH_URL,
                params={
                    "grant_type": "client_credentials",
                    "client_id": self.AMADEUS_API_KEY,
                    "client_secret": self.AMADEUS_API_SECRET,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if response.status_code == 200:
                return response.json().get("access_token")
            logger.error(f"[Flights] Amadeus auth failed: {response.status_code}")
        except Exception as e:
            logger.error(f"[Flights] Amadeus auth error: {e}")
        return None

    def _scrape_amadeus(self, route):
        token = self._get_amadeus_token()
        if not token:
            logger.warning("[Flights] No Amadeus token, falling back to Google Flights")
            self._scrape_google_flights(route)
            return

        depart_dates = self._date_range(route.depart_range_start, route.depart_range_end)
        return_dates = self._date_range(route.return_range_start, route.return_range_end)

        db = get_db()
        try:
            for d_date in depart_dates[:7]:
                for r_date in return_dates[:3]:
                    if r_date <= d_date:
                        continue

                    self.rate_limiter.wait()
                    params = {
                        "originLocationCode": route.origin,
                        "destinationLocationCode": route.destination,
                        "departureDate": d_date.isoformat(),
                        "returnDate": r_date.isoformat(),
                        "adults": self.config.guests,
                        "currencyCode": "GBP",
                        "max": 5,
                    }

                    try:
                        response = self._cffi_get(
                            self.AMADEUS_FLIGHT_OFFERS,
                            params=params,
                            headers={"Authorization": f"Bearer {token}"},
                        )
                        if response.status_code != 200:
                            logger.warning(f"[Flights] Amadeus search failed: {response.status_code}")
                            continue

                        data = response.json()
                        for offer in data.get("data", [])[:5]:
                            price = float(offer.get("price", {}).get("grandTotal", 0))
                            currency = offer.get("price", {}).get("currency", "GBP")
                            airline = ""
                            stops = 0
                            itineraries = offer.get("itineraries", [])
                            if itineraries:
                                segments = itineraries[0].get("segments", [])
                                if segments:
                                    airline = segments[0].get("carrierCode", "")
                                stops = len(segments) - 1 if len(segments) > 1 else 0

                            flight = self._get_or_create_flight(
                                db, route.origin, route.destination,
                                d_date.isoformat(), r_date.isoformat(),
                            )
                            self._log_flight_price(db, flight, price, currency, airline, stops)

                    except Exception as e:
                        logger.error(f"[Flights] Amadeus request failed: {e}")
                        continue

            db.commit()
            logger.info(f"[Flights] Logged {self.new_snapshots} flight snapshots via Amadeus")
        finally:
            db.close()

    def _scrape_google_flights(self, route):
        depart_dates = self._date_range(route.depart_range_start, route.depart_range_end)

        db = get_db()
        try:
            for d_date in depart_dates[:5]:
                r_date = d_date + timedelta(days=7)

                url = (
                    f"https://www.google.com/travel/flights"
                    f"?q=Flights+to+{route.destination}+from+{route.origin}"
                    f"+on+{d_date.isoformat()}+return+{r_date.isoformat()}"
                    f"+adults+{self.config.guests}"
                )

                self.rate_limiter.wait()
                context = self._new_context()
                page = context.new_page()
                with page:
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=60000)
                        page.wait_for_timeout(8000 + int(random.random() * 5000))
                        html = page.content()

                        prices = re.findall(r'[£$€](\d+[\d,\.]*)', html)
                        for price_str in prices[:3]:
                            try:
                                price = float(price_str.replace(",", ""))
                                if 20 < price < 5000:
                                    flight = self._get_or_create_flight(
                                        db, route.origin, route.destination,
                                        d_date.isoformat(), r_date.isoformat(),
                                    )
                                    self._log_flight_price(db, flight, price, "GBP")
                            except ValueError:
                                continue
                    except Exception as e:
                        logger.error(f"[Flights] Google Flights error: {e}")
                context.close()

            db.commit()
            logger.info(f"[Flights] Logged {self.new_snapshots} flight snapshots via Google Flights")
        finally:
            db.close()

    def _date_range(self, start_str: str, end_str: str) -> list[date]:
        start = date.fromisoformat(start_str)
        end = date.fromisoformat(end_str)
        dates = []
        current = start
        while current <= end:
            dates.append(current)
            current += timedelta(days=1)
        return dates
