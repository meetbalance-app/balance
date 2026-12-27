"""A figure two screens both draw is divided by one thing (#1578).

- *Where your money goes* on Insights set each category against the categorised spending from
  January, the trend card against all of it: 300 not yet filed beside 900 of groceries read 100 % on
  Insights and 75 % on the card. Both now divide by every category's total.
- With no point in the period, `/dashboard/networth` answered one live point where the history
  chart and Insights draw none. It now answers none either.

The third, the shops behind "Why?", is in `test_insight_why.py`.
"""
from __future__ import annotations

import itertools
from datetime import date, datetime

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()


def _paid(month: str, amount: float, category_id: str) -> Transaction:
    """One payment on the 1st of ``month``, so the ledger reaches every month from its start."""
    return Transaction(
        id=f"txn_1578_den_{next(_ids)}", account_id="acc_1578_den",
        booking_date=date(int(month[:4]), int(month[5:7]), 1), amount=-amount, currency="EUR",
        category_id=category_id,
    )


@time_machine.travel(NOW, tick=False)
async def test_the_yearly_share_on_insights_is_the_trend_cards(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id="acc_1578_den", iban="NL00DENO0000015781", name="Current",
                           balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    db_session.add_all([
        *(_paid(f"{year}-{month:02d}", 100.0, "cat_groceries")
          for year in (2025, 2026) for month in range(1, 10)),
        _paid("2026-03", 300.0, "cat_uncategorized"),
    ])
    await db_session.commit()

    trend = (
        await client.get("/api/v1/dashboard/multi-category-trend", params={"year": 2026})
    ).json()
    totals = {item["category_id"]: sum(item["months"]) for item in trend}
    card = totals["cat_groceries"] / sum(totals.values()) * 100
    slope = (await client.get("/api/v1/insights/month")).json()["slope"]
    groceries = next(share for share in slope["shares"] if share["category_id"] == "cat_groceries")

    assert card == pytest.approx(75.0)
    assert groceries["current"] == pytest.approx(card), "one denominator: everything spent"
    assert groceries["previous"] == pytest.approx(100.0)


@time_machine.travel(NOW, tick=False)
async def test_networth_draws_no_point_where_the_history_and_insights_draw_none(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An account linked this morning: no snapshot yet, and no day before today is known."""
    db_session.add(Account(id="acc_1578_nw", iban="NL00DENO0000015782", name="Current",
                           balance=1500.0, currency="EUR", is_active=True, is_manual=False,
                           created_at=datetime(2026, 9, 15, 8, 0)))
    await db_session.commit()
    window = {"from_date": "2026-09-01", "to_date": "2026-09-15"}

    history = (await client.get("/api/v1/dashboard/net-worth-history", params=window)).json()
    insights = (await client.get("/api/v1/insights/month")).json()["net_worth"]
    networth = (await client.get("/api/v1/dashboard/networth", params=window)).json()

    assert history == [] and insights == []
    assert networth == [], "one live point drew a series where the history and Insights draw none"
