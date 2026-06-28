from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from tracker.database import get_db
from tracker.models import Accommodation, Flight, FlightPriceSnapshot, PriceSnapshot


def find_price_drops(days: int = 7, threshold_percent: float = 20.0) -> list[dict]:
    db = get_db()
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)

        latest_subq = (
            db.query(
                PriceSnapshot.accommodation_id,
                func.max(PriceSnapshot.scraped_at).label("max_time"),
            )
            .filter(PriceSnapshot.scraped_at >= cutoff)
            .group_by(PriceSnapshot.accommodation_id)
            .subquery()
        )

        latest = (
            db.query(PriceSnapshot)
            .join(
                latest_subq,
                (PriceSnapshot.accommodation_id == latest_subq.c.accommodation_id)
                & (PriceSnapshot.scraped_at == latest_subq.c.max_time),
            )
            .all()
        )

        drops = []
        for snap in latest:
            previous = (
                db.query(PriceSnapshot)
                .filter(
                    PriceSnapshot.accommodation_id == snap.accommodation_id,
                    PriceSnapshot.scraped_at < snap.scraped_at,
                )
                .order_by(PriceSnapshot.scraped_at.desc())
                .first()
            )

            if not previous:
                continue

            old_price = previous.price_total or previous.price_nightly
            new_price = snap.price_total or snap.price_nightly

            if not old_price or not new_price or old_price <= 0:
                continue

            drop_pct = ((old_price - new_price) / old_price) * 100

            if drop_pct >= threshold_percent:
                acc = db.query(Accommodation).filter(Accommodation.id == snap.accommodation_id).first()
                if acc:
                    drops.append({
                        "name": acc.name,
                        "site": acc.site,
                        "old_price": old_price,
                        "new_price": new_price,
                        "drop_pct": round(drop_pct, 1),
                        "currency": snap.currency,
                        "scraped_at": snap.scraped_at.isoformat(),
                    })

        return sorted(drops, key=lambda d: d["drop_pct"], reverse=True)
    finally:
        db.close()


def get_latest_prices() -> list[dict]:
    db = get_db()
    try:
        subq = (
            db.query(
                PriceSnapshot.accommodation_id,
                func.max(PriceSnapshot.scraped_at).label("max_time"),
            )
            .group_by(PriceSnapshot.accommodation_id)
            .subquery()
        )

        latest = (
            db.query(PriceSnapshot, Accommodation)
            .join(Accommodation, PriceSnapshot.accommodation_id == Accommodation.id)
            .join(
                subq,
                (PriceSnapshot.accommodation_id == subq.c.accommodation_id)
                & (PriceSnapshot.scraped_at == subq.c.max_time),
            )
            .order_by(PriceSnapshot.price_nightly.asc())
            .all()
        )

        return [
            {
                "name": acc.name,
                "site": acc.site,
                "price_nightly": snap.price_nightly,
                "price_total": snap.price_total,
                "currency": snap.currency,
                "scraped_at": snap.scraped_at.isoformat() if snap.scraped_at else "N/A",
            }
            for snap, acc in latest
        ]
    finally:
        db.close()


def get_price_history(accommodation_id: int) -> list[dict]:
    db = get_db()
    try:
        snapshots = (
            db.query(PriceSnapshot)
            .filter(PriceSnapshot.accommodation_id == accommodation_id)
            .order_by(PriceSnapshot.scraped_at.asc())
            .all()
        )
        return [
            {
                "price_total": s.price_total,
                "price_nightly": s.price_nightly,
                "currency": s.currency,
                "scraped_at": s.scraped_at.isoformat() if s.scraped_at else "",
            }
            for s in snapshots
        ]
    finally:
        db.close()


def get_flight_price_history(flight_id: int) -> list[dict]:
    db = get_db()
    try:
        snapshots = (
            db.query(FlightPriceSnapshot)
            .filter(FlightPriceSnapshot.flight_id == flight_id)
            .order_by(FlightPriceSnapshot.scraped_at.asc())
            .all()
        )
        return [
            {
                "price": s.price,
                "currency": s.currency,
                "airline": s.airline,
                "stops": s.stops,
                "scraped_at": s.scraped_at.isoformat() if s.scraped_at else "",
            }
            for s in snapshots
        ]
    finally:
        db.close()


def get_accommodation_stats() -> list[dict]:
    db = get_db()
    try:
        results = (
            db.query(
                Accommodation,
                func.count(PriceSnapshot.id).label("snapshot_count"),
                func.min(PriceSnapshot.price_total).label("min_price"),
                func.max(PriceSnapshot.price_total).label("max_price"),
                func.avg(PriceSnapshot.price_total).label("avg_price"),
            )
            .outerjoin(PriceSnapshot, Accommodation.id == PriceSnapshot.accommodation_id)
            .group_by(Accommodation.id)
            .all()
        )

        return [
            {
                "id": acc.id,
                "name": acc.name,
                "site": acc.site,
                "location": acc.location,
                "snapshot_count": count,
                "min_price": round(min_p, 2) if min_p else None,
                "max_price": round(max_p, 2) if max_p else None,
                "avg_price": round(avg_p, 2) if avg_p else None,
            }
            for acc, count, min_p, max_p, avg_p in results
        ]
    finally:
        db.close()
