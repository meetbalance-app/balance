"""The map's coordinates come from Balance's own table and nowhere else (#1312).

Until 22 September 2026 a city the table did not hold was sent to Nominatim. What must be true now
is that a known city still draws, and an unknown one is answered without anything leaving the box —
and without the table growing a row nobody put there.
"""
from __future__ import annotations

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.city_coordinates import CityCoordinates
from app.services.geocoding import known_city_coordinates, normalize_city_key


@pytest.mark.asyncio
async def test_a_city_the_table_holds_comes_back_from_the_table(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    city_key = normalize_city_key("Amsterdam")
    assert city_key is not None
    db_session.add(
        CityCoordinates(
            city_key=city_key,
            city_name="Amsterdam",
            latitude=52.3676,
            longitude=4.9041,
            country_code="NL",
            source="seed",
        )
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/transactions/city-coordinates",
        params={"city": "  amsterdam "},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["city"] == "Amsterdam"
    assert payload["latitude"] == pytest.approx(52.3676)
    assert payload["longitude"] == pytest.approx(4.9041)
    assert payload["source"] == "seed"


@pytest.mark.asyncio
async def test_a_city_the_table_does_not_hold_is_not_looked_up_outside(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The test client was built before this line, so it keeps working; anything the request
    # itself would construct to reach the internet now fails the test instead.
    def _refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("a city lookup tried to leave the machine")

    monkeypatch.setattr(httpx, "AsyncClient", _refuse)

    response = await client.get(
        "/api/v1/transactions/city-coordinates",
        params={"city": "Rotterdam", "country_code": "NLD"},
    )

    assert response.status_code == 404
    rows = await db_session.scalar(select(func.count()).select_from(CityCoordinates))
    assert rows == 0


@pytest.mark.asyncio
async def test_the_lookup_answers_none_for_a_name_that_is_no_city(db_session: AsyncSession) -> None:
    assert await known_city_coordinates(db_session, "  ") is None
    assert await known_city_coordinates(db_session, "x") is None


def test_the_key_folds_case_accents_and_a_postcode() -> None:
    assert normalize_city_key("1012 AB  Amsterdam") == "amsterdam"
    assert normalize_city_key("Bélgica") == normalize_city_key("belgica")
