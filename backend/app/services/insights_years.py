"""Insights over the years: the table "Where your money goes" (#1663), `GET /api/v1/insights/years`.

The designer's answer to #1662, section 4, measured against her drawing `Balance - Insights v2`.
One view per request — a lens and a window — with every figure worked out here, as on the rest of
the page: the page formats and positions, and never adds, averages or compares.

THE ROWS are the expense categories the Insights page lists (their OWN totals, split-aware and
FX-folded by one `money_agg.category_totals_in_base_by_month` over the whole ledger, in the
dashboard's cashflow scope, each month's spend spread over its categories as the page spreads it,
#1999), ranked by what they cost in the last full year: the seven largest, then Other
(`REST_ID`) with the rest summed; `all_rows` lists every category.

THREE LENSES. `year`: what each category cost each year, in the base. `income`: that as a share of
the year's income, in percent. `month`: the twelve months of one year, in the base.

EXACT SINCE #1849 (ADR-0045). Every amount is `Money` in the installation's base, read from
money_agg's exact functions, each currency's total converted once; a month a missing rate withholds
is None, never zero, and withholds the year and the Other row it is part of. A year and Other are
exact sums. An amount in prices of now is the amount times the index ratio (a float, ADR-0045
decision 7), rounded once. A cell's deviation from its row's mean and a share of income are
ratios of whole minor units, a float (`Ratio`) as a percentage may be; the answer hands each amount
on as `Money`.

THE COLOUR (section 4.4) is always a comparison in the prices of now, whatever the figures show:
  * `year` and `income`: a cell against the mean of its own row over the full years in the window,
    in prices of now (`year`) or as a share (`income`);
  * `month`: a cell against the same month in the three years before it, in prices of now; with
    none of those, no colour.
Within 3 % no colour; beyond it two steps each way, the second past 12 %. The running year is
never coloured, nor is the running month (it is not over). Under two full years, nothing is.

A FULL YEAR has ended, and the ledger reaches its 1 January: the app's observed-month rule
(#1538, #1568) a year at a time. The drawing counts every past year; a ledger that began in June
would otherwise set a half year against whole ones.

THE HALF FIRST YEAR (her answer of 28 September, §1a) is treated as the running year is, being a
part of a year too: its cells are `partial` (muted on the page, never coloured, in every lens), it
is in no row's mean, the sparkline and the two-full-years count leave it out, and its head carries
the month of the first booking (`partial_year`, `partial_from`). Its prices of now average the
index over the months it has. In the month lens a month the ledger did not see from its 1st is no
base for the same month later (#1622).

PRICES OF NOW (section 6, `price_index`): a year's amounts times the index of the latest month
over that year's average index. A cell carries its figure as spent (`shown`) and in prices of now
(`real`); `real` is null where no index reaches, and the colour then has nothing to rest on.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.money import Money, from_minor, to_minor
from app.core.timezone import today_local
from app.models.category import KIND_EXPENSE, Category
from app.models.transaction import Transaction
from app.schemas.money import Ratio
from app.services import exact_figures, fx, money_agg, price_index
from app.services.insights import as_percent
from app.services.observed_months import first_whole_month_from
from app.services.report_scope import NO_FILTER, ReportFilter, category_family

Lens = Literal["year", "income", "month"]

#: Section 4.2: seven full years and the running one.
WINDOW_YEARS = 8
#: Section 4.3: a step of seven, so the window before keeps this one's first year as its last.
WINDOW_STEP = 7
#: Section 4.4: the seven largest, then Other.
TOP_ROWS = 7
REST_ID = "rest"
#: Section 4.4: within 3 % no colour; the second step past 12 %.
NEUTRAL_WITHIN = 0.03
STRONG_BEYOND = 0.12
#: Section 4.4, the month lens: the same month in this many years before.
MONTH_BASE_YEARS = 3
#: Section 4.4: colour needs two full years to compare.
MIN_FULL_YEARS = 2
#: In the income lens a share at or below this many percent is no share: the floor the lens kept
#: when it compared on floats, a tolerance on a percentage, not on money.
SHARE_FLOOR = 0.005


def step_of(deviation: Ratio | None) -> int | None:
    """The colour step of a deviation from its base: 0 within 3 %, ±1 up to 12 %, ±2 beyond; None
    when there is nothing to compare (no base, a withheld figure)."""
    if deviation is None or not math.isfinite(deviation):
        return None
    size = abs(deviation)
    if size <= NEUTRAL_WITHIN:
        return 0
    return (1 if size <= STRONG_BEYOND else 2) * (1 if deviation > 0 else -1)


def deviation_of(
    value: Money | Ratio | None, base: Sequence[Money] | Sequence[Ratio]
) -> Ratio | None:
    """How far `value` lies from the mean of `base`, as a fraction; None without a base, with a
    withheld figure on either side, or over a mean of nothing. Amounts (`Money`) are compared
    exactly, in whole minor units against the exact mean; shares (the income lens) as floats."""
    if value is None or not base:
        return None
    if isinstance(value, Money):
        minors = [to_minor(v) for v in base if isinstance(v, Money)]
        if len(minors) < len(base):
            return None
        exact_mean = Fraction(sum(minors), len(minors))
        if not exact_mean > 0:
            return None
        ratio = (to_minor(value) - exact_mean) / exact_mean
        return ratio.numerator / ratio.denominator
    shares = [v for v in base if not isinstance(v, Money)]
    if not math.isfinite(value) or len(shares) < len(base) or not all(map(math.isfinite, shares)):
        return None
    mean = sum(shares) / len(shares)
    if mean <= SHARE_FLOOR:
        return None
    return (value - mean) / mean


def windows_of(years: Sequence[int]) -> list[list[int]]:
    """The windows ‹ › steps through, the latest first: up to eight years each, ending at the
    running year and stepping back by seven, so each window's first year is the next one's last."""
    out: list[list[int]] = []
    end = years[-1] if years else 0
    while years:
        window = [y for y in years if end - WINDOW_YEARS < y <= end]
        out.append(window)
        if window[0] == years[0]:
            break
        end -= WINDOW_STEP
    return out


def share_of(part: Money | None, whole: Money | None) -> float | None:
    """`part` as a percentage of `whole`, of whole minor units; None when either is withheld or the
    whole is nothing."""
    if part is None or whole is None or not to_minor(whole) > 0:
        return None
    return as_percent(Fraction(to_minor(part), to_minor(whole)))


def total_of(values: Iterable[Money | None], zero: Money) -> Money | None:
    """The exact sum of ``values`` (the months that exist); None when one of them was withheld."""
    total = zero
    for value in values:
        if value is None:
            return None
        total = total + value
    return total


def _positive(value: Money | Ratio | None) -> bool:
    """An amount of at least one minor unit, or a share above the floor."""
    if value is None:
        return False
    return to_minor(value) > 0 if isinstance(value, Money) else value > SHARE_FLOOR


def _cell(
    shown: Money | Ratio | None, real: Money | None, *, exists: bool, deviation: Ratio | None,
    running: bool, partial: bool = False, withheld: bool = False,
) -> dict[str, Any]:
    """One cell. ``withheld`` marks an amount a missing rate left unanswerable: it is not empty, and
    its figure is null."""
    if withheld:
        empty = False
    elif isinstance(shown, Money):
        empty = to_minor(shown) == 0
    else:
        empty = shown is None or (math.isfinite(shown) and abs(shown) <= SHARE_FLOOR)
    return {
        "exists": exists,
        "empty": exists and empty,
        "shown": None if not exists or empty else shown,
        "real": None if not exists or empty else real,
        "deviation": fx.finite_or_none(deviation),
        "step": step_of(deviation),
        "running": running,
        "partial": partial,
    }


@dataclass(frozen=True)
class _Ledger:
    """What the table and the slope read: the ledger's years and every month's totals, in the base."""

    today: date
    first: tuple[int, int]
    #: The first month the ledger saw from its 1st (#1622): a month before it is no month's base.
    first_whole: tuple[int, int]
    years: list[int]
    full_years: list[int]
    #: The ledger's first year when it began after 1 January and has ended: the half first year.
    partial_first: int | None
    #: Per "YYYY-MM": each category's own spending (split-aware, the cashflow's excluded parts out).
    by_month: dict[str, dict[str | None, Money | None]]
    income_by: dict[str, Money | None]
    spent_by: dict[str, Money | None]
    meta: dict[str, Any]
    #: The expense categories with spending anywhere in the ledger, by id.
    cat_ids: list[str]
    #: Nothing, in the base.
    zero: Money


async def _ledger(db: AsyncSession, report_filter: ReportFilter = NO_FILTER) -> _Ledger | None:
    """The ledger in the dashboard's cashflow scope, or None without a single booking.

    UNDER A REPORT'S FILTER (#1744) when the years table is a block of a filtered report, as every
    other block of it is (`report_scope.build_scope`): an account it leaves out leaves the scope,
    and a row filed under a category it leaves out leaves whole, while the category sums skip a
    split's part in one, as the report's category blocks do. The page passes no filter.
    """
    today = today_local()
    # A category the filter leaves out takes its subcategories with it, as in every other block.
    excluded = await category_family(db, report_filter.exclude_category_ids)
    left_out = [*await _cashflow_excluded_category_ids(db), *excluded]
    accounts = [
        aid for aid in await _eb_account_ids(db) if aid not in report_filter.exclude_account_ids
    ]
    own_ibans = await _own_ibans(db)
    scope = _external_cashflow_filter(accounts, own_ibans, left_out)
    # The category sums leave the categories out of the totals PER PART (#1707), by the sum and not
    # on the parent row; only the report filter's own clause stays on the row.
    part_scope = _external_cashflow_filter(
        accounts, own_ibans, list(excluded)
    )
    earliest: date | None = (
        await db.execute(
            select(func.min(Transaction.booking_date)).where(*scope, Transaction.booking_date <= today)
        )
    ).scalar_one_or_none()
    if earliest is None:
        return None
    years = list(range(earliest.year, today.year + 1))
    full_years = [
        y for y in years if y < today.year and (y > earliest.year or earliest == date(y, 1, 1))
    ]
    partial_first = (
        earliest.year if earliest.year < today.year and earliest != date(earliest.year, 1, 1)
        else None
    )
    whole = first_whole_month_from(earliest)
    conversion = await exact_figures.conversion(db)
    window = [Transaction.booking_date >= date(earliest.year, 1, 1), Transaction.booking_date <= today]
    clause = [*window, *scope]
    label = func.strftime("%Y-%m", Transaction.booking_date)
    by_month = await money_agg.category_totals_in_base_by_month(
        db,
        [*window, *part_scope, Transaction.amount < 0],
        *conversion,
        absolute=True,
        excluded_category_ids=left_out,
        spread=True,
    )
    income_by = await money_agg.grouped_in_base(
        db, label, Transaction.amount, [*clause, Transaction.amount > 0], *conversion
    )
    spent_by = await money_agg.grouped_in_base(
        db, label, func.abs(Transaction.amount), [*clause, Transaction.amount < 0], *conversion
    )
    meta = {
        row.id: row
        for row in (
            await db.execute(select(Category.id, Category.name, Category.parent_id, Category.kind))
        ).all()
    }
    spent_on = {
        cid for totals in by_month.values() for cid, total in totals.items()
        if cid is not None and (total is None or to_minor(total) > 0)
    }
    cat_ids = sorted(
        cid for cid in spent_on
        if cid in meta and cid not in (CAT_UNCATEGORIZED, CAT_INTERNAL)
        and meta[cid].kind == KIND_EXPENSE
    )
    return _Ledger(
        today=today, first=(earliest.year, earliest.month), first_whole=(whole.year, whole.month),
        years=years, full_years=full_years, partial_first=partial_first, by_month=by_month, income_by=income_by, spent_by=spent_by, meta=meta, cat_ids=cat_ids,
        zero=from_minor(0, conversion.base),
    )


async def build_years(
    db: AsyncSession, lens: Lens, end: int | None, *, report_filter: ReportFilter = NO_FILTER
) -> dict[str, Any]:
    """The table for one lens. `end` is the window's last year (`year`, `income`) or the year shown
    (`month`); None is the latest window, or the last full year for `month`. `report_filter` is the
    report's, for the block (#1744)."""
    ledger = await _ledger(db, report_filter)
    if ledger is None:
        return _empty(lens, today_local(), await fx.get_base_currency(db))
    today, first, years, full_years = ledger.today, ledger.first, ledger.years, ledger.full_years
    by_month, income_by, spent_by = ledger.by_month, ledger.income_by, ledger.spent_by
    meta, cat_ids, zero = ledger.meta, ledger.cat_ids, ledger.zero
    latest = (today.year, today.month)
    colour = len(full_years) >= MIN_FULL_YEARS

    def exists(y: int, m: int) -> bool:
        """A month from the ledger's first to the running one; outside it the table shows nothing."""
        return first <= (y, m) <= latest

    def months_of(value: Callable[[str], Money | None]) -> dict[int, list[Money | None]]:
        """A year's twelve months: None for a month outside the ledger (`exists` says which) and
        for a month a missing rate withheld."""
        return {
            y: [value(f"{y}-{m:02d}") if exists(y, m) else None for m in range(1, 13)] for y in years
        }

    def withheld(y: int, m: int, value: Money | None) -> bool:
        return exists(y, m) and value is None

    def year_total(y: int, months: list[Money | None]) -> Money | None:
        """The exact sum of the months of ``y`` that exist; None when one of them was withheld."""
        return total_of((months[m - 1] for m in range(1, 13) if exists(y, m)), zero)

    def category(cid: str) -> Callable[[str], Money | None]:
        return lambda key: by_month.get(key, {}).get(cid, zero)

    series_month: dict[str, dict[int, list[Money | None]]] = {
        cid: months_of(category(cid)) for cid in cat_ids
    }
    income_month = months_of(lambda key: income_by.get(key, zero))
    spent_month = months_of(lambda key: spent_by.get(key, zero))

    def size(total: Money | None) -> int:
        return 0 if total is None else to_minor(total)

    last_full = full_years[-1] if full_years else today.year
    ranked = sorted(
        cat_ids,
        key=lambda c: (-size(year_total(last_full, series_month[c][last_full])), meta[c].name, c),
    )
    top, rest = ranked[:TOP_ROWS], ranked[TOP_ROWS:]
    if rest:
        series_month[REST_ID] = {
            y: [
                None if not exists(y, m + 1)
                else total_of((series_month[c][y][m] for c in rest), zero)
                for m in range(12)
            ]
            for y in years
        }
    series_year = {rid: {y: year_total(y, s[y]) for y in years} for rid, s in series_month.items()}
    income_year = {y: year_total(y, income_month[y]) for y in years}
    spent_year = {y: year_total(y, spent_month[y]) for y in years}

    partial_first = ledger.partial_first
    factor = {
        y: price_index.factor(
            y, to_year=latest[0], to_month=latest[1], today=today,
            from_month=first[1] if y == partial_first else 1,
        )
        for y in years
    }

    def real(value: Money | None, y: int) -> Money | None:
        """``value`` in prices of now (`price_index.in_prices_of`)."""
        return None if value is None else price_index.in_prices_of(value, factor[y])

    if lens == "month":
        shown_year = end if end in years else last_full
        columns: list[int] = list(range(1, 13))
        window: list[int] = []

        def cells(rid: str) -> list[dict[str, Any]]:
            out = []
            for m in range(1, 13):
                value = series_month[rid][shown_year][m - 1]
                base = [
                    r for y in range(shown_year - MONTH_BASE_YEARS, shown_year)
                    if y in series_month[rid] and (y, m) >= ledger.first_whole
                    and (r := real(series_month[rid][y][m - 1], y)) is not None
                    and to_minor(r) > 0
                ]
                running = (shown_year, m) == latest
                partial = shown_year == partial_first
                empty = value is None or to_minor(value) == 0
                deviation = (
                    None if running or partial or empty or not colour
                    else deviation_of(real(value, shown_year), base)
                )
                out.append(_cell(value, real(value, shown_year), exists=exists(shown_year, m),
                                 deviation=deviation, running=running, partial=partial,
                                 withheld=withheld(shown_year, m, value)))
            return out

        def foot(kind: str) -> list[dict[str, Any]]:
            out = []
            for m in range(12):
                inc, out_ = income_month[shown_year][m], spent_month[shown_year][m]
                out.append(_foot(kind, inc, out_, shown_year, real, amounts=True))
            return out

        nav = {
            "prev": shown_year - 1 if shown_year - 1 in years else None,
            "next": shown_year + 1 if shown_year + 1 in years else None,
        }
    else:
        windows = windows_of(years)
        # A window's last year steps back by seven from the running year; an `end` between those
        # (a report on 2024, #1668) gets the eight years that end in it, and no arrows.
        at: int | None = next((k for k, w in enumerate(windows) if w[-1] == end), None)
        if at is not None:
            window = windows[at]
        elif end is not None and years[0] <= end < years[-1]:
            window = [y for y in years if end - WINDOW_YEARS < y <= end]
        else:
            at, window = 0, windows[0]
        columns = window
        shown_year = None
        in_view = [y for y in window if y in full_years]

        def measure(rid: str, y: int) -> Money | Ratio | None:
            value = series_year[rid][y]
            return share_of(value, income_year[y]) if lens == "income" else real(value, y)

        def cells(rid: str) -> list[dict[str, Any]]:
            # An empty year (the drawing's null: nothing spent yet) is no part of the base.
            base: Any = [v for y in in_view if _positive(v := measure(rid, y))]
            out = []
            for y in window:
                value = series_year[rid][y]
                running = y == today.year
                empty = value is None or to_minor(value) == 0
                deviation = (
                    None if running or empty or not colour or y not in full_years
                    else deviation_of(measure(rid, y), base)
                )
                partial = y == partial_first
                if lens == "income":
                    out.append(_cell(share_of(value, income_year[y]), None, exists=True,
                                     deviation=deviation, running=running, partial=partial))
                else:
                    out.append(_cell(value, real(value, y), exists=True, deviation=deviation,
                                     running=running, partial=partial, withheld=value is None))
            return out

        def foot(kind: str) -> list[dict[str, Any]]:
            return [
                _foot(kind, income_year[y], spent_year[y], y, real, amounts=lens != "income")
                for y in window
            ]

        nav = {
            "prev": windows[at + 1][-1] if at is not None and at + 1 < len(windows) else None,
            "next": windows[at - 1][-1] if at is not None and at > 0 else None,
        }

    def spark(rid: str) -> list[dict[str, Any]]:
        """Section 4.5: over every full year, in prices of now (a share for `income`)."""
        points = []
        for y in full_years:
            value = series_year[rid][y]
            v = share_of(value, income_year[y]) if lens == "income" else real(value, y)
            if v is not None:
                points.append({"year": y, "value": v})
        return points

    def row(rid: str) -> dict[str, Any]:
        name = None if rid == REST_ID else meta[rid].name
        fam = None if rid == REST_ID else (
            meta[rid].parent_id if meta[rid].parent_id in meta else rid
        )
        return {
            "id": rid, "name": name, "family_id": fam,
            "family_name": None if fam is None else meta[fam].name,
            "cells": cells(rid), "spark": spark(rid),
        }

    kinds = ("spent", "over") if lens == "income" else ("spent", "income", "over", "savings_rate")
    last = price_index.last_month()
    return {
        "base_currency": zero.currency,
        "lens": lens,
        "years": years,
        "full_years": full_years,
        "running_year": today.year,
        "through_month": today.month,
        "partial_year": partial_first,
        "partial_from": first[1] if partial_first is not None else None,
        "columns": columns,
        "window": window,
        "shown_year": shown_year,
        "nav": nav,
        "colour": colour,
        "prices": {
            "year": today.year,
            "available": any(f is not None for f in factor.values()),
            "through": f"{last[0]}-{last[1]:02d}" if last is not None and last < latest else None,
        },
        "rows": [row(c) for c in top] + ([row(REST_ID)] if rest else []),
        "all_rows": [row(c) for c in ranked],
        "foot": {kind: foot(kind) for kind in kinds},
    }


def slope_years(
    years: Sequence[int], full_years: Sequence[int], a: int | None, b: int | None
) -> tuple[int, int] | None:
    """The two years "How it shifts" compares (section 5), earlier first.

    Two years of the ledger, as asked. Otherwise the default: the first full year in the latest
    window and the last full year; with one full year (or both defaults the same year), that year
    and the running one; without a full year, the first year and the running one. A half first year
    is therefore never the default while a full year is in view (her answer of 28 September, §1b);
    it is picked in the table. A ledger of one year has nothing to compare: None."""
    if a is not None and b is not None and a != b and a in years and b in years:
        return (min(a, b), max(a, b))
    if len(years) < 2:
        return None
    running = years[-1]
    window = windows_of(years)[0]
    in_view = [y for y in window if y in full_years]
    if in_view and in_view[0] != full_years[-1]:
        return (in_view[0], full_years[-1])
    if full_years:
        return (full_years[-1], running)
    return (years[0], running)


async def build_slope(db: AsyncSession, a: int | None, b: int | None) -> dict[str, Any] | None:
    """Each expense category's share of a year's spending, in two years (section 5): the slope
    "How it shifts" draws it. A share is of the trend card's year (#1578, #1979): every category's
    own total, Uncategorised included, and a row filed under no category left out, as the card and
    the month page leave it. The running year counts to today. None without two years to compare,
    or when either year's spending is nothing or was withheld by a missing rate (#1581)."""
    ledger = await _ledger(db)
    if ledger is None:
        return None
    pair = slope_years(ledger.years, ledger.full_years, a, b)
    if pair is None:
        return None
    before, after = pair

    zero = ledger.zero

    def year_totals(y: int) -> dict[str, Money | None]:
        """Each category's exact total over the year; None where a month of it was withheld."""
        out: dict[str, Money | None] = {}
        for key, totals in ledger.by_month.items():
            if key.startswith(f"{y}-"):
                for cid, total in totals.items():
                    if cid is not None:
                        out[cid] = total_of((out.get(cid, zero), total), zero)
        return out

    then, now = year_totals(before), year_totals(after)
    then_sum, now_sum = total_of(then.values(), zero), total_of(now.values(), zero)
    if then_sum is None or now_sum is None or not (to_minor(then_sum) > 0 and to_minor(now_sum) > 0):
        return None
    shares: list[dict[str, Any]] = [
        {
            "category_id": cid,
            "previous": share_of(then.get(cid, zero), then_sum),
            "current": share_of(now.get(cid, zero), now_sum),
        }
        for cid in ledger.cat_ids
        if _positive(then.get(cid, zero)) or _positive(now.get(cid, zero))
    ]
    shares.sort(key=lambda share: (-share["current"], share["category_id"]))
    running = after == ledger.today.year
    return {
        "year": after,
        "previous_year": before,
        # Her answer of 28 September, §1b: the half first year, picked in the table, says since when.
        "previous_from": ledger.first[1] if before == ledger.partial_first else None,
        "through_month": ledger.today.month if running else 12,
        "running": running,
        "shares": shares,
    }


def _foot(
    kind: str, income: Money | None, spent: Money | None, year: int,
    real: Callable[[Money | None, int], Money | None], *, amounts: bool,
) -> dict[str, Any]:
    """One cell of the rows under the table (section 4.6): what went out, came in, was left over,
    and the savings rate ((in − out) / in); in the income lens what went out and was left over as
    a share of income. These rows are never coloured."""
    over = None if income is None or spent is None else income - spent
    if kind == "savings_rate" or not amounts:
        value = {"spent": spent, "over": over}.get(kind) if kind != "savings_rate" else over
        return {"shown": share_of(value, income), "real": None}
    value = {"spent": spent, "income": income, "over": over}[kind]
    return {"shown": value, "real": real(value, year)}


def _empty(lens: Lens, today: date, base: str) -> dict[str, Any]:
    return {
        "base_currency": base, "lens": lens, "years": [], "full_years": [], "running_year": today.year,
        "through_month": today.month, "partial_year": None, "partial_from": None, "columns": [], "window": [], "shown_year": None,
        "nav": {"prev": None, "next": None}, "colour": False,
        "prices": {"year": today.year, "available": False}, "rows": [], "all_rows": [], "foot": {},
    }
