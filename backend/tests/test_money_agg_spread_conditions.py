"""The spread over categories and labels: where it is asked for, where it is not, and where it
cannot be.

`test_money_agg_conditions.py` and the exact-figure files read the spread with rows in the base,
where each line is already its exact share and spreading changes no cent; the mutation run of
19 October 2026 left alive what only a row in another currency shows: that the months' totals and
the label groupings spread only when asked (and spread when asked, merged or not), and the fold
each line keeps when a currency without a rate withholds the total.

The rows here are three lines of one minor unit of the other currency (the dollar beside the euro,
the euro beside the dollar). Each folded alone is one minor unit of the base; their total,
converted once, is not three, so the spread is not the lines folded alone.

Four mutants of that run change nothing the module returns, so no test here reads them (a fifth,
`True` for `False` as `_category_totals`' default for `spread`, went with the default: both of its
callers pass `spread=`, so it is a required keyword now):
  * `and` for `or` in `_spread_fold`'s guard: the total is withheld exactly where a line is, since
    the total holds every line's currencies and both read each currency by one rule (`base_ratio`
    is `to_base`'s ratio), so the two halves of the guard are never apart;
  * `zip(..., strict=True)` as `strict=None`, `strict=False` or without it in `_spread_fold` (three
    mutants): `spread_signed` returns one line for every category it is given, never another count.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.transaction import Transaction
from app.services import money_agg
from tests.conftest import BaseCurrency
from tests.test_money_agg_conditions import _categories, _txn

pytestmark = pytest.mark.asyncio

_IDS = ("c_a", "c_b", "c_c")
_NAMES = ("Alpha", "Beta", "Gamma")


def _other(base: str) -> str:
    return "USD" if base == "EUR" else "EUR"


def _m(amount: str, base: str) -> Money:
    return Money(Decimal(amount), base)


def _alone(base: str) -> list[Money]:
    """Each line of one minor unit of the other currency folded on its own: 0.008 euro or 0.0125
    dollar, one minor unit of the base either way."""
    return [_m("-0.01", base)] * 3


def _spread(base: str) -> list[Money]:
    """The three lines' total converted once (0.024 euro is 0.02; 0.0375 dollar is 0.04), spread by
    the largest remainder, the tie to the earlier line."""
    return {
        "EUR": [_m("-0.01", "EUR"), _m("-0.01", "EUR"), _m("0", "EUR")],
        "USD": [_m("-0.02", "USD"), _m("-0.01", "USD"), _m("-0.01", "USD")],
    }[base]


async def _three_lines(db: AsyncSession, base: str) -> None:
    await _categories(db, *_IDS)
    db.add_all(
        _txn(f"t{i}", -0.01, cid, name=name, currency=_other(base))
        for i, (cid, name) in enumerate(zip(_IDS, _NAMES, strict=True))
    )
    await db.commit()


async def test_the_months_spread_only_when_asked(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _three_lines(db_session, base_currency)

    plain = await money_agg.category_totals_in_base_by_month(
        db_session, [], *base_currency.conversion
    )
    spread = await money_agg.category_totals_in_base_by_month(
        db_session, [], *base_currency.conversion, spread=True
    )

    assert plain == {"2026-06": dict(zip(_IDS, _alone(base_currency), strict=True))}
    assert spread == {"2026-06": dict(zip(_IDS, _spread(base_currency), strict=True))}


@pytest.mark.parametrize("normalize_label", [False, True])
async def test_the_labels_spread_when_asked_merged_or_not(
    db_session: AsyncSession, base_currency: BaseCurrency, normalize_label: bool
) -> None:
    await _three_lines(db_session, base_currency)

    async def grouped(**spread: bool) -> dict[str, Money | None]:
        return await money_agg.grouped_in_base(
            db_session,
            Transaction.counterparty_name,
            Transaction.amount,
            [],
            *base_currency.conversion,
            normalize_label=normalize_label,
            **spread,
        )

    assert await grouped() == dict(zip(_NAMES, _alone(base_currency), strict=True))
    assert await grouped(spread=True) == dict(zip(_NAMES, _spread(base_currency), strict=True))


async def test_a_withheld_line_keeps_each_line_its_own_fold(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A category in a currency without a rate withholds itself and the total, so nothing is
    spread: the other category keeps its own figure, the withheld one is blank."""
    await _categories(db_session, "c_base", "c_gbp")
    db_session.add_all(
        [
            _txn("b1", -12.34, "c_base", currency=base_currency),
            _txn("g1", -5.0, "c_gbp", currency="GBP"),
        ]
    )
    await db_session.commit()

    totals = await money_agg.category_totals_in_base(
        db_session, [], *base_currency.conversion, spread=True
    )

    assert totals == {"c_base": _m("-12.34", base_currency), "c_gbp": None}
