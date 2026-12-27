"""`FORECAST_INCOME_AUTO` is reachable over the API, so its switch can exist.

The key has been in `DB_MANAGED_KEYS` since the forecast learned to detect recurring income
categories by itself, but it appeared in NO schema and NO endpoint: the settings surface could
neither read the state nor write it, and the only way to change the behaviour was to edit
`.env` by hand. The designer's panel 4 puts a switch on it ("Automatisch herkennen", above the
category chips), and a switch that cannot save is worse than no switch — so the plumbing is
asserted here rather than assumed at the call site.

`SALARY_DETECT_WINDOW_DAYS` is the neighbouring key in the same panel and was ALREADY wired end
to end, bounds included. It is covered here too, because the two were reported together as
"in DB_MANAGED_KEYS without a control" and only one of them was actually missing a path — a
distinction worth keeping true.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.services.settings_store import DB_MANAGED_KEYS


def test_both_keys_are_db_managed() -> None:
    # Writing either through the API is only legal because they are on this list.
    assert "FORECAST_INCOME_AUTO" in DB_MANAGED_KEYS
    assert "SALARY_DETECT_WINDOW_DAYS" in DB_MANAGED_KEYS


@pytest.mark.asyncio
async def test_get_config_carries_the_forecast_switch(client: AsyncClient) -> None:
    got = (await client.get("/api/v1/system/config")).json()
    assert "forecast_income_auto" in got
    assert isinstance(got["forecast_income_auto"], bool)
    assert got["forecast_income_auto"] == get_settings().FORECAST_INCOME_AUTO


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [True, False])
async def test_the_forecast_switch_round_trips(client: AsyncClient, value: bool) -> None:
    response = await client.put("/api/v1/system/config", json={"forecast_income_auto": value})
    assert response.status_code == 200, response.text

    got = (await client.get("/api/v1/system/config")).json()
    assert got["forecast_income_auto"] is value


@pytest.mark.asyncio
async def test_omitting_the_switch_leaves_it_alone(client: AsyncClient) -> None:
    """A partial PUT must not reset it — every other field on this payload is optional too."""
    await client.put("/api/v1/system/config", json={"forecast_income_auto": False})
    await client.put("/api/v1/system/config", json={"salary_day": 24})

    got = (await client.get("/api/v1/system/config")).json()
    assert got["forecast_income_auto"] is False
    assert got["salary_day"] == 24


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [0, 5, 15])
async def test_the_search_window_accepts_its_whole_range(client: AsyncClient, value: int) -> None:
    response = await client.put(
        "/api/v1/system/config", json={"salary_detect_window_days": value}
    )
    assert response.status_code == 200, response.text
    assert (await client.get("/api/v1/system/config")).json()["salary_detect_window_days"] == value


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [-1, 16, 420])
async def test_the_search_window_refuses_what_the_backend_cannot_hold(
    client: AsyncClient, value: int
) -> None:
    """420 is the figure the first draft of the panel drew, and the backend would have rejected it."""
    response = await client.put(
        "/api/v1/system/config", json={"salary_detect_window_days": value}
    )
    assert response.status_code == 422, response.text
