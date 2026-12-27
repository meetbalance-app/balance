"""The money core (#1846, plan #1811): `Money`, the one rounding rule, dividing and allocating.

The acceptance of #1846, as properties: allocate adds up to the total exactly; a figure is rounded
once and the API offers no second rounding; adding across currencies refuses; to_minor and
from_minor round-trip exactly for EUR, USD, JPY and KWD. Around them, the rules each function
states: a tie goes away from zero, an amount off its currency's grid is refused rather than
rounded, text is read without a float, and a float from the old columns is taken only within 1e-6
of a minor unit of a whole one. Then the readers' side (#1848): a written number read into a
`Decimal`, a JSON answer's amount, and the one float a reader hands unconverted code. At the end,
what a reader enters (#1886, #1870): a currency code ISO 4217 lists, and an amount on its grid.

`app/core/money.py` is in the weekly mutation run (backend/pyproject.toml [tool.mutmut]). Its
first run, 30 September 2026 at eight children, made 305 mutants and this file with
test_money_serializers.py killed all 305; with the readers' side it makes 336, and a run the same
day killed all 336. With the checks of what a reader enters it makes 368, and a run of the core's
mutants on 1 October 2026 killed all 368. Three lines carry `# pragma: no mutate`, because every
mutant of their comparison is equivalent, and each says why at the line:
  * `_half_away_from_zero`'s sign (`numerator < 0` or `<= 0`: at zero both give 0);
  * `allocate`'s sign (a zero total has only zero parts, which negate to themselves);
  * `from_float`'s slack (`off > denominator` or `>=`: a multiple of 10**6 never equals a power
    of two, so the two are never equal).
"""

from __future__ import annotations

import dataclasses
from decimal import ROUND_HALF_UP, Context, Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core import money as core
from app.core.money import (
    CurrencyMismatchError,
    Money,
    NotWholeMinorUnitError,
    Unrounded,
    allocate,
    divide,
    from_float,
    from_minor,
    from_text,
    minor_exponent,
    round_money,
    to_minor,
)

FOUR = ["EUR", "USD", "JPY", "KWD"]
NO_DECIMALS = ["BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG"]
NO_DECIMALS += ["RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"]
THREE_DECIMALS = ["BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"]
UNIT = {"EUR": Decimal("0.01"), "USD": Decimal("0.01"), "JPY": Decimal("1"), "KWD": Decimal("0.001")}
WIDE = Context(prec=200)

# Minor units well past anything a household holds, and past a double's 2**53, so a float slipping
# into the arithmetic shows.
MINOR = st.integers(min_value=-(10**20), max_value=10**20)
CURRENCY = st.sampled_from(FOUR)


def eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


# ── The exponent per currency ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("currency", "exponent"),
    [
        *[(c, 0) for c in NO_DECIMALS],
        *[(c, 3) for c in THREE_DECIMALS],
        ("EUR", 2),
        ("USD", 2),
        ("GBP", 2),
        # A code the table does not list has the default, 2.
        ("XYZ", 2),
    ],
)
def test_the_exponent_comes_from_iso_4217(currency: str, exponent: int) -> None:
    assert minor_exponent(currency) == exponent


@pytest.mark.parametrize("code", ["eur", "EU", "EURO", "E1R", "", " EUR", "EUR ", "ÉUR"])
def test_a_currency_is_three_capital_letters(code: str) -> None:
    with pytest.raises(ValueError, match=r"^a currency is a three-letter ISO 4217 code in capitals$"):
        minor_exponent(code)
    with pytest.raises(ValueError, match=r"^a currency is a three-letter ISO 4217 code in capitals$"):
        Money(Decimal("1"), code)


def test_a_currency_that_is_not_text_is_refused() -> None:
    with pytest.raises(ValueError, match=r"^a currency is a three-letter ISO 4217 code in capitals$"):
        minor_exponent(978)


# ── Money ────────────────────────────────────────────────────────────────────


def test_money_holds_its_amount_on_the_currencys_grid() -> None:
    money = eur("12.3")

    assert money.amount == Decimal("12.30")
    assert str(money.amount) == "12.30"
    assert str(Money(Decimal("12.340"), "EUR").amount) == "12.34"
    assert str(Money(Decimal("5"), "KWD").amount) == "5.000"
    assert str(Money(Decimal("1234"), "JPY").amount) == "1234"
    assert str(Money(Decimal("1.2E+3"), "JPY").amount) == "1200"
    assert money.currency == "EUR"


def test_a_negative_zero_is_zero() -> None:
    assert str(Money(Decimal("-0.00"), "EUR").amount) == "0.00"
    assert str(from_minor(0, "EUR").amount) == "0.00"


@pytest.mark.parametrize(
    ("text", "currency"),
    [("0.001", "EUR"), ("12.345", "USD"), ("1.5", "JPY"), ("0.0001", "KWD"), ("-0.005", "EUR")],
)
def test_an_amount_with_more_decimals_than_its_currency_is_refused_not_rounded(
    text: str, currency: str
) -> None:
    exponent = minor_exponent(currency)
    message = rf"^an amount with more decimals than {currency} has \({exponent}\): round it first$"
    with pytest.raises(ValueError, match=message):
        Money(Decimal(text), currency)


@pytest.mark.parametrize(
    ("amount", "kind"),
    [(12.34, "float"), (12, "int"), (True, "bool"), ("12.34", "str"), (None, "NoneType")],
)
def test_money_takes_a_decimal_and_nothing_else(amount: object, kind: str) -> None:
    with pytest.raises(TypeError, match=f"^an amount is a Decimal, not {kind}$"):
        Money(amount, "EUR")


@pytest.mark.parametrize("amount", ["NaN", "sNaN", "Infinity", "-Infinity"])
def test_money_refuses_a_value_that_is_not_a_number(amount: str) -> None:
    with pytest.raises(ValueError, match=r"^an amount is a finite Decimal$"):
        Money(Decimal(amount), "EUR")


def test_money_is_frozen() -> None:
    money = eur("1.00")

    with pytest.raises(dataclasses.FrozenInstanceError):
        money.amount = Decimal("2.00")


def test_money_is_equal_to_the_same_amount_in_the_same_currency_only() -> None:
    assert eur("1.5") == eur("1.50")
    assert hash(eur("1.5")) == hash(eur("1.50"))
    assert eur("1.00") != Money(Decimal("1.00"), "USD")


# ── Minor units ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "currency", "minor"),
    [
        ("12.34", "EUR", 1234),
        ("-0.05", "EUR", -5),
        ("0", "USD", 0),
        ("1234", "JPY", 1234),
        ("-7", "JPY", -7),
        ("1.234", "KWD", 1234),
        ("-0.001", "KWD", -1),
        ("123456789012345678901234567.89", "EUR", 12345678901234567890123456789),
    ],
)
def test_to_minor_and_from_minor_are_exact(text: str, currency: str, minor: int) -> None:
    money = Money(Decimal(text), currency)

    assert to_minor(money) == minor
    assert type(to_minor(money)) is int
    assert from_minor(minor, currency) == money


@pytest.mark.parametrize(
    ("minor", "kind"), [(12.0, "float"), (True, "bool"), (Decimal("12"), "Decimal"), ("12", "str")]
)
def test_from_minor_takes_a_whole_number(minor: object, kind: str) -> None:
    with pytest.raises(TypeError, match=f"^minor units are an int, not {kind}$"):
        from_minor(minor, "EUR")


@given(minor=MINOR, currency=CURRENCY)
def test_minor_units_round_trip_exactly(minor: int, currency: str) -> None:
    money = from_minor(minor, currency)

    assert to_minor(money) == minor
    assert from_minor(to_minor(money), currency) == money
    assert money.amount == Decimal(minor).scaleb(-minor_exponent(currency), context=WIDE)


# ── The rounding rule ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "currency", "rounded"),
    [
        ("0.125", "EUR", "0.13"),
        ("-0.125", "EUR", "-0.13"),
        ("0.135", "EUR", "0.14"),
        ("0.145", "USD", "0.15"),
        ("0.1249999999", "EUR", "0.12"),
        ("-0.1249999999", "EUR", "-0.12"),
        ("0.005", "EUR", "0.01"),
        ("-0.005", "EUR", "-0.01"),
        ("0.0049", "EUR", "0.00"),
        ("2.5", "JPY", "3"),
        ("-2.5", "JPY", "-3"),
        ("3.5", "JPY", "4"),
        ("0.0005", "KWD", "0.001"),
        ("-1.2345", "KWD", "-1.235"),
        ("12.34", "EUR", "12.34"),
        ("0", "EUR", "0.00"),
    ],
)
def test_a_half_goes_away_from_zero(value: str, currency: str, rounded: str) -> None:
    money = round_money(Decimal(value), currency)

    assert money == Money(Decimal(rounded), currency)


@given(
    whole=st.integers(min_value=0, max_value=10**15),
    currency=CURRENCY,
    negative=st.booleans(),
)
def test_every_half_goes_away_from_zero(whole: int, currency: str, negative: bool) -> None:
    unit = UNIT[currency]
    sign = -1 if negative else 1
    half = WIDE.multiply(Decimal(sign) * (Decimal(whole) + Decimal("0.5")), unit)

    assert to_minor(round_money(half, currency)) == sign * (whole + 1)


@given(
    value=st.decimals(allow_nan=False, allow_infinity=False, places=6, min_value=-(10**12), max_value=10**12),
    currency=CURRENCY,
)
def test_a_figure_is_rounded_once(value: Decimal, currency: str) -> None:
    once = round_money(value, currency)

    # Rounding what is already rounded changes nothing, so a second rounding cannot move a figure.
    assert round_money(once.amount, currency) == once
    # The one rule is Decimal's own ROUND_HALF_UP to the currency's exponent,
    assert once.amount == value.quantize(UNIT[currency], rounding=ROUND_HALF_UP, context=WIDE)
    # and it moves a value by half a minor unit at most.
    assert abs(once.amount - value) <= UNIT[currency] / 2


def test_the_rounding_rule_takes_a_decimal_only() -> None:
    with pytest.raises(TypeError, match="^an amount is a Decimal, not float$"):
        round_money(0.125, "EUR")
    with pytest.raises(TypeError, match="^an amount is a Decimal, not Money$"):
        round_money(eur("0.13"), "EUR")
    with pytest.raises(ValueError, match="^an amount is a finite Decimal$"):
        round_money(Decimal("NaN"), "EUR")


def test_the_api_offers_no_second_rounding() -> None:
    money = eur("10.00")

    # No division operator, no round() of Money, no rounding method: `divide`, `round_money` and
    # `Unrounded.round` are the only ways onto the grid, and each takes what is not on it yet.
    with pytest.raises(TypeError):
        money / 3
    with pytest.raises(TypeError):
        round(money)
    assert not hasattr(money, "round")
    assert not hasattr(money, "quantize")


# ── Multiplying: an exact intermediate, rounded once on purpose ─────────────


def test_a_product_is_unrounded_until_it_is_rounded_once() -> None:
    product = eur("10.00") * Decimal("0.333")

    assert isinstance(product, Unrounded)
    assert product == Unrounded(Decimal("3.33"), "EUR")
    assert product.amount == Decimal("3.33000")
    assert (Decimal("3") * eur("0.05")).amount == Decimal("0.15")
    assert (eur("0.05") * 3).round() == eur("0.15")
    assert (eur("0.01") * Decimal("0.5")).round() == eur("0.01")
    assert (eur("-0.01") * Decimal("0.5")).round() == eur("-0.01")


def test_a_chain_of_products_stays_exact_however_long() -> None:
    rate = Decimal("1.2345678901234567890123456789")
    product = eur("98765432109876543210.99") * rate * rate

    assert product.amount == WIDE.multiply(WIDE.multiply(Decimal("98765432109876543210.99"), rate), rate)
    assert product.currency == "EUR"


def test_unrounded_amounts_add_and_subtract_exactly_within_one_currency() -> None:
    a = eur("1.00") * Decimal("0.3333")
    b = eur("2.00") * Decimal("0.3333")

    assert (a + b).amount == Decimal("0.999900")
    assert (b - a).amount == Decimal("0.3333")
    assert (a + b).round() == eur("1.00")
    with pytest.raises(CurrencyMismatchError):
        a + Money(Decimal("1"), "USD") * 1
    with pytest.raises(CurrencyMismatchError):
        a - Money(Decimal("1"), "USD") * 1
    with pytest.raises(TypeError):
        a + eur("1.00")


@pytest.mark.parametrize(
    ("factor", "kind"), [(1.5, "float"), (True, "bool"), ("2", "str"), (None, "NoneType")]
)
def test_money_multiplies_by_a_decimal_or_an_int_only(factor: object, kind: str) -> None:
    message = f"^a factor is an int or a Decimal, not {kind}$"
    with pytest.raises(TypeError, match=message):
        eur("1.00") * factor
    with pytest.raises(TypeError, match=message):
        (eur("1.00") * 2) * factor


def test_a_factor_that_is_not_a_number_is_refused() -> None:
    with pytest.raises(ValueError, match="^a factor is a finite number$"):
        eur("1.00") * Decimal("NaN")
    with pytest.raises(ValueError, match="^an amount is a finite Decimal$"):
        Unrounded(Decimal("Infinity"), "EUR")
    with pytest.raises(TypeError, match="^an amount is a Decimal, not float$"):
        Unrounded(1.5, "EUR")
    with pytest.raises(ValueError, match=r"^a currency is a three-letter ISO 4217 code in capitals$"):
        Unrounded(Decimal("1"), "eur")


# ── Adding ───────────────────────────────────────────────────────────────────


def test_money_adds_and_subtracts_exactly_within_one_currency() -> None:
    assert eur("0.10") + eur("0.20") == eur("0.30")
    assert eur("0.10") - eur("0.30") == eur("-0.20")
    big = Money(Decimal("123456789012345678901234567.89"), "EUR")
    assert big + eur("0.01") == Money(Decimal("123456789012345678901234567.90"), "EUR")
    assert big - eur("0.01") == Money(Decimal("123456789012345678901234567.88"), "EUR")


@given(a=MINOR, b=MINOR, currencies=st.lists(st.sampled_from(FOUR + ["GBP", "CHF"]), min_size=2, max_size=2, unique=True))
def test_adding_across_currencies_refuses(a: int, b: int, currencies: list[str]) -> None:
    left, right = from_minor(a, currencies[0]), from_minor(b, currencies[1])

    with pytest.raises(CurrencyMismatchError):
        left + right
    with pytest.raises(CurrencyMismatchError):
        left - right


@given(a=MINOR, b=MINOR, currency=CURRENCY)
def test_adding_within_a_currency_is_integer_addition(a: int, b: int, currency: str) -> None:
    assert to_minor(from_minor(a, currency) + from_minor(b, currency)) == a + b
    assert to_minor(from_minor(a, currency) - from_minor(b, currency)) == a - b


def test_the_mismatch_names_both_currencies_and_is_a_value_error() -> None:
    with pytest.raises(
        CurrencyMismatchError, match="^EUR and USD do not add up without a conversion$"
    ) as caught:
        eur("1.00") + Money(Decimal("1.00"), "USD")

    assert isinstance(caught.value, ValueError)


@pytest.mark.parametrize("other", [1, Decimal("1.00"), 1.0])
def test_money_adds_money_only(other: object) -> None:
    with pytest.raises(TypeError):
        eur("1.00") + other
    with pytest.raises(TypeError):
        eur("1.00") - other


# ── Dividing: one rounding ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("amount", "divisor", "share"),
    [
        ("10.00", 3, "3.33"),
        ("20.00", 3, "6.67"),
        ("0.05", 2, "0.03"),
        ("-0.05", 2, "-0.03"),
        ("0.07", 2, "0.04"),
        ("1.00", 1, "1.00"),
        ("100.00", Decimal("4.35"), "22.99"),
        ("-100.00", Decimal("4.35"), "-22.99"),
        ("1.00", Decimal("0.5"), "2.00"),
        ("0.01", 3, "0.00"),
        ("0.02", 3, "0.01"),
    ],
)
def test_divide_rounds_the_exact_quotient_once(amount: str, divisor: int | Decimal, share: str) -> None:
    assert divide(eur(amount), divisor) == eur(share)


def test_divide_takes_an_unrounded_figure_and_rounds_it_once() -> None:
    # A month of 12.34 into a week, 12 / 52 of it: 2.8476..., one rounding at the end.
    assert divide(eur("12.34") * 12, 52) == eur("2.85")
    assert divide(Money(Decimal("1000"), "JPY") * 7, 3) == Money(Decimal("2333"), "JPY")
    assert divide(Money(Decimal("1.000"), "KWD"), 8) == Money(Decimal("0.125"), "KWD")
    assert divide(Money(Decimal("1.000"), "KWD"), 16) == Money(Decimal("0.063"), "KWD")


@given(minor=MINOR, divisor=st.integers(min_value=1, max_value=10**6), currency=CURRENCY)
def test_divide_is_the_rounding_rule_on_the_exact_quotient(minor: int, divisor: int, currency: str) -> None:
    money = from_minor(minor, currency)
    exact = WIDE.divide(money.amount, Decimal(divisor))

    assert divide(money, divisor) == round_money(exact, currency)


@pytest.mark.parametrize("divisor", [0, -3, Decimal("0"), Decimal("-1.5")])
def test_divide_needs_a_divisor_above_zero(divisor: int | Decimal) -> None:
    with pytest.raises(ValueError, match="^a divisor is above zero$"):
        divide(eur("1.00"), divisor)


@pytest.mark.parametrize(
    ("divisor", "kind"), [(2.0, "float"), (True, "bool"), ("2", "str"), (None, "NoneType")]
)
def test_divide_takes_an_int_or_a_decimal_divisor(divisor: object, kind: str) -> None:
    with pytest.raises(TypeError, match=f"^a factor is an int or a Decimal, not {kind}$"):
        divide(eur("1.00"), divisor)


def test_divide_refuses_a_divisor_that_is_not_a_number() -> None:
    with pytest.raises(ValueError, match="^a factor is a finite number$"):
        divide(eur("1.00"), Decimal("Infinity"))


# ── Allocating: the parts add up to the total ────────────────────────────────


@pytest.mark.parametrize(
    ("total", "weights", "parts"),
    [
        # Three equal parts: the cent left over goes to the first (a tie goes to the earlier part).
        ("10.00", [1, 1, 1], ["3.34", "3.33", "3.33"]),
        ("0.05", [1, 2], ["0.02", "0.03"]),
        ("0.05", [2, 1], ["0.03", "0.02"]),
        ("0.02", [1, 1, 1], ["0.01", "0.01", "0.00"]),
        # A debit splits like its credit, mirrored.
        ("-10.00", [1, 1, 1], ["-3.34", "-3.33", "-3.33"]),
        ("-0.05", [1, 2], ["-0.02", "-0.03"]),
        # A zero weight gets nothing, and the parts still add up.
        ("1.00", [0, 1, 0, 2], ["0.00", "0.33", "0.00", "0.67"]),
        # Decimal weights: a half and two quarters.
        ("0.03", [Decimal("0.5"), Decimal("0.25"), Decimal("0.25")], ["0.01", "0.01", "0.01"]),
        ("100.00", [Decimal("0.1"), 3], ["3.23", "96.77"]),
        # The largest remainder takes the unit, wherever it stands.
        ("1.00", [3, 3, 4], ["0.30", "0.30", "0.40"]),
        ("0.03", [4, 1], ["0.02", "0.01"]),
        ("0.10", [5, 1, 1], ["0.07", "0.02", "0.01"]),
        # Equal remainders: the earlier part takes the unit.
        ("0.10", [1, 5, 1], ["0.02", "0.07", "0.01"]),
        ("0.10", [1, 1, 5], ["0.02", "0.01", "0.07"]),
        ("0.00", [1, 1], ["0.00", "0.00"]),
        ("7.00", [1], ["7.00"]),
    ],
)
def test_allocate_by_the_largest_remainder(total: str, weights: list[int | Decimal], parts: list[str]) -> None:
    assert allocate(eur(total), weights) == [eur(p) for p in parts]


def test_allocate_keeps_the_currency() -> None:
    assert allocate(Money(Decimal("10"), "JPY"), [1, 1, 1]) == [
        Money(Decimal("4"), "JPY"),
        Money(Decimal("3"), "JPY"),
        Money(Decimal("3"), "JPY"),
    ]
    assert allocate(Money(Decimal("0.010"), "KWD"), [1, 2]) == [
        Money(Decimal("0.003"), "KWD"),
        Money(Decimal("0.007"), "KWD"),
    ]


WEIGHT = st.one_of(
    st.integers(min_value=0, max_value=10**6),
    st.decimals(min_value=0, max_value=10**4, places=3, allow_nan=False, allow_infinity=False),
)


@given(minor=MINOR, weights=st.lists(WEIGHT, min_size=1, max_size=20), currency=CURRENCY)
def test_allocate_adds_up_to_the_total_exactly(minor: int, weights: list[int | Decimal], currency: str) -> None:
    if not any(weights):
        weights = [*weights, 1]
    total = from_minor(minor, currency)

    parts = allocate(total, weights)

    assert len(parts) == len(weights)
    assert all(part.currency == currency for part in parts)
    assert sum(to_minor(part) for part in parts) == minor
    # Each part is its exact share rounded down or up by less than one minor unit,
    whole = sum(Decimal(w) for w in weights)
    for part, weight in zip(parts, weights, strict=True):
        share = WIDE.divide(WIDE.multiply(Decimal(minor), Decimal(weight)), whole)
        assert abs(to_minor(part) - share) < 1
        # and a zero weight gets nothing.
        if weight == 0:
            assert to_minor(part) == 0
    # A debit splits like its credit, mirrored.
    assert [to_minor(p) for p in allocate(from_minor(-minor, currency), weights)] == [-to_minor(p) for p in parts]


def test_allocate_needs_a_weight_above_zero() -> None:
    with pytest.raises(ValueError, match="^allocate needs at least one weight$"):
        allocate(eur("1.00"), [])
    with pytest.raises(ValueError, match="^allocate needs a weight above zero$"):
        allocate(eur("1.00"), [0, Decimal("0")])
    with pytest.raises(ValueError, match="^allocate takes no weight below zero$"):
        allocate(eur("1.00"), [2, -1])
    with pytest.raises(ValueError, match="^a factor is a finite number$"):
        allocate(eur("1.00"), [Decimal("NaN")])


@pytest.mark.parametrize(
    ("weight", "kind"), [(0.5, "float"), (True, "bool"), ("1", "str"), (None, "NoneType")]
)
def test_allocate_takes_int_or_decimal_weights(weight: object, kind: str) -> None:
    with pytest.raises(TypeError, match=f"^a factor is an int or a Decimal, not {kind}$"):
        allocate(eur("1.00"), [1, weight])


# ── Reading text ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("text", "currency", "amount"),
    [
        ("12.34", "EUR", "12.34"),
        ("-0.50", "EUR", "-0.50"),
        ("+3.1", "EUR", "3.10"),
        (" 7 ", "EUR", "7.00"),
        ("0.29", "EUR", "0.29"),
        ("1.15", "USD", "1.15"),
        ("12.340", "EUR", "12.34"),
        ("1234", "JPY", "1234"),
        ("1.234", "KWD", "1.234"),
        ("90071992547409.93", "EUR", "90071992547409.93"),
    ],
)
def test_from_text_reads_the_decimal_as_written(text: str, currency: str, amount: str) -> None:
    money = from_text(text, currency)

    assert money == Money(Decimal(amount), currency)
    assert str(money.amount) == str(Money(Decimal(amount), currency).amount)


@pytest.mark.parametrize(
    "text", ["", " ", "abc", "1e3", "1E-2", "12,34", "1 234.00", "NaN", "Infinity", ".5", "5.", "--1", "١٢", "€12.34"]
)
def test_from_text_reads_a_plain_decimal_only(text: str) -> None:
    with pytest.raises(ValueError, match="^not a plain decimal amount$"):
        from_text(text, "EUR")


def test_from_text_refuses_more_decimals_than_the_currency_has() -> None:
    with pytest.raises(ValueError, match="more decimals than"):
        from_text("12.345", "EUR")
    with pytest.raises(ValueError, match="more decimals than"):
        from_text("12.5", "JPY")


@given(minor=MINOR, currency=CURRENCY)
def test_text_round_trips_exactly(minor: int, currency: str) -> None:
    money = from_minor(minor, currency)

    assert from_text(format(money.amount, "f"), currency) == money


# ── Reading a float from the old columns ─────────────────────────────────────


@pytest.mark.parametrize(
    ("value", "currency", "minor"),
    [
        (0.1 + 0.2, "EUR", 30),
        (0.30000000000000004, "EUR", 30),
        (12.34, "EUR", 1234),
        (-12.34, "EUR", -1234),
        (1234.0, "JPY", 1234),
        (-7.0, "JPY", -7),
        (1.234, "KWD", 1234),
        (0.0, "EUR", 0),
        (-0.0, "EUR", 0),
        (12, "EUR", 1200),
        # 0.9e-6 of a cent off a whole cent: float noise, taken.
        (0.120000009, "EUR", 12),
        (-0.120000009, "EUR", -12),
        (123456.78, "USD", 12345678),
    ],
)
def test_from_float_takes_a_value_within_a_millionth_of_a_minor_unit(value: float, currency: str, minor: int) -> None:
    money = from_float(value, currency)

    assert to_minor(money) == minor
    assert money.currency == currency


@pytest.mark.parametrize(
    ("value", "currency"),
    [
        (0.305, "EUR"),
        (-0.305, "EUR"),
        (12.345, "EUR"),
        (0.125, "EUR"),
        (1234.5, "JPY"),
        (1.2345, "KWD"),
        # 1.1e-6 of a cent off a whole cent: more than float noise, refused.
        (0.120000011, "EUR"),
        (-0.120000011, "EUR"),
        (0.119999989, "EUR"),
    ],
)
def test_from_float_refuses_a_value_off_a_whole_minor_unit(value: float, currency: str) -> None:
    message = f"^a float more than 1e-6 of a minor unit from a whole minor unit of {currency}$"
    with pytest.raises(NotWholeMinorUnitError, match=message) as caught:
        from_float(value, currency)

    assert isinstance(caught.value, ValueError)
    # The message names no amount: it may reach a log (backend/app/core/redaction.py).
    assert str(abs(value)) not in str(caught.value)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_from_float_refuses_a_value_that_is_not_a_number(value: float) -> None:
    with pytest.raises(ValueError, match="^a float amount is finite$"):
        from_float(value, "EUR")


@pytest.mark.parametrize(
    ("value", "kind"), [(True, "bool"), (Decimal("1.00"), "Decimal"), ("1.00", "str"), (None, "NoneType")]
)
def test_from_float_takes_a_float_or_an_int(value: object, kind: str) -> None:
    with pytest.raises(TypeError, match=f"^from_float takes a float, not {kind}$"):
        from_float(value, "EUR")


@given(minor=st.integers(min_value=-(10**9), max_value=10**9), currency=CURRENCY)
def test_every_float_of_a_whole_minor_unit_is_taken_as_that_unit(minor: int, currency: str) -> None:
    # What the float columns hold: the nearest double to a whole number of minor units. A double
    # holds that within a millionth of a minor unit up to 2**27 of a two-decimal currency, 2**24 of
    # a three-decimal one and 2**33 of one without decimals; 10**9 minor units is inside all three.
    value = float(Decimal(minor).scaleb(-minor_exponent(currency)))

    assert to_minor(from_float(value, currency)) == minor


def test_a_whole_cent_past_what_a_double_holds_that_closely_is_refused() -> None:
    # 268,435,456.03 is a whole cent, and its nearest double lies 2.9e-6 of a cent from it. The
    # check does not guess which cent was meant: #1847's migration stops and names the column.
    with pytest.raises(NotWholeMinorUnitError):
        from_float(268435456.03, "EUR")
    assert to_minor(from_float(134217728.01, "EUR")) == 13421772801


# ── The readers' side (#1848): an amount as it arrives, and the float unconverted code gets ──
# A reader reads the text into a `Decimal`, exactly and on no currency's grid yet, and hands code
# that ADR-0003 still governs one float, through `to_float_for_unconverted`. That float is the one
# `float()` of the same text gave: both are the double nearest to the decimal.

WRITTEN = [
    ("12.34", "12.34"),
    ("-0.50", "-0.5"),
    ("+3.1", "3.1"),
    (" 7 ", "7"),
    ("0.1", "0.1"),
    ("0.2", "0.2"),
    ("0.30", "0.3"),
    ("1.005", "1.005"),
    ("2.675", "2.675"),
    ("1234567.89", "1234567.89"),
    ("-0.01", "-0.01"),
    ("99999999.99", "99999999.99"),
    ("12.345", "12.345"),
    (".5", "0.5"),
    ("-.5", "-0.5"),
    ("5.", "5"),
    ("1e5", "100000"),
    ("1.5E+05", "150000"),
    ("25e-3", "0.025"),
    ("-0", "0"),
]


@pytest.mark.parametrize(("text", "amount"), [*WRITTEN, ("9" * 400, "9" * 400)])
def test_decimal_from_text_reads_a_written_number_exactly(text: str, amount: str) -> None:
    value = core.decimal_from_text(text)

    assert type(value) is Decimal
    assert value == Decimal(amount)


@pytest.mark.parametrize(
    "text",
    ["", " ", ".", "+", "-.", "e5", ".e5", "1e", "1e+", "abc", "12,34", "1 234.00", "NaN", "nan",
     "-Infinity", "inf", "sNaN", "--1", "+-1", "1_000", "١٢", "€12.34", "0x10", "12.30-",
     # An exponent past what a Decimal holds: `Decimal()` raises its own InvalidOperation there.
     "1e-99999999999999999999999", "0e99999999999999999999999"],
)
def test_decimal_from_text_reads_a_written_number_only(text: str) -> None:
    with pytest.raises(ValueError, match="^not a plain decimal amount$"):
        core.decimal_from_text(text)


@pytest.mark.parametrize(
    ("value", "amount"),
    [
        ("12.34", "12.34"),
        (" -0.10 ", "-0.1"),
        (12, "12"),
        (-7, "-7"),
        (0, "0"),
        # A number the JSON parser made a float of is read as the shortest decimal that reads back
        # as that float: the digits the answer wrote, whenever it wrote seventeen or fewer.
        (0.1, "0.1"),
        (12.5, "12.5"),
        (1234567.89, "1234567.89"),
        (-0.01, "-0.01"),
        (1e16, "1E+16"),
        (Decimal("12.345"), "12.345"),
        (Decimal("-0.10"), "-0.1"),
    ],
)
def test_decimal_from_json_reads_text_a_whole_number_or_a_parsed_number(value: object, amount: str) -> None:
    read = core.decimal_from_json(value)

    assert type(read) is Decimal
    assert read == Decimal(amount)


@pytest.mark.parametrize(
    ("value", "error", "message"),
    [
        (True, TypeError, "an amount is text or a number, not bool"),
        (False, TypeError, "an amount is text or a number, not bool"),
        (None, TypeError, "an amount is text or a number, not NoneType"),
        ([], TypeError, "an amount is text or a number, not list"),
        ({"amount": "1"}, TypeError, "an amount is text or a number, not dict"),
        (b"12.34", TypeError, "an amount is text or a number, not bytes"),
        ("nan", ValueError, "not a plain decimal amount"),
        ("12,34", ValueError, "not a plain decimal amount"),
        (float("nan"), ValueError, "a float amount is finite"),
        (float("inf"), ValueError, "a float amount is finite"),
        (float("-inf"), ValueError, "a float amount is finite"),
        (Decimal("NaN"), ValueError, "an amount is a finite Decimal"),
        (Decimal("-Infinity"), ValueError, "an amount is a finite Decimal"),
    ],
)
def test_decimal_from_json_refuses_what_is_no_finite_amount(
    value: object, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=f"^{message}$"):
        core.decimal_from_json(value)


@pytest.mark.parametrize(("text", "amount"), WRITTEN)
def test_the_float_handed_on_is_the_float_of_the_same_text(text: str, amount: str) -> None:
    handed_on = core.to_float_for_unconverted(core.decimal_from_text(text))

    assert type(handed_on) is float
    # repr tells every double apart, -0.0 from 0.0 included: the same float, not a close one.
    assert repr(handed_on) == repr(float(text))


@given(
    value=st.decimals(allow_nan=False, allow_infinity=False, min_value=-(10**15), max_value=10**15),
    style=st.sampled_from(["f", "e"]),
)
def test_any_written_decimal_reaches_the_float_its_text_gives(value: Decimal, style: str) -> None:
    text = format(value, style)

    assert core.decimal_from_text(text) == value
    assert repr(core.to_float_for_unconverted(core.decimal_from_text(text))) == repr(float(text))


@pytest.mark.parametrize("text", ["1e309", "-1e309", "9" * 400, "1e999"])
def test_an_amount_past_what_a_float_holds_is_refused_not_made_infinite(text: str) -> None:
    with pytest.raises(ValueError, match="^an amount past what a float holds$"):
        core.to_float_for_unconverted(core.decimal_from_text(text))


def test_the_largest_float_is_handed_on_and_one_too_small_for_a_float_is_zero() -> None:
    assert core.to_float_for_unconverted(Decimal("1.7976931348623157e308")) == 1.7976931348623157e308
    assert repr(core.to_float_for_unconverted(Decimal("-1e-400"))) == "-0.0"


@pytest.mark.parametrize(
    ("value", "error"),
    [
        (0.1, TypeError),
        ("0.1", TypeError),
        (1, TypeError),
        (Decimal("NaN"), ValueError),
        (Decimal("Infinity"), ValueError),
    ],
)
def test_only_a_finite_decimal_is_handed_on(value: Any, error: type[Exception]) -> None:
    with pytest.raises(error):
        core.to_float_for_unconverted(value)


# ── What a reader enters (#1886, #1870): a currency that exists, an amount on its grid ────────
# The write routes check both here (`schemas/currency.py`); test_currency_entry.py and
# test_amount_on_grid.py hold them route by route.


@pytest.mark.parametrize("text", ["XYZ", "€€€", "BTC", "X1Y", "EU", "EURO", "XTS", "XXX", "XAU", "CLF", "", "e ur"])
def test_a_code_iso_does_not_list_is_refused_and_named(text: str) -> None:
    with pytest.raises(core.UnknownCurrencyError, match="is not an ISO 4217 currency code") as refusal:
        core.currency_code(text)
    assert str(refusal.value) == f"{text} is not an ISO 4217 currency code"


@pytest.mark.parametrize("value", [None, 978, b"EUR"])
def test_a_code_that_is_no_text_is_refused(value: Any) -> None:
    with pytest.raises(core.UnknownCurrencyError):
        core.currency_code(value)


@pytest.mark.parametrize(("text", "code"), [("eur", "EUR"), (" usd ", "USD"), ("Kwd", "KWD"), ("JPY", "JPY")])
def test_lower_case_is_taken_in_capitals(text: str, code: str) -> None:
    assert core.currency_code(text) == code


def test_every_exponent_the_core_knows_is_a_listed_code() -> None:
    """The grid table and the list are one standard: a code with a 0 or a 3 is a code one may enter."""
    assert set(core._MINOR_EXPONENTS) <= core.ISO_4217
    assert not {"CLF", "UYW", "XAU", "XAG", "XPD", "XPT", "XDR", "XTS", "XXX"} & core.ISO_4217


GRID = [("EUR", 12.345, 12.34), ("JPY", 1200.5, 1200), ("KWD", 1.2345, 1.234)]


@pytest.mark.parametrize(("currency", "off", "on"), GRID)
def test_an_amount_off_its_grid_is_refused_and_one_on_it_taken(currency: str, off: float, on: float) -> None:
    with pytest.raises(ValueError, match=f"more decimals than {currency} has"):
        core.check_on_grid(off, currency)
    assert core.check_on_grid(on, currency) is None


@pytest.mark.parametrize("value", [0.1 + 0.2, 1e-7, 2.675000001])
def test_the_digits_json_carried_decide_not_a_tolerance(value: float) -> None:
    """A figure is read as the digits it was written with: thirty cents and a sliver is not thirty
    cents. A client that adds floats rounds before it sends (the split editor does)."""
    with pytest.raises(ValueError, match="more decimals than EUR has"):
        core.check_on_grid(value, "EUR")


@pytest.mark.parametrize("value", [123456789012.34, -0.01, 0.0, 1e20, 7])
def test_a_large_whole_or_negative_amount_on_the_grid_is_taken(value: float) -> None:
    core.check_on_grid(value, "EUR")
