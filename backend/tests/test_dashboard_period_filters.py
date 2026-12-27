from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.budget_envelopes import PLANS_RECORDED_KEY


async def _seed_account(db_session: AsyncSession) -> Account:
    account = Account(
        id="acc_dashboard_period",
        iban="NL90ABNA0123456789",
        name="Dashboard Period Account",
        balance=9999.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        # Linked long before the snapshots below were taken, so they already hold it: an account
        # created after a snapshot is added to it as a late entry (#1559).
        created_at=datetime(2020, 1, 1, 12),
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest.mark.asyncio
async def test_dashboard_summary_uses_selected_period(client: AsyncClient, db_session: AsyncSession) -> None:
    account = await _seed_account(db_session)

    # The month before today's, so the period is closed on every calendar day (#770). The summary
    # reads a LIVE figure for a period that has not ended yet, and the literal May 2026 this
    # fixture used to name was such a period on 1 January and 1 March: the account balance stood
    # in for the snapshot and every figure below moved.
    period_to = today_local().replace(day=1) - timedelta(days=1)
    period_from = period_to.replace(day=1)

    db_session.add_all(
        [
            NetWorthSnapshot(snapshot_date=period_from - timedelta(days=1), total_balance=1000.0),
            NetWorthSnapshot(snapshot_date=period_to, total_balance=1100.0),
            Transaction(
                id="txn_period_income",
                account_id=account.id,
                booking_date=period_from + timedelta(days=9),
                value_date=period_from + timedelta(days=9),
                amount=200.0,
                currency="EUR",
                category_id="cat_salary",
            ),
            Transaction(
                id="txn_period_expense",
                account_id=account.id,
                booking_date=period_from + timedelta(days=10),
                value_date=period_from + timedelta(days=10),
                amount=-80.0,
                currency="EUR",
                category_id="cat_groceries",
            ),
            Transaction(
                id="txn_period_internal_excluded",
                account_id=account.id,
                booking_date=period_from + timedelta(days=11),
                value_date=period_from + timedelta(days=11),
                amount=-50.0,
                currency="EUR",
                category_id="cat_internal",
                is_internal_transfer=True,
            ),
            Transaction(
                id="txn_period_outside_window",
                account_id=account.id,
                booking_date=period_from - timedelta(days=16),
                value_date=period_from - timedelta(days=16),
                amount=999.0,
                currency="EUR",
                category_id="cat_salary",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": period_from.isoformat(), "to_date": period_to.isoformat()},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["net_worth"] == pytest.approx(1100.0)
    assert payload["net_worth_delta_month"] == pytest.approx(100.0)
    assert payload["net_worth_delta_pct"] == pytest.approx(10.0)
    assert payload["total_income_month"] == pytest.approx(200.0)
    assert payload["total_expenses_month"] == pytest.approx(80.0)
    assert payload["cashflow_month"] == pytest.approx(120.0)


@pytest.mark.asyncio
async def test_dashboard_cashflow_uses_selected_period(client: AsyncClient, db_session: AsyncSession) -> None:
    account = await _seed_account(db_session)

    db_session.add_all(
        [
            Transaction(
                id="txn_cashflow_may",
                account_id=account.id,
                booking_date=date(2026, 5, 20),
                value_date=date(2026, 5, 20),
                amount=300.0,
                currency="EUR",
                category_id="cat_salary",
            ),
            Transaction(
                id="txn_cashflow_june_income",
                account_id=account.id,
                booking_date=date(2026, 6, 2),
                value_date=date(2026, 6, 2),
                amount=100.0,
                currency="EUR",
                category_id="cat_salary",
            ),
            Transaction(
                id="txn_cashflow_june_expense",
                account_id=account.id,
                booking_date=date(2026, 6, 3),
                value_date=date(2026, 6, 3),
                amount=-40.0,
                currency="EUR",
                category_id="cat_groceries",
            ),
            Transaction(
                id="txn_cashflow_internal_excluded",
                account_id=account.id,
                booking_date=date(2026, 6, 4),
                value_date=date(2026, 6, 4),
                amount=-25.0,
                currency="EUR",
                category_id="cat_internal",
                is_internal_transfer=True,
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/cashflow",
        params={"from_date": "2026-06-01", "to_date": "2026-06-30"},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert len(payload) == 1
    assert payload[0]["month"] == "2026-06"
    assert payload[0]["income"] == pytest.approx(100.0)
    assert payload[0]["expenses"] == pytest.approx(40.0)
    assert payload[0]["net"] == pytest.approx(60.0)


@pytest.mark.asyncio
@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_dashboard_categories_budget_scales_with_period_months(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """In June with plans recorded through April, May and June both stand at the plan: a recorded
    past month without its row would assign nothing (#2260)."""
    account = await _seed_account(db_session)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-04"))

    db_session.add_all(
        [
            Transaction(
                id="txn_cat_may",
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                value_date=date(2026, 5, 10),
                amount=-100.0,
                currency="EUR",
                category_id="cat_groceries",
            ),
            Transaction(
                id="txn_cat_june",
                account_id=account.id,
                booking_date=date(2026, 6, 10),
                value_date=date(2026, 6, 10),
                amount=-200.0,
                currency="EUR",
                category_id="cat_groceries",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": "2026-05-01", "to_date": "2026-06-30"},
    )

    assert resp.status_code == 200
    payload = resp.json()["items"]
    assert len(payload) == 1
    assert payload[0]["category_id"] == "cat_groceries"
    assert payload[0]["total"] == pytest.approx(300.0)
    # Budget = the actual monthly budget × whole months in the period (May + June = 2).
    # No pro-rata day scaling any more, so no "odd" fluctuating figures.
    assert payload[0]["budget"] == pytest.approx(800.0)
    assert payload[0]["budget_used_pct"] == pytest.approx(
        300.0 / payload[0]["budget"] * 100, abs=0.5
    )


@pytest.mark.asyncio
@time_machine.travel("2026-05-20 12:00:00", tick=False)
async def test_dashboard_categories_budget_is_full_month_amount(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """The budget shows the full monthly budget, whatever the month length or day of the month.

    Regression for the bug where a 31-day month showed €407 instead of €400 and
    a running (half) month a fraction of the budget. Read in May itself, where the plan stands
    (#2260).
    """
    account = await _seed_account(db_session)
    db_session.add(
        Transaction(
            id="txn_cat_full_month",
            account_id=account.id,
            booking_date=date(2026, 5, 10),
            value_date=date(2026, 5, 10),
            amount=-100.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.flush()

    # A full 31-day month → exactly the monthly budget.
    full = await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )
    assert full.status_code == 200
    assert full.json()["items"][0]["budget"] == pytest.approx(400.0)

    # Half a month (up to and including day 15) → still the full monthly budget,
    # with a pace indicator < 100.
    half = await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": "2026-05-01", "to_date": "2026-05-15"},
    )
    assert half.status_code == 200
    body = half.json()["items"][0]
    assert body["budget"] == pytest.approx(400.0)
    assert 0.0 < body["expected_pct"] < 100.0


@pytest.mark.asyncio
async def test_dashboard_excludes_transfers_to_own_iban(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """
    Income/expenses must NOT contain transactions with a counterparty IBAN
    that is itself an own account — not even when is_internal_transfer has
    not (yet) been set by the matcher. The IBAN list is the source of truth.
    """
    eb = Account(
        id="acc_eb_own",
        iban="NL90ABNA0123456789",
        name="EB Betaalrekening",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    savings = Account(
        id="acc_manual_savings",
        iban="NL11ABNA0000000011",
        name="Spaarrekening",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
    )
    db_session.add_all([eb, savings])
    await db_session.flush()

    db_session.add_all(
        [
            # Real income from an external party — counts
            Transaction(
                id="txn_real_income",
                account_id=eb.id,
                booking_date=date(2026, 5, 5),
                amount=500.0,
                currency="EUR",
                counterparty_iban="NL00EXTERN0000001",
            ),
            # Transfer from an own savings account — must be excluded
            Transaction(
                id="txn_from_own_savings",
                account_id=eb.id,
                booking_date=date(2026, 5, 6),
                amount=1000.0,
                currency="EUR",
                counterparty_iban=savings.iban,
            ),
            # Transfer to an own savings account — must be excluded
            Transaction(
                id="txn_to_own_savings",
                account_id=eb.id,
                booking_date=date(2026, 5, 7),
                amount=-400.0,
                currency="EUR",
                counterparty_iban=savings.iban,
            ),
            # Real expense to an external party — counts
            Transaction(
                id="txn_real_expense",
                account_id=eb.id,
                booking_date=date(2026, 5, 8),
                amount=-120.0,
                currency="EUR",
                counterparty_iban="NL00EXTERN0000002",
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total_income_month"] == pytest.approx(500.0)
    assert payload["total_expenses_month"] == pytest.approx(120.0)
    assert payload["cashflow_month"] == pytest.approx(380.0)


@pytest.mark.asyncio
async def test_dashboard_excludes_manual_accounts_from_cashflow(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Transactions on manual savings accounts do not count as cashflow."""
    manual = Account(
        id="acc_manual_only",
        iban="NL22ABNA0000000022",
        name="Handmatige Spaarpot",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
    )
    db_session.add(manual)
    await db_session.flush()

    db_session.add(
        Transaction(
            id="txn_on_manual_account",
            account_id=manual.id,
            booking_date=date(2026, 5, 15),
            amount=750.0,
            currency="EUR",
            counterparty_iban="NL00EXTERN0000003",
        )
    )
    await db_session.flush()

    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["total_income_month"] == pytest.approx(0.0)
    assert payload["total_expenses_month"] == pytest.approx(0.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/dashboard/categories", "/api/v1/dashboard/financial-health"])
@pytest.mark.parametrize(
    "period",
    [
        {"from_date": "1899-12-01"},
        {"from_date": "2101-01-01"},
        {"from_date": "2100-12-01", "to_date": "2101-01-31"},
        # A period longer than two years ends past the board's years (the API fuzz, on #2397).
        {"from_date": "2026-06-19", "to_date": "4827-12-13"},
    ],
)
async def test_a_period_in_months_the_board_cannot_name_is_refused_with_a_422(
    client: AsyncClient, path: str, period: dict[str, str]
) -> None:
    """#1801: the breakdown reads the envelope board for the period's months, and a month key's
    year lies between 1900 and 2100. A period outside those years is the caller's to correct, so it
    is a 422 that says why, where it was a 500 from the board's own ValueError."""
    resp = await client.get(path, params=period)

    assert resp.status_code == 422, resp.text
    assert "1900" in resp.json()["detail"] and "2100" in resp.json()["detail"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/dashboard/categories", "/api/v1/dashboard/financial-health"])
async def test_the_first_and_the_last_month_the_board_names_still_answer(client: AsyncClient, path: str) -> None:
    """The bound is the board's own, not a stricter one: January 1900 and December 2100 are months."""
    for period in ({"from_date": "1900-01-01", "to_date": "1900-01-31"},
                   {"from_date": "2100-12-01", "to_date": "2100-12-31"}):
        resp = await client.get(path, params=period)
        assert resp.status_code == 200, resp.text
