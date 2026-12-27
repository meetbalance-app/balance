"""A refund is not spend in the category trend, and a left-out booking raises no pill (#1336).

Measured before the change, on one ledger: the category trend said 180 for a month where the
multi-category trend beside it said 150 — the trend summed a refund's magnitude as spend. And the
insight pills' category windows carried neither left-out rule, so one booking the reader had left
out of the totals raised "200 % above average".

And the ACCOUNTS (the owner's ruling of 24 September: the same as the KPI, everywhere): the
category trends, the day heatmap and every pill now count linked accounts only and leave a transfer
to an own IBAN out, as the Expenses KPI does. The heatmap said 140 on a day the KPI said 100.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def _base(db: AsyncSession) -> None:
    db.add_all([
        Account(id="acc_kpi", iban="NL00KPIS0000013361", name="Current", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="checking"),
        Category(id="cat_kpi_1336", name="Shops 1336"),
    ])
    await db.flush()


def _row(tid: str, day: date, amount: float, *, left_out: bool = False) -> Transaction:
    return Transaction(id=f"t1336_{tid}", account_id="acc_kpi", booking_date=day, amount=amount, currency="EUR",
                       category_id="cat_kpi_1336", excluded_from_reports=left_out)


async def test_a_refund_is_not_spend_in_either_trend(client: AsyncClient, db_session: AsyncSession) -> None:
    await _base(db_session)
    today = today_local()
    day = date(today.year, today.month, 1)
    db_session.add_all([_row("out", day, -100.0), _row("refund", day, 20.0)])
    await db_session.commit()
    trend = (await client.get("/api/v1/dashboard/category-trend", params={"category_id": "cat_kpi_1336", "year": day.year})).json()
    single = next(m for m in trend if m["month"] == day.month)["total"]
    multi = next(
        r for r in (await client.get("/api/v1/dashboard/multi-category-trend", params={"year": day.year})).json()
        if r["category_id"] == "cat_kpi_1336"
    )["months"][day.month - 1]
    assert single == pytest.approx(100.0)
    assert multi == pytest.approx(single)


async def test_a_left_out_booking_raises_no_pill(client: AsyncClient, db_session: AsyncSession) -> None:
    await _base(db_session)
    today = today_local()
    first = date(today.year, today.month, 1)
    for back in (1, 2, 3):
        month_day = (first - timedelta(days=28 * back)).replace(day=5)
        db_session.add(_row(f"hist{back}", month_day, -50.0))
    db_session.add(_row("now", first, -40.0))
    db_session.add(_row("left_out", first, -300.0, left_out=True))
    await db_session.commit()
    body = (await client.get("/api/v1/dashboard/insights")).json()
    items = body if isinstance(body, list) else body.get("insights", body.get("items", []))
    assert not [i for i in items if i.get("id", "").startswith("avg_deviation_cat_kpi_1336")]


async def test_every_surface_counts_what_the_kpi_counts(client: AsyncClient, db_session: AsyncSession) -> None:
    """One ledger: a spend, a refund, a hand-kept account, a transfer to an own IBAN, a left-out booking."""
    await _base(db_session)
    db_session.add_all([
        Account(id="acc_kpi_cash", iban="MANUAL-1336-CASH", name="Cash", balance=0.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True),
        Account(id="acc_kpi_save", iban="NL00KPIS0000013362", name="Savings", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
    ])
    await db_session.flush()
    today = today_local()
    day = date(today.year, today.month, 1)
    db_session.add_all([
        _row("spend", day, -100.0),
        _row("refund", day, 20.0),
        _row("left", day, -30.0, left_out=True),
        Transaction(id="t1336_cash", account_id="acc_kpi_cash", booking_date=day, amount=-40.0,
                    currency="EUR", category_id="cat_kpi_1336"),
        Transaction(id="t1336_own", account_id="acc_kpi", booking_date=day, amount=-500.0, currency="EUR",
                    category_id="cat_kpi_1336", counterparty_iban="NL00KPIS0000013362"),
    ])
    await db_session.commit()

    summary = (await client.get("/api/v1/dashboard/summary")).json()
    kpi = summary["total_expenses_month"]
    assert kpi == pytest.approx(100.0)

    trend = (await client.get("/api/v1/dashboard/category-trend", params={"category_id": "cat_kpi_1336", "year": day.year})).json()
    assert next(m for m in trend if m["month"] == day.month)["total"] == pytest.approx(kpi)
    multi = next(
        r for r in (await client.get("/api/v1/dashboard/multi-category-trend", params={"year": day.year})).json()
        if r["category_id"] == "cat_kpi_1336"
    )["months"][day.month - 1]
    assert multi == pytest.approx(kpi)
    heat = (await client.get("/api/v1/dashboard/daily-spend",
                             params={"from_date": day.isoformat(), "to_date": today.isoformat()})).json()
    assert sum(d["total"] for d in heat["days"]) == pytest.approx(kpi)
    shares = (await client.get("/api/v1/dashboard/categories",
                               params={"from_date": day.isoformat(), "to_date": today.isoformat()})).json()
    assert next(i for i in shares["items"] if i["category_id"] == "cat_kpi_1336")["total"] == pytest.approx(kpi)
