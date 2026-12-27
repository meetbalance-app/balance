"""#1799 — the price index is the installation's country's, and it ships.

A German installation corrects with Germany's HICP (Eurostat), an American one with the BLS CPI-U,
a British one with the ONS CPI and a Canadian one with Statistics Canada's (#1833), a Dutch one keeps
CBS; a country none of them publishes for shows amounts as spent. Measured
with the real shipped values of two known months per index, so a rebuilt file that moved them is
seen, and with the one month BLS never published (October 2025).
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date
from decimal import Decimal

import pytest

from app.core.config import apply_db_overrides
from app.core.money import Money
from app.services import price_index

TODAY = date(2026, 9, 27)
Choose = Callable[[str], None]


def _in_prices_of(amount: str, year: int) -> float | None:
    """`amount` of `year` in the prices of August 2026, rounded once to the cent."""
    ratio = price_index.factor(year, to_year=2026, to_month=8, today=TODAY)
    got = price_index.in_prices_of(Money(Decimal(amount), "EUR"), ratio)
    return None if got is None else float(got.amount)


@pytest.fixture
def installation_in() -> Iterator[Choose]:
    def choose(code: str) -> None:
        apply_db_overrides({"INSTALLATION_COUNTRY": code})

    yield choose
    apply_db_overrides({})


def test_a_german_installation_corrects_with_germanys_hicp(installation_in: Choose) -> None:
    installation_in("DE")
    # Eurostat prc_hicp_minr, all items, 2025=100, geo=DE.
    assert price_index.month_index(2025, 1) == pytest.approx(98.47)
    assert price_index.month_index(2026, 8) == pytest.approx(103.36)
    # 2025 is the base year: its months average 100.
    average_2025 = price_index.year_index(2025, today=TODAY)
    assert average_2025 == pytest.approx(100.0, abs=0.01)
    assert _in_prices_of("1000", 2025) == pytest.approx(1000.0 * 103.36 / average_2025, abs=0.005)


def test_an_american_installation_corrects_with_the_bls_cpi(installation_in: Choose) -> None:
    installation_in("US")
    # BLS CUUR0000SA0: CPI-U, U.S. city average, all items, not seasonally adjusted, 1982-84=100.
    assert price_index.month_index(2024, 1) == pytest.approx(308.417)
    assert price_index.month_index(2026, 8) == pytest.approx(334.98)
    average_2024 = price_index.year_index(2024, today=TODAY)
    assert average_2024 is not None
    assert _in_prices_of("100", 2024) == pytest.approx(100.0 * 334.98 / average_2024, abs=0.005)


def test_the_month_bls_never_published_is_left_out_not_filled_in(installation_in: Choose) -> None:
    installation_in("US")
    assert price_index.month_index(2025, 10) is None
    eleven = [price_index.month_index(2025, m) or 0.0 for m in (1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12)]
    assert all(eleven)
    assert price_index.year_index(2025, today=TODAY) == pytest.approx(sum(eleven) / 11)


def test_a_dutch_installation_keeps_cbs_not_eurostat() -> None:
    """Eurostat publishes an HICP for the Netherlands too; a Dutch installation reads CBS, the index
    it read before the country was a setting."""
    hicp_nl = price_index._read("price_index_hicp.json")["countries"]["NL"]["months"]
    cbs_nl = price_index._read("price_index_nl.json")["months"]
    assert price_index.month_index(2020, 1) == pytest.approx(cbs_nl["2020-01"])
    assert price_index.month_index(2020, 1) != pytest.approx(hicp_nl["2020-01"])


def test_a_series_that_stopped_does_not_ship() -> None:
    """The United Kingdom's HICP stops in November 2020: carried forward, every later year would
    read as 2020 prices. The Eurostat file leaves it out; the UK reads the ONS CPI instead (#1833)."""
    assert "GB" not in price_index._read("price_index_hicp.json")["countries"]


def test_a_british_installation_corrects_with_the_ons_cpi(installation_in: Choose) -> None:
    """#1833: the ONS CPI, series D7BT (all items, 2015=100), two known months."""
    installation_in("GB")
    assert price_index.has_index()
    assert price_index.month_index(2020, 1) == pytest.approx(108.2)
    assert price_index.month_index(2026, 8) == pytest.approx(143.6)
    average_2020 = price_index.year_index(2020, today=TODAY)
    assert average_2020 is not None
    assert _in_prices_of("100", 2020) == pytest.approx(100.0 * 143.6 / average_2020, abs=0.005)


def test_a_canadian_installation_corrects_with_the_statistics_canada_cpi(installation_in: Choose) -> None:
    """#1833: Statistics Canada table 18-10-0004-01, Canada, all-items (2002=100), two known months."""
    installation_in("CA")
    assert price_index.has_index()
    assert price_index.month_index(2020, 1) == pytest.approx(136.8)
    assert price_index.month_index(2026, 8) == pytest.approx(169.8)
    average_2020 = price_index.year_index(2020, today=TODAY)
    assert average_2020 is not None
    assert _in_prices_of("100", 2020) == pytest.approx(100.0 * 169.8 / average_2020, abs=0.005)


def test_a_country_nobody_publishes_for_shows_amounts_as_spent(installation_in: Choose) -> None:
    installation_in("JP")
    assert not price_index.has_index()
    assert _in_prices_of("100", 2024) is None
