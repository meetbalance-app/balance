"""The assets summary says every reason its totals are null (#2117, item 2).

`unconvertible_currencies` said it was "non-empty exactly when the three totals above are null".
The endpoint also withholds the totals when a stored value cannot be read, and then names no
currency, because no rate is missing: a client trusting the description read an empty list beside
null totals as impossible. The description now says the list names the currencies without a rate,
and that the totals are also null when a stored value cannot be read. It claims no empty list for
that case: an unreadable value beside a currency without a rate still names that currency.
"""
from __future__ import annotations

import math

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import app
from app.models.manual_asset import ManualAsset

pytestmark = pytest.mark.asyncio


async def test_an_unreadable_value_withholds_the_totals_and_names_no_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A house at an infinite value beside a car: no rate is missing, the value is unreadable."""
    db_session.add_all([
        ManualAsset(id="ast_2117_house", name="House", kind="property", current_value=math.inf,
                    currency="EUR", is_active=True),
        ManualAsset(id="ast_2117_car", name="Car", kind="vehicle", current_value=9000.0,
                    currency="EUR", is_active=True),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/assets/summary")).json()

    assert (body["total_assets"], body["total_liabilities"], body["net"]) == (None, None, None)
    assert body["unconvertible_currencies"] == []
    assert (body["asset_count"], body["liability_count"]) == (2, 0)


async def test_an_unreadable_value_beside_a_missing_rate_still_names_that_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The case the description may not call empty: both reasons at once."""
    db_session.add_all([
        ManualAsset(id="ast_2117_house_inf", name="House", kind="property", current_value=math.inf,
                    currency="EUR", is_active=True),
        ManualAsset(id="ast_2117_flat_aed", name="Flat", kind="property", current_value=500000.0,
                    currency="AED", is_active=True),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/assets/summary")).json()

    assert (body["total_assets"], body["total_liabilities"], body["net"]) == (None, None, None)
    assert body["unconvertible_currencies"] == ["AED"]


async def test_the_schema_names_both_reasons_for_null_totals() -> None:
    described = app.openapi()["components"]["schemas"]["ManualAssetSummary"]["properties"][
        "unconvertible_currencies"
    ]["description"]
    assert "exactly when" not in described
    assert "no loaded exchange rate" in described
    assert "cannot be read" in described
    assert "names only the currencies without a rate, so it is empty when none is missing" in described
