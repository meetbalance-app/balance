from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.dashboard import DailySpendDay


async def _seed_account(db_session: AsyncSession) -> Account:
    account = Account(
        id="acc_daily_spend",
        iban="NL90ABNA0123456789",
        name="Daily Spend Account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest.mark.asyncio
async def test_daily_spend_aggregates_expenses_per_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account = await _seed_account(db_session)

    db_session.add_all(
        [
            # Two expenses on the same day → summed (abs) + counted together.
            Transaction(
                id="txn_ds_a",
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                amount=-12.50,
                currency="EUR",
            ),
            Transaction(
                id="txn_ds_b",
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                amount=-7.50,
                currency="EUR",
            ),
            # A second day.
            Transaction(
                id="txn_ds_c",
                account_id=account.id,
                booking_date=date(2026, 5, 12),
                amount=-30.0,
                currency="EUR",
            ),
            # Income (positive) → excluded.
            Transaction(
                id="txn_ds_income",
                account_id=account.id,
                booking_date=date(2026, 5, 11),
                amount=200.0,
                currency="EUR",
            ),
            # Internal transfer → excluded even though negative.
            Transaction(
                id="txn_ds_internal",
                account_id=account.id,
                booking_date=date(2026, 5, 13),
                amount=-99.0,
                currency="EUR",
                is_internal_transfer=True,
            ),
            # Outside the period → excluded.
            Transaction(
                id="txn_ds_outside",
                account_id=account.id,
                booking_date=date(2026, 4, 30),
                amount=-50.0,
                currency="EUR",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/daily-spend",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )

    assert resp.status_code == 200
    days = resp.json()["days"]
    # Only the two expense days remain, sorted ascending.
    assert [d["day"] for d in days] == ["2026-05-10", "2026-05-12"]
    assert days[0]["total"] == pytest.approx(20.0)
    assert days[0]["count"] == 2
    assert days[1]["total"] == pytest.approx(30.0)
    assert days[1]["count"] == 1


@pytest.mark.asyncio
async def test_daily_spend_keys_on_the_booking_date_the_expenses_kpi_uses(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1708: the day is the booking date, the date the period window and the Expenses KPI use.
    A weekend payment booked on Monday lands on Monday; it used to land on the Saturday."""
    account = await _seed_account(db_session)

    db_session.add(
        Transaction(
            id="txn_ds_weekend",
            account_id=account.id,
            booking_date=date(2026, 5, 11),  # Monday (bank processing day)
            transaction_date=date(2026, 5, 9),  # Saturday (actual payment)
            amount=-15.0,
            currency="EUR",
        )
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/daily-spend",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )

    assert resp.status_code == 200
    days = resp.json()["days"]
    assert len(days) == 1
    assert days[0]["day"] == "2026-05-11"
    assert days[0]["total"] == pytest.approx(15.0)


def _month_bounds(first: date) -> tuple[date, date]:
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return first, last


@pytest.mark.asyncio
async def test_a_purchase_across_a_month_boundary_counts_in_exactly_one_month_as_the_kpi_does(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1708, the issue's three rows: -80 dated the last day of the month before and booked on the
    1st, -20 mid-month, -50 dated the last day and booked on the 1st of the next month. Each
    month's days lie inside the month asked for, sum to that month's Expenses KPI, and the -50
    is in exactly one month."""
    account = await _seed_account(db_session)
    this_month = today_local().replace(day=1)
    month = (this_month - timedelta(days=1)).replace(day=1)
    month = (month - timedelta(days=1)).replace(day=1)  # two whole months back: both are past
    month_from, month_to = _month_bounds(month)
    next_from, next_to = _month_bounds(month_to + timedelta(days=1))

    db_session.add_all(
        [
            Transaction(
                id="txn_ds_in_from_before",
                account_id=account.id,
                booking_date=month_from,
                transaction_date=month_from - timedelta(days=1),
                amount=-80.0,
                currency="EUR",
            ),
            Transaction(
                id="txn_ds_mid",
                account_id=account.id,
                booking_date=month_from + timedelta(days=9),
                amount=-20.0,
                currency="EUR",
            ),
            Transaction(
                id="txn_ds_out_to_next",
                account_id=account.id,
                booking_date=next_from,
                transaction_date=month_to,
                amount=-50.0,
                currency="EUR",
            ),
        ]
    )
    await db_session.flush()

    seen_fifty = 0
    for first, last, expected in ((month_from, month_to, 100.0), (next_from, next_to, 50.0)):
        params = {"from_date": first.isoformat(), "to_date": last.isoformat()}
        days = (await client.get("/api/v1/dashboard/daily-spend", params=params)).json()["days"]
        kpi = (await client.get("/api/v1/dashboard/summary", params=params)).json()
        assert all(first.isoformat() <= d["day"] <= last.isoformat() for d in days), days
        assert sum(d["total"] for d in days) == pytest.approx(expected)
        assert kpi["total_expenses_month"] == pytest.approx(expected)
        seen_fifty += sum(1 for d in days if d["total"] == pytest.approx(50.0))
    assert seen_fifty == 1


@pytest.mark.asyncio
async def test_a_day_with_an_amount_no_rate_converts_is_null_not_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1708: a day holding a currency with no exchange rate is withheld (`null`); the schema
    says so, and a day in euros beside it keeps its figure."""
    account = await _seed_account(db_session)
    first, last = _month_bounds((today_local().replace(day=1) - timedelta(days=1)).replace(day=1))
    db_session.add_all(
        [
            Transaction(
                id="txn_ds_no_rate",
                account_id=account.id,
                booking_date=first + timedelta(days=9),
                amount=-12.0,
                currency="XTS",
            ),
            Transaction(
                id="txn_ds_eur",
                account_id=account.id,
                booking_date=first + timedelta(days=11),
                amount=-30.0,
                currency="EUR",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/daily-spend",
        params={"from_date": first.isoformat(), "to_date": last.isoformat()},
    )

    assert resp.status_code == 200
    days = {d["day"]: d for d in resp.json()["days"]}
    withheld = days[(first + timedelta(days=9)).isoformat()]
    assert withheld["total"] is None
    assert withheld["count"] == 1
    assert days[(first + timedelta(days=11)).isoformat()]["total"] == pytest.approx(30.0)
    properties = DailySpendDay.model_json_schema()["properties"]
    assert {"type": "null"} in properties["total"]["anyOf"]


@pytest.mark.asyncio
async def test_daily_spend_excludes_soft_merged_duplicates(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#164: a soft-merged duplicate must not inflate the heatmap total, matching
    every sibling cashflow endpoint (which already excludes duplicate_of_id rows)."""
    account = await _seed_account(db_session)

    db_session.add_all(
        [
            Transaction(
                id="txn_ds_survivor",
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                amount=-50.0,
                currency="EUR",
            ),
            # Soft-merged duplicate of the survivor above — must not be counted.
            Transaction(
                id="txn_ds_dup",
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                amount=-50.0,
                currency="EUR",
                duplicate_of_id="txn_ds_survivor",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/daily-spend",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )

    assert resp.status_code == 200
    days = resp.json()["days"]
    assert len(days) == 1
    assert days[0]["total"] == pytest.approx(50.0)
    assert days[0]["count"] == 1
