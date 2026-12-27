"""FX-aware (and split-aware) money aggregation helpers, exact (#1849, ADR-0045).

Transaction amounts are stored in their native currency (`Transaction.currency`).
Summing them with a raw SQL ``SUM(amount)`` silently adds unlike currencies 1:1.
These helpers sum per currency and convert each currency's total to the installation's base
currency via :mod:`app.services.fx`, so headline figures are correct for multi-currency users.

EXACT SINCE #1849, the first money path moved onto the money core (plan #1811, step 6). A sum
reads the whole-minor-unit twins #1847 keeps beside the money columns (`amount_minor`,
`balance_minor`) with an integer ``SUM()`` per currency, which SQLite adds exactly, and folds the
currencies through `fx.sum_to_base`: each currency's TOTAL converted into the base
(`fx.get_base_currency`) and rounded once, a half away from zero, then the rounded totals added
(ADR-0045, decision 4). A figure that cannot be stated exactly is withheld, never a zero and never
one to one: a currency without a quote (or a price, for a coin), a currency code that is no ISO
4217 code, or a row whose twin is missing (SQL's ``SUM`` would skip it). A figure in the base
alone is the exact sum, and nothing is rounded.

`sum_by_currency_in_base`, `sum_amount_in_base`, `grouped_in_base`, `category_totals_in_base` and
`category_totals_in_base_by_month` return `Money` in the base, or None for a withheld figure. They
take the conversion `exact_figures.conversion` reads (the base, the ECB quotes and the coin prices),
as `fx.to_base` does. Their float faces for the callers ADR-0003 governed went with the last of them.

Split transactions (``Transaction.splits`` — a JSON list of ``{category_id, amount}``
whose parts sum to the parent amount) only affect *category attribution*, never the
income/expense/cashflow/net totals. :func:`category_totals_in_base` is therefore the one
place that expands splits; the plain sums ignore them by design. A part's amount is JSON, which
has no twin: it is read onto its currency's grid by the rule the triggers read a row's amount
with (#1847), so a part the split editor wrote (on the grid) is read unchanged, and the parts are
then added in minor units with the rows, one currency total per category.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping
from decimal import Decimal
from typing import Any, TypeVar

from sqlalchemy import Column, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import visitors

from app.core.money import Money, decimal_from_json, from_minor, round_money, to_minor
from app.models.transaction import Transaction
from app.services import exact_figures, fx
from app.services.exact_figures import Conversion

#: Whole minor units per currency code; None for a currency one of whose amounts could not be read.
_MinorTotals = dict[str, int | None]
#: The key a fold is per: a category id (None for the uncategorised), a label, a line.
_K = TypeVar("_K")


def _in_minor_units(value: Any) -> Any:
    """`value` — a money column, or an expression over one such as
    ``func.abs(Transaction.amount)`` — with each money column in it replaced by its
    whole-minor-unit twin (``<column>_minor``, #1847), which is in the currency of its own row."""
    swapped: list[Column[Any]] = []

    def twin(element: Any, **_kw: Any) -> Any:
        if isinstance(element, Column) and element.table is not None:
            minor = element.table.c.get(f"{element.name}_minor")
            if minor is not None:
                # Only the list's length is read, so appending anything else is the same: no mutant.
                swapped.append(minor)  # pragma: no mutate
                return minor
        return None

    replaced = visitors.replacement_traverse(value.__clause_element__(), {}, twin)
    if not swapped:
        raise TypeError("a money sum reads a column that has a whole-minor-unit twin")
    return replaced


def _unread(minor: Any) -> Any:
    """Per group, the rows whose twin is missing: a group with any cannot be summed exactly. (The
    money columns summed here are NOT NULL, so every row of a group has an amount.)"""
    return func.count() - func.count(minor)


def _code(currency: str | None, base: str) -> str:
    """A row's currency code, upper-cased as the triggers read it; a row without one is in the
    base, as the triggers read it too."""
    return (currency or base).upper()


def _add(totals: _MinorTotals, code: str, minor: int | None) -> None:
    """`minor` added to `code`'s total; an amount that could not be read (None) withholds it."""
    held = totals.get(code, 0)
    totals[code] = None if held is None or minor is None else held + minor


def _fold(totals: Mapping[str, int | None], conversion: Conversion) -> Money | None:
    """Each currency's total converted into the base once and the results added
    (`fx.sum_to_base`); None where a total could not be read, a code is no ISO 4217 code, or a
    currency has no quote or price."""
    amounts: list[Money] = []
    for code, minor in totals.items():
        if minor is None:
            return None
        try:
            amounts.append(from_minor(minor, code))
        except ValueError:
            return None
    return fx.sum_to_base(amounts, conversion.base, conversion.quotes, conversion.coin_prices)


def _part_minor(amount: object, code: str) -> int | None:
    """A split part's amount in whole minor units of `code`: its shortest decimal, onto the grid a
    half away from zero, which is the rule the triggers read a row's float with (#1847). None for
    what is no finite number or no ISO 4217 code."""
    try:
        return to_minor(round_money(decimal_from_json(amount), code))
    except (TypeError, ValueError):
        return None


async def sum_by_currency_in_base(
    db: AsyncSession,
    value_col,
    currency_col,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> Money | None:
    """The base total of a money column over ``conditions``: its twin summed per currency, each
    total converted once. For balance-style single totals (accounts, holdings, amounts).
    ``currency_col`` is the currency of the column's own row, the one its twin is in."""
    return await _sum_by_currency(
        db, value_col, currency_col, conditions, Conversion(base, quotes, coin_prices or {})
    )


async def _sum_by_currency(
    db: AsyncSession, value_col, currency_col, conditions: list, conversion: Conversion
) -> Money | None:
    minor = _in_minor_units(value_col)
    rows = (
        await db.execute(
            select(currency_col, func.sum(minor), _unread(minor))
            .where(*conditions)
            .group_by(currency_col)
        )
    ).all()
    totals: _MinorTotals = {}
    for cur, s, unread in rows:
        _add(totals, _code(cur, conversion.base), None if unread else s or 0)
    return _fold(totals, conversion)


async def sum_amount_in_base(
    db: AsyncSession,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    absolute: bool = False,
) -> Money | None:
    """The base total of ``Transaction.amount`` (or its absolute value) over ``conditions``,
    grouped/converted by currency. Splits are irrelevant here (parts sum to the parent)."""
    value_col = func.abs(Transaction.amount) if absolute else Transaction.amount
    return await sum_by_currency_in_base(
        db, value_col, Transaction.currency, conditions, base, quotes, coin_prices
    )


async def grouped_in_base(
    db: AsyncSession,
    label_col,
    value_expr,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    normalize_label: bool = False,
    spread: bool = False,
) -> dict[str, Money | None]:
    """label → base total, summing per (label, currency) and converting each currency's total.

    With ``normalize_label`` (counterparty groupings), labels differing only by case or
    whitespace are merged so one merchant/employer isn't split across rows; the
    highest-value variant is the canonical name, and the merged figure is its currencies' totals
    over every variant, each converted once. ``spread`` (#1999): the labels are lines of their
    total, which is spread over them in the order of their labels, as `category_totals_in_base`'s.
    """
    conversion = Conversion(base, quotes, coin_prices or {})
    minor = _in_minor_units(value_expr)
    rows = (
        await db.execute(
            select(
                label_col,
                Transaction.currency,
                func.sum(minor).label("s"),
                _unread(minor),
            )
            .where(*conditions)
            .group_by(label_col, Transaction.currency)
        )
    ).all()
    per_label: dict[str, _MinorTotals] = {}
    for label, cur, s, unread in rows:
        _add(per_label.setdefault(str(label), {}), _code(cur, base), None if unread else s or 0)
    if not normalize_label:
        return _fold_labels(per_label, conversion, spread=spread)
    merged: dict[str, _MinorTotals] = {}
    best_name: dict[str, str] = {}
    best_val: dict[str, Money | None] = {}
    for raw, totals in per_label.items():
        key = " ".join(raw.split()).casefold()
        merged_totals = merged.setdefault(key, {})
        for code, amount in totals.items():
            _add(merged_totals, code, amount)
        total = _fold(totals, conversion)
        # ``key not in best_name`` FIRST: a label whose every variant was withheld never got a
        # canonical name, and the comprehension below then raised ``KeyError`` — a 500 where the
        # reader should have seen a blank figure. The first variant seen is the fallback name, and
        # a withheld variant neither takes the name nor keeps a later one from it (as NaN compared
        # before); the merged TOTAL is still withheld at the boundary.
        held = best_val.get(key)
        if key not in best_name or (
            total is not None and held is not None and total.amount > held.amount
        ):
            best_val[key] = total
            best_name[key] = raw
    return _fold_labels(
        {best_name[key]: totals for key, totals in merged.items()}, conversion, spread=spread
    )


def _fold_labels(
    per_label: dict[str, _MinorTotals], conversion: Conversion, *, spread: bool
) -> dict[str, Money | None]:
    """Each label's currency totals converted once; with ``spread``, the labels' total spread over
    them in the order of their labels (`_spread_fold`)."""
    if spread:
        return _spread_fold(dict(sorted(per_label.items())), conversion)
    return {label: _fold(totals, conversion) for label, totals in per_label.items()}


async def category_totals_in_base(
    db: AsyncSession,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    absolute: bool = False,
    excluded_category_ids: Collection[str] | None = None,
    spread: bool = False,
    branches: Mapping[str, Collection[str]] | None = None,
) -> dict[str | None, Money | None]:
    """``category_id`` → base total, FX-converted **and split-aware**.

    A transaction with ``splits`` contributes each split part's amount to that part's
    ``category_id`` (in the parent's currency); a transaction without splits contributes
    its whole amount to its own ``category_id``. ``absolute`` sums magnitudes (for
    spending breakdowns). Callers pass their own row filters (date/account/direction);
    do NOT filter by ``category_id`` here or splits would be mis-scoped.

    ``excluded_category_ids`` leaves those categories out PER PART (#1342, the owner's ruling of
    24 September 2026): a split whose parent sits in an excluded category still counts its parts in
    other categories, and a part in an excluded category counts nowhere. A caller that passes it
    drops its own parent-level category clause — that clause judged the whole row by the parent,
    so an envelope counted 30 where 90 was right.

    ``spread`` is for a screen that shows the categories as lines beside their total (V8, the
    owner's decision of 1 October 2026): the total over every category — each currency's total
    converted once — is spread over them by the largest-remainder method (`exact_figures.spread`),
    so the lines add up to it. Without it each category is its own currency totals converted once,
    and lines in another currency need not add up to the total to the cent.

    ``branches`` (a root → the categories under it) keys the totals on the roots: a branch is one
    figure, each currency's total over it converted once (#1999); one with nothing in it is absent.
    """
    per_month = await _category_totals(
        db,
        conditions,
        Conversion(base, quotes, coin_prices or {}),
        absolute=absolute,
        excluded_category_ids=excluded_category_ids,
        spread=spread,
        branches=branches,
    )
    return per_month.get(None, {})


async def category_totals_in_base_by_month(
    db: AsyncSession,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    absolute: bool = False,
    excluded_category_ids: Collection[str] | None = None,
    spread: bool = False,
    branches: Mapping[str, Collection[str]] | None = None,
) -> dict[str, dict[str | None, Money | None]]:
    """:func:`category_totals_in_base` for every booking month at once: ``'YYYY-MM'`` →
    ``category_id`` → base total (#1532).

    ONE ``GROUP BY`` MONTH, CATEGORY AND CURRENCY FOR THE WHOLE WINDOW, and one read of its split
    rows: the same two statements for three months or thirty-six. The envelope walk asked for the
    category totals once for every month of history. Each month's map is exactly what
    :func:`category_totals_in_base` returns over that month's rows, because both are the one
    computation below: the split expansion, the conversion per currency, the exclusion per part and
    the stated order. A month without rows is absent. With ``spread`` each month's total is spread
    over its categories; with ``branches`` a month is keyed on the roots.
    """
    per_month = await _category_totals(
        db,
        conditions,
        Conversion(base, quotes, coin_prices or {}),
        absolute=absolute,
        excluded_category_ids=excluded_category_ids,
        by_month=True,
        spread=spread,
        branches=branches,
    )
    return {str(month): totals for month, totals in per_month.items()}


async def _category_totals(
    db: AsyncSession,
    conditions: list,
    conversion: Conversion,
    *,
    absolute: bool,
    excluded_category_ids: Collection[str] | None,
    spread: bool,
    by_month: bool = False,
    branches: Mapping[str, Collection[str]] | None = None,
) -> dict[str | None, dict[str | None, Money | None]]:
    """The split-aware base totals per category: per booking month with ``by_month``, and under the
    one key ``None`` without it. WITHOUT IT THE TWO STATEMENTS ARE THE ONES THIS HAS ALWAYS SENT:
    the month is a leading column only when it is asked for. ``spread``, ``branches``: see
    `category_totals_in_base`."""
    amount_expr = func.abs(Transaction.amount) if absolute else Transaction.amount
    minor = _in_minor_units(amount_expr)
    excluded = set(excluded_category_ids or ())
    # `strftime` is SQLite, which is this app's only engine.
    months = [func.strftime("%Y-%m", Transaction.booking_date)] if by_month else []

    # Un-split transactions: group in SQL by (category, currency).
    unsplit_conditions = [*conditions, Transaction.splits.is_(None)]
    if excluded:
        unsplit_conditions.append(
            or_(Transaction.category_id.is_(None), Transaction.category_id.notin_(excluded))
        )
    unsplit = (
        await db.execute(
            select(
                *months,
                Transaction.category_id,
                Transaction.currency,
                func.sum(minor),
                _unread(minor),
            )
            .where(*unsplit_conditions)
            .group_by(*months, Transaction.category_id, Transaction.currency)
        )
    ).all()
    per_month: dict[str | None, dict[str | None, _MinorTotals]] = {}
    for *month, cat_id, cur, s, unread in unsplit:
        totals = per_month.setdefault(month[0] if month else None, {})
        _add(totals.setdefault(cat_id, {}), _code(cur, conversion.base), None if unread else s or 0)

    # Split transactions: expand each part in Python (splits is JSON, not groupable in SQL).
    split_rows = (
        await db.execute(
            select(
                *months,
                Transaction.splits,
                Transaction.currency,
                Transaction.category_id,
                Transaction.amount_minor,
            ).where(*conditions, Transaction.splits.is_not(None))
        )
    ).all()
    for *month, splits, cur, parent_cat_id, parent_minor in split_rows:
        code = _code(cur, conversion.base)
        # An empty list ([], not None) is NOT a split: attribute the whole amount to the
        # parent category so a stray [] can never silently drop the row from the breakdown
        # (the unsplit query above only catches ``splits IS NULL``).
        parts = (
            [(part.get("category_id"), part.get("amount") or 0) for part in splits]
            if splits
            else [(parent_cat_id, None)]
        )
        for cat_id, amount in parts:
            if cat_id in excluded:
                continue
            # nan-ok: split parts are validated to reconcile to the parent, so a part without an
            # amount is invalid data rather than a withheld amount.
            part = parent_minor if amount is None else _part_minor(amount, code)
            if absolute and part is not None:
                part = abs(part)
            totals = per_month.setdefault(month[0] if month else None, {})
            _add(totals.setdefault(cat_id, {}), code, part)
    if branches is not None:
        per_month = {key: _branch_totals(totals, branches) for key, totals in per_month.items()}
    # RETURNED IN A STATED ORDER (#514). The dict above is filled from a `GROUP BY`
    # carrying no `ORDER BY` and then from the split rows, so its insertion order is
    # whatever the engine chose to emit — and a caller that ranks on the value and
    # then truncates was letting that decide which category a reader is shown. Every
    # caller states its own tiebreak since #928; this is the floor under them, so a
    # NEW caller cannot quietly inherit an order nobody wrote down.
    #
    # The order is the category id — the tiebreak every ranking of categories in this
    # app uses, because the client resolves names through `categoryNames.<id>` and
    # a name order would therefore differ between the response and the screen
    # reading it. Uncategorised (`None`) sorts last: it is not a category, and it is
    # the one key with no id to compare.
    fold = _spread_fold if spread else _fold_each
    return {
        key: fold(
            dict(sorted(totals.items(), key=lambda kv: (kv[0] is None, kv[0] or ""))), conversion
        )
        for key, totals in per_month.items()
    }


def _branch_totals(
    per_category: Mapping[str | None, _MinorTotals], branches: Mapping[str, Collection[str]]
) -> dict[str | None, _MinorTotals]:
    """Each root's currency totals over itself and the categories under it, where one has any."""
    out: dict[str | None, _MinorTotals] = {}
    for root, members in branches.items():
        for member in (root, *members):
            for code, minor in per_category.get(member, {}).items():
                _add(out.setdefault(root, {}), code, minor)
    return out


def _fold_each(
    per_category: Mapping[_K, _MinorTotals], conversion: Conversion
) -> dict[_K, Money | None]:
    """Each category's currency totals converted once, on its own."""
    return {cat: _fold(currencies, conversion) for cat, currencies in per_category.items()}


def _spread_fold(
    per_category: Mapping[_K, _MinorTotals], conversion: Conversion
) -> dict[_K, Money | None]:
    """V8 (#1849): the categories' total — every currency's total over them, converted once —
    spread over the categories by the largest-remainder method, so they add up to it, of either
    sign (`exact_figures.spread_signed`, #2107). Where the total or a category is withheld, each
    keeps its own fold, as without the spread."""
    merged: _MinorTotals = {}
    for currencies in per_category.values():
        for code, minor in currencies.items():
            _add(merged, code, minor)
    total = _fold(merged, conversion)
    lines = [exact_figures.exact_value(c, *conversion) for c in per_category.values()]
    known = [line for line in lines if line is not None]
    if total is None or len(known) != len(lines):
        return _fold_each(per_category, conversion)
    return dict(zip(per_category, exact_figures.spread_signed(total, known), strict=True))
