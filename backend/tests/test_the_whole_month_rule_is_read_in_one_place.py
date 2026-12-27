"""Five readers of "a month the ledger saw whole" ask `observed_months` for it (#1781).

The rule of #763 and #1538 has one home since #1622 (`observed_months`), and the route of #1744
answers it per scope from there. Five backend places still spelled it themselves, each from its own
earliest booking: the pill's average and the merchant window (`dashboard_trends.get_insights`),
the Insights page (`insights_page.build_month`), the forecast's history and the financial health.
Each case moves the answer `observed_months` gives and checks that the place moves with it, which
a place with its own copy of the rule does not. Every calendar day is derived from `today_local()`.
"""
from __future__ import annotations

import itertools
from collections.abc import Sequence
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import build_month_forecast
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import financial_health, insights_page, observed_months

pytestmark = pytest.mark.asyncio

_ids = itertools.count()


def _first_of(months_back: int) -> date:
    """The 1st of the month ``months_back`` months before the running one."""
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


def _booking(day: date, amount: float, *, category_id: str | None = None,
             name: str | None = None) -> Transaction:
    return Transaction(
        id=f"txn_1781w_{next(_ids)}", account_id="acc_1781w", booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category_id, counterparty_name=name,
        is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(Account(id="acc_1781w", iban="NL00TEST0000017810", name="Current", balance=2000.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()


def _floor_at(monkeypatch: pytest.MonkeyPatch, first_whole: date) -> list[Sequence[Any]]:
    """Make `observed_months.first_whole_month` answer ``first_whole``; returns the filters asked."""
    asked: list[Sequence[Any]] = []

    async def first_whole_month(db: AsyncSession, filters: Sequence[Any]) -> date | None:
        asked.append(filters)
        return first_whole

    monkeypatch.setattr(observed_months, "first_whole_month", first_whole_month)
    return asked


async def test_the_pill_averages_from_the_month_observed_months_names(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Groceries 100, 400 and 400 in the three months before this one and 500 so far: 300 on
    average, 67% above. With the first whole month two months back the average is 400, 25%."""
    await _ledger(db_session, [
        _booking(_first_of(3), -100.0, category_id="cat_groceries"),
        _booking(_first_of(2), -400.0, category_id="cat_groceries"),
        _booking(_first_of(1), -400.0, category_id="cat_groceries"),
        _booking(_first_of(0), -500.0, category_id="cat_groceries"),
    ])

    def pill(body: list[dict]) -> tuple[int, float]:
        (found,) = [i for i in body if i["type"] == "avg_deviation"]
        return found["params"]["pct"], found["params"]["avg"]

    assert pill((await client.get("/api/v1/dashboard/insights")).json()) == (67, pytest.approx(300.0))
    asked = _floor_at(monkeypatch, _first_of(2))
    assert pill((await client.get("/api/v1/dashboard/insights")).json()) == (25, pytest.approx(400.0))
    assert asked


async def test_the_merchant_window_opens_at_the_month_observed_months_names(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A shop at 100, 30 and 30 in the three months before this one and 90 so far: 1.7 times its
    usual, no spike. From two months back its usual is 30, and 90 is three times that."""
    await _ledger(db_session, [
        _booking(_first_of(3), -100.0, name="Bikeshop"),
        _booking(_first_of(2), -30.0, name="Bikeshop"),
        _booking(_first_of(1), -30.0, name="Bikeshop"),
        _booking(_first_of(0), -90.0, name="Bikeshop"),
    ])

    def spikes(body: list[dict]) -> list[float]:
        return [i["params"]["avg"] for i in body if i["type"] == "merchant_spike"]

    assert spikes((await client.get("/api/v1/dashboard/insights")).json()) == []
    _floor_at(monkeypatch, _first_of(2))
    assert spikes((await client.get("/api/v1/dashboard/insights")).json()) == [pytest.approx(30.0)]


async def test_the_insights_page_counts_the_months_observed_months_names(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ledger begun on the 1st four months back has four whole months before this one: a short
    history. With the first whole month two months back there are two, and none to judge by."""
    await _ledger(db_session, [
        _booking(_first_of(k), -100.0, category_id="cat_groceries") for k in range(4, -1, -1)
    ])

    assert (await insights_page.build_month(db_session, None))["history"] == "short"

    def from_two_months_back(earliest: date) -> date:
        return _first_of(2)

    monkeypatch.setattr(observed_months, "first_whole_month_from", from_two_months_back)
    assert (await insights_page.build_month(db_session, None))["history"] == "none"


async def test_the_forecast_history_starts_at_the_month_observed_months_names(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three whole months before this one make a baseline of three; from two months back, two."""
    await _ledger(db_session, [_booking(_first_of(k), -100.0) for k in (3, 2, 1)])

    assert (await build_month_forecast(db_session, today_local())).exact.based_on_months == 3
    asked = _floor_at(monkeypatch, _first_of(2))
    assert (await build_month_forecast(db_session, today_local())).exact.based_on_months == 2
    assert asked


async def test_the_health_income_month_is_whole_when_observed_months_says_so(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Last month's income counts for the fixed-cost ratio when the ledger saw that month whole.
    With the first whole month this one, it did not, and there is no income to divide by."""
    await _ledger(db_session, [_booking(_first_of(2), -50.0),
                               _booking(_first_of(1) + timedelta(days=4), 3000.0)])
    seen: list[Money | None] = []
    compute = financial_health.compute_financial_health

    def spy(**kwargs: Any) -> Any:
        seen.append(kwargs["observed_month_income"])
        return compute(**kwargs)

    monkeypatch.setattr(financial_health, "compute_financial_health", spy)

    assert (await client.get("/api/v1/dashboard/financial-health")).status_code == 200
    assert seen[-1] == Money(Decimal("3000.00"), "EUR")
    _floor_at(monkeypatch, _first_of(0))
    assert (await client.get("/api/v1/dashboard/financial-health")).status_code == 200
    assert seen[-1] is None
