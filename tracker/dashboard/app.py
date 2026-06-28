import io
import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pandas as pd
import streamlit as st
import yaml

from tracker.analysis import (
    find_price_drops,
    get_accommodation_stats,
    get_latest_prices,
    get_price_history,
)
from tracker.config import load_config
from tracker.database import get_db, init_db

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

config_path = os.environ.get("TRACKER_CONFIG", "config.yaml")
config = load_config(config_path)
init_db(config.db_path)

st.set_page_config(
    page_title="Holiday Price Tracker",
    page_icon="🏖️",
    layout="wide",
)

if "scrape_logs" not in st.session_state:
    st.session_state.scrape_logs = []
if "scraping" not in st.session_state:
    st.session_state.scraping = False
if "scheduler_running" not in st.session_state:
    st.session_state.scheduler_running = False
if "scheduler_thread" not in st.session_state:
    st.session_state.scheduler_thread = None


def log(msg: str):
    timestamp = datetime.now().strftime("%H:%M:%S")
    st.session_state.scrape_logs.append(f"[{timestamp}] {msg}")


ROOT_DIR = Path(__file__).parent.parent.parent
CONFIG_YAML = ROOT_DIR / "config.yaml"

# --- Sidebar ---
st.sidebar.title("🏖️ Holiday Tracker")
page = st.sidebar.radio(
    "Navigation",
    ["Scrape", "Analysis", "Config", "Export", "Scheduler"],
)
st.sidebar.divider()
st.sidebar.caption(f"DB: {config.db_path}")
if not HAS_PLAYWRIGHT:
    st.sidebar.warning("Cloud mode: Playwright unavailable. Booking & Expedia disabled.")

# --- Scrape Page ---
if page == "Scrape":
    st.title("Run Price Scrapers")

    col1, col2, col3, col4 = st.columns(4)

    class StreamlitLogHandler(logging.Handler):
        def emit(self, record):
            log(self.format(record))

    def run_scrape(site: str | None = None):
        st.session_state.scraping = True
        st.session_state.scrape_logs = []
        log(f"Starting scrape{' all sites' if not site else f' for {site}'}...")

        handler = StreamlitLogHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        old_level = root_logger.level
        root_logger.setLevel(logging.INFO)

        try:
            from tracker.scrapers.airbnb import AirbnbScraper
            from tracker.scrapers.base import ScraperManager

            cfg = load_config(str(CONFIG_YAML))
            init_db(cfg.db_path)
            Path(cfg.scraper.session_dir).mkdir(parents=True, exist_ok=True)

            manager = ScraperManager(cfg)

            if site:
                site_map = {}
                site_map["airbnb"] = AirbnbScraper
                if HAS_PLAYWRIGHT:
                    from tracker.scrapers.booking import BookingScraper
                    from tracker.scrapers.expedia import ExpediaScraper
                    site_map["booking"] = BookingScraper
                    site_map["expedia"] = ExpediaScraper

                from tracker.scrapers.flights import FlightScraper
                site_map["flights"] = FlightScraper

                if site in site_map:
                    manager.add_scraper(site_map[site])
                else:
                    log(f"Site '{site}' not available (requires Playwright)")
            else:
                manager.add_scraper(AirbnbScraper)
                if HAS_PLAYWRIGHT:
                    from tracker.scrapers.booking import BookingScraper
                    from tracker.scrapers.expedia import ExpediaScraper
                    for acc in cfg.accommodations:
                        if acc.enabled:
                            if acc.site == "booking":
                                manager.add_scraper(BookingScraper)
                            elif acc.site == "expedia":
                                manager.add_scraper(ExpediaScraper)
                else:
                    log("Skipping Booking.com & Expedia (need Playwright / local install)")
                if cfg.flights and cfg.flights.enabled:
                    from tracker.scrapers.flights import FlightScraper
                    manager.add_scraper(FlightScraper)

            results = manager.run_all()

            for name, result in results.items():
                log(
                    f"{name}: {result.get('snapshots', 0)} snapshots, "
                    f"{result.get('new_listings', 0)} new, "
                    f"{result.get('errors', 0)} errors"
                )
            log("Scrape complete!")

        except Exception as e:
            log(f"ERROR: {e}")
        finally:
            root_logger.removeHandler(handler)
            root_logger.setLevel(old_level)
            st.session_state.scraping = False

    with col1:
        disabled = st.session_state.scraping
        if st.button("Scrape All", type="primary", disabled=disabled, use_container_width=True):
            threading.Thread(target=run_scrape, daemon=True).start()
    with col2:
        disabled = st.session_state.scraping or not HAS_PLAYWRIGHT
        lbl = "Booking.com" if HAS_PLAYWRIGHT else "Booking.com (offline)"
        if st.button(lbl, disabled=disabled, use_container_width=True):
            threading.Thread(target=run_scrape, args=("booking",), daemon=True).start()
    with col3:
        if st.button("Airbnb", disabled=st.session_state.scraping, use_container_width=True):
            threading.Thread(target=run_scrape, args=("airbnb",), daemon=True).start()
    with col4:
        if st.button("Flights", disabled=st.session_state.scraping, use_container_width=True):
            threading.Thread(target=run_scrape, args=("flights",), daemon=True).start()

    col1b, col2b, col3b, col4b = st.columns(4)
    with col1b:
        disabled = st.session_state.scraping or not HAS_PLAYWRIGHT
        lbl = "Expedia" if HAS_PLAYWRIGHT else "Expedia (offline)"
        if st.button(lbl, disabled=disabled, use_container_width=True):
            threading.Thread(target=run_scrape, args=("expedia",), daemon=True).start()

    if st.session_state.scraping:
        st.info("Scraping in progress...")

    st.subheader("Live Log")
    log_container = st.container(height=400)
    with log_container:
        if st.session_state.scrape_logs:
            for line in st.session_state.scrape_logs:
                st.text(line)
        else:
            st.caption("Logs will appear here when a scrape runs...")

    if st.session_state.scraping:
        time.sleep(1)
        st.rerun()

# --- Analysis Page ---
elif page == "Analysis":
    st.title("Price Analysis")

    latest_prices = get_latest_prices()
    stats = get_accommodation_stats()
    drops = find_price_drops(days=7, threshold_percent=config.analysis.drop_threshold_percent)

    col1, col2, col3 = st.columns(3)
    with col1:
        st.metric("Tracked Properties", len(stats))
    with col2:
        total_snapshots = sum(s["snapshot_count"] for s in stats)
        st.metric("Price Snapshots", total_snapshots)
    with col3:
        st.metric("Recent Price Drops", len(drops))

    st.divider()

    tab1, tab2, tab3 = st.tabs(["Latest Prices", "Price Drops", "Price History"])

    with tab1:
        if latest_prices:
            df_latest = pd.DataFrame(latest_prices)
            if "price_nightly" in df_latest.columns:
                df_latest = df_latest.sort_values("price_nightly")
            st.dataframe(
                df_latest,
                column_config={
                    "name": "Property",
                    "site": "Site",
                    "price_nightly": st.column_config.NumberColumn("Price/Night", format="GBP %.2f"),
                    "price_total": st.column_config.NumberColumn("Total", format="GBP %.2f"),
                    "scraped_at": "Last Scraped",
                },
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.info("No data yet. Run a scrape first!")

    with tab2:
        if drops:
            df_drops = pd.DataFrame(drops)
            st.dataframe(
                df_drops,
                column_config={
                    "name": "Property",
                    "site": "Site",
                    "old_price": st.column_config.NumberColumn("Old Price", format="GBP %.2f"),
                    "new_price": st.column_config.NumberColumn("New Price", format="GBP %.2f"),
                    "drop_pct": st.column_config.NumberColumn("Drop %", format="%.1f%%"),
                    "scraped_at": "Detected At",
                },
                hide_index=True,
                use_container_width=True,
            )
        else:
            st.info(f"No drops exceeding {config.analysis.drop_threshold_percent}% in the last 7 days.")

    with tab3:
        if latest_prices:
            property_options = [f"{p['name']} ({p['site']})" for p in latest_prices]
            selected = st.selectbox("Select property", options=property_options)
            if selected:
                idx = property_options.index(selected)
                acc_id = stats[idx]["id"]
                history = get_price_history(acc_id)
                if history:
                    df_hist = pd.DataFrame(history)
                    df_hist["scraped_at"] = pd.to_datetime(df_hist["scraped_at"])
                    df_hist = df_hist.set_index("scraped_at")
                    st.line_chart(df_hist[["price_total", "price_nightly"]])
        else:
            st.info("No data yet.")

# --- Config Page ---
elif page == "Config":
    st.title("Configuration")

    raw_yaml = CONFIG_YAML.read_text()

    edited = st.text_area(
        "Edit config.yaml",
        value=raw_yaml,
        height=500,
        key="config_editor",
    )

    col1, col2 = st.columns(2)
    with col1:
        if st.button("Save Config", type="primary", use_container_width=True):
            try:
                yaml.safe_load(edited)
                CONFIG_YAML.write_text(edited)
                st.success("Config saved! Reload the page.")
            except yaml.YAMLError as e:
                st.error(f"Invalid YAML: {e}")
    with col2:
        if st.button("Reset to Saved", use_container_width=True):
            st.rerun()

# --- Export Page ---
elif page == "Export":
    st.title("Export Data")

    col1, col2 = st.columns(2)
    with col1:
        include_flights = st.checkbox("Include flight data", value=True)
    with col2:
        export_format = st.selectbox("Format", ["CSV", "JSON"])

    if st.button("Generate Export", type="primary"):
        db = get_db()
        try:
            from tracker.models import (
                Accommodation,
                Flight,
                FlightPriceSnapshot,
                PriceSnapshot,
            )

            rows = []
            accommodations = db.query(Accommodation).all()
            for acc in accommodations:
                snapshots = (
                    db.query(PriceSnapshot)
                    .filter(PriceSnapshot.accommodation_id == acc.id)
                    .order_by(PriceSnapshot.scraped_at.asc())
                    .all()
                )
                for snap in snapshots:
                    rows.append({
                        "type": "accommodation",
                        "name": acc.name,
                        "site": acc.site,
                        "location": acc.location,
                        "url": acc.url,
                        "check_in": acc.check_in,
                        "check_out": acc.check_out,
                        "guests": acc.guests,
                        "price_nightly": snap.price_nightly,
                        "price_total": snap.price_total,
                        "currency": snap.currency,
                        "scraped_at": snap.scraped_at.isoformat() if snap.scraped_at else "",
                    })

            if include_flights:
                flights = db.query(Flight).all()
                for flight in flights:
                    snapshots = (
                        db.query(FlightPriceSnapshot)
                        .filter(FlightPriceSnapshot.flight_id == flight.id)
                        .order_by(FlightPriceSnapshot.scraped_at.asc())
                        .all()
                    )
                    for snap in snapshots:
                        rows.append({
                            "type": "flight",
                            "name": f"{flight.origin} -> {flight.destination}",
                            "site": flight.site,
                            "location": "",
                            "url": "",
                            "check_in": flight.depart_date,
                            "check_out": flight.return_date,
                            "guests": flight.passengers,
                            "price_nightly": None,
                            "price_total": snap.price,
                            "currency": snap.currency,
                            "scraped_at": snap.scraped_at.isoformat() if snap.scraped_at else "",
                            "airline": snap.airline or "",
                            "stops": snap.stops or 0,
                        })

            df = pd.DataFrame(rows)

            if export_format == "CSV":
                output = io.BytesIO()
                df.to_csv(output, index=False)
                st.download_button(
                    label="Download CSV",
                    data=output.getvalue(),
                    file_name=f"holiday_prices_{datetime.now().strftime('%Y%m%d_%H%M')}.csv",
                    mime="text/csv",
                )
            else:
                output = io.BytesIO()
                df.to_json(output, orient="records", indent=2)
                st.download_button(
                    label="Download JSON",
                    data=output.getvalue(),
                    file_name=f"holiday_prices_{datetime.now().strftime('%Y%m%d_%H%M')}.json",
                    mime="application/json",
                )

            st.success(f"{len(rows)} records ready for download")
            st.dataframe(df, hide_index=True, use_container_width=True)
        finally:
            db.close()

# --- Scheduler Page ---
elif page == "Scheduler":
    st.title("Automated Scheduler")

    st.markdown("Runs all scrapers every 12 hours. Leave this page open.")

    def run_scheduler():
        st.session_state.scheduler_running = True
        from tracker.scrapers.airbnb import AirbnbScraper
        from tracker.scrapers.base import ScraperManager

        cfg = load_config(str(CONFIG_YAML))
        init_db(cfg.db_path)

        manager = ScraperManager(cfg)
        manager.add_scraper(AirbnbScraper)
        if HAS_PLAYWRIGHT:
            from tracker.scrapers.booking import BookingScraper
            from tracker.scrapers.expedia import ExpediaScraper
            for acc in cfg.accommodations:
                if acc.enabled:
                    if acc.site == "booking":
                        manager.add_scraper(BookingScraper)
                    elif acc.site == "expedia":
                        manager.add_scraper(ExpediaScraper)
        if cfg.flights and cfg.flights.enabled:
            from tracker.scrapers.flights import FlightScraper
            manager.add_scraper(FlightScraper)

        while st.session_state.scheduler_running:
            log(f"[Scheduler] Running scrapers at {datetime.now().strftime('%H:%M:%S')}")
            try:
                results = manager.run_all()
                for name, result in results.items():
                    log(f"[Scheduler] {name}: {result.get('snapshots', 0)} snapshots, {result.get('errors', 0)} errors")
            except Exception as e:
                log(f"[Scheduler] Error: {e}")
            for _ in range(12 * 60 * 60):
                if not st.session_state.scheduler_running:
                    break
                time.sleep(1)

    col1, col2 = st.columns(2)
    with col1:
        if not st.session_state.scheduler_running:
            if st.button("Start Scheduler", type="primary", use_container_width=True):
                st.session_state.scrape_logs = []
                t = threading.Thread(target=run_scheduler, daemon=True)
                t.start()
                st.session_state.scheduler_thread = t
                st.rerun()
        else:
            if st.button("Stop Scheduler", type="secondary", use_container_width=True):
                st.session_state.scheduler_running = False
                log("[Scheduler] Stopped")
                st.rerun()

    if st.session_state.scheduler_running:
        st.success("Scheduler running — every 12 hours")

    st.subheader("Scheduler Log")
    log_box = st.container(height=300)
    with log_box:
        if st.session_state.scrape_logs:
            for line in st.session_state.scrape_logs[-50:]:
                st.text(line)
        else:
            st.caption("Logs appear here...")

    if st.session_state.scheduler_running:
        time.sleep(1)
        st.rerun()
