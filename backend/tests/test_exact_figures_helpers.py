"""The shared helpers the exact-money slices build on (#1849, #1850; wave 0 of the night plan).

  * `exact_figures.conversion(db)` and `conversion_on(db, day)`: the base, the ECB's quotes and the
    coins' prices, read once from the exact columns, as `fx.to_base` and `money_agg`'s exact
    functions take them; a rate that is neither a quote nor a coin's price converts nothing.
  * `exact_figures.read` passes a `Money` of its currency through, where it used to answer None
    (`from_unconverted` swallowed the TypeError), and refuses one of another currency.
  * `exact_figures.json_numbers` turns every `Money` in a structure into the JSON number
    `MoneyNumber` sends, for what leaves Python as JSON outside a schema, and refuses an `Unrounded`.
  * `BaseCurrency.quotes` and `.conversion` (conftest): what a test on both bases passes to the
    exact functions.
"""

from __future__ import annotations

import json
import math
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import CurrencyMismatchError, Money, Unrounded, from_minor
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.services import exact_figures, fx
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

DAY = date(2026, 3, 13)


def _money(text: str, currency: str) -> Money:
    return Money(Decimal(text), currency)


def _ecb(currency: str, quote: str) -> ExchangeRate:
    return ExchangeRate(currency=currency, rate=1.0 / float(quote), quote=quote, source="ecb")


# -- conversion(db) and conversion_on(db, day) ----------------------------------------------------


async def test_conversion_is_the_quotes_and_the_coins_prices(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add_all([
        _ecb("USD", str(USD_QUOTE)),
        _ecb("GBP", "0.846"),
        # A coin's price in euros, which no quote is the inverse of: a price on both sides.
        ExchangeRate(currency="BTC", rate=58234.12, quote=None, source="coingecko"),
    ])
    await db_session.commit()

    conversion = await exact_figures.conversion(db_session)

    base, quotes, coin_prices = conversion
    assert base == base_currency.code
    assert quotes == {"EUR": Decimal(1), "USD": USD_QUOTE, "GBP": Decimal("0.846")}
    assert coin_prices == {"BTC": Decimal("58234.12")}
    one_coin = fx.to_base(_money("1", "BTC"), *conversion)
    assert one_coin == fx.to_base(_money("58234.12", "EUR"), *conversion)


async def test_conversion_on_a_day_is_that_days_quotes(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add_all([
        _ecb("USD", "1.0850"),
        _ecb("GBP", "0.846"),
        ExchangeRate(currency="BTC", rate=58234.12, quote=None, source="coingecko"),
        # The publication before DAY, one on DAY for another currency, and one after DAY.
        ExchangeRateHistory(currency="USD", day=date(2026, 3, 12), rate=1.0 / 1.0912, quote="1.0912", source="ecb"),
        ExchangeRateHistory(currency="GBP", day=DAY, rate=1.0 / 0.851, quote="0.851", source="ecb"),
        ExchangeRateHistory(currency="USD", day=date(2026, 3, 16), rate=1.0 / 1.0999, quote="1.0999", source="ecb"),
    ])
    await db_session.commit()

    conversion = await exact_figures.conversion_on(db_session, DAY)

    assert conversion.base == base_currency.code
    assert conversion.quotes == {
        "EUR": Decimal(1), "USD": Decimal("1.0912"), "GBP": Decimal("0.851"),
    }
    assert conversion.coin_prices == {"BTC": Decimal("58234.12")}
    # Today's conversion is today's rows, not the day's.
    assert (await exact_figures.conversion(db_session)).quotes["USD"] == Decimal("1.0850")


async def test_a_coin_whose_price_reads_back_as_a_quote_converts_at_its_price(
    db_session: AsyncSession,
) -> None:
    # 0.5 euro a coin is the inverse of a quote of 2; the exact columns hold it as the price it is.
    db_session.add(ExchangeRate(currency="ADA", rate=0.5, quote=None, source="coingecko"))
    await db_session.commit()

    exact = await exact_figures.conversion(db_session)

    assert exact.coin_prices == {"ADA": Decimal("0.5")}
    assert "ADA" not in exact.quotes
    for amount, euros in (("1", "0.50"), ("0.01", "0.01"), ("12345.67", "6172.84"), ("-3.33", "-1.67")):
        assert fx.to_base(_money(amount, "ADA"), *exact) == _money(euros, "EUR")


async def test_a_rate_that_is_neither_a_quote_nor_a_coins_price_is_withheld(
    db_session: AsyncSession,
) -> None:
    # A row a test or an old import wrote as euros per unit with no quote and no price source: the
    # exact columns hold no figure for it, so a conversion of it is withheld (`fx.load_quotes`).
    db_session.add(ExchangeRate(currency="CHF", rate=1.17, quote=None, source="manual"))
    await db_session.commit()

    exact = await exact_figures.conversion(db_session)

    assert "CHF" not in exact.quotes
    assert "CHF" not in exact.coin_prices
    assert fx.to_base(_money("10", "CHF"), *exact) is None


async def test_both_bases_name_the_conversion_their_database_reads(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db_session.commit()

    assert base_currency.quotes == {"EUR": Decimal(1), "USD": USD_QUOTE}
    assert await exact_figures.conversion(db_session) == base_currency.conversion
    assert await exact_figures.conversion_on(db_session, DAY) == base_currency.conversion
    # A euro figure in the base, the exact way, is what `of` says it is.
    in_base = fx.to_base(_money("12.34", "EUR"), *base_currency.conversion)
    assert in_base is not None and float(in_base.amount) == base_currency.of(12.34)


# -- read ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("figure", "currency"),
    [("12.34", "EUR"), ("-0.01", "USD"), ("0", "EUR"), ("1234", "JPY"), ("-1.234", "KWD")],
)
def test_read_passes_a_money_of_its_currency_through(figure: str, currency: str) -> None:
    money = _money(figure, currency)

    assert exact_figures.read(money, currency) is money
    assert exact_figures.stored(None, money, currency) is money
    assert exact_figures.total([money, money], currency) == money + money


def test_read_refuses_a_money_of_another_currency() -> None:
    with pytest.raises(CurrencyMismatchError, match="USD"):
        exact_figures.read(_money("12.34", "USD"), "EUR")
    with pytest.raises(CurrencyMismatchError):
        exact_figures.total([_money("1", "EUR"), _money("1", "JPY")], "EUR")


def test_read_refuses_an_unrounded_figure() -> None:
    # A product not yet rounded is no figure: read once, it would round a second time unseen.
    with pytest.raises(TypeError, match="round"):
        exact_figures.read(_money("1.00", "EUR") * Decimal("0.5"), "EUR")


@pytest.mark.parametrize(
    ("value", "currency", "expected"),
    [
        (12.34, "EUR", "12.34"),
        (0.1 + 0.2, "EUR", "0.30"),
        (0.125, "EUR", "0.13"),
        (-0.125, "EUR", "-0.13"),
        (1234.5, "JPY", "1235"),
        (1.2345, "KWD", "1.235"),
        (7, "USD", "7.00"),
    ],
)
def test_read_still_reads_a_float_once_onto_the_grid(value: float, currency: str, expected: str) -> None:
    assert exact_figures.read(value, currency) == _money(expected, currency)


@pytest.mark.parametrize("withheld", [None, math.nan, math.inf])
def test_read_still_withholds_a_withheld_float(withheld: float | None) -> None:
    assert exact_figures.read(withheld, "EUR") is None


# -- json_numbers ----------------------------------------------------------------------------------


def test_json_numbers_turns_every_money_into_the_number_money_number_sends() -> None:
    held = {
        "total": _money("12.30", "EUR"),
        "withheld": None,
        "lines": [_money("0.10", "EUR"), _money("-7", "JPY"), {"deep": _money("1.234", "KWD")}],
        "pair": (_money("0.29", "USD"), "text"),
        "count": 3,
        "share": 0.25,
        "label": "groceries",
    }

    numbers = exact_figures.json_numbers(held)

    assert numbers == {
        "total": 12.3,
        "withheld": None,
        "lines": [0.1, -7.0, {"deep": 1.234}],
        "pair": [0.29, "text"],
        "count": 3,
        "share": 0.25,
        "label": "groceries",
    }
    # Read back as decimals, the numbers ARE the amounts, as `MoneyNumber` sends them.
    back = json.loads(json.dumps(numbers), parse_float=Decimal)
    assert back["total"] == Decimal("12.30")
    assert back["lines"][2]["deep"] == Decimal("1.234")
    assert held["total"] == _money("12.30", "EUR"), "the structure handed in is left as it was"


def test_json_numbers_refuses_an_unrounded_figure_anywhere() -> None:
    unrounded = _money("1.00", "EUR") * Decimal("0.333")
    assert isinstance(unrounded, Unrounded)

    for held in (unrounded, {"a": unrounded}, [1, [unrounded]], ("x", {"b": unrounded})):
        with pytest.raises(TypeError, match="round"):
            exact_figures.json_numbers(held)


def test_json_numbers_refuses_an_amount_a_json_number_cannot_carry() -> None:
    with pytest.raises(ValueError, match="JSON number"):
        exact_figures.json_numbers({"total": _money("90071992547409.93", "EUR")})


def test_json_numbers_leaves_what_holds_no_money_as_it_is() -> None:
    plain = {"a": [1, 2.5, None, "x"], "b": {"c": True}}
    assert exact_figures.json_numbers(plain) == plain
    assert exact_figures.json_numbers(from_minor(5, "EUR")) == 0.05
