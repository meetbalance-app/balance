"""The dashboard endpoints' own sums in exact money, in the installation's base (#1849, ADR-0045).

The services under the dashboard were converted in #1849's first steps; the endpoints still added
and subtracted their floats. A difference of two floats went onto the wire unrounded (5000.33 −
4000.11 is 1000.2199999999998), and a sum was rounded to the cent again. Each figure is now read
back exactly and the endpoint adds and subtracts in minor units (`exact_figures`): the summary's
change in net worth and its year-earlier figures, the monthly cash flow, and the category
breakdown's merged rows and budgets. Every test runs with EUR and with USD as the base.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import exact_figures, money_agg
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-30 12:00:00"

#: (id, day, amount, currency, category): a year earlier and this month, in two currencies.
_BOOKINGS = (
    ("dx_ly_in", date(2025, 9, 10), 5000.33, "EUR", None),
    ("dx_ly_out", date(2025, 9, 20), -4000.11, "EUR", "cat_dx_food"),
    ("dx_in", date(2026, 9, 10), 1000.22, "EUR", None),
    ("dx_aug_in", date(2026, 8, 3), 2000.07, "EUR", None),
    ("dx_aug_out", date(2026, 8, 4), -1500.03, "EUR", "cat_dx_food"),
    ("dx_aug_usd", date(2026, 8, 5), -0.07, "USD", "cat_dx_food2"),
    ("dx_sep_out", date(2026, 9, 12), -12.34, "EUR", "cat_dx_food2"),
    ("dx_sep_usd", date(2026, 9, 13), -0.07, "USD", "cat_dx_food"),
)


def _decimal(value: float) -> Decimal:
    return Decimal(repr(value))


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        [
            Category(id="cat_dx_food", name="Food", color="#71717a", monthly_budget=100.1),
            Category(id="cat_dx_food2", name="Food (2)", color="#71717a", monthly_budget=0.2),
            Account(id="acc_dx", iban="NL91TESTDXACC00001", name="Dashboard exact",
                    balance=5000.33 + 0.0, currency="EUR", is_active=True, is_manual=False,
                    is_own_account=True),
        ]
    )
    await db.flush()
    db.add_all(
        Transaction(id=id_, account_id="acc_dx", booking_date=day, amount=amount,
                    currency=currency, category_id=category)
        for id_, day, amount, currency, category in _BOOKINGS
    )
    await db.commit()


@time_machine.travel(NOW, tick=False)
async def test_a_change_and_a_year_earlier_net_are_exact_differences(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    # The stand at the end of August, stored in the base: the change is measured from it.
    stored = {"EUR": 4000.11, "USD": 5000.14}[base_currency.code]
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 8, 31), total_balance=stored))
    await db_session.commit()
    resp = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": "2026-09-01", "to_date": "2026-09-30", "compare": "yoy"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # A year earlier: 5000.33 in, 4000.11 out. Each total is converted once into the base, and the
    # net is their difference to the cent, where the float difference was 1000.2199999999998.
    income, expenses = body["yoy_income"], body["yoy_expenses"]
    assert (income, expenses) == {
        "EUR": (5000.33, 4000.11),
        "USD": (6250.41, 5000.14),
    }[base_currency.code]
    assert _decimal(body["yoy_cashflow"]) == _decimal(income) - _decimal(expenses)
    # The change in net worth over the month is the two stands' difference, on the grid.
    delta = body["net_worth_delta_month"]
    assert _decimal(delta) == _decimal(body["net_worth"]) - _decimal(stored)
    assert delta == {"EUR": 1000.22, "USD": 1250.27}[base_currency.code]


@time_machine.travel(NOW, tick=False)
async def test_the_monthly_cash_flow_is_the_periods_one_fold_spread_over_its_months(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get(
        "/api/v1/dashboard/cashflow", params={"from_date": "2025-09-01", "to_date": "2026-09-30"}
    )
    assert resp.status_code == 200, resp.text
    points = {point["month"]: point for point in resp.json()}
    assert {point["base_currency"] for point in points.values()} == {base_currency.code}
    # Parity with money_agg's exact fold: the period's currency totals converted once and spread over
    # its months (V8), so the months add up to the period's Income and Expenses (#2826, APP-2).
    conversion = await exact_figures.conversion(db_session)
    label = func.strftime("%Y-%m", Transaction.booking_date)
    window = [Transaction.booking_date >= date(2025, 9, 1), Transaction.account_id == "acc_dx"]
    income = await money_agg.grouped_in_base(
        db_session, label, Transaction.amount, [*window, Transaction.amount > 0], *conversion,
        spread=True,
    )
    spent = await money_agg.grouped_in_base(
        db_session, label, func.abs(Transaction.amount), [*window, Transaction.amount < 0], *conversion,
        spread=True,
    )
    assert sorted(points) == sorted(income.keys() | spent.keys())
    for month, point in points.items():
        for side, totals in (("income", income), ("expenses", spent)):
            figure = totals.get(month)
            assert point[side] == (0.0 if figure is None else float(figure.amount)), (month, side)
        # The net is the difference to the cent, never the float difference's noise.
        assert _decimal(point["net"]) == _decimal(point["income"]) - _decimal(point["expenses"])
    assert points["2026-08"]["net"] == {"EUR": 499.98, "USD": 624.98}[base_currency.code]


@time_machine.travel(NOW, tick=False)
async def test_two_rows_of_one_name_merge_into_their_exact_sum(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get(
        "/api/v1/dashboard/categories", params={"from_date": "2026-08-01", "to_date": "2026-09-30"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    rows = [row for row in body["items"] if row["category_name"] == "Food"]
    assert len(rows) == 1, "'Food' and 'Food (2)' are one row"
    food = rows[0]
    # Food: 1500.03 EUR and 0.07 USD; Food (2): 12.34 EUR and 0.07 USD. The period's spend, each
    # currency's total converted once (0.14 dollars are 0.112 euros, 0.11), is spread over the
    # categories (V8), where each category's dollars converted on their own made 0.06 + 0.06.
    assert food["total"] == {"EUR": 1512.48, "USD": 1890.60}[base_currency.code]
    # The lines add up to the total they stand under, and that is the Expenses figure.
    lines = sum(_decimal(row["total"]) for row in body["items"]) + _decimal(
        body["uncategorized_total"]
    )
    assert lines == _decimal(body["total_spend"])
    summary = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": "2026-08-01", "to_date": "2026-09-30"}
    )
    assert _decimal(summary.json()["total_expenses_month"]) == _decimal(body["total_spend"])


@time_machine.travel(NOW, tick=False)
async def test_the_annual_report_is_its_months_as_printed_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The year's currency totals are converted once and spread over its months, so the table adds
    up to the year the KPI and the categories fold (#1999): the months folded on their own made
    1500.09 + 12.40, a cent over the year's 1512.482. The float report answered a dollar base in
    euros."""
    await _seed(db_session)
    resp = await client.get("/api/v1/dashboard/annual", params={"year": 2026})
    assert resp.status_code == 200, resp.text
    report = resp.json()
    months = report["months"]
    for side in ("income", "expenses", "net"):
        total = sum(_decimal(month[side]) for month in months if month[side] is not None)
        assert _decimal(report[f"total_{side}"]) == total, side
    assert (report["total_income"], report["total_expenses"]) == {
        "EUR": (3000.29, 1512.48),
        "USD": (3750.36, 1890.60),
    }[base_currency.code]
    # The year before: each currency's year total converted once.
    assert (report["prev_year_income"], report["prev_year_expenses"]) == {
        "EUR": (5000.33, 4000.11),
        "USD": (6250.41, 5000.14),
    }[base_currency.code]
    assert _decimal(report["prev_year_net"]) == _decimal(report["prev_year_income"]) - _decimal(
        report["prev_year_expenses"]
    )
    assert report["unconvertible_currencies"] == []


@time_machine.travel(NOW, tick=False)
async def test_a_days_spend_is_its_currency_totals_converted_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    resp = await client.get(
        "/api/v1/dashboard/daily-spend",
        params={"from_date": "2026-08-01", "to_date": "2026-08-31"},
    )
    assert resp.status_code == 200, resp.text
    days = {day["day"]: day["total"] for day in resp.json()["days"]}
    # 1500.03 euros on the 4th, 0.07 dollars on the 5th (0.056 euros, 0.06).
    assert (days["2026-08-04"], days["2026-08-05"]) == {
        "EUR": (1500.03, 0.06),
        "USD": (1875.04, 0.07),
    }[base_currency.code]
