"""Lines of both signs beside their total add up to it, and the total is one fold (#2107, item 1).

V8 (the owner's decision of 1 October 2026) spreads a total over the lines a screen prints beside
it; `exact_figures.spread_signed` (#1999) splits lines of both signs as well. Three spreads still
fell back to each line's own fold where the lines differed in sign: the categories of a scope
(`money_agg`), the holdings summary's kinds and a report column. Each line rounded on its own then
missed the total folded once by a minor unit, or the total became the lines added up.

The amounts, per base: a line of 0.07 dollars (0.056 euros, 0.06) beside a line of 0.07 dollars
and -1.00 euro (-0.944, -0.94) under their total of 0.14 dollars (0.11) and -1.00 euro: -0.89, where
the two folded on their own add to -0.88. On the dollar base, 0.05 euros (6.25 cents, 0.06) beside
0.05 euros and -1.00 dollar (-0.9375, -0.94) under 0.10 euros (0.13) and -1.00: -0.87, against -0.88.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, Unrounded
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.transaction import Transaction
from app.services import fx, money_agg, report_planner
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency


def _foreign(base: BaseCurrency) -> tuple[str, float]:
    """The other currency and the amount of it whose fold lands a minor unit off on this base."""
    return ("USD", 0.07) if base.code == "EUR" else ("EUR", 0.05)


def _one_fold(base: BaseCurrency) -> Decimal:
    return Decimal("-0.89") if base.code == "EUR" else Decimal("-0.87")


async def _usd_quote(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db.commit()


async def test_categories_of_both_signs_spread_over_the_scope_total(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _usd_quote(db_session)
    foreign, amount = _foreign(base_currency)
    db_session.add_all([
        Category(id="cat_sgn_a", name="A"),
        Category(id="cat_sgn_b", name="B"),
        Account(id="acc_sgn", iban="NL00SGNA0000000001", name="Signs", balance=0.0,
                currency=base_currency.code, is_active=True, is_manual=False, is_own_account=True),
    ])
    await db_session.flush()
    db_session.add_all(
        Transaction(id=f"sgn_{n}", account_id="acc_sgn", booking_date=date(2026, 8, 3 + n),
                    amount=value, currency=currency, category_id=category)
        for n, (category, value, currency) in enumerate([
            ("cat_sgn_a", amount, foreign), ("cat_sgn_b", amount, foreign),
            ("cat_sgn_b", -1.0, base_currency.code),
        ])
    )
    await db_session.commit()
    conditions = [Transaction.account_id == "acc_sgn"]
    conversion = (base_currency.code, await fx.load_quotes(db_session))
    lines = await money_agg.category_totals_in_base(db_session, conditions, *conversion, spread=True)
    total = await money_agg.sum_amount_in_base(db_session, conditions, *conversion)
    assert total is not None and total.amount == _one_fold(base_currency)
    assert all(line is not None for line in lines.values())
    # Before: 0.06 and -0.94, each its own fold, added to -0.88 under a total of -0.89.
    assert sum((line.amount for line in lines.values() if line), Decimal(0)) == total.amount


async def test_holding_kinds_of_both_signs_add_up_to_each_currency_folded_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _usd_quote(db_session)
    foreign, amount = _foreign(base_currency)
    db_session.add_all([
        Investment(id="inv_sgn_a", name="a", kind="etf", current_value=1.0, cost_basis=amount,
                   currency=foreign),
        Investment(id="inv_sgn_b", name="b", kind="stock", current_value=1.0, cost_basis=amount,
                   currency=foreign),
        # A cost stored negative before its bound: the kind's cost has the other sign.
        Investment(id="inv_sgn_c", name="c", kind="stock", current_value=1.0, cost_basis=-1.0,
                   currency=base_currency.code),
    ])
    await db_session.commit()
    body = (await client.get("/api/v1/investments/summary")).json()
    costs = {kind["kind"]: kind["cost"] for kind in body["kinds"]}
    # Before: the total was the kinds added, 0.06 - 0.94 = -0.88, not each currency folded once.
    assert body["cost"] == float(_one_fold(base_currency))
    assert round(sum(costs.values()), 2) == body["cost"]


def _report_rows(figures: list[Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for figure in figures:
        row: dict[str, Any] = {}
        report_planner._money_cell(row, "amount", figure)
        rows.append(row)
    return rows


@pytest.mark.parametrize("shape", ["unrounded", "in_base"])
async def test_a_report_column_of_both_signs_adds_up_to_its_total_rounded_once(
    base_currency: BaseCurrency, shape: str
) -> None:
    """Both shapes of a report column: figures not on the grid yet (a recurring group's, 0.056 and
    -0.944 of the base whatever it is), and each currency's totals converted once (a transaction
    figure), which `money_agg` spreads."""
    base = base_currency.code
    if shape == "unrounded":
        line = Unrounded(Decimal("0.056"), base)
        figures: list[Any] = [line, line + Unrounded(Decimal(-1), base)]
        expected = Decimal("-0.89")
    else:
        foreign, amount = _foreign(base_currency)
        minor = round(amount * 100)
        figures = [report_planner._InBase({foreign: minor}, base_currency.conversion),
                   report_planner._InBase({foreign: minor, base: -100}, base_currency.conversion)]
        expected = _one_fold(base_currency)
    rows = _report_rows(figures)
    report_planner._spread_over_lines(rows, ["amount"])
    total = report_planner._metric_totals(rows, ["amount"])["amount"]
    # Before: each line its own figure, 0.06 and -0.94, and the total their sum, -0.88.
    assert total == Money(expected, base)
    assert sum(Decimal(str(row["amount"])) for row in rows) == expected
