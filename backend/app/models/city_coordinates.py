from __future__ import annotations

from sqlalchemy import Float, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class CityCoordinates(Base, TimestampMixin):
    """Where a city is, keyed by its normalized name — the map's only source (#1312)."""

    __tablename__ = "city_coordinates"

    city_key: Mapped[str] = mapped_column(
        String(120),
        primary_key=True,
        doc="Normalized lookup key for city search (lowercase, folded).",
    )
    city_name: Mapped[str] = mapped_column(
        String(120),
        nullable=False,
        doc="Display city name.",
    )
    latitude: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Latitude in decimal degrees.",
    )
    longitude: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Longitude in decimal degrees.",
    )
    country_code: Mapped[str | None] = mapped_column(
        String(2),
        nullable=True,
        doc="Optional ISO 3166-1 alpha-2 country code.",
    )
    source: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        doc="Where the row came from: 'nominatim' for the lookups made before #1312.",
    )

    __table_args__ = (
        Index("ix_city_coordinates_city_name", "city_name"),
        Index("ix_city_coordinates_updated_at", "updated_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<CityCoordinates city_key={self.city_key!r} "
            f"lat={self.latitude!r} lon={self.longitude!r}>"
        )
