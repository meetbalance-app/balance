"""The Insights table "Where your money goes" in exact money: parity with the float table (#1849,
#1811).

`insights_years` reads every amount as `Money` in the installation's base since #1849 (ADR-0045),
from money_agg's exact functions, each currency's total converted once. A year and Other are exact
sums; an amount in prices of now is the amount times the index ratio (a float, ADR-0045 decision 7),
rounded once; a cell's deviation from its row's mean is a ratio of those amounts in whole minor
units against the exact mean, and a share of income a ratio of whole minor units.

This file holds the table to the float table as it stood before #1849: the same months read
money_agg folds (`category_totals_in_base_by_month`, `grouped_in_base`, read as floats), added and
multiplied as floats, to the cent as `money_parity` records a float, on a ledger of two currencies
over five years, with EUR and with USD as the base. The colour of every cell — the decision the
table makes — is the float table's. What moves, and why: a deviation is now taken over the amounts
in prices of now as the table shows them (each rounded once), where the float table took it over
the unrounded products, so it differs in the fifth decimal; its step does not, here or on either
demo household (measured outside the suite on the databases `money_parity.py seed` builds, every
figure equal to the cent and every step equal).
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from datetime import date
from typing import TypeVar

import pytest
import time_machine
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, to_minor
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, insights_years, money_agg, price_index
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency
from tests.test_insights_parity import _minor_units_of_float

_K = TypeVar("_K")


def _ns(figures: Mapping[_K, Money | None]) -> dict[_K, float]:
    """`money_agg`'s exact figures as the floats the old page added; NaN where withheld."""
    return {key: math.nan if figure is None else float(figure.amount) for key, figure in figures.items()}


def _nss(by_month: Mapping[str, Mapping[_K, Money | None]]) -> dict[str, dict[_K, float]]:
    return {month: _ns(figures) for month, figures in by_month.items()}


pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()
_CATEGORIES = ("cat_groceries", "cat_dining", "cat_transport")


def _amount(cid: str, y: int, m: int) -> tuple[float, str]:
    """A payment for ``cid`` in month ``m`` of ``y``: a level that rises a little each year, a
    spread by month, a dear year of groceries and a cheap one of transport, and every third month of
    dining in dollars."""
    level = {"cat_groceries": 300.0, "cat_dining": 90.0, "cat_transport": 60.0}[cid]
    level *= {("cat_groceries", 2024): 1.25, ("cat_transport", 2023): 0.9}.get((cid, y), 1.0)
    value = round(level * (1 + 0.04 * (y - 2022)) + ((m * 37 + y) % 23) - 11 + 0.01 * (m % 7), 2)
    currency = "USD" if cid == "cat_dining" and m % 3 == 0 else "EUR"
    return value, currency


async def _seed(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_iyp", iban="NL00INYP0000000001", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    rows: list[Transaction] = []
    for y in range(2022, 2027):
        for m in range(1, 13):
            if (y, m) > (2026, 9):
                break
            for n, cid in enumerate(_CATEGORIES):
                value, currency = _amount(cid, y, m)
                rows.append(Transaction(
                    id=f"txn_iyp_{next(_ids)}", account_id="acc_iyp", booking_date=date(y, m, 1 + n),
                    amount=-value, currency=currency, category_id=cid,
                ))
            rows.append(Transaction(
                id=f"txn_iyp_{next(_ids)}", account_id="acc_iyp", booking_date=date(y, m, 5),
                amount=2400.0 + 10 * (y - 2022), currency="EUR", category_id=None,
            ))
    db.add_all(rows)
    await db.commit()


def _f_deviation(value: float | None, base: list[float]) -> float | None:
    """`deviation_of` as it stood before #1849 (frozen)."""
    if value is None or not base or not math.isfinite(value) or not all(map(math.isfinite, base)):
        return None
    mean = sum(base) / len(base)
    if mean <= 0.005:
        return None
    return (value - mean) / mean


@time_machine.travel(NOW, tick=False)
async def test_the_exact_table_agrees_with_the_float_table_to_the_cent(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    base = base_currency.code
    conversion = await exact_figures.conversion(db_session)
    scope = [Transaction.account_id == "acc_iyp"]
    # Each month's categories spread over its spend, as the table reads them since #1999.
    by_month = _nss(await money_agg.category_totals_in_base_by_month(
        db_session, [*scope, Transaction.amount < 0], *conversion, absolute=True, spread=True
    ))
    label = func.strftime("%Y-%m", Transaction.booking_date)
    income_by = _ns(await money_agg.grouped_in_base(
        db_session, label, Transaction.amount, [*scope, Transaction.amount > 0], *conversion
    ))
    years = list(range(2022, 2027))

    def months(y: int) -> list[str]:
        return [f"{y}-{m:02d}" for m in range(1, 13) if (y, m) <= (2026, 9)]

    def cents(value: float | None) -> int | None:
        return None if value is None else _minor_units_of_float(value, base)

    def minor(figure: Money | None) -> int | None:
        return None if figure is None else to_minor(figure)

    factor = {
        y: price_index.factor(y, to_year=2026, to_month=9, today=date(2026, 9, 15))
        for y in years
    }
    old_year = {
        cid: {y: sum(by_month[k][cid] for k in months(y)) for y in years} for cid in _CATEGORIES
    }
    old_real = {
        cid: {y: None if factor[y] is None else old_year[cid][y] * factor[y] for y in years}
        for cid in _CATEGORIES
    }

    table = await insights_years.build_years(db_session, "year", None)
    assert table["columns"] == years and table["colour"] is True
    rows = {row["id"]: row for row in table["all_rows"]}
    full = [2022, 2023, 2024, 2025]
    for cid in _CATEGORIES:
        base_values = [v for y in full if (v := old_real[cid][y]) is not None and v > 0.005]
        for y, cell in zip(years, rows[cid]["cells"], strict=True):
            assert minor(cell["shown"]) == cents(old_year[cid][y]), (cid, y)
            assert minor(cell["real"]) == cents(old_real[cid][y]), (cid, y)
            expected = None if y == 2026 else _f_deviation(old_real[cid][y], base_values)
            assert cell["step"] == insights_years.step_of(expected), (cid, y)
            if expected is not None:
                assert cell["deviation"] == pytest.approx(expected, abs=1e-4)
    # The table colours here: the comparison above is of steps, not of a column of nothing.
    assert any(cell["step"] not in (None, 0) for cid in _CATEGORIES for cell in rows[cid]["cells"])
    assert all(factor[y] is not None for y in years)
    income_foot = table["foot"]["income"]
    for y, cell in zip(years, income_foot, strict=True):
        assert minor(cell["shown"]) == cents(sum(income_by[k] for k in months(y))), y

    month = await insights_years.build_years(db_session, "month", 2025)
    rows = {row["id"]: row for row in month["all_rows"]}
    for cid in _CATEGORIES:
        for m, cell in zip(range(1, 13), rows[cid]["cells"], strict=True):
            key = f"2025-{m:02d}"
            assert minor(cell["shown"]) == cents(by_month[key][cid]), (cid, m)
            real = None if factor[2025] is None else by_month[key][cid] * factor[2025]
            assert minor(cell["real"]) == cents(real), (cid, m)

    income = await insights_years.build_years(db_session, "income", None)
    rows = {row["id"]: row for row in income["all_rows"]}
    for cid in _CATEGORIES:
        for y, cell in zip(years, rows[cid]["cells"], strict=True):
            whole = sum(income_by[k] for k in months(y))
            assert cell["shown"] == pytest.approx(old_year[cid][y] / whole * 100, rel=1e-9)

    slope = await insights_years.build_slope(db_session, None, None)
    assert slope is not None
    then = {cid: old_year[cid][slope["previous_year"]] for cid in _CATEGORIES}
    for share in slope["shares"]:
        cid = share["category_id"]
        assert share["previous"] == pytest.approx(then[cid] / sum(then.values()) * 100, rel=1e-9)
