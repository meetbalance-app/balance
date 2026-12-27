"""A currency and an amount as a reader enters them, checked the one way every write route checks
them (#1886, #1870).

THE LIST AND THE GRID ARE THE MONEY CORE'S (`money.ISO_4217`, `money.currency_code`,
`money.check_on_grid`); this module only puts them where a write route meets them.
  * `CurrencyCode`, the type of a currency field on a write schema: "eur" is stored as "EUR", and a
    code ISO 4217 does not list (XYZ, €€€) is a 422 that names it.
  * `on_grid`, for a write schema whose amount and currency come in one body: its model validator
    calls it, and an amount with more decimals than its currency has is a 422 with the reason.
  * `refuse_off_grid`, for a route whose currency is on a row (an account's, a transaction's, an
    asset's): the same check, as a 422 whose detail is the reason.
  * Both refuse an amount past reach too (`in_reach`), and `refuse_out_of_reach` refuses it alone,
    for a route that takes any figure in the base and keeps its own rounding (a category's budget,
    an envelope's allocation).

A READ SCHEMA NEVER TAKES THESE: a row stored before them, with a code nobody may enter now, still
lists, and still takes an amount on the grid its twin is written at (`refuse_off_grid`).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

from fastapi import HTTPException, status
from pydantic import AfterValidator, WithJsonSchema

from app.core import money


def _entered_code(text: str) -> str:
    return money.currency_code(text)


#: Published with the shape a code has, so a client (and the API fuzzer) can see it; what decides
#: is the list, through `money.currency_code`.
CurrencyCode = Annotated[
    str,
    AfterValidator(_entered_code),
    WithJsonSchema({"type": "string", "pattern": "^[A-Za-z]{3}$"}),
]


def on_grid(value: object, currency: str) -> None:
    """For a model validator: a `ValueError` with the reason when `value` is off `currency`'s
    grid, or past reach (`in_reach`). An amount left out (None) passes."""
    if value is not None:
        money.check_on_grid(value, currency)
        in_reach(value, currency)


#: Fifteen digits: a double carries every amount of up to fifteen significant digits exactly
#: (`schemas/money.py`), so the app can send back every amount it took.
_REACH = Decimal(10) ** 15


def in_reach(value: object, currency: str) -> None:
    """A `ValueError` with the reason when `value` has more than fifteen digits in `currency`'s
    minor units: ten trillion euros, a thousand trillion yen. An amount left out (None) passes.

    PAST REACH, A TOTAL CANNOT GO OUT (#1850). `MoneyNumber` refuses a figure a JSON number would
    carry as a neighbour, and a refused total fails its whole answer: an asset of 1e16 took the
    assets summary down, and a category budget of 1e200 the budget board, with no way left to
    reach the envelope and undo it. Refused here, such an amount is never stored; the totals of a
    few amounts at the edge still go out exactly.
    """
    if value is None:
        return
    amount = money.decimal_from_json(value)
    if abs(amount).scaleb(money.minor_exponent(currency)) >= _REACH:
        raise ValueError(
            f"an amount with more than fifteen digits in {currency}, its decimals counted: "
            "the app could not send it back exactly"
        )


#: ISO 4217's code for "no currency". The money core gives it a hundredth, as it gives every code
#: its table does not list: the grid a stored code that names no currency is checked on.
_NO_CURRENCY = "XXX"


def twin_code(currency: str) -> str:
    """The code a row's twins were written at (`money_minor_triggers.scale_sql`): in capitals, and
    XXX's hundredth where it names no grid, an imported "€" or "202" (`refuse_off_grid`)."""
    code = currency.upper() if currency.isascii() else currency
    try:
        money.minor_exponent(code)
    except ValueError:
        return _NO_CURRENCY
    return code


def refuse_off_grid(value: object, currency: str) -> None:
    """For a route: a 422 with the reason when `value` is off `currency`'s grid, the currency
    being the one the row holds. An amount left out (None) passes.

    THE CODE A ROW HOLDS IS READ AS THE TWINS' TRIGGERS READ IT (`money_minor_triggers.scale_sql`):
    in capitals (SQLite's UPPER folds ASCII letters only, so only an ASCII code is folded here), and
    at a hundredth where it then names no currency. Before #1886 an import kept what a currency cell
    held, "€" or "202" from a date under a "Valuta" header, and the money core reads no grid off
    such a code: every split and every new amount on that row was refused, whatever the amount. It
    now meets the grid the row's twin is written at; an amount off it is refused as one off XXX's.
    """
    try:
        on_grid(value, twin_code(currency))
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc


def refuse_out_of_reach(value: object, currency: str) -> None:
    """For a route: a 422 with the reason when `value` is past reach (`in_reach`) in `currency`.
    An amount left out (None) passes."""
    try:
        in_reach(value, currency)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
