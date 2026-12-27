"""#1665 — the shipped price index, one test per rule of the designer's section 6.

Measured against the shipped Dutch index itself (`app/data/price_index_nl.json`), so a rebuilt file
keeps meeting the same rules.
"""
from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.core.money import Money
from app.services import price_index

DATA = json.loads(
    (Path(price_index.__file__).resolve().parent.parent / "data" / "price_index_nl.json").read_text(
        encoding="utf-8"
    )
)
MONTHS = DATA["months"]
LAST_YEAR, LAST_MONTH = (int(p) for p in DATA["last_month"].split("-"))
TODAY = date(2026, 9, 27)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values)


def _in_prices_of(amount: str, year: int, **when: Any) -> float | None:
    """`amount` euros of `year` in other prices (`factor`), rounded once to the cent."""
    got = price_index.in_prices_of(Money(Decimal(amount), "EUR"), price_index.factor(year, **when))
    return None if got is None else float(got.amount)


def test_the_amount_in_the_prices_of_the_latest_month_over_the_average_of_its_year() -> None:
    """amount × index(latest month in the table) / average index of that year."""
    average_2020 = _mean([MONTHS[f"2020-{m:02d}"] for m in range(1, 13)])
    expected = 1000.0 * MONTHS["2026-08"] / average_2020
    got = _in_prices_of("1000", 2020, to_year=2026, to_month=8, today=TODAY)
    assert got == pytest.approx(expected, abs=0.005)


def test_the_running_year_averages_its_months_so_far() -> None:
    """On 27 September the running year is January to September; September is not published yet
    and counts at August's value (the next rule)."""
    months = [MONTHS[f"2026-{m:02d}"] for m in range(1, 9)] + [MONTHS["2026-08"]]
    assert price_index.year_index(2026, today=TODAY) == pytest.approx(_mean(months))


def test_a_half_first_year_averages_the_months_it_has() -> None:
    """Her answer of 28 September, §1a: the running year's rule, for a ledger begun in June 2020."""
    months = [MONTHS[f"2020-{m:02d}"] for m in range(6, 13)]
    assert price_index.year_index(2020, from_month=6, today=TODAY) == pytest.approx(_mean(months))
    got = _in_prices_of("700", 2020, to_year=2026, to_month=8, from_month=6, today=TODAY)
    assert got == pytest.approx(700.0 * MONTHS["2026-08"] / _mean(months), abs=0.005)


def test_a_month_after_the_last_one_published_takes_its_value_never_an_extrapolation() -> None:
    last = MONTHS[DATA["last_month"]]
    assert price_index.month_index(LAST_YEAR, LAST_MONTH) == last
    assert price_index.month_index(LAST_YEAR + 1, 6) == last


def test_a_month_before_the_index_begins_has_none() -> None:
    assert price_index.month_index(1990, 1) is None
    assert price_index.year_index(1990, today=TODAY) is None
    assert _in_prices_of("100", 1990, to_year=2026, today=TODAY) is None


def test_a_country_with_no_index_is_shown_as_it_was() -> None:
    """No conversion and no colour, never a guess: every function answers None. Japan: neither
    CBS, Eurostat nor BLS publishes its index (#1799)."""
    assert not price_index.has_index("JP")
    assert price_index.month_index(2020, 1, country="JP") is None
    assert price_index.year_index(2020, country="JP", today=TODAY) is None
    assert _in_prices_of("100", 2020, to_year=2026, country="JP", today=TODAY) is None


def test_a_year_to_come_has_no_index() -> None:
    assert price_index.year_index(2027, today=TODAY) is None


def test_the_same_year_is_its_own_price() -> None:
    assert _in_prices_of("250", 2019, to_year=2019, today=TODAY) == 250.0


def test_an_installation_that_never_chose_reads_the_dutch_index() -> None:
    """A Dutch installation keeps CBS, whatever Eurostat publishes for the Netherlands (#1799)."""
    assert price_index.home_country() == "NL"
    assert price_index.month_index(2020, 1) == MONTHS["2020-01"]


def test_the_last_month_the_index_holds_is_said() -> None:
    """#1984: a month after the last one takes its value, and the page says where that is, so the
    function that says it reads the file's own last month. None without an index."""
    assert price_index.last_month() == (LAST_YEAR, LAST_MONTH)
    assert price_index.last_month("JP") is None
