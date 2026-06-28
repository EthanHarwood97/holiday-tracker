import os
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from tracker.analysis import find_price_drops, get_latest_prices
from tracker.config import load_config
from tracker.database import init_db
from tracker.export import export_to_csv

cli = typer.Typer(help="Holiday & Flight Price Tracker")
console = Console()


@cli.command()
def init(config_path: str = typer.Option("config.yaml", help="Path to config file")):
    """Initialize the database."""
    config = load_config(config_path)
    init_db(config.db_path)
    console.print(f"[green]Database initialized at {config.db_path}[/green]")


@cli.command()
def scrape(
    site: Optional[str] = typer.Option(None, help="Site to scrape: booking, airbnb, expedia, flights"),
    location: Optional[str] = typer.Option(None, help="Location to search (e.g., Cornwall)"),
    config_path: str = typer.Option("config.yaml", help="Path to config file"),
):
    """Run scrapers to collect price data."""
    from tracker.scrapers.airbnb import AirbnbScraper
    from tracker.scrapers.base import ScraperManager
    from tracker.scrapers.booking import BookingScraper
    from tracker.scrapers.expedia import ExpediaScraper
    from tracker.scrapers.flights import FlightScraper

    config = load_config(config_path)
    init_db(config.db_path)

    Path(config.scraper.session_dir).mkdir(parents=True, exist_ok=True)

    manager = ScraperManager(config)

    scrapers = []
    if site:
        site_map = {
            "booking": BookingScraper,
            "airbnb": AirbnbScraper,
            "expedia": ExpediaScraper,
            "flights": FlightScraper,
        }
        if site not in site_map:
            console.print(f"[red]Unknown site: {site}. Choose from: {', '.join(site_map.keys())}[/red]")
            raise typer.Exit(1)
        scrapers = [site_map[site]]
    else:
        for acc in config.accommodations:
            if acc.enabled:
                if acc.site == "booking":
                    scrapers.append(BookingScraper)
                elif acc.site == "airbnb":
                    scrapers.append(AirbnbScraper)
                elif acc.site == "expedia":
                    scrapers.append(ExpediaScraper)
        if config.flights and config.flights.enabled:
            scrapers.append(FlightScraper)

    for scraper_cls in scrapers:
        manager.add_scraper(scraper_cls)

    results = manager.run_all(location_filter=location)

    table = Table(title="Scrape Results")
    table.add_column("Scraper", style="cyan")
    table.add_column("Snapshots", style="green")
    table.add_column("New", style="yellow")
    table.add_column("Errors", style="red")

    for name, result in results.items():
        table.add_row(
            name,
            str(result.get("snapshots", 0)),
            str(result.get("new_listings", 0)),
            str(result.get("errors", 0)),
        )

    console.print(table)


@cli.command()
def analyze(
    days: int = typer.Option(7, help="Number of days to look back"),
    threshold: float = typer.Option(20.0, help="Price drop threshold percentage"),
    config_path: str = typer.Option("config.yaml", help="Path to config file"),
):
    """Analyze price drops and trends."""
    config = load_config(config_path)
    init_db(config.db_path)

    drops = find_price_drops(days=days, threshold_percent=threshold)

    if not drops:
        console.print("[yellow]No significant price drops found.[/yellow]")
    else:
        table = Table(title=f"Price Drops (>{threshold}% in {days} days)")
        table.add_column("Property", style="cyan")
        table.add_column("Site", style="blue")
        table.add_column("Old Price", style="red")
        table.add_column("New Price", style="green")
        table.add_column("Drop %", style="yellow")

        for drop in drops:
            table.add_row(
                drop["name"],
                drop["site"],
                f"{drop['currency']}{drop['old_price']:.2f}",
                f"{drop['currency']}{drop['new_price']:.2f}",
                f"{drop['drop_pct']:.1f}%",
            )
        console.print(table)


@cli.command()
def export(
    output: str = typer.Option("prices.csv", help="Output CSV file path"),
    include_flights: bool = typer.Option(True, help="Include flight data"),
    config_path: str = typer.Option("config.yaml", help="Path to config file"),
):
    """Export price data to CSV."""
    config = load_config(config_path)
    init_db(config.db_path)

    export_to_csv(output, include_flights=include_flights)
    console.print(f"[green]Exported to {output}[/green]")


@cli.command()
def dashboard(config_path: str = typer.Option("config.yaml", help="Path to config file")):
    """Launch the Streamlit analysis dashboard."""
    config = load_config(config_path)
    init_db(config.db_path)

    dashboard_path = Path(__file__).parent / "dashboard" / "app.py"
    os.environ["TRACKER_CONFIG"] = config_path

    import streamlit.web.cli as stcli
    sys.argv = ["streamlit", "run", str(dashboard_path)]
    stcli.main()


@cli.command()
def status(config_path: str = typer.Option("config.yaml", help="Path to config file")):
    """Show current tracking status."""
    config = load_config(config_path)
    init_db(config.db_path)

    latest = get_latest_prices()

    table = Table(title="Latest Tracked Prices")
    table.add_column("Property", style="cyan")
    table.add_column("Site", style="blue")
    table.add_column("Price/Night", style="green")
    table.add_column("Total", style="green")
    table.add_column("Last Scraped", style="dim")

    for item in latest:
        table.add_row(
            item["name"],
            item["site"],
            f"{item['currency']}{item['price_nightly']:.2f}" if item["price_nightly"] else "N/A",
            f"{item['currency']}{item['price_total']:.2f}" if item["price_total"] else "N/A",
            item["scraped_at"],
        )

    console.print(table)


@cli.command()
def schedule(config_path: str = typer.Option("config.yaml", help="Path to config file")):
    """Start the scheduler for periodic scraping."""
    from tracker.scheduler import start_scheduler

    config = load_config(config_path)
    init_db(config.db_path)

    console.print("[green]Starting scheduler... Press Ctrl+C to stop.[/green]")
    start_scheduler(config)


def main():
    cli()
