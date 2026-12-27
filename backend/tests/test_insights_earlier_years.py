"""#1666 — the thin lines of Over the years: every year before the three the chart marks, in the
prices of the shown year (the designer's answer to #1662, §3.1), measured through
`GET /api/v1/insights/month` on a seeded ledger.

The clock stands on 15 September 2026. The conversion is the shipped index's
(`price_index.factor`), so the expected figures are worked out with it here too.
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

from app.core.money import decimal_from_json, round_money, to_float_for_unconverted
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import price_index
from tests.conftest import BaseCurrency

NOW = "2026-09-15 12:00:00"
TODAY = date(2026, 9, 15)
URL = "/api/v1/insights/month"
_ids = itertools.count()


@pytest.fixture(autouse=True)
def _on_both_bases(base_currency: BaseCurrency) -> None:
    """Every test here runs with EUR and with USD as the base, its rows in that base (#1849)."""
    global _BASE
    _BASE = base_currency.code


_BASE = "EUR"


async def _ledger(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(Account(id="acc_thin", iban="NL00THIN0000000001", name="Current", balance=0.0,
                   currency=_BASE, is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()


def _monthly(category_id: str, first_year: int, value: float, *, skip: set[int] = frozenset()) -> list[Transaction]:
    """One payment of `value` on the 1st of every month from January `first_year` to September 2026."""
    return [
        Transaction(id=f"txn_thin_{next(_ids)}", account_id="acc_thin", booking_date=date(y, m, 1),
                    amount=-value, currency=_BASE, category_id=category_id)
        for y in range(first_year, 2027) if y not in skip
        for m in range(1, 13) if (y, m) <= (2026, 9)
    ]


async def _groceries(client: AsyncClient, m: str | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    resp = await client.get(URL, params={"m": m} if m else {})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return data, next(c for c in data["categories"] if c["id"] == "cat_groceries")


def _in_prices(amount: int, factor: float) -> float:
    """``amount`` euros times the index ratio, rounded once to the cent, as the page states it."""
    exact = round_money(Decimal(amount) * decimal_from_json(factor), "EUR")
    return to_float_for_unconverted(exact.amount)


@time_machine.travel(NOW, tick=False)
async def test_the_years_before_the_three_marked_are_thin_lines_in_prices_of_the_shown_year(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, _monthly("cat_groceries", 2020, 100.0))
    data, groceries = await _groceries(client)

    assert [e["year"] for e in groceries["earlier"]] == [2020, 2021, 2022, 2023]
    assert data["earlier_prices"] == {"year": 2026, "available": True}
    for line in groceries["earlier"]:
        f = price_index.factor(line["year"], to_year=2026, today=TODAY)
        assert f is not None and f > 1.0, "an earlier year is worth more euros in today's prices"
        # The amount times the ratio, rounded once to the cent (#1849, ADR-0045).
        assert line["values"] == [_in_prices(100, f)] * 12


@time_machine.travel(NOW, tick=False)
async def test_stepping_back_moves_the_marked_years_and_the_prices(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Shown March 2025: 2023–2025 are marked, so 2020–2022 are thin, in 2025's prices."""
    await _ledger(db_session, _monthly("cat_groceries", 2020, 100.0))
    data, groceries = await _groceries(client, "2025-03")

    assert [e["year"] for e in groceries["earlier"]] == [2020, 2021, 2022]
    assert data["earlier_prices"]["year"] == 2025
    f = price_index.factor(2021, to_year=2025, today=TODAY)
    assert f is not None
    assert groceries["earlier"][1]["values"][0] == _in_prices(100, f)


@time_machine.travel(NOW, tick=False)
async def test_a_year_without_spending_is_no_thin_line(client: AsyncClient, db_session: AsyncSession) -> None:
    rows = _monthly("cat_groceries", 2020, 100.0, skip={2021})
    await _ledger(db_session, rows)
    _, groceries = await _groceries(client)
    assert [e["year"] for e in groceries["earlier"]] == [2020, 2022, 2023]


@time_machine.travel(NOW, tick=False)
async def test_three_years_or_fewer_draw_no_thin_line(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session, _monthly("cat_groceries", 2024, 100.0))
    _, groceries = await _groceries(client)
    assert groceries["earlier"] == []
