"""The endpoints' totals in exact money (#1849, ADR-0045): a figure read once, a sum that never rounds.

WHY THIS EXISTS. An endpoint that lists figures and their total used to add the floats and round
the sum to the cent (`round(sum(...), 2)`), on every board and card that has a total line. The
figures come from the services #1849 converted, as the floats they hand the code ADR-0003 still
governs; read back into `Money`, each is the exact figure it was, and their sum is exact, so the
total is the total of the lines as printed. Nothing here rounds what is on the grid already: a
figure is read once onto its currency's grid by the money core's one rule
(`financial_health.from_unconverted`, a half away from zero), which leaves an exact figure as it
is, and the parts are then added in minor units.

A withheld figure — None, or a NaN not yet turned into None — withholds the total, never a zero.

`conversion` reads what figures are converted into the base with, `read` takes a converted
provider's `Money` as it is, and `json_numbers` sends money that leaves Python as JSON outside a
schema (docs/rules/backend-architecture.md, "One read of the conversion").
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from datetime import date
from decimal import Decimal
from fractions import Fraction
from typing import Any, NamedTuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import (
    CurrencyMismatchError,
    Money,
    Unrounded,
    allocate,
    from_minor,
    minor_exponent,
    to_float_for_unconverted,
    to_minor,
)
from app.schemas.money import TraceValue, money_number
from app.services import fx
from app.services.financial_health import from_unconverted


class Conversion(NamedTuple):
    """The base, the ECB's quotes and the coins' prices in euros, in the order `fx.to_base` and
    `money_agg`'s exact functions take them: `fx.to_base(amount, *conversion)`."""

    base: str
    quotes: Mapping[str, Decimal]
    coin_prices: Mapping[str, Decimal]


async def conversion(db: AsyncSession) -> Conversion:
    """The conversion as it stands, read once, from the exact columns (`fx.load_quotes`,
    `fx.load_coin_prices`). A rate that is neither an ECB quote nor a coin's price (euros per unit
    typed in) converts nothing: every exact figure in its currency is withheld."""
    return Conversion(await fx.get_base_currency(db), await fx.load_quotes(db), await fx.load_coin_prices(db))


async def conversion_on(db: AsyncSession, day: date) -> Conversion:
    """The conversion as it stood on `day` (`fx.quotes_on`); a coin's price has no history."""
    return Conversion(await fx.get_base_currency(db), await fx.quotes_on(db, day), await fx.load_coin_prices(db))


def read(value: object, currency: str) -> Money | None:
    """`value`, a figure as an unconverted path hands it on (a float), as `Money` of `currency`,
    read once onto its grid; None where it is withheld. A `Money` of `currency` (a converted
    provider's) comes back as it is, where it used to read as None; another currency and an
    `Unrounded`, whose one rounding is its own, are refused."""
    if isinstance(value, Money):
        if value.currency != currency:
            raise CurrencyMismatchError(f"a figure of {value.currency} read as one of {currency}")
        return value
    if isinstance(value, Unrounded):
        raise TypeError("an Unrounded figure is rounded once (its round()) before it is read")
    return from_unconverted(value, currency)


def stored(minor: int | None, value: object, currency: str) -> Money | None:
    """A stored figure: its whole-minor-unit twin (#1847) where the row holds one, else its float
    column read once onto the grid (a row not yet flushed, whose twin the trigger has not written)."""
    if minor is not None:
        return from_minor(minor, currency)
    return read(value, currency)


def total(values: Iterable[object], currency: str) -> Money | None:
    """The exact sum of `values`, each read once (`read`); zero for none, None when one is
    withheld."""
    return add((read(value, currency) for value in values), currency)


def json_numbers(value: Any) -> Any:
    """A copy of `value` with every `Money` in its dicts, lists and tuples as the number
    `MoneyNumber` sends, for a stored report run, an assistant message or a tool result (#1850): a
    `Money` is never stored as itself. A tuple becomes a list; an `Unrounded` is refused."""
    if isinstance(value, Money):
        return money_number(value)
    if isinstance(value, Unrounded):
        raise TypeError("an Unrounded figure is rounded once (its round()) before it is sent")
    if isinstance(value, Mapping):
        return {key: json_numbers(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [json_numbers(item) for item in value]
    return value


def trace_value(figure: Money | None) -> TraceValue | None:
    """A figure as a trace step carries it: a number in the trace's unit, None where it is withheld
    (D3: a trace's values are numbers, not money)."""
    return None if figure is None else to_float_for_unconverted(figure.amount)


def difference(left: Money | None, right: Money | None) -> Money | None:
    """`left - right`, which never rounds; None when either is withheld."""
    return None if left is None or right is None else left - right


def add(figures: Iterable[Money | None], currency: str) -> Money | None:
    """The exact sum of figures already in `Money`; zero for none, None when one is withheld."""
    result: Money | None = from_minor(0, currency)
    for figure in figures:
        result = None if result is None or figure is None else result + figure
    return result


def exact_value(
    totals: Mapping[str, int | None],
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> Fraction | None:
    """Whole minor units per currency, `money_agg`'s totals, as their exact value in `base`, before
    any rounding: each currency's amount times what one unit of it is in the base
    (`fx.base_ratio`). None where an amount could not be read or a currency has no quote."""
    value = Fraction(0)
    for code, minor in totals.items():
        if minor is None:
            return None
        try:
            amount = from_minor(minor, code)
        except ValueError:
            return None
        ratio = fx.base_ratio(code, base, quotes, coin_prices)
        if ratio is None:
            return None
        value += Fraction(amount.amount) * ratio
    return value


def net_above_zero(
    totals: Mapping[str, int | None],
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal],
) -> bool:
    """Whether an income category's net, its whole minor units per currency, is above zero in the
    base: the one answer the income picker (`GET /categories/income-active`) and the forecast's
    income detection (`detect_income_categories`) give (#1849).

    TOTALS THAT AGREE ON A SIGN NEED NO RATE: at or above zero with one above is a net above zero
    in any base, so a salary in a currency without a quote still counts. Totals of both signs are
    weighed at their exact value in the base, before any rounding (`exact_value`). Where that cannot
    be done — a currency without a quote, a total that could not be read — the net counts as above
    zero: the kind says income and money came in, and a missing rate would otherwise lose the
    salary both callers exist to find.
    """
    read = [minor for minor in totals.values() if minor is not None]
    if len(read) == len(totals):
        if all(minor >= 0 for minor in read):
            return any(read)
        if all(minor <= 0 for minor in read):
            return False
    value = exact_value(totals, base, quotes, coin_prices)
    return value is None or value > 0


def spread(total: Money, lines: Sequence[Fraction]) -> list[Money] | None:
    """`total` split over `lines` of one sign so they add up to it exactly, the owner's V8 of
    1 October 2026 for lines shown with their total (#1849): each line's magnitude rounded down, and
    the units left one each to the largest remainders, equal ones to the earlier line, so under the
    total their sum rounds to each line is its exact value rounded down or up (#2106: split in
    proportion, a line on the grid could move a unit). A total out of that reach is split in
    proportion (`money.allocate`). None where the lines do not share one sign (`spread_signed`)."""
    if not lines:
        return []
    if all(line >= 0 for line in lines):
        sign = 1
    elif all(line <= 0 for line in lines):
        sign = -1
    else:
        return None
    if not any(lines):
        return [from_minor(0, total.currency) for _ in lines]
    exact = [sign * line * 10 ** minor_exponent(total.currency) for line in lines]
    minor = [math.floor(value) for value in exact]
    left = sign * to_minor(total) - sum(minor)
    if not 0 <= left <= sum(1 for value, part in zip(exact, minor, strict=True) if value != part):
        common = math.lcm(*(line.denominator for line in lines))
        return allocate(total, [int(sign * line * common) for line in lines])
    for index in sorted(range(len(exact)), key=lambda i: (minor[i] - exact[i], i))[:left]:
        minor[index] += 1
    return [from_minor(sign * part, total.currency) for part in minor]


def spread_signed(total: Money, lines: Sequence[Fraction]) -> list[Money]:
    """`total` over `lines` of either sign, so they add up to it exactly (#1999): `spread` where
    they share one. Otherwise each line is its exact value rounded down to whole minor units, and the
    units the total lacks (or holds over) go one at a time to the line whose exact value lies
    furthest above (below) its part, equal distances to the earlier line; a line of zero stays zero."""
    parts = spread(total, lines)
    if parts is not None:
        return parts
    exact = [line * 10 ** minor_exponent(total.currency) for line in lines]
    minor = [math.floor(value) for value in exact]
    left = to_minor(total) - sum(minor)
    step = 1 if left > 0 else -1
    for _ in range(abs(left)):
        index = max(
            (i for i, value in enumerate(exact) if value),
            key=lambda i: (step * (exact[i] - minor[i]), -i),
        )
        minor[index] += step
    return [from_minor(part, total.currency) for part in minor]
