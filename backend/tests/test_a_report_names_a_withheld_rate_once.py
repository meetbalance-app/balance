"""A report names a rate that withholds its figures once, as missing, never also as out of date
(#2117, item 9).

The render lists the held currencies without a rate (`fx_estimate_currencies`, whose figures are
withheld) and those whose rate is out of date (`fx_stale_currencies`, whose figures "stand,
converted at that older rate"). They were asked independently, so a dirham rate typed by hand ten
days ago, which converts no exact figure, was in both: the PDF's footer said "No exchange rate
available: AED" and "Exchange rate out of date: AED", and the second claimed figures that were not
there. The stale list now leaves out what the first names; a stale ECB rate is still named stale.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate

pytestmark = pytest.mark.asyncio

_CONFIG: dict[str, Any] = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 6}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["category"],
                "metrics": ["income", "expense", "net"],
                "filters": {},
            },
            "style": {"title": "Block"},
        }
    ],
}


async def test_a_hand_typed_rate_ten_days_old_is_missing_not_also_stale(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    ten_days_ago = datetime.utcnow() - timedelta(days=10)
    db_session.add_all([
        Account(id="a_aed_2117", iban="AE00AED0000002117", name="Dubai", balance=100.0,
                currency="AED", is_active=True, is_manual=True, is_own_account=True),
        Account(id="a_gbp_2117", iban="GB00GBP0000002117", name="London", balance=100.0,
                currency="GBP", is_active=True, is_manual=True, is_own_account=True),
        # Typed by hand, the inverse of no ECB quote, so it converts no exact figure (#1849).
        ExchangeRate(currency="AED", rate=0.9, quote=None, source="manual",
                     updated_at=ten_days_ago),
        # An ECB quote as the refresh writes it, as old: its figures stand, so it is stale.
        ExchangeRate(currency="GBP", rate=1.0 / 0.85, quote="0.85", source="ecb",
                     updated_at=ten_days_ago),
    ])
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/preview",
        json={"from_date": date(2026, 5, 1).isoformat(), "to_date": date(2026, 5, 31).isoformat(),
              "locale": "en", "runtime_filters": {}, "config_json": _CONFIG},
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["fx_estimate_currencies"] == ["AED"]
    assert body["fx_stale_currencies"] == ["GBP"]
