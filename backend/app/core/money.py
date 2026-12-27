"""The money core (#1846, plan #1811): an amount with its currency, exact, and one rounding rule.

THE MONEY PATHS COMPUTE WITH IT (#1848, #1849). The readers — the statement files, the bank feeds,
the receipts and the crypto prices — read an amount's text into a `Decimal` here
(`decimal_from_text`, `decimal_from_json`). `fx` reads the ECB's quotes with the same functions,
recovers a quote from a stored rate with `quote_from_rate`, and converts into the installation's
base with `divide` (`fx.to_base`, `fx.sum_to_base`). The money paths #1849 converted — `money_agg`
first, then the balances, net worth, cash flow, the envelopes, the recurring sets, the forecast,
Insights, the report builder, the copilot and the endpoints over them — sum the minor-unit columns
#1847 added into `Money` and fold each currency's total into the base once. Where a figure still
meets code that computes with floats, and on the wire until #1850 puts `Money` on the schemas, it
goes through `to_float_for_unconverted`; until the contract step (#1852) ADR-0003's rules hold on
what is not converted. The write routes check a currency a reader enters against `ISO_4217`
(`currency_code`, #1886) and an amount against its currency's grid (`check_on_grid`, #1870) here.

THE RULES IT HOLDS.
  * An amount is a `Decimal` with its currency (`Money`), never a float, and on its currency's
    grid: an amount with more decimals than the currency has is refused, not rounded.
  * The grid is the minor-unit exponent of ISO 4217: 2, unless `_MINOR_EXPONENTS` says 0 or 3.
  * Adding and subtracting are exact and within one currency; a second currency raises
    `CurrencyMismatchError`.
  * Rounding is commercial, a half away from zero (what `ROUND_HALF_UP` does on a `Decimal`), to
    the currency's exponent, once per figure. `_half_away_from_zero` is the only code that rounds,
    reached through `round_money`, `divide` and `Unrounded.round`. Each takes what is not on the
    grid yet and returns `Money`, which has no rounding of its own; rounding an amount already on
    the grid returns it unchanged, so a second rounding cannot move a figure.
  * `Money` times a `Decimal` or an `int` is `Unrounded`: the exact product, which becomes
    `Money` only through its one `round()`. It does not mix with `Money`.
  * `allocate` splits a total into parts that add up to it exactly.

Every step is integer or exact `Decimal` arithmetic, so no decimal context, its precision or its
rounding, can change a result. Stdlib only.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import (
    MAX_EMAX,
    MAX_PREC,
    MIN_EMIN,
    Context,
    Decimal,
    Inexact,
    InvalidOperation,
    Overflow,
    Rounded,
)
from typing import TypeVar

#: The ISO 4217 currencies whose minor unit is not a hundredth; every other code has 2.
#: `frontend/src/lib/money.ts` holds the same table, and its test reads this one.
_MINOR_EXPONENTS: dict[str, int] = {
    "BIF": 0, "CLP": 0, "DJF": 0, "GNF": 0, "ISK": 0, "JPY": 0, "KMF": 0, "KRW": 0, "PYG": 0,
    "RWF": 0, "UGX": 0, "UYI": 0, "VND": 0, "VUV": 0, "XAF": 0, "XOF": 0, "XPF": 0,
    "BHD": 3, "IQD": 3, "JOD": 3, "KWD": 3, "LYD": 3, "OMR": 3, "TND": 3,
}

#: THE CURRENCIES AN AMOUNT CAN BE ENTERED IN (#1886): ISO 4217 list one, the current currency and
#: funds codes, as its maintenance agency (SIX Financial Information) published it on 17 September
#: 2026, less fifteen codes. Thirteen have no minor unit and so no grid: the metals (XAG, XAU, XPD,
#: XPT), the bond-market units (XBA to XBD), XDR, XSU and XUA, and XTS and XXX, which the standard
#: keeps for testing and for "no currency". Two have four decimals (CLF, UYW), which the minor-unit
#: columns' triggers (#1847) do not hold. Every code here has its ISO exponent: `_MINOR_EXPONENTS`
#: lists each that is not 2, and `test_currency_entry.py` holds the two tables together. A code
#: the standard withdraws (BGN with Bulgaria's euro) stays readable on the rows that carry it; only
#: a new entry is refused.
ISO_4217: frozenset[str] = frozenset({
    "AED", "AFN", "ALL", "AMD", "AOA", "ARS", "AUD", "AWG", "AZN", "BAM", "BBD", "BDT", "BHD",
    "BIF", "BMD", "BND", "BOB", "BOV", "BRL", "BSD", "BTN", "BWP", "BYN", "BZD", "CAD", "CDF",
    "CHE", "CHF", "CHW", "CLP", "CNY", "COP", "COU", "CRC", "CUP", "CVE", "CZK", "DJF", "DKK",
    "DOP", "DZD", "EGP", "ERN", "ETB", "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD",
    "GNF", "GTQ", "GYD", "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR", "IQD", "IRR", "ISK",
    "JMD", "JOD", "JPY", "KES", "KGS", "KHR", "KMF", "KPW", "KRW", "KWD", "KYD", "KZT", "LAK",
    "LBP", "LKR", "LRD", "LSL", "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU",
    "MUR", "MVR", "MWK", "MXN", "MXV", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR", "NZD",
    "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR", "RON", "RSD", "RUB", "RWF",
    "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP", "SLE", "SOS", "SRD", "SSP", "STN", "SVC",
    "SYP", "SZL", "THB", "TJS", "TMT", "TND", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "UGX",
    "USD", "USN", "UYI", "UYU", "UZS", "VED", "VES", "VND", "VUV", "WST", "XAD", "XAF", "XCD",
    "XCG", "XOF", "XPF", "YER", "ZAR", "ZMW", "ZWG",
})

_CODE = re.compile(r"[A-Z]{3}")
_PLAIN_DECIMAL = re.compile(r"[+-]?[0-9]+(\.[0-9]+)?")
#: A number as a statement or a bank writes it (#1848): the finite decimals `float()` reads, a
#: point with a digit on either side of it and an exponent included, without Python's additions to
#: that grammar (an underscore between digits, the digits of another script, NaN and infinity).
_WRITTEN_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")

#: At this precision a sum or a product of two finite Decimals is never rounded; the traps turn
#: any rounding into an error instead.
_EXACT = Context(
    prec=MAX_PREC, Emax=MAX_EMAX, Emin=MIN_EMIN, traps=[InvalidOperation, Inexact, Rounded, Overflow]
)

#: A float from the old columns is read as a whole minor unit when it lies within 1/_FLOAT_SLACK
#: (1e-6) of one: float noise sits far below that. #1847's migration uses the same check.
_FLOAT_SLACK = 10**6

#: An ECB quote has at most seven significant digits; ten leaves room without admitting a guess.
#: #1847's migration recovers its quotes with the same bound.
_QUOTE_MAX_DIGITS = 10

_Figure = TypeVar("_Figure", "Money", "Unrounded")


class CurrencyMismatchError(ValueError):
    """Two amounts in different currencies met in one sum; one has to be converted first."""


class NotWholeMinorUnitError(ValueError):
    """A float lies more than 1e-6 of a minor unit from a whole one: not an amount of its currency."""


class UnknownCurrencyError(ValueError):
    """A currency entered as a code `ISO_4217` does not hold (#1886)."""


def minor_exponent(currency: str) -> int:
    """How many decimals `currency` has (ISO 4217): 2, unless the table says 0 or 3."""
    if not isinstance(currency, str) or not _CODE.fullmatch(currency):
        raise ValueError("a currency is a three-letter ISO 4217 code in capitals")
    return _MINOR_EXPONENTS.get(currency, 2)


def currency_code(text: str) -> str:
    """`text` as the ISO 4217 code it names, in capitals: "eur" is "EUR", the owner's decision of
    1 October 2026 (#1886). Whitespace around it is dropped.

    THE ONE CHECK every place a currency is entered goes through: a code `ISO_4217` does not hold
    (XYZ, €€€, BTC) is refused with `UnknownCurrencyError`, which names it. A row that already
    carries such a code is not read through here, so it stays readable.
    """
    code = text.strip().upper() if isinstance(text, str) else None
    if code is None or code not in ISO_4217:
        raise UnknownCurrencyError(f"{text} is not an ISO 4217 currency code")
    return code


def check_on_grid(value: object, currency: str) -> None:
    """Refuses an amount entered with more decimals than `currency` has, yen with cents or euros
    with three decimals (#1870): a `ValueError` with the reason. Nothing is rounded.

    THE ONE GRID CHECK of the write routes while their columns are floats (ADR-0003 until #1852).
    The triggers of #1847 round each stored float to its minor unit, so an amount off the grid
    would leave the twin column and the float apart. The amount is read as the digits a JSON number
    carries (`decimal_from_json`), so 12.34 is twelve euros and 34 cents rather than the double
    nearest to it, and the grid is `Money`'s own.
    """
    Money(decimal_from_json(value), currency)


def _checked(value: object) -> Decimal:
    if not isinstance(value, Decimal):
        raise TypeError(f"an amount is a Decimal, not {type(value).__name__}")
    if not value.is_finite():
        raise ValueError("an amount is a finite Decimal")
    return value


def _factor(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        raise TypeError(f"a factor is an int or a Decimal, not {type(value).__name__}")
    factor = Decimal(value)
    if not factor.is_finite():
        raise ValueError("a factor is a finite number")
    return factor


def _minor_of(amount: Decimal, currency: str) -> int:
    exponent = minor_exponent(currency)
    numerator, denominator = amount.as_integer_ratio()
    minor, rest = divmod(numerator * 10**exponent, denominator)
    if rest:
        raise ValueError(
            f"an amount with more decimals than {currency} has ({exponent}): round it first"
        )
    return minor


def _same_currency(left: Money | Unrounded, right: _Figure) -> _Figure:
    if right.currency != left.currency:
        raise CurrencyMismatchError(
            f"{left.currency} and {right.currency} do not add up without a conversion"
        )
    return right


@dataclass(frozen=True, slots=True)
class Money:
    """An amount of one currency, on that currency's grid (see the module docstring).

    Held in its canonical form, with exactly the currency's decimals: `Money(Decimal("12.3"),
    "EUR").amount` is `Decimal("12.30")`, the same value written the way the grid writes it.
    """

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        minor = _minor_of(_checked(self.amount), self.currency)
        exponent = minor_exponent(self.currency)
        object.__setattr__(self, "amount", Decimal(minor).scaleb(-exponent, context=_EXACT))

    def __add__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        return from_minor(to_minor(self) + to_minor(_same_currency(self, other)), self.currency)

    def __sub__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        return from_minor(to_minor(self) - to_minor(_same_currency(self, other)), self.currency)

    def __mul__(self, factor: Decimal | int) -> Unrounded:
        return Unrounded(_EXACT.multiply(self.amount, _factor(factor)), self.currency)

    __rmul__ = __mul__


@dataclass(frozen=True, slots=True)
class Unrounded:
    """An exact figure of `currency` that is not on its grid yet: a product of `Money`, or a sum
    of such products. It becomes `Money` through `round()`, once."""

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        _checked(self.amount)
        minor_exponent(self.currency)

    def __add__(self, other: object) -> Unrounded:
        if not isinstance(other, Unrounded):
            return NotImplemented
        total = _EXACT.add(self.amount, _same_currency(self, other).amount)
        return Unrounded(total, self.currency)

    def __sub__(self, other: object) -> Unrounded:
        if not isinstance(other, Unrounded):
            return NotImplemented
        total = _EXACT.subtract(self.amount, _same_currency(self, other).amount)
        return Unrounded(total, self.currency)

    def __mul__(self, factor: Decimal | int) -> Unrounded:
        return Unrounded(_EXACT.multiply(self.amount, _factor(factor)), self.currency)

    __rmul__ = __mul__

    def round(self) -> Money:
        return round_money(self.amount, self.currency)


def to_minor(money: Money) -> int:
    """`money` in whole minor units of its currency (cents for EUR), exactly."""
    return _minor_of(money.amount, money.currency)


def from_minor(minor: int, currency: str) -> Money:
    """`minor` whole minor units of `currency` as `Money`, exactly."""
    if isinstance(minor, bool) or not isinstance(minor, int):
        raise TypeError(f"minor units are an int, not {type(minor).__name__}")
    return Money(Decimal(minor).scaleb(-minor_exponent(currency), context=_EXACT), currency)


def _half_away_from_zero(numerator: int, denominator: int) -> int:
    """numerator / denominator (denominator above zero) to the nearest whole number, a half away
    from zero: the one rounding in this module."""
    whole, rest = divmod(abs(numerator), denominator)
    if 2 * rest >= denominator:
        whole += 1
    # At zero both answers are 0, so `<=` here would change nothing: an equivalent mutant.
    negative = numerator < 0  # pragma: no mutate
    return -whole if negative else whole


def _round_ratio(numerator: int, denominator: int, currency: str) -> Money:
    scaled = numerator * 10 ** minor_exponent(currency)
    return from_minor(_half_away_from_zero(scaled, denominator), currency)


def round_money(value: Decimal, currency: str) -> Money:
    """`value` rounded to `currency`'s decimals, a half away from zero: the one rounding rule."""
    return _round_ratio(*_checked(value).as_integer_ratio(), currency)


def divide(value: Money | Unrounded, divisor: int | Decimal) -> Money:
    """`value` divided by `divisor` (above zero), the exact quotient rounded once.

    `n` shares of `divide(x, n)` need not add up to `x`; `allocate` is for parts that must.
    """
    numerator, denominator = value.amount.as_integer_ratio()
    top, bottom = _factor(divisor).as_integer_ratio()
    if top <= 0:
        raise ValueError("a divisor is above zero")
    return _round_ratio(numerator * bottom, denominator * top, value.currency)


def allocate(total: Money, weights: Sequence[int | Decimal]) -> list[Money]:
    """`total` split in proportion to `weights`, in parts that add up to it exactly.

    The largest-remainder method, in minor units: each part is its exact share rounded down, and
    the units that leaves over go one each to the parts with the largest remainders. EQUAL
    REMAINDERS GO TO THE EARLIER PART in `weights`, so a call always splits the same way. A zero
    weight gets nothing. A negative total is split as its positive and each part negated, so a
    debit splits like its credit. Weights are ints or Decimals, none below zero, one above.
    """
    if not weights:
        raise ValueError("allocate needs at least one weight")
    ratios = [_factor(weight).as_integer_ratio() for weight in weights]
    if any(numerator < 0 for numerator, _ in ratios):
        raise ValueError("allocate takes no weight below zero")
    common = math.lcm(*(denominator for _, denominator in ratios))
    scaled = [numerator * (common // denominator) for numerator, denominator in ratios]
    whole = sum(scaled)
    if not whole:
        raise ValueError("allocate needs a weight above zero")
    minor = to_minor(total)
    shares = [divmod(abs(minor) * weight, whole) for weight in scaled]
    parts = [floor for floor, _ in shares]
    left = abs(minor) - sum(parts)
    for index in sorted(range(len(shares)), key=lambda i: (-shares[i][1], i))[:left]:
        parts[index] += 1
    # A zero total has only zero parts, which negate to themselves: `<=` is an equivalent mutant.
    negative = minor < 0  # pragma: no mutate
    return [from_minor(-part if negative else part, total.currency) for part in parts]


def from_text(text: str, currency: str) -> Money:
    """A decimal written out, as a bank or a statement sends it ("12.34", "-0.5"), read straight
    into a `Decimal`, never through a float.

    Whitespace around it is dropped. Anything else that is not a plain decimal (a comma, an
    exponent, a currency sign) is refused, and so is more decimals than `currency` has.
    """
    stripped = text.strip()
    if not _PLAIN_DECIMAL.fullmatch(stripped):
        raise ValueError("not a plain decimal amount")
    return Money(Decimal(stripped), currency)


def from_float(value: float, currency: str) -> Money:
    """A float from the old `Float` columns as `Money`, for the move off them (#1847 to #1852).

    Read as the whole minor unit it lies within 1e-6 of (float noise: 0.1 + 0.2 is 30 cents), and
    refused with `NotWholeMinorUnitError` when it lies further off (0.305 is no whole cent). A
    double is that close to every whole amount below 2**27 of a two-decimal currency, 2**24 of a
    three-decimal one and 2**33 of one without decimals; past that a whole amount can be refused,
    and the caller names it rather than this guessing.
    """
    if isinstance(value, bool) or not isinstance(value, float | int):
        raise TypeError(f"from_float takes a float, not {type(value).__name__}")
    if not math.isfinite(value):
        raise ValueError("a float amount is finite")
    numerator, denominator = value.as_integer_ratio()
    scaled = numerator * 10 ** minor_exponent(currency)
    minor = _half_away_from_zero(scaled, denominator)
    off = abs(scaled - minor * denominator) * _FLOAT_SLACK
    # `off` is a whole number and the denominator a power of two, so they are never equal (10**6
    # does not divide a power of two): `>=` here is an equivalent mutant.
    if off > denominator:  # pragma: no mutate
        raise NotWholeMinorUnitError(
            f"a float more than 1e-6 of a minor unit from a whole minor unit of {currency}"
        )
    return from_minor(minor, currency)


def quote_from_rate(rate: float) -> Decimal | None:
    """The ECB quote (units per euro) a stored `rate` (euros per unit, `1.0 / quote`) was made
    from: the shortest decimal q, at most `_QUOTE_MAX_DIGITS` significant digits, for which
    `1.0 / float(q) == rate`. None where there is none, or where `rate` is no number above zero.

    For a rate row that holds no quote (#1848): the recovery #1847's migration ran (`ecb_quote`,
    its frozen copy, to which `test_money_minor_migration.py` holds this one value for value). The
    ECB publishes at most seven significant digits and its figure is the shortest that reads back,
    so this finds that figure; a rate typed as euros per unit, or a coin's price, is the inverse of
    no quote.

    `1.0 / rate` written with one significant digit more at each try, until one reads back. The
    first that does has no trailing zero (the same figure one digit shorter would have read back
    first), so it is returned as written. The migration also tries each try's two neighbours in
    its last digit; they never read back before the try itself does, since a figure of at most ten
    digits is the nearest such figure to anything within a float's error of it.
    """
    if isinstance(rate, bool) or not isinstance(rate, float | int):
        return None
    rate = float(rate)
    if not math.isfinite(rate) or rate <= 0:
        return None
    inverse = 1.0 / rate
    for decimals in range(_QUOTE_MAX_DIGITS):
        candidate = Decimal(f"{inverse:.{decimals}e}")
        if 1.0 / float(candidate) == rate:
            return candidate
    return None


def decimal_from_text(text: str) -> Decimal:
    """A number as a statement or a bank writes it ("12.34", "-.5", "1.5E+05"), read straight into
    a `Decimal`, never through a float, and on no currency's grid yet: the readers' side of
    `from_text` (#1848).

    A reader does not always know the currency yet, and a figure with more decimals than its
    currency has is kept as written until #1849 decides what it is. It reads what `float()` read as
    a finite decimal (`_WRITTEN_NUMBER`), so the float handed on (`to_float_for_unconverted`) is
    the one `float()` of the same text gave. Whitespace around it is dropped; a comma, a currency
    sign, NaN, infinity or an exponent past what a `Decimal` holds is refused.
    """
    stripped = text.strip()
    if not _WRITTEN_NUMBER.fullmatch(stripped):
        raise ValueError("not a plain decimal amount")
    try:
        return Decimal(stripped)
    except InvalidOperation:
        raise ValueError("not a plain decimal amount") from None


def decimal_from_json(value: object) -> Decimal:
    """An amount as a JSON answer carries it, read into a `Decimal` (#1848).

    Text goes through `decimal_from_text`; a whole number is taken as it is, and so is a `Decimal`
    a parser read with `parse_float=Decimal`. A number the parser already made a float of is read
    as the shortest decimal that reads back as that float: the digits the answer wrote, whenever it
    wrote seventeen significant ones or fewer. What is not finite is refused (`ValueError`), and a
    bool, None or any other type is a `TypeError`, where `float()` read `True` as 1.0.
    """
    if isinstance(value, str):
        return decimal_from_text(value)
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise TypeError(f"an amount is text or a number, not {type(value).__name__}")
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a float amount is finite")
        return Decimal(repr(value))
    return _checked(Decimal(value))


def to_float_for_unconverted(amount: Decimal) -> float:
    """`amount` as the float that code not converted yet computes with, or the wire carries
    (ADR-0003 on what is not converted, until #1852).

    THE ONE CONVERSION between an exact amount and a float (#1848): each reader hands its float on
    through here, and each converted path hands its float callers and the schemas each exact figure
    through here (#1849), so #1850 and #1852 find every place a float still leaves exact code by
    this name. `float()` of a `Decimal` is the double nearest to it, as `float()` of its text is,
    so the float handed on is the one the reader handed on when it read the text as a float. An
    amount past what a float holds is refused, where `float()` made it an infinity.
    """
    value = float(_checked(amount))
    if math.isinf(value):
        raise ValueError("an amount past what a float holds")
    return value
