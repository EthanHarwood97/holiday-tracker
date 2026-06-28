from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml


@dataclass
class Location:
    name: str
    region: str


@dataclass
class SearchDates:
    check_in: str
    check_out: str


@dataclass
class AccommodationSite:
    site: str
    enabled: bool
    search_terms: list[str]


@dataclass
class FlightRoute:
    origin: str
    destination: str
    depart_range_start: str
    depart_range_end: str
    return_range_start: str
    return_range_end: str


@dataclass
class FlightConfig:
    enabled: bool
    routes: list[FlightRoute]


@dataclass
class ScraperConfig:
    request_delay_min: int = 15
    request_delay_max: int = 60
    max_retries: int = 3
    retry_delay: int = 120
    session_dir: str = "data/sessions"


@dataclass
class AnalysisConfig:
    drop_threshold_percent: int = 20
    lookback_hours: int = 24


@dataclass
class DatabaseConfig:
    path: str = "data/tracker.db"


@dataclass
class Config:
    locations: list[Location] = field(default_factory=list)
    search_dates: Optional[SearchDates] = None
    guests: int = 4
    accommodations: list[AccommodationSite] = field(default_factory=list)
    flights: Optional[FlightConfig] = None
    scraper: ScraperConfig = field(default_factory=ScraperConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)

    @property
    def db_path(self) -> str:
        return self.database.path

    @property
    def session_path(self) -> Path:
        return Path(self.scraper.session_dir)


def load_config(path: str = "config.yaml") -> Config:
    with open(path, "r") as f:
        raw = yaml.safe_load(f)

    config = Config()

    if "locations" in raw:
        config.locations = [Location(**loc) for loc in raw["locations"]]

    if "search_dates" in raw:
        config.search_dates = SearchDates(**raw["search_dates"])

    if "guests" in raw:
        config.guests = raw["guests"]

    if "accommodations" in raw:
        config.accommodations = [
            AccommodationSite(**acc) for acc in raw["accommodations"]
        ]

    if "flights" in raw and raw["flights"]:
        routes = [FlightRoute(**r) for r in raw["flights"].get("routes", [])]
        config.flights = FlightConfig(
            enabled=raw["flights"].get("enabled", True),
            routes=routes,
        )

    if "scraper" in raw:
        config.scraper = ScraperConfig(**raw["scraper"])

    if "analysis" in raw:
        config.analysis = AnalysisConfig(**raw["analysis"])

    if "database" in raw:
        config.database = DatabaseConfig(**raw["database"])

    return config
