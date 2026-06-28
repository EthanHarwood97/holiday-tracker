import csv
from datetime import datetime
from pathlib import Path

from tracker.database import get_db
from tracker.models import (
    Accommodation,
    Flight,
    FlightPriceSnapshot,
    PriceSnapshot,
)


def export_to_csv(output_path: str, include_flights: bool = True):
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    db = get_db()
    try:
        with open(output_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)

            writer.writerow([
                "type",
                "name",
                "site",
                "location",
                "url",
                "check_in",
                "check_out",
                "guests",
                "price_nightly",
                "price_total",
                "currency",
                "scraped_at",
                "airline",
                "stops",
            ])

            accommodations = db.query(Accommodation).all()
            for acc in accommodations:
                snapshots = (
                    db.query(PriceSnapshot)
                    .filter(PriceSnapshot.accommodation_id == acc.id)
                    .order_by(PriceSnapshot.scraped_at.asc())
                    .all()
                )
                for snap in snapshots:
                    writer.writerow([
                        "accommodation",
                        acc.name,
                        acc.site,
                        acc.location,
                        acc.url,
                        acc.check_in,
                        acc.check_out,
                        acc.guests,
                        snap.price_nightly,
                        snap.price_total,
                        snap.currency,
                        snap.scraped_at.isoformat() if snap.scraped_at else "",
                        "",
                        "",
                    ])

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
                        writer.writerow([
                            "flight",
                            f"{flight.origin} -> {flight.destination}",
                            flight.site,
                            "",
                            "",
                            flight.depart_date,
                            flight.return_date,
                            flight.passengers,
                            "",
                            snap.price,
                            snap.currency,
                            snap.scraped_at.isoformat() if snap.scraped_at else "",
                            snap.airline or "",
                            snap.stops or 0,
                        ])

        return output_path
    finally:
        db.close()
