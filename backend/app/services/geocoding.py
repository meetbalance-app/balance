"""City coordinates from Balance's own table — nothing is looked up outside.

No city is sent to a geocoding service (#1312): the table is the source, not a cache. It keeps the
rows earlier lookups left in it, and the places list brings the rest when its quarterly build
carries coordinates (#1290). A city the table does not hold is simply not known yet, and the map
says so.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.city_coordinates import CityCoordinates

_MAX_CITY_LEN = 120
_CITY_ALLOWED_RE = re.compile(r"[^A-Za-z0-9À-ÖØ-öø-ÿ .,'-]+")


def normalize_city_name(raw_city: str) -> str | None:
    """Normalize a city string for display and lookup input."""
    city = raw_city.strip()
    if not city:
        return None

    # Strip common NL postal-code prefixes like "1012 AB Amsterdam".
    city = re.sub(r"^\d{4}\s?[A-Za-z]{2}\s+", "", city)

    # Keep only city-safe characters and collapse whitespace.
    city = _CITY_ALLOWED_RE.sub(" ", city)
    city = re.sub(r"\s+", " ", city).strip(" ,.-")
    if len(city) < 2:
        return None

    if len(city) > _MAX_CITY_LEN:
        city = city[:_MAX_CITY_LEN].rstrip()

    return city or None


def normalize_city_key(raw_city: str) -> str | None:
    """Create a canonical key for table lookups (case/diacritics-insensitive)."""
    city = normalize_city_name(raw_city)
    if city is None:
        return None

    folded = unicodedata.normalize("NFKD", city.casefold())
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    key = re.sub(r"[^a-z0-9\s'-]", " ", stripped)
    key = re.sub(r"\s+", " ", key).strip()
    return key or None


async def known_city_coordinates(db: AsyncSession, city: str) -> CityCoordinates | None:
    """The row the table holds for ``city``, or ``None`` when it holds none. Never calls out."""
    city_key = normalize_city_key(city)
    if city_key is None:
        return None
    return await db.get(CityCoordinates, city_key)
