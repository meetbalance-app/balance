"""The inflation correction is cumulative (#1819).

The owner, 30 September 2026: an amount of twenty years ago gets the price rise of every year since,
not only this year's. Measured through `price_index.factor` and `in_prices_of`, what both Insights
screens convert with (`insights_years.py` for the table, `insights_page.py` for the thin lines),
on an index invented for the purpose: 2% a year, every month of a year at that year's value, from
January 2006 to August 2026. An amount of 2006 in the prices of 2026 is then `1.02 ** 20` times
itself, about 1.486 — and not 1.02, which is what applying one year would give.

A year before the index's oldest value has no index, and the function says so: None, never a
factor of 1. The callers show such an amount as it was spent and say that they do
(`earlier_prices.available`, the thin lines' "as spent" footnote).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.core.money import Money
from app.services import price_index

FIRST_YEAR, LAST = 2006, (2026, 8)
TODAY = date(2026, 9, 27)
INDEX = {
    (year, month): 100.0 * 1.02 ** (year - FIRST_YEAR)
    for year in range(FIRST_YEAR, LAST[0] + 1)
    for month in range(1, 13)
    if (year, month) <= LAST
}


def _in_prices_of(year: int, **when: Any) -> float | None:
    """100 euros of `year` in other prices, rounded once to the cent."""
    got = price_index.in_prices_of(Money(Decimal(100), "EUR"), price_index.factor(year, **when))
    return None if got is None else float(got.amount)


@pytest.fixture(autouse=True)
def _invented_index(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(price_index, "_months", lambda _country: INDEX)


@pytest.mark.parametrize("to_month", [8, None], ids=["the latest month", "the year's average"])
def test_twenty_years_ago_gets_twenty_years_of_price_rise(to_month: int | None) -> None:
    got = _in_prices_of(2006, to_year=2026, to_month=to_month, country="NL", today=TODAY)
    assert got == pytest.approx(100.0 * 1.02**20, abs=0.005)
    assert got == pytest.approx(148.59, abs=0.01)
    assert got != pytest.approx(102.0), "one year's rise, not twenty"


@pytest.mark.parametrize("years_ago", [1, 5, 10, 19])
def test_every_year_between_gets_the_rise_of_every_year_since(years_ago: int) -> None:
    got = _in_prices_of(2026 - years_ago, to_year=2026, to_month=8, country="NL", today=TODAY)
    assert got == pytest.approx(100.0 * 1.02**years_ago, abs=0.005)


def test_a_year_before_the_oldest_value_has_no_factor_rather_than_a_factor_of_one() -> None:
    assert price_index.year_index(FIRST_YEAR - 1, country="NL", today=TODAY) is None
    assert _in_prices_of(FIRST_YEAR - 1, to_year=2026, to_month=8, country="NL", today=TODAY) is None
    assert _in_prices_of(FIRST_YEAR - 1, to_year=2026, country="NL", today=TODAY) is None
