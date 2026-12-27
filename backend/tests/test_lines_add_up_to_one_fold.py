"""#1999 — a total is one fold, and the lines printed beside it are spread over it.

ADR-0045 rounds once per figure: each currency's total over the figure's rows converted once. V8
(the owner's decision of 1 October 2026) spreads such a total over the lines a screen prints beside
it, by the largest-remainder method, so they add up to it. Three screens added lines each folded on
its own instead, so with a foreign currency their total was a minor unit off the same figure folded
once elsewhere (BH-24):

* the annual report's year was its twelve months added, while its categories, the next year's
  "previous year" and the KPI folded the year once;
* the income sources were each payer folded on its own, and every client adds them up as the
  period's income, which the KPI folds once;
* the profit and loss account's Total expenses was its lines added, the KPI one fold.

The amounts: 10.02 in the other currency is 8.016 euros (8.02) at a dollar quote of 1.25, or 12.525
dollars (12.53); two of them are 16.032 (16.03) or 25.05.
"""
from __future__ import annotations

import itertools
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()
#: Two payments of 10.02 in the other currency, folded once.
TWO = {"EUR": Decimal("16.03"), "USD": Decimal("25.05")}


def _other(base: str) -> str:
    return "USD" if base == "EUR" else "EUR"


async def _ledger(db: AsyncSession, base: str, *rows: tuple[date, float, str, str | None, str | None]) -> None:
    """`rows`: (day, amount, currency, category, counterparty)."""
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all([
        Account(id="acc_lines", iban="NL00LINE0000000001", name="Current", balance=0.0,
                currency=base, is_active=True, is_manual=False, is_own_account=True),
        Category(id="cat_lines_a", name="Lines A"),
        Category(id="cat_lines_b", name="Lines B"),
    ])
    await db.flush()
    db.add_all(
        Transaction(id=f"txn_lines_{next(_ids)}", account_id="acc_lines", booking_date=day,
                    amount=amount, currency=currency, category_id=category,
                    counterparty_name=payer, is_internal_transfer=False)
        for day, amount, currency, category, payer in rows
    )
    await db.commit()


def _d(value: Any) -> Decimal:
    return Decimal(str(value))


@time_machine.travel(NOW, tick=False)
async def test_the_annual_report_folds_its_year_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    other = _other(base_currency.code)
    await _ledger(db_session, base_currency.code, *(
        (date(y, m, 3), -10.02, other, "cat_lines_a", None) for y in (2025, 2026) for m in (2, 5)
    ))

    report = (await client.get("/api/v1/dashboard/annual", params={"year": 2026})).json()
    before = (await client.get("/api/v1/dashboard/annual", params={"year": 2025})).json()
    kpi = (await client.get(
        "/api/v1/dashboard/summary", params={"from_date": "2026-01-01", "to_date": "2026-09-15"}
    )).json()

    year = TWO[base_currency.code]
    assert _d(report["total_expenses"]) == year
    assert sum(_d(m["expenses"]) for m in report["months"]) == year
    assert sum(_d(c["total"]) for c in report["categories"]) == year
    assert _d(before["total_expenses"]) == _d(report["prev_year_expenses"]) == year
    assert _d(kpi["total_expenses_month"]) == year


@time_machine.travel(NOW, tick=False)
async def test_the_income_sources_add_up_to_the_income(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    other = _other(base_currency.code)
    await _ledger(db_session, base_currency.code,
                  (date(2026, 8, 3), 10.02, other, None, "Payer one"),
                  (date(2026, 8, 4), 10.02, other, None, "Payer two"))
    period = {"from_date": "2026-08-01", "to_date": "2026-08-31"}

    sources = (await client.get("/api/v1/dashboard/income-sources", params=period)).json()
    kpi = (await client.get("/api/v1/dashboard/summary", params=period)).json()

    assert sum(_d(s["total"]) for s in sources) == _d(kpi["total_income_month"]) == TWO[base_currency.code]


@time_machine.travel(NOW, tick=False)
async def test_the_profit_and_loss_totals_its_expenses_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    other = _other(base_currency.code)
    await _ledger(db_session, base_currency.code,
                  (date(2026, 8, 1), 100.0, base_currency.code, None, "Employer"),
                  (date(2026, 8, 3), -10.02, other, "cat_lines_a", None),
                  (date(2026, 8, 4), -10.02, other, "cat_lines_b", None))
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="profit_loss", from_date=date(2026, 8, 1),
        to_date=date(2026, 8, 31), dimensions=["line"], metrics=["amount"],
        merged_filters={"compare_to": "none"},
    )
    kpi = (await client.get(
        "/api/v1/dashboard/summary", params={"from_date": "2026-08-01", "to_date": "2026-08-31"}
    )).json()

    expense_lines = [_d(r["amount"]) for r in rows if r["group"] == "expense" and r["kind"] == "line"]
    total = next(_d(r["amount"]) for r in rows if r["label"] == "Total expenses")
    income = next(_d(r["amount"]) for r in rows if r["label"] == "Total income")
    result = next(_d(r["amount"]) for r in rows if r["label"] == "Net result")
    assert sum(expense_lines) == total == _d(kpi["total_expenses_month"]) == TWO[base_currency.code]
    assert result == income - total
