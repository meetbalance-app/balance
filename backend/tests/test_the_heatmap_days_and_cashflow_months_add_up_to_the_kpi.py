"""Audit (finance, 13 Nov 2026), #2826 APP-2: the heatmap's days and the cash-flow chart's months
add up to the Expenses KPI once a foreign currency is in the period.

`GET /dashboard/daily-spend` promises in its description that "a month's days sum to that month's
Expenses", and the cashflow chart's months are the same period's expenses month by month. Both
called `money_agg.grouped_in_base` WITHOUT `spread`, so each day (each month) was its own currency
total converted and rounded once, and the rounded parts did not add up to the KPI, which converts
the period's total once. They now spread the period's one fold over their lines (V8, `spread=True`,
the owner's decision of 1 October 2026), as the annual report and the category breakdown do.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE, USD_RATE

pytestmark = pytest.mark.asyncio


async def _ledger(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_usd_audit", iban="NL00USDA0000000001", name="Dollars", balance=500.0,
                   currency="USD", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    # Three purchases of 10.01 USD in March, on three days: 8.008 EUR each.
    db.add_all([
        Transaction(id=f"txn_usd_audit_{d}", account_id="acc_usd_audit", booking_date=date(2026, 3, d),
                    value_date=date(2026, 3, d), amount=-10.01, currency="USD",
                    counterparty_name=f"Shop {d}", is_internal_transfer=False)
        for d in (3, 4, 5)
    ])
    # And in April, three more: the chart's two months against the two-month KPI.
    db.add_all([
        Transaction(id=f"txn_usd_audit_a{d}", account_id="acc_usd_audit", booking_date=date(2026, 4, d),
                    value_date=date(2026, 4, d), amount=-10.01, currency="USD",
                    counterparty_name=f"Shop {d}", is_internal_transfer=False)
        for d in (3, 4, 5)
    ])
    await db.commit()


async def test_the_days_add_up_to_the_months_expenses(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session)
    period = {"from_date": "2026-03-01", "to_date": "2026-03-31"}
    kpi = (await client.get("/api/v1/dashboard/summary", params=period)).json()
    heat = (await client.get("/api/v1/dashboard/daily-spend", params=period)).json()
    assert kpi["base_currency"] == "EUR"
    days = sum(Decimal(str(day["total"])) for day in heat["days"])
    # 30.03 USD at 1.25 is 24.024 EUR: the KPI says 24.02; three days of 8.01 say 24.03.
    assert Decimal(str(kpi["total_expenses_month"])) == Decimal("24.02")
    assert days == Decimal(str(kpi["total_expenses_month"])), (
        f"heatmap days {[d['total'] for d in heat['days']]} sum to {days}, "
        f"the Expenses KPI is {kpi['total_expenses_month']}"
    )


async def test_the_months_add_up_to_the_periods_expenses(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session)
    period = {"from_date": "2026-03-01", "to_date": "2026-04-30"}
    kpi = (await client.get("/api/v1/dashboard/summary", params=period)).json()
    chart = (await client.get("/api/v1/dashboard/cashflow", params=period)).json()
    months = sum(Decimal(str(point["expenses"])) for point in chart)
    # 60.06 USD is 48.048 EUR: 48.05 for the period; two months of 24.02 say 48.04.
    assert Decimal(str(kpi["total_expenses_month"])) == Decimal("48.05")
    assert months == Decimal(str(kpi["total_expenses_month"])), (
        f"chart months {[p['expenses'] for p in chart]} sum to {months}, "
        f"the Expenses KPI is {kpi['total_expenses_month']}"
    )


async def test_the_months_income_adds_up_to_the_periods_income(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The chart's income side is spread the same way: three 10.01 USD refunds a month, two months."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add(Account(id="acc_usd_in", iban="NL00USDI0000000001", name="Dollars in",
                           balance=500.0, currency="USD", is_active=True, is_manual=False,
                           is_own_account=True))
    await db_session.flush()
    db_session.add_all([
        Transaction(id=f"txn_usd_in_{m}_{d}", account_id="acc_usd_in", booking_date=date(2026, m, d),
                    value_date=date(2026, m, d), amount=10.01, currency="USD",
                    counterparty_name=f"Payer {d}", is_internal_transfer=False)
        for m in (3, 4) for d in (3, 4, 5)
    ])
    await db_session.commit()
    period = {"from_date": "2026-03-01", "to_date": "2026-04-30"}
    kpi = (await client.get("/api/v1/dashboard/summary", params=period)).json()
    chart = (await client.get("/api/v1/dashboard/cashflow", params=period)).json()
    months = sum(Decimal(str(point["income"])) for point in chart)
    nets = sum(Decimal(str(point["net"])) for point in chart)
    assert Decimal(str(kpi["total_income_month"])) == Decimal("48.05")
    assert months == Decimal(str(kpi["total_income_month"])), [p["income"] for p in chart]
    assert nets == months, [p["net"] for p in chart]


async def test_a_base_only_ledger_keeps_each_day_as_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The control: in the base every day is already whole cents, and the spread moves none."""
    db_session.add(Account(id="acc_eur_ctl", iban="NL00EURC0000000001", name="Euros", balance=500.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    db_session.add_all([
        Transaction(id=f"txn_eur_ctl_{d}", account_id="acc_eur_ctl", booking_date=date(2026, 3, d),
                    value_date=date(2026, 3, d), amount=-amount, currency="EUR",
                    counterparty_name=f"Shop {d}", is_internal_transfer=False)
        for d, amount in ((3, 8.01), (4, 8.01), (5, 8.02))
    ])
    await db_session.commit()
    heat = (await client.get(
        "/api/v1/dashboard/daily-spend", params={"from_date": "2026-03-01", "to_date": "2026-03-31"}
    )).json()
    assert [(d["day"], d["total"]) for d in heat["days"]] == [
        ("2026-03-03", 8.01), ("2026-03-04", 8.01), ("2026-03-05", 8.02)
    ]
