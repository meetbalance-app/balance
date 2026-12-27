"""Exact rates and the conversion to the base currency (#1848, part B; ADR-0045 point 5).

`fx` kept the ECB's figure only as its float inverse, `rate` (euros per unit), which is not the
number the ECB published: 1 / 1.0850 has no end in decimals. It now keeps the figure as published
beside it (`quote`, units per euro, exact text, the column #1847 added), reads it back as a
`Decimal` (`load_quotes`, `quotes_on`), and converts a `Money` to the base through the euro with
ONE rounding per figure (`to_base`) and one per currency total (`sum_to_base`), with the money
core's rule, a half away from zero. `load_rates`, `to_eur` and `convert` stay as they were, float,
for the code #1849 has not converted.

A row without a usable quote (a database `create_all` made, a stale quote, a demo row) gives the
quote its `rate` was made from, `money.quote_from_rate`, the recovery #1847's migration runs;
a CoinGecko row holds a price (euros per coin), and is read as a price, never turned around into a
quote. `source` tells the two apart.

The rounding oracle here (`_one_rounding`) is written apart from the money core: exact fractions,
rounded once. The ECB is never reached; `httpx.AsyncClient` is replaced by a stand-in. That a
refresh's quote survives #1847's `_quote_stale` trigger is in `test_money_minor_triggers.py`, which
runs the migration chain (the mutation run's sandbox holds no migrations).
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — registers every table on the metadata
from app.core import money
from app.core.money import Money, from_minor, minor_exponent
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.services import demo_data, fx
from tests.schema_template import create_schema

DAY = date(2026, 5, 20)
_NS = (
    'xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" '
    'xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref"'
)


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


def _one_rounding(value: Fraction, currency: str) -> Money:
    """`value` rounded once to `currency`'s decimals, a half away from zero: the oracle."""
    scaled = value * 10 ** minor_exponent(currency)
    whole = math.floor(abs(scaled) + Fraction(1, 2))
    return from_minor(whole if scaled >= 0 else -whole, currency)


# ── The ECB's figure is kept as it was published ────────────────────────────────


class _Feeds:
    """`httpx.AsyncClient` stand-in serving the daily feed and the ninety-day feed."""

    def __init__(self, daily: str, ninety_days: str | None = None) -> None:
        self._bodies = {fx._ECB_URL: daily, fx._ECB_HIST_90D_URL: ninety_days or daily}

    def __call__(self, **kwargs: object) -> _Feeds:
        return self

    async def __aenter__(self) -> _Feeds:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get(self, url: str) -> _Feeds:
        self.text = self._bodies[url]
        return self

    def raise_for_status(self) -> None:
        return None


def _feed(day: str, **per_eur: str) -> str:
    cubes = "".join(f'<Cube currency="{code}" rate="{rate}"/>' for code, rate in per_eur.items())
    return f'<gesmes:Envelope {_NS}><Cube><Cube time="{day}">{cubes}</Cube></Cube></gesmes:Envelope>'


async def _rates_held(db: AsyncSession) -> dict[str, tuple[float, str | None, str | None]]:
    rows = await db.execute(select(ExchangeRate.currency, ExchangeRate.rate, ExchangeRate.quote, ExchangeRate.source))
    return {code: (rate, quote, source) for code, rate, quote, source in rows.all()}


async def _history_held(db: AsyncSession) -> dict[tuple[str, date], tuple[float, str | None]]:
    rows = await db.execute(
        select(ExchangeRateHistory.currency, ExchangeRateHistory.day, ExchangeRateHistory.rate, ExchangeRateHistory.quote)
    )
    return {(code, day): (rate, quote) for code, day, rate, quote in rows.all()}


@pytest.mark.asyncio
async def test_a_refresh_keeps_the_ecbs_figure_as_published_beside_its_float_inverse(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The quote is the feed's own text, trailing zero included (a figure written with an exponent
    is written out as plain decimal text); `rate` is the float it always was, one over the float of
    that text, to the last bit. A row the refresh finds is written the same."""
    db_session.add(ExchangeRate(currency="GBP", rate=1.0 / 0.85, quote="0.85", source="ecb"))
    await db_session.commit()
    monkeypatch.setattr(
        fx.httpx, "AsyncClient", _Feeds(_feed("2026-05-20", USD="1.0850", GBP="0.84600", JPY="163.20", CHF="9.63E-1"))
    )

    assert await fx.refresh_rates(db_session) == 4

    assert await _rates_held(db_session) == {
        "USD": (1.0 / float("1.0850"), "1.0850", "ecb"),
        "GBP": (1.0 / float("0.84600"), "0.84600", "ecb"),
        "JPY": (1.0 / float("163.20"), "163.20", "ecb"),
        "CHF": (1.0 / 0.963, "0.963", "ecb"),
    }
    held = await _history_held(db_session)
    assert held[("USD", DAY)] == (1.0 / float("1.0850"), "1.0850")
    assert held[("JPY", DAY)] == (1.0 / float("163.20"), "163.20")
    assert held[("CHF", DAY)] == (1.0 / 0.963, "0.963")


@pytest.mark.asyncio
async def test_the_ninety_day_fill_keeps_each_days_figure_too(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    ninety = (
        f"<gesmes:Envelope {_NS}><Cube>"
        '<Cube time="2026-05-20"><Cube currency="USD" rate="1.0850"/></Cube>'
        '<Cube time="2026-05-19"><Cube currency="USD" rate="1.0912"/></Cube>'
        "</Cube></gesmes:Envelope>"
    )
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feeds(_feed("2026-05-20", USD="1.0850"), ninety))

    await fx.refresh_rates(db_session)

    assert await _history_held(db_session) == {
        ("USD", DAY): (1.0 / 1.085, "1.0850"),
        ("USD", DAY - timedelta(days=1)): (1.0 / 1.0912, "1.0912"),
    }


@pytest.mark.parametrize(
    "text",
    ["0", "-3", "n/a", "NaN", "inf", "1e999", "1e-400", "1e-310", "1_000"],
)
def test_a_figure_that_is_no_positive_number_a_float_can_turn_around_is_no_publication(text: str) -> None:
    """Zero, a negative, text, NaN, infinity, a figure past a float (it was stored as a rate of 0.0),
    one whose float is 0.0, one whose inverse is no finite float, and Python's own `1_000`: none is
    a publication. Zero and a negative were passed over before too, only later, at the write."""
    root = fx._safe_fromstring(_feed("2026-05-20", USD="1.0850", XXX=text))
    assert fx._publications(root) == {DAY: {"USD": Decimal("1.0850")}}


def test_a_figure_whose_inverse_a_float_still_holds_is_a_publication_however_small() -> None:
    """One over 1e-308 is 1e308, still a float: kept, where 2e308 would not be."""
    root = fx._safe_fromstring(_feed("2026-05-20", XXX="1e-308"))
    assert fx._publications(root) == {DAY: {"XXX": Decimal("1e-308")}}


@pytest.mark.asyncio
async def test_a_feed_with_no_usable_figure_held_no_rates(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every figure passed over is a feed that held no rates, said as such, and nothing written. It
    used to write nothing and report 0 rates updated, which the screen reads as "up to date"."""
    monkeypatch.setattr(fx.httpx, "AsyncClient", _Feeds(_feed("2026-05-20", USD="0", GBP="n/a")))

    with pytest.raises(fx.FxRefreshError, match="held no rates"):
        await fx.refresh_rates(db_session)
    assert await _rates_held(db_session) == {}


# ── Reading the quotes back ──────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_quotes_are_the_published_figures_and_a_coin_is_a_price(db_session: AsyncSession) -> None:
    """A quote is read as written, even where a shorter figure would read back as the same rate
    (3.0000000000000001 and 3 are the same float). Where it is NULL, is no number above zero, or is
    no longer the figure `rate` was made from (a database without the trigger), the quote `rate`
    was made from is read instead. A rate no quote reads back as is no ECB figure and gives none;
    nor does a rate of zero or below. A CoinGecko row is a price in euros per coin: it is no quote,
    even where its inverse would read back as one (0.5 as 2), and reads as that price."""
    db_session.add_all([
        ExchangeRate(currency="ADA", rate=0.5, quote=None, source="coingecko"),
        ExchangeRate(currency="USD", rate=1.0 / 1.085, quote="1.0850", source="ecb"),
        ExchangeRate(currency="XAU", rate=1.0 / 3.0, quote="3.0000000000000001", source="ecb"),
        ExchangeRate(currency="PLN", rate=4.0, quote="0.25000000000000001", source="ecb"),
        ExchangeRate(currency="CZK", rate=1.0 / 25.0, quote="0", source="ecb"),
        ExchangeRate(currency="HKD", rate=1.0 / 8.5, quote=None, source=None),
        ExchangeRate(currency="GBP", rate=1.0 / 0.846, quote=None, source="demo"),
        ExchangeRate(currency="CHF", rate=1.0 / 0.963, quote="0.95", source="ecb"),
        ExchangeRate(currency="JPY", rate=1.0 / 163.2, quote="not a number", source="ecb"),
        ExchangeRate(currency="SEK", rate=0.9, quote=None, source="manual"),
        ExchangeRate(currency="NOK", rate=0.0, quote=None, source="ecb"),
        ExchangeRate(currency="DKK", rate=-0.13, quote=None, source="ecb"),
        ExchangeRate(currency="BTC", rate=58000.5, quote=None, source="coingecko"),
        ExchangeRate(currency="eth", rate=2500.25, quote=None, source="CoinGecko"),
        ExchangeRate(currency="DOG", rate=0.15, quote=None, source="coingecko"),
        ExchangeRate(currency="LTC", rate=0.0, quote=None, source="coingecko"),
        ExchangeRate(currency="XRP", rate=math.inf, quote=None, source="coingecko"),
    ])
    await db_session.commit()

    assert await fx.load_quotes(db_session) == {
        "EUR": Decimal(1),
        "USD": Decimal("1.0850"),
        "XAU": Decimal("3.0000000000000001"),
        "PLN": Decimal("0.25000000000000001"),
        "CZK": Decimal(25),
        "HKD": Decimal("8.5"),
        "GBP": Decimal("0.846"),
        "CHF": Decimal("0.963"),
        "JPY": Decimal("163.2"),
    }
    assert await fx.load_coin_prices(db_session) == {
        "ADA": Decimal("0.5"),
        "BTC": Decimal("58000.5"),
        "ETH": Decimal("2500.25"),
        "DOG": Decimal("0.15"),
    }


@pytest.mark.asyncio
async def test_the_quotes_of_a_day_are_its_last_publications(db_session: AsyncSession) -> None:
    """As `rates_on`: per currency the last publication on or before the day, the current quote
    for a currency without one, and a history row without a quote read through its rate."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=1.0 / 1.2, quote="1.2", source="ecb"),
        ExchangeRate(currency="GBP", rate=1.0 / 0.9, quote="0.9", source="ecb"),
        ExchangeRate(currency="CHF", rate=1.0 / 0.96, quote="0.96", source="ecb"),
        ExchangeRate(currency="XAU", rate=1.0 / 3.0, quote="3", source="ecb"),
        ExchangeRate(currency="BTC", rate=58000.5, source="coingecko"),
        ExchangeRateHistory(currency="USD", day=DAY, rate=1.0 / 1.085, quote="1.0850", source="ecb"),
        ExchangeRateHistory(currency="XAU", day=DAY, rate=0.5, quote="2.0000000000000001", source="ecb"),
        ExchangeRateHistory(currency="USD", day=DAY + timedelta(days=1), rate=1.0 / 1.5, quote="1.5", source="ecb"),
        ExchangeRateHistory(currency="GBP", day=DAY - timedelta(days=3), rate=1.0 / 0.846, source="ecb"),
        ExchangeRateHistory(currency="CHF", day=DAY, rate=-1.0, source="ecb"),
    ])
    await db_session.commit()

    assert await fx.quotes_on(db_session, DAY) == {
        "EUR": Decimal(1),
        "USD": Decimal("1.0850"),
        "XAU": Decimal("2.0000000000000001"),
        "GBP": Decimal("0.846"),
        "CHF": Decimal("0.96"),
    }


@pytest.mark.asyncio
async def test_the_base_currency_is_read_from_its_setting(db_session: AsyncSession) -> None:
    """The row #1847 writes on every installation; a database without it (`create_all`) is EUR."""
    assert await fx.get_base_currency(db_session) == "EUR"
    db_session.add(AppSetting(key="BASE_CURRENCY", value="usd"))
    await db_session.commit()
    assert await fx.get_base_currency(db_session) == "USD"


# ── One conversion, one rounding ─────────────────────────────────────────────────

QUOTES = {"EUR": Decimal(1), "USD": Decimal("1.0850"), "GBP": Decimal("0.846"), "JPY": Decimal("163.20"),
          "KWD": Decimal("0.3321")}


@pytest.mark.parametrize(
    ("amount", "base", "expected"),
    [
        (_eur("100.00"), "USD", Money(Decimal("108.50"), "USD")),
        (Money(Decimal("100.00"), "USD"), "EUR", _eur("92.17")),  # 92.16589…
        (_eur("12.34"), "JPY", Money(Decimal("2014"), "JPY")),  # 2013.888
        (Money(Decimal("1000"), "JPY"), "EUR", _eur("6.13")),  # 6.12745…
        (Money(Decimal("102"), "JPY"), "EUR", _eur("0.63")),  # 0.625 exactly: a half, away from zero
        (Money(Decimal("-102"), "JPY"), "EUR", _eur("-0.63")),
        (_eur("10.00"), "KWD", Money(Decimal("3.321"), "KWD")),  # three decimals
        # Dollars to pounds through the euro, rounded once: 77.97235…. Rounding the euros first
        # (92.17) and the pounds after gives 77.98, the double rounding the cross rate never does.
        (Money(Decimal("100.00"), "USD"), "GBP", Money(Decimal("77.97"), "GBP")),
        (Money(Decimal("77.97"), "GBP"), "GBP", Money(Decimal("77.97"), "GBP")),
    ],
)
def test_to_base_converts_through_the_euro_and_rounds_once(amount: Money, base: str, expected: Money) -> None:
    assert fx.to_base(amount, base, QUOTES) == expected


def test_a_currency_without_a_quote_is_withheld_never_zero_and_never_one_to_one() -> None:
    assert fx.to_base(Money(Decimal("5.00"), "SEK"), "EUR", QUOTES) is None
    assert fx.to_base(_eur("5.00"), "SEK", QUOTES) is None
    assert fx.to_base(Money(Decimal("5.00"), "USD"), "SEK", QUOTES) is None
    assert fx.to_base(_eur("5.00"), "USD", {"USD": Decimal(0)}) is None
    assert fx.to_base(Money(Decimal("5.00"), "USD"), "EUR", {"USD": Decimal(0)}) is None
    assert fx.to_base(Money(Decimal("5.00"), "USD"), "EUR", {"USD": Decimal("-1.085")}) is None
    # The euro is one by definition, not by lookup, as in `to_eur`.
    assert fx.to_base(_eur("5.00"), "USD", {"USD": Decimal("1.0850")}) == Money(Decimal("5.43"), "USD")
    assert fx.to_base(Money(Decimal("5.00"), "USD"), "EUR", {"USD": Decimal("1.0850")}) == _eur("4.61")


def test_a_coin_converts_at_its_price_and_is_no_base() -> None:
    """0.01 BTC at 58,000.50 euros a coin is 580.005 euros, rounded once: 580.01. In dollars the
    price and the dollar's quote make one figure, 629.305425, rounded once."""
    prices = {"BTC": Decimal("58000.50")}
    coin = Money(Decimal("0.01"), "BTC")
    assert fx.to_base(coin, "EUR", QUOTES, prices) == _eur("580.01")
    assert fx.to_base(coin, "USD", QUOTES, prices) == Money(Decimal("629.31"), "USD")
    assert fx.to_base(coin, "EUR", QUOTES) is None
    assert fx.to_base(_eur("580.01"), "BTC", QUOTES, prices) is None
    assert fx.to_base(coin, "EUR", QUOTES, {"BTC": Decimal(0)}) is None
    # A price under a euro is a price like any other: 0.15 euros a coin, 1000 coins, 150 euros.
    assert fx.to_base(Money(Decimal("1000.00"), "DOG"), "EUR", QUOTES, {"DOG": Decimal("0.15")}) == _eur("150.00")


def test_sum_to_base_rounds_each_currency_total_once_not_each_row() -> None:
    """Three single yen are 0.01838… euros together: 0.02. Rounded row by row they would be 0.03."""
    yen = [Money(Decimal(1), "JPY")] * 3
    assert fx.sum_to_base(yen, "EUR", QUOTES) == _eur("0.02")
    assert fx.sum_to_base([*yen, _eur("1.00"), Money(Decimal("100.00"), "USD")], "EUR", QUOTES) == _eur("93.19")
    assert fx.sum_to_base([], "USD", QUOTES) == Money(Decimal(0), "USD")
    assert fx.sum_to_base([_eur("1.00"), Money(Decimal("1.00"), "SEK")], "EUR", QUOTES) is None
    assert fx.sum_to_base([Money(Decimal("0.01"), "BTC")], "EUR", QUOTES, {"BTC": Decimal("58000.5")}) == _eur("580.01")


# ── The same, over every amount hypothesis draws ─────────────────────────────────

CODES = ["EUR", "USD", "GBP", "JPY", "KWD", "CHF"]
#: A quote as the ECB writes one: one to seven significant digits.
QUOTE = st.builds(lambda digits, shift: Decimal(digits).scaleb(shift), st.integers(1, 9_999_999), st.integers(-7, 3))
QUOTE_SETS = st.fixed_dictionaries({code: QUOTE for code in CODES if code != "EUR"}).map(
    lambda quotes: {**quotes, "EUR": Decimal(1)}
)
MINOR = st.integers(-(10**12), 10**12)


def _exact_in(amount: Money, base: str, quotes: dict[str, Decimal]) -> Fraction:
    return Fraction(amount.amount) * Fraction(quotes[base]) / Fraction(quotes[amount.currency])


@given(minor=MINOR, source=st.sampled_from(CODES), base=st.sampled_from(CODES), quotes=QUOTE_SETS)
def test_to_base_is_the_exact_figure_rounded_once(
    minor: int, source: str, base: str, quotes: dict[str, Decimal]
) -> None:
    """No intermediate figure is rounded, the euro amount of a cross rate included: the answer is
    the exact product and quotient, rounded once by the one rule."""
    amount = from_minor(minor, source)
    assert fx.to_base(amount, base, quotes) == _one_rounding(_exact_in(amount, base, quotes), base)


@given(
    minor=MINOR, per=st.integers(1, 800), source=st.sampled_from(CODES), base=st.sampled_from(CODES),
    quotes=QUOTE_SETS,
)
def test_a_share_is_divided_and_converted_in_the_one_rounding(
    minor: int, per: int, source: str, base: str, quotes: dict[str, Decimal]
) -> None:
    """`per` divides the figure in the same rounding (#1849): a month of a year's amount in another
    currency is the exact quotient rounded once, in its own currency as well."""
    amount = from_minor(minor, source)
    expected = _one_rounding(_exact_in(amount, base, quotes) / per, base)
    assert fx.to_base(amount, base, quotes, per=per) == expected


def test_a_month_of_dollars_every_two_weeks_is_one_rounding_in_euros() -> None:
    """2,000 dollars every two weeks is 4,333.33... a month: at 1.25 dollars a euro 3,466.666...,
    3,466.67 rounded once. Rounding the dollars first (4,333.33) and the euros after gives 3,466.66."""
    quotes = {"EUR": Decimal(1), "USD": Decimal("1.25")}
    twenty_six = Money(Decimal("52000.00"), "USD")
    assert fx.to_base(twenty_six, "EUR", quotes, per=12) == _eur("3466.67")
    assert fx.to_base(Money(Decimal("4333.33"), "USD"), "EUR", quotes) == _eur("3466.66")
    # In the base itself `per` divides, rounded once, and 1 is the amount as it is.
    assert fx.to_base(_eur("1000.01"), "EUR", quotes, per=2) == _eur("500.01")
    assert fx.to_base(_eur("1000.01"), "EUR", quotes) == _eur("1000.01")
    with pytest.raises(ValueError):
        fx.to_base(_eur("1000.01"), "USD", quotes, per=0)


@given(minor=MINOR, source=st.sampled_from(CODES), other=st.sampled_from(CODES), quotes=QUOTE_SETS)
def test_there_and_back_is_within_half_a_minor_unit_of_each_side(
    minor: int, source: str, other: str, quotes: dict[str, Decimal]
) -> None:
    """Each way rounds once, by at most half a minor unit of the currency it lands in, so the way
    back lands within half a unit of the start plus half a unit of the other side, valued in the
    start's currency: within one minor unit of each side, and exact when there is nothing to round."""
    amount = from_minor(minor, source)
    there = fx.to_base(amount, other, quotes)
    assert there is not None
    back = fx.to_base(there, source, quotes)
    assert back is not None and back.currency == source
    half_here = Fraction(1, 2 * 10 ** minor_exponent(source))
    half_there = Fraction(1, 2 * 10 ** minor_exponent(other)) * Fraction(quotes[source]) / Fraction(quotes[other])
    assert abs(Fraction(back.amount) - Fraction(amount.amount)) <= half_here + half_there


@given(
    rows=st.lists(st.tuples(st.sampled_from(CODES), MINOR), max_size=12),
    base=st.sampled_from(CODES),
    quotes=QUOTE_SETS,
    order=st.randoms(use_true_random=False),
)
def test_sum_to_base_is_each_currency_total_converted_once_and_added(
    rows: list[tuple[str, int]], base: str, quotes: dict[str, Decimal], order: random.Random
) -> None:
    amounts = [from_minor(minor, code) for code, minor in rows]
    totals: dict[str, int] = {}
    for amount in amounts:
        totals[amount.currency] = totals.get(amount.currency, 0) + money.to_minor(amount)
    expected = from_minor(0, base)
    for code, minor in totals.items():
        expected += _one_rounding(_exact_in(from_minor(minor, code), base, quotes), base)

    assert fx.sum_to_base(amounts, base, quotes) == expected
    order.shuffle(amounts)
    assert fx.sum_to_base(amounts, base, quotes) == expected


# ── The quote a stored rate was made from ────────────────────────────────────────


def _published() -> Iterator[Decimal]:
    """Every shape of an ECB figure: one to seven significant digits, from 0.0001 to 999,999.9."""
    for digits in range(1, 8):
        for shift in range(-4, 6):
            for mantissa in (10 ** (digits - 1), 10**digits - 1, 7 * 10 ** (digits - 1) + 3 if digits > 1 else 7):
                yield Decimal(mantissa).scaleb(shift - (digits - 1))


def test_the_quote_read_from_a_rate_is_the_figure_it_was_made_from() -> None:
    """`money.quote_from_rate` finds the published figure behind `1.0 / figure` on every shape the
    ECB publishes, and the shortest one where two read back alike (1/3 was made from 3). A rate that
    is the inverse of no short decimal (a rate typed as euros per unit, a coin's price) and anything
    that is no number above zero give none. That it is the recovery #1847's migration ran, value for
    value, is `test_money_minor_migration.py`'s (the mutation run's sandbox holds no migrations)."""
    for quote in _published():
        assert money.quote_from_rate(1.0 / float(quote)) == quote
    assert money.quote_from_rate(1.0 / 3.0) == Decimal(3)
    # Ten significant digits are the most it looks for: 1.234567891 is found, 1.2345678901 is not.
    assert money.quote_from_rate(1.0 / float(Decimal("1.234567891"))) == Decimal("1.234567891")
    assert money.quote_from_rate(1.0 / float(Decimal("1.2345678901"))) is None
    assert money.quote_from_rate(2) == Decimal("0.5")
    assert money.quote_from_rate(1e-300) == Decimal("1E+300")
    for foreign in (0.9, 1.17, math.pi, 58000.5, 5e-324):
        assert money.quote_from_rate(foreign) is None, foreign
    for bad in (0.0, -1.085, math.inf, -math.inf, math.nan, True, "1.085", None):
        assert money.quote_from_rate(bad) is None, bad


# ── Parity with the float fold, on the demo households' rates ────────────────────


async def _household_rates(household: str) -> tuple[dict[str, float], dict[str, Decimal]]:
    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)() as session:
            await session.run_sync(demo_data.build_household, household)
            await session.commit()
            return await fx.load_rates(session), await fx.load_quotes(session)
    finally:
        await engine.dispose()


def _fold(amounts: list[Money], rates: dict[str, float]) -> Money:
    """The float fold the unconverted paths run, `sum(to_eur(...))`, rounded once at the end. By the
    one rule, on the float's exact value, as the screen's number format rounds it: so a difference
    is the arithmetic's, not a second rounding rule's."""
    total = sum(fx.to_eur(float(amount.amount), amount.currency, rates) for amount in amounts)
    return money.round_money(Decimal(total), "EUR")


def _spread(seed: int) -> list[int]:
    """Minor amounts: every one from -300 to 300, and 300 drawn across nine orders of magnitude."""
    draw = random.Random(seed)
    return list(range(-300, 301)) + [draw.randint(-(10 ** draw.randint(3, 11)), 10 ** draw.randint(3, 11)) for _ in range(300)]


def _half_cent_ties(code: str, quote: Decimal, steps: int = 20_000) -> Iterator[int]:
    """The amounts of `code`, in minor units, whose value in euros is a half cent exactly — where a
    fold that lands a hair off the half rounds the other way — for the first `steps` odd halves."""
    step = Fraction(quote) * 10 ** minor_exponent(code) / 200
    for odd in range(-steps, steps):
        minor = (2 * odd + 1) * step
        if minor.denominator == 1:
            yield int(minor)


#: How many of the baskets below differ by a cent, measured on 30 September 2026: every one of them
#: for the first reason, none for the second. The reason is asserted per basket, not only counted.
BASKETS_A_CENT_APART = {"nl": 201, "us": 157}


@pytest.mark.asyncio
@pytest.mark.parametrize("household", ["nl", "us"])
async def test_sum_to_base_agrees_with_the_float_fold_to_the_cent_on_the_demo_rates(household: str) -> None:
    """On the rates each demo household seeds, read through `load_quotes` (the demo rows carry no
    quote, so through the recovery):

    ONE CURRENCY AT A TIME the exact conversion and the old fold agree on every amount: a spread of
    901 per currency, and every amount whose euros are a half cent exactly (320 in yen, 1,600 in
    kronor for the Dutch household; the other currencies' quotes make none). There the one rounding
    goes a half away from zero, and the fold, which could land a hair below the half and round
    down, measured to land on it or above it every time.

    BASKETS of two currencies and the euro (40 per pair) agree within a cent. Where they differ, the
    reason is checked for each basket, and it is always the same one: `sum_to_base` rounds each
    currency's total once, as ADR-0045 rules ("per currency total"), so two foreign currencies carry
    two roundings, while the fold rounds its grand total once; the fold equals the exact grand total
    rounded once. The other possible reason, the fold's own double rounding (its float sum off the
    exact grand total across a half cent), occurs in none."""
    rates, quotes = await _household_rates(household)
    foreign = sorted(code for code in quotes if code != "EUR")
    assert len(foreign) >= 6, "the household's rates did not load as quotes; nothing was compared"

    apart: list[tuple[str, int]] = []
    ties = 0
    for code in foreign:
        tie_amounts = list(_half_cent_ties(code, quotes[code]))
        ties += len(tie_amounts)
        for minor in _spread(seed=ord(code[0]) * 3 + len(code)) + tie_amounts:
            amount = from_minor(minor, code)
            exact = fx.sum_to_base([amount], "EUR", quotes)
            assert exact == _one_rounding(_exact_in(amount, "EUR", quotes), "EUR")
            if exact != _fold([amount], rates):
                apart.append((code, minor))
    assert apart == []
    assert ties >= 320, "no amount on a half cent was tried: the ties measure nothing"

    draw = random.Random(1848)
    reasons: dict[str, list[list[Money]]] = {"per currency total": [], "double rounding": []}
    for first in foreign:
        for second in foreign:
            if first >= second:
                continue
            for _ in range(40):
                basket = [from_minor(draw.randint(-(10**7), 10**7), code) for code in (first, second, "EUR")
                          for _ in range(draw.randint(1, 3))]
                exact = fx.sum_to_base(basket, "EUR", quotes)
                fold = _fold(basket, rates)
                assert exact is not None and abs(money.to_minor(exact) - money.to_minor(fold)) <= 1
                if exact == fold:
                    continue
                grand = _one_rounding(sum((_exact_in(a, "EUR", quotes) for a in basket), Fraction(0)), "EUR")
                reasons["per currency total" if fold == grand else "double rounding"].append(basket)
    assert reasons["double rounding"] == []
    assert len(reasons["per currency total"]) == BASKETS_A_CENT_APART[household]
