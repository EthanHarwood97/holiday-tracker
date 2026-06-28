from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Accommodation(Base):
    __tablename__ = "accommodations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(500), nullable=False)
    site: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    location: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    check_in: Mapped[str] = mapped_column(String(20), nullable=False)
    check_out: Mapped[str] = mapped_column(String(20), nullable=False)
    guests: Mapped[int] = mapped_column(Integer, default=4)
    property_type: Mapped[str] = mapped_column(String(50), default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    price_snapshots = relationship("PriceSnapshot", back_populates="accommodation", cascade="all, delete-orphan")


class PriceSnapshot(Base):
    __tablename__ = "price_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    accommodation_id: Mapped[int] = mapped_column(ForeignKey("accommodations.id"), nullable=False, index=True)
    price_nightly: Mapped[float] = mapped_column(Float, nullable=True)
    price_total: Mapped[float] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="GBP")
    scraped_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    available: Mapped[bool] = mapped_column(Boolean, default=True)

    accommodation = relationship("Accommodation", back_populates="price_snapshots")


class Flight(Base):
    __tablename__ = "flights"

    id: Mapped[int] = mapped_column(primary_key=True)
    origin: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    destination: Mapped[str] = mapped_column(String(10), nullable=False, index=True)
    depart_date: Mapped[str] = mapped_column(String(20), nullable=False)
    return_date: Mapped[str] = mapped_column(String(20), nullable=False)
    passengers: Mapped[int] = mapped_column(Integer, default=1)
    site: Mapped[str] = mapped_column(String(50), default="unknown")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    price_snapshots = relationship("FlightPriceSnapshot", back_populates="flight", cascade="all, delete-orphan")


class FlightPriceSnapshot(Base):
    __tablename__ = "flight_price_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), nullable=False, index=True)
    price: Mapped[float] = mapped_column(Float, nullable=True)
    currency: Mapped[str] = mapped_column(String(10), default="GBP")
    airline: Mapped[str] = mapped_column(String(100), nullable=True)
    stops: Mapped[int] = mapped_column(Integer, default=0)
    scraped_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    flight = relationship("Flight", back_populates="price_snapshots")
