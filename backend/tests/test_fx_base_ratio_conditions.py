"""The exact ratio, the one rounding and the session's base, condition by condition.

`base_ratio` is what `exact_figures.exact_value` multiplies a currency's total by, so every spread
line and every decision on an exact figure stands on it (#1849); the mutation run of 19 October 2026
left fifteen of its mutants alive, because the files on the money run reach it with the euro and the
dollar's quote of 1.25 alone. Here it gets a coin and its price (above and below one), a quote below
one, a quote and a price of zero, a base that is not the euro, and a base without a quote, each
against `to_base` as well, which rounds the same ratio once. Beside it the same run left alive: a
quote that `to_base` read to fewer digits than it has, `get_base_currency` asking the database again
within one session, a publication of zero in `rates_on`, and the history's upsert naming its columns
in a spelling the table does not have (SQLite takes it, SQLAlchemy warns about it).

The one mutant of that run that changed nothing `base_ratio` returns, `ratio = Fraction(price)` for
`ratio *= Fraction(price)` (the ratio was still 1 on that line), is now the line itself.
"""

from __future__ import annotations

import warnings
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import SAWarning
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.money_minor_triggers import BASE_CURRENCY_CACHE_KEY
from app.services import fx
from tests.conftest import test_engine

DAY = date(2026, 6, 5)


def _m(amount: str, currency: str) -> Money:
    return Money(Decimal(amount), currency)


# ── base_ratio and to_base ───────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("currency", "base", "quotes", "prices", "ratio"),
    [
        # A coin is its price in euros, above one and below one.
        ("BTC", "EUR", {}, {"BTC": Decimal("50000")}, Fraction(50000)),
        ("XYZ", "EUR", {}, {"XYZ": Decimal("0.5")}, Fraction(1, 2)),
        # A quote below one: 0.85 pounds to the euro is 20/17 euro a pound. No euro in the quotes:
        # the euro's quote is 1 by definition, not by lookup.
        ("GBP", "EUR", {"GBP": Decimal("0.85")}, {}, Fraction(20, 17)),
        # A base that is not the euro: the cross rate, the base's quote over the currency's.
        ("USD", "GBP", {"USD": Decimal("1.25"), "GBP": Decimal("0.85")}, {}, Fraction(17, 25)),
        ("EUR", "GBP", {"GBP": Decimal("0.85")}, {}, Fraction(17, 20)),
        # A coin into a base that is not the euro: its price, then the base's quote.
        ("BTC", "USD", {"USD": Decimal("1.25")}, {"BTC": Decimal("2")}, Fraction(5, 2)),
    ],
)
def test_the_ratio_is_the_one_to_base_rounds_once(
    currency: str,
    base: str,
    quotes: dict[str, Decimal],
    prices: dict[str, Decimal],
    ratio: Fraction,
) -> None:
    assert fx.base_ratio(currency, base, quotes, prices) == ratio
    hundred = _m("100", currency)
    expected = Fraction(hundred.amount) * ratio
    assert fx.to_base(hundred, base, quotes, prices) == _m(
        str(round(Decimal(expected.numerator) / Decimal(expected.denominator), 2)), base
    )


@pytest.mark.parametrize(
    ("currency", "base", "quotes", "prices"),
    [
        # A quote of zero is none, and with no price beside it the currency is withheld.
        ("USD", "EUR", {"USD": Decimal("0")}, {}),
        # A price of zero is none.
        ("XYZ", "EUR", {}, {"XYZ": Decimal("0")}),
        # A base the ECB does not quote, or quotes at zero.
        ("USD", "GBP", {"USD": Decimal("1.25")}, {}),
        ("USD", "GBP", {"USD": Decimal("1.25"), "GBP": Decimal("0")}, {}),
        ("EUR", "GBP", {"GBP": Decimal("0")}, {}),
    ],
)
def test_the_ratio_is_withheld_exactly_where_to_base_withholds(
    currency: str, base: str, quotes: dict[str, Decimal], prices: dict[str, Decimal]
) -> None:
    assert fx.base_ratio(currency, base, quotes, prices) is None
    assert fx.to_base(_m("100", currency), base, quotes, prices) is None


def test_a_quote_counts_to_its_last_digit() -> None:
    """A quote just above 2 makes a cent a hair under half a cent: it rounds down. Read to the 28
    digits of Python's default precision it would be 2 exactly, and the cent half of one, rounded
    up: the product of the quote and `per` is formed at the largest precision, never rounded."""
    quotes = {"USD": Decimal("2.00000000000000000000000000001")}

    assert fx.to_base(_m("0.01", "USD"), "EUR", quotes) == _m("0", "EUR")
    assert fx.to_base(_m("0.03", "USD"), "EUR", quotes, per=3) == _m("0", "EUR")


# ── get_base_currency, once per session ──────────────────────────────────────────
async def _selects(work: Callable[[], Awaitable[Any]]) -> tuple[int, Any]:
    """How many SELECTs ``work`` sends."""
    selects = {"n": 0}

    def _on_exec(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        result = await work()
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    return selects["n"], result


async def test_a_session_asks_for_its_base_once(db_session: AsyncSession) -> None:
    db_session.add(AppSetting(key="BASE_CURRENCY", value="usd"))
    await db_session.commit()
    assert BASE_CURRENCY_CACHE_KEY not in db_session.info

    assert await _selects(lambda: fx.get_base_currency(db_session)) == (1, "USD")
    assert db_session.info[BASE_CURRENCY_CACHE_KEY] == "USD"
    assert await _selects(lambda: fx.get_base_currency(db_session)) == (0, "USD")


# ── rates_on and the history's upsert ────────────────────────────────────────────
async def test_a_publication_of_zero_is_no_rate(db_session: AsyncSession) -> None:
    """A stored rate of zero is not a rate, as one below zero is not: the day keeps the current
    one."""
    db_session.add_all(
        [
            ExchangeRate(currency="USD", rate=0.9, source="ecb"),
            ExchangeRateHistory(currency="USD", day=DAY, rate=0.0, source="ecb"),
        ]
    )
    await db_session.flush()

    assert (await fx.rates_on(db_session, DAY))["USD"] == 0.9


async def test_the_upsert_names_the_columns_the_history_has(db_session: AsyncSession) -> None:
    """A second publication of a day replaces the first, rate, quote and source, and SQLAlchemy has
    nothing to warn about: every key of what the upsert sets is a column of the table."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", SAWarning)
        assert await fx._record_history(db_session, {DAY: {"USD": Decimal("1.25")}}) == 1
        assert await fx._record_history(db_session, {DAY: {"USD": Decimal("1.6")}}) == 1
    await db_session.flush()
    db_session.expunge_all()

    rows = (await db_session.execute(select(ExchangeRateHistory))).scalars().all()
    assert [(r.currency, r.day, r.rate, r.quote, r.source) for r in rows] == [
        ("USD", DAY, 0.625, "1.6", "ecb")
    ]
