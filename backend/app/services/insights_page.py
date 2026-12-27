"""The Insights page's month, `GET /api/v1/insights/month` (the designer's brief of 25 September
2026).

ONE ANSWER PER CALENDAR MONTH, and every sum, mean and percentage in it is worked out here: the page
formats and positions, and never adds. A month is a calendar month; the running one counts to
today, and is set against the same days of the months before it (#1568).

EXACT SINCE #1849 (ADR-0045). Every amount is `Money` in the installation's base
(`fx.get_base_currency`), read from money_agg's exact functions, each currency's total converted
once; a figure a missing rate withholds is None, never zero. Sums and differences are exact; a
normal is divided once and rounded once (`insights.normal_of`); an amount in the prices of another
year is the amount times the index ratio (a float, ADR-0045 decision 7), rounded once. Money is
compared in whole minor units of the base; the threshold on a difference (`SAME_BELOW`) is the
same money on every base (`assistant.base_threshold`), those on a change (`FRUGAL_BELOW`,
`EXPENSIVE_ABOVE`) ratios. Each figure leaves as `Money` (`MoneyNumber`), a withheld one as None.

THE SCOPE IS THE DASHBOARD'S CASHFLOW, verbatim: `_external_cashflow_filter` over the linked
accounts — no transfer to an own IBAN, no internal transfer, no duplicate, nothing left out of the
totals. It is also what the report builder counts (`report_scope.SCOPE_CASHFLOW`), so a month's
"spent" is the Expenses KPI's figure for the same days. A category's series is its OWN total, not
folded into its parent, split-aware and FX-folded by ONE `money_agg.category_totals_in_base_by_month`
over the whole history: the dashboard's category trends count it the same way, a month at a time.

The rules (the normal, the band, the findings, the words for holiday pay) are pure functions in
`insights.py`, and trips are `trips.py`; this module puts the ledger's window around them.
"""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from fractions import Fraction
from typing import Any, Literal

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _categories_per_part,
    _eb_account_ids,
    _external_cashflow_filter,
    _net_worth_as_of_in_base,
    _own_ibans,
)
from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.money import Money, from_minor, to_minor
from app.core.month_bounds import month_bounds_inclusive
from app.core.timezone import today_local
from app.models.category import KIND_EXPENSE, Category
from app.models.transaction import Transaction
from app.services import (
    assistant,
    exact_figures,
    insights,
    money_agg,
    net_worth_history,
    observed_months,
    price_index,
)
from app.services.measured_series import nothing_measured
from app.services.net_worth_entries import any_entry_in_window
from app.services.trips import trips_between

#: A difference under this many euro-sized units of the base (`assistant.base_threshold`) reads
#: "equal to …" (brief §4). A threshold on a difference, never an equality.
SAME_BELOW = 15
#: The masthead's first sentence (brief §4): spending more than 4 % under the base is frugal, more
#: than 8 % over it expensive; a shortfall wins over both.
FRUGAL_BELOW = -0.04
EXPENSIVE_ABOVE = 0.08
#: The row on a first visit: the six largest categories of the running month (brief §6).
DEFAULT_ROW_SIZE = 6
Tone = Literal["frugal", "expensive", "ordinary", "shortfall"]


def _key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def _first_day(month: str) -> date:
    return date(int(month[:4]), int(month[5:7]), 1)


def _total(values: Iterable[Money | None], zero: Money) -> Money | None:
    """The exact sum of ``values``; None when one of them was withheld."""
    total = zero
    for value in values:
        if value is None:
            return None
        total = total + value
    return total


def _tone(spent: Money, base_spent: Money, over: Money) -> Tone:
    """The masthead's first sentence against one base (brief §4): the money in whole minor units,
    the change an exact ratio against the two bounds."""
    if to_minor(over) < 0:
        return "shortfall"
    if not to_minor(base_spent) > 0:
        # Nothing spent in the base: any spending now is more than it, and none is the same.
        return "expensive" if to_minor(spent) > 0 else "ordinary"
    change = Fraction(to_minor(spent - base_spent), to_minor(base_spent))
    if change < Fraction(str(FRUGAL_BELOW)):
        return "frugal"
    if change > Fraction(str(EXPENSIVE_ABOVE)):
        return "expensive"
    return "ordinary"


def _compare(
    now: tuple[Money | None, Money | None],
    base: tuple[Money | None, Money | None] | None,
    base_month: str | None,
    same_below: Money,
) -> dict[str, Any] | None:
    """The shown month (its spent, its income) against one base, or None when that base does not
    exist. A figure a missing exchange rate made unanswerable gets no comparison either: a tone
    over it would be a sentence about a number nobody has."""
    if base is None:
        return None
    (spent, income), (base_spent, base_income) = now, base
    if spent is None or income is None or base_spent is None or base_income is None:
        return None
    over, base_over = income - spent, base_income - base_spent
    d_spent, d_income, d_over = spent - base_spent, income - base_income, over - base_over
    return {
        "base_month": base_month,
        "spent": base_spent,
        "income": base_income,
        "over": base_over,
        "d_spent": d_spent,
        "d_income": d_income,
        "d_over": d_over,
        "same_spent": abs(d_spent.amount) < same_below.amount,
        "same_income": abs(d_income.amount) < same_below.amount,
        "same_over": abs(d_over.amount) < same_below.amount,
        "tone": _tone(spent, base_spent, over),
    }


def _over(income: Money | None, spent: Money | None) -> Money | None:
    """Income minus spent, exactly; None when either was withheld."""
    return None if income is None or spent is None else income - spent


def _figures_of(
    spent: Mapping[str, Money | None], income: Mapping[str, Money | None], month: str
) -> tuple[Money | None, Money | None] | None:
    """A ledger month's spent and income, or None when the ledger did not observe the month."""
    return (spent[month], income[month]) if month in spent else None


def _normals(
    spent: Mapping[str, Money | None], income: Mapping[str, Money | None], month: str
) -> tuple[Money, Money] | None:
    """The normal's spent and income for ``month``, or None while there is no normal yet."""
    normal_spent = insights.normal_of(spent, month)
    normal_income = insights.normal_of(income, month)
    if normal_spent is None or normal_income is None:
        return None
    return normal_spent, normal_income


def _pct(value: Money | None, ref: Money | Fraction | None) -> float | None:
    """(value − ref) / ref as a percentage (`insights.percent_of`); None without a reference,
    against zero or below, or for a withheld value. A normal is its exact mean (`insights.mean_of`)."""
    if value is None or ref is None:
        return None
    return insights.percent_of(value, ref)


def _year_to_date(
    series_by_cat: Mapping[str, Mapping[str, Money | None]], year: int, through: int, zero: Money
) -> dict[str, Money | None]:
    """Each category's spending from January through month ``through`` of ``year``."""
    keys = [f"{year:04d}-{month:02d}" for month in range(1, through + 1)]
    return {
        cid: _total((series.get(key, zero) for key in keys), zero)
        for cid, series in series_by_cat.items()
    }


def _spent_to_date(
    by_month: Mapping[str, Mapping[str | None, Money | None]], year: int, through: int, zero: Money
) -> Money | None:
    """Everything spent from January through month ``through`` of ``year``: every category's total,
    Uncategorized and a category the page does not draw included, as the trend card adds up its
    year (#1578). A row filed under no category at all is left out there, and here."""
    keys = [f"{year:04d}-{month:02d}" for month in range(1, through + 1)]
    return _total(
        (total for key in keys for cid, total in by_month.get(key, {}).items() if cid is not None),
        zero,
    )


def _share(part: Money | None, whole: Money) -> float:
    """``part`` as a percentage of ``whole`` (above zero), of whole minor units; not-a-number for a
    withheld part, as the float division made it."""
    return math.nan if part is None else insights.as_percent(Fraction(to_minor(part), to_minor(whole)))


async def _income_extras(
    db: AsyncSession, scope: list[ColumnElement[bool]], first: str, last: str, today: date
) -> dict[str, str]:
    """Month → the extra its incoming payments name, from ``first`` through ``last`` (brief §8):
    the words on the rows, never an amount or a calendar guess."""
    month_label = func.strftime("%Y-%m", Transaction.booking_date)
    rows = (
        await db.execute(
            select(month_label, Transaction.description, Transaction.counterparty_name).where(
                *scope,
                Transaction.amount > 0,
                Transaction.booking_date >= _first_day(first),
                Transaction.booking_date <= min(month_bounds_inclusive(_first_day(last))[1], today),
            )
        )
    ).all()
    texts: dict[str, list[str | None]] = defaultdict(list)
    for month, description, counterparty in rows:
        texts[str(month)].extend((description, counterparty))
    named = {month: insights.income_extra(words) for month, words in texts.items()}
    return {month: extra for month, extra in named.items() if extra is not None}


async def build_month(db: AsyncSession, month: str | None) -> dict[str, Any]:
    """The page for ``month`` ("YYYY-MM", already validated; None is the running month), exactly
    as `GET /insights/month` answers it. A month outside the ledger is clamped to it: from the
    ledger's third month (the stepper's floor) to the running one."""
    today = today_local()
    current = _key(today)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    scope = _external_cashflow_filter(
        await _eb_account_ids(db), await _own_ibans(db), excluded_cat_ids
    )
    earliest = (
        await db.execute(
            select(func.min(Transaction.booking_date)).where(
                *scope, Transaction.booking_date <= today
            )
        )
    ).scalar_one_or_none()
    months = [current if earliest is None else _key(earliest)]
    while months[-1] < current:
        months.append(insights.month_shift(months[-1], 1))
    # A month is observed only from the ledger's 1st (`observed_months`): a first month the ledger
    # began partway through stays on the page, and nothing is judged against it.
    observed = (
        months
        if earliest is None
        else [m for m in months if m >= _key(observed_months.first_whole_month_from(earliest))]
    )
    # The stepper's floor: the first month with three observed months before it (a normal's
    # minimum); a ledger too young for one stops at today's.
    first_steppable = next(
        (m for m in months if sum(1 for o in observed if o < m) >= insights.NORMAL_MIN_MONTHS),
        current,
    )
    shown = min(max(month or current, first_steppable), current)
    before = sum(1 for m in observed if m < shown)
    if before < insights.NORMAL_MIN_MONTHS:
        history = "none"
    elif before < insights.NORMAL_WINDOW_MONTHS:
        history = "short"
    else:
        history = "full"

    conversion = await exact_figures.conversion(db)
    base_currency = conversion.base
    zero = from_minor(0, base_currency)
    window = [
        Transaction.booking_date >= _first_day(months[0]),
        Transaction.booking_date <= today,
        *scope,
    ]
    month_label = func.strftime("%Y-%m", Transaction.booking_date)
    income_by = await money_agg.grouped_in_base(
        db, month_label, Transaction.amount, [*window, Transaction.amount > 0], *conversion
    )
    spent_by = await money_agg.grouped_in_base(
        db, month_label, func.abs(Transaction.amount), [*window, Transaction.amount < 0], *conversion
    )
    # A category left out of the totals is left out PER PART (#1707): by the sum, not on the parent.
    # THE ROWS ADD UP TO THEIR MONTH (V8, the owner's decision of 1 October 2026): each month's
    # spend, each currency's total converted once, is spread over its categories by the
    # largest-remainder method, so the categories and their shares add up to what they stand under.
    by_month = await money_agg.category_totals_in_base_by_month(
        db,
        _categories_per_part([*window, Transaction.amount < 0]),
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_cat_ids,
        spread=True,
    )
    # THE RUNNING MONTH AGAINST THE SAME DAYS (#1568): it counts to today, so what it is set
    # against counts every month to the same day, the KPI band's window (#1080). A past month
    # shown is whole, and so is everything it is set against.
    to_day = [*window, extract("day", Transaction.booking_date) <= today.day]
    income_to_day = await money_agg.grouped_in_base(
        db, month_label, Transaction.amount, [*to_day, Transaction.amount > 0], *conversion
    )
    spent_to_day = await money_agg.grouped_in_base(
        db, month_label, func.abs(Transaction.amount), [*to_day, Transaction.amount < 0], *conversion
    )
    by_month_to_day = await money_agg.category_totals_in_base_by_month(
        db,
        _categories_per_part([*to_day, Transaction.amount < 0]),
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_cat_ids,
        spread=True,
    )
    running = shown == current
    # A series carries every month of the ledger, a month without rows as zero and a withheld one
    # as None (see `insights`).
    income = {m: income_by.get(m, zero) for m in months}
    spent = {m: spent_by.get(m, zero) for m in months}
    # What the shown month is set against: the observed months, each to today's day while the
    # running month is shown. The shown month's own figure is the same either way.
    base_income = {m: (income_to_day if running else income_by).get(m, zero) for m in observed}
    base_spent = {m: (spent_to_day if running else spent_by).get(m, zero) for m in observed}

    meta = {
        row.id: row
        for row in (
            await db.execute(select(Category.id, Category.name, Category.parent_id, Category.kind))
        ).all()
    }
    # A month a missing rate made unanswerable is spending too (#1581), so its category is listed.
    with_spend = {
        cid
        for totals in by_month.values()
        for cid, total in totals.items()
        if total is None or to_minor(total) > 0
    }
    series_by_cat: dict[str, dict[str, Money | None]] = {}
    for cid in sorted(c for c in with_spend if c is not None):
        if cid in (CAT_UNCATEGORIZED, CAT_INTERNAL) or cid not in meta:
            continue
        if meta[cid].kind != KIND_EXPENSE:
            continue
        # ONE UNCONVERTIBLE ROW LEAVES ITS MONTH UNANSWERABLE, NOT THE CATEGORY (#1581): it stays,
        # marked `unmeasured`; that month is not-a-number, and so is every normal, band and share
        # it is part of. Not-a-number fails every comparison in `insights`, so no finding rests on it.
        series_by_cat[cid] = {m: by_month.get(m, {}).get(cid, zero) for m in months}
    family = {
        cid: meta[cid].parent_id if meta[cid].parent_id in meta else cid for cid in series_by_cat
    }
    # Per category, the observed months whole and to today's day: the running month is set
    # against the second wherever it is judged, a past month against the first.
    whole_by_cat = {cid: {m: series[m] for m in observed} for cid, series in series_by_cat.items()}
    to_day_by_cat = {
        cid: {m: by_month_to_day.get(m, {}).get(cid, zero) for m in observed}
        for cid in series_by_cat
    }
    base_by_cat = to_day_by_cat if running else whole_by_cat

    bounds = month_bounds_inclusive(_first_day(shown))
    month_first, month_last = bounds[0].isoformat(), bounds[1].isoformat()
    trips = await trips_between(db, _first_day(months[0]), today)
    overlapping = [
        trip for trip in trips if trip["start"] <= month_last and trip["end"] >= month_first
    ]
    # Her §3.3 (#1662 v2): the chart names a trip at its own month in any of the three years it
    # marks, not only in the shown month; a trip is placed at the month it began.
    chart_trips = [trip for trip in trips if int(shown[:4]) - 2 <= int(trip["start"][:4]) <= int(shown[:4])]
    # Two trips in one month: the one with more payments, then the earlier one.
    trip: dict[str, Any] | None = (
        min(overlapping, key=lambda t: (-t["payments"], t["start"], t["country3"]))
        if overlapping
        else None
    )

    prev_month, yoy_month = insights.month_shift(shown, -1), insights.month_shift(shown, -12)
    # The thin lines (#1666): every year before the three marked ones, in the shown year's prices
    # (`price_index.in_prices_of`, a half first year averaged over its months). Where no index
    # reaches, a year stays as spent and `earlier_prices.available` says so; the marked years never
    # convert.
    shown_year = int(shown[:4])
    first_year, first_month = int(months[0][:4]), int(months[0][5:7])
    earlier_years = range(first_year, shown_year - 2)
    factor = {
        y: price_index.factor(
            y, to_year=shown_year, today=today, from_month=first_month if y == first_year else 1
        )
        for y in earlier_years
    }

    def earlier_of(series: Mapping[str, Money | None]) -> list[dict[str, Any]]:
        out = []
        for y in earlier_years:
            spent = [series.get(f"{y}-{m:02d}") for m in range(1, 13)]
            if not any(v is not None and to_minor(v) != 0 for v in spent):
                continue
            f = factor[y]
            out.append({
                "year": y,
                "values": [
                    v if v is None or f is None else price_index.in_prices_of(v, f) for v in spent
                ],
            })
        return out

    categories: list[dict[str, Any]] = []
    # Grouped by family (its root first), then by id: an order that does not move when the month
    # does, and does not depend on the language a name is shown in.
    for cid in sorted(series_by_cat, key=lambda c: (family[c], c != family[c], c)):
        series, base = series_by_cat[cid], base_by_cat[cid]
        value, normal = series[shown], insights.normal_of(base, shown)
        mean = insights.mean_of(base, shown)
        band = insights.band_of(base, shown)
        # THE SAME MONTH A YEAR EARLIER, for the line over the years chart beside the value and the
        # normal (#1568, her answer of 26 September 2026). In the running month it counts the same
        # days they do: the row's own base, so a month the ledger did not see from its 1st has
        # none. A past month's is whole, as the chart's line draws it.
        year_earlier = base.get(yoy_month) if running else series.get(yoy_month)
        # Each month's own normal, for the grid of every month (brief §6): a cell is shaded against
        # the normal of ITS month, not the shown one's. The running month's cell counts to today, so
        # its normal is taken over the same days (#1568).
        normals = [
            insights.normal_of((to_day_by_cat if m == current else whole_by_cat)[cid], m)
            for m in months
        ]
        means = [
            insights.mean_of((to_day_by_cat if m == current else whole_by_cat)[cid], m)
            for m in months
        ]
        categories.append(
            {
                "id": cid,
                "name": meta[cid].name,
                "family_id": family[cid],
                "family_name": meta[family[cid]].name,
                "values": [series[m] for m in months],
                "normals": normals,
                # Each month against its own normal, in percent (#1667): the grid's tooltip says it
                # in words. Null where the month has no normal or a rate withheld its figure.
                "normal_pcts": [_pct(series[m], means[k]) for k, m in enumerate(months)],
                "value": value,
                "normal": normal,
                "band": band,
                "delta_pct": {
                    "prev": _pct(value, base.get(prev_month)),
                    "yoy": _pct(value, base.get(yoy_month)),
                    "norm": _pct(value, mean),
                },
                "year_earlier": year_earlier,
                "earlier": earlier_of(series),
                # The first month with spending (her drawing, #1662 v2 §3.5): the grid leaves the
                # months before it empty, as the table leaves a year before the ledger.
                "since": next(
                    (m for m in months if (v := series[m]) is None or to_minor(v) > 0), None
                ),
                "unmeasured": None in series.values(),
            }
        )
    # The six largest of the RUNNING month (brief §6), whichever month is shown; a month too young
    # to rank six is filled from the whole history's totals, and a tie goes to the id.
    # A figure a missing rate made unanswerable has no size (#1581): it ranks after every measured one.
    def _size(value: Money | None) -> tuple[bool, int]:
        return (True, 0) if value is None else (False, -to_minor(value))

    default_row = sorted(
        series_by_cat,
        key=lambda c: (
            *_size(series_by_cat[c][current]), *_size(_total(series_by_cat[c].values(), zero)), c
        ),
    )[:DEFAULT_ROW_SIZE]
    # The grid's rows (her drawing, #1662 v2 §3.5): the largest of the last calendar year first, as
    # the table ranks them, then of the running year; the list stays grouped by family.
    last_year, this_year = str(int(current[:4]) - 1), current[:4]

    def _year_total(cid: str, year: str) -> Money | None:
        return _total((v for m, v in series_by_cat[cid].items() if m.startswith(year)), zero)

    grid_order = sorted(
        series_by_cat,
        key=lambda c: (
            *_size(_year_total(c, last_year)), *_size(_year_total(c, this_year)), meta[c].name, c
        ),
    )

    # The up-to-twelve months ending at the shown one that the ledger covers: the sparklines and
    # the income-against-spending chart. A month before the ledger is not drawn as a zero.
    twelve = [m for m in (insights.month_shift(shown, k) for k in range(-11, 1)) if m in spent]
    findings: list[dict[str, Any]] = []
    if history != "none":
        above = insights.category_above_normal(base_by_cat, shown)
        below = insights.category_below_normal(base_by_cat, shown)
        # A streak is months above their own normals, so it walks whole months: cut to today's
        # day, its earlier months would be judged on part of themselves and its mean read as a
        # month's. The running month's own step is then its figure so far against whole months,
        # which can miss a streak early in the month and never makes one up.
        third = insights.category_streak(
            whole_by_cat, shown, exclude=above["category_id"] if above else None
        ) or insights.savings_rate(base_income, base_spent, shown)
        # The number is the slot, so a missing 02 leaves 01 and 03: the explanation asks by it.
        for number, finding in ((1, above), (2, below), (3, third)):
            if finding is None:
                continue
            cid = finding["category_id"]
            entry: dict[str, Any] = {"number": number, **finding}
            if number in (1, 2):
                # THE NOTE SAYS A MONTH (#1568): "usually X a month" gets the whole-month normal.
                entry["normal_month"] = (
                    insights.normal_of(whole_by_cat[cid], shown) if running else finding["normal"]
                )
            if cid is None:
                entry["spark"] = [_over(income[m], spent[m]) for m in twelve]
            else:
                entry["spark"] = [series_by_cat[cid][m] for m in twelve]
                # A trip is named where its payments are: on a finding about their category.
                entry["trip"] = trip if trip is not None and cid in trip["category_ids"] else None
            findings.append(entry)

    year, through = int(shown[:4]), int(shown[5:7])
    previous_totals = _year_to_date(series_by_cat, year - 1, through, zero)
    current_totals = _year_to_date(series_by_cat, year, through, zero)
    # ONE DENOMINATOR WITH THE TREND CARD (#1578): a share is of everything spent in those months,
    # as `/dashboard/multi-category-trend` adds up the card's year, the uncategorised included.
    previous_sum = _spent_to_date(by_month, year - 1, through, zero)
    current_sum = _spent_to_date(by_month, year, through, zero)
    # A previous year, for where the money goes, is spending in the same months of it: a share of
    # nothing is no share, on either side. Spending a missing rate made unanswerable is spending, so
    # the year is there; but a share of a whole nobody measured is no share either (#1581): none,
    # rather than the others' adding up to 100 % without it.
    has_previous_year = previous_sum is None or to_minor(previous_sum) > 0
    slope: dict[str, Any] | None = None
    if (
        previous_sum is not None
        and current_sum is not None
        and to_minor(previous_sum) > 0
        and to_minor(current_sum) > 0
    ):
        shares: list[dict[str, Any]] = [
            {
                "category_id": cid,
                "previous": _share(previous_totals[cid], previous_sum),
                "current": _share(current_totals[cid], current_sum),
            }
            for cid in series_by_cat
        ]
        shares.sort(key=lambda share: (-share["current"], share["category_id"]))
        slope = {
            "year": year,
            "previous_year": year - 1,
            "through_month": through,
            "shares": shares,
        }

    extras = await _income_extras(db, scope, twelve[0], shown, today)
    over_of = {m: _over(income[m], spent[m]) for m in twelve}
    cashflow: list[dict[str, Any]] = [
        {
            "month": m,
            "income": income[m],
            "spent": spent[m],
            "over": over_of[m],
            "income_extra": extras.get(m),
        }
        for m in twelve
    ]
    # The note under it (brief §8): how many months kept something (income at least spending,
    # within tolerance) and which kept the most, more than the tolerance; a tie goes to the earlier.
    # THREE COUNTS, AND A MONTH IN NONE OF THEM (#1581). A month with an amount a missing rate made
    # unanswerable is withheld, where it counted as falling short; a month without a single row
    # kept nothing, where it counted as keeping something; and the page is told how many fell
    # short, which it read off the kept count.
    widest: str | None = None
    kept = short = withheld = 0
    for m in twelve:
        over = over_of[m]
        if over is None:
            withheld += 1
            continue
        if m in income_by or m in spent_by:
            if to_minor(over) >= 0:
                kept += 1
            else:
                short += 1
        widest_over = None if widest is None else over_of[widest]
        if to_minor(over) > 0 and (widest_over is None or over.amount > widest_over.amount):
            widest = m
    cashflow_summary = {
        "kept_months": kept,
        "widest_month": widest,
        "short_months": short,
        "withheld_months": withheld,
    }

    # Net worth: each month's last point, and the running month live — the history chart's rule
    # (`dashboard_trends.get_net_worth_history`), so the two end on the same figure: the stored
    # snapshots with what was entered later, and before the first one the month ends calculated
    # from bookings and dated valuations (#1559). No point at all is no series, as there; a month
    # whose last point is withheld has no value rather than an earlier day's.
    worth_days = await net_worth_history.net_worth_series(
        db, from_date=None, to_date=today, today=today
    )
    last_of_month = {_key(point.day): point for point in worth_days}
    worth = {m: p.figure for m, p in last_of_month.items() if p.figure is not None}
    computed = {m: p.computed for m, p in last_of_month.items()}
    if worth_days:
        live, _as_of = await _net_worth_as_of_in_base(db, today)
        if live is not None:
            worth[current] = live
            computed[current] = False
    # Nothing measured is no series (#1538), the floor the report builder shares: an instance with
    # nothing connected stores a 0.00 snapshot every night.
    if await nothing_measured(db, worth.values()):
        worth = {}
    exact_worth = sorted(worth.items())
    net_worth: list[dict[str, Any]] = [
        {"month": m, "value": v, "computed": computed[m]} for m, v in exact_worth
    ]
    net_worth_high = (
        net_worth[max(range(len(exact_worth)), key=lambda k: exact_worth[k][1].amount)]
        if net_worth
        else None
    )
    # Its change over the twelve months up to the shown one (brief §9): the last value at or before
    # it against the last one twelve months earlier, or against the first value when the series is
    # younger than that (`full` says which).
    def _at_or_before(month: str) -> dict[str, Any] | None:
        found = None
        for point in net_worth:
            if point["month"] <= month:
                found = point
        return found

    at_shown, twelve_back = _at_or_before(shown), _at_or_before(insights.month_shift(shown, -12))
    since = twelve_back or (net_worth[0] if net_worth else None)
    net_worth_change = (
        None
        if at_shown is None or since is None or since is at_shown
        else {
            "value": worth[at_shown["month"]] - worth[since["month"]],
            "since": since["month"],
            "full": twelve_back is not None,
        }
    )
    # AN ENTRY IS NOT A CHANGE (#1559). Since the past is calculated, the older point leaves out
    # what was not known yet: a house valued from 2023 on, a wallet, an account without bookings.
    # Its arrival between the two points would read as a year of saving. The dashboard card marks
    # such a period as an entry; here the sentence has no room for that, so it is not said.
    if net_worth_change is not None and since is not None and at_shown is not None:
        start = last_of_month[since["month"]].day if since["month"] in last_of_month else None
        end = today if at_shown["month"] == current else last_of_month[at_shown["month"]].day
        if start is not None and await any_entry_in_window(
            db, from_date=start + timedelta(days=1), to_date=end
        ):
            net_worth_change = None

    now = (spent[shown], income[shown])
    same = assistant.base_threshold(SAME_BELOW, conversion)
    # NO LEDGER, NO MONTH AND NO FIGURE (#1538). `months` is then only the running month the rest
    # was worked out in: listing it, or its sums over nothing, would state a month nobody measured.
    ledger = earliest is not None
    return {
        "base_currency": base_currency,
        "month": shown,
        "months": months if ledger else [],
        "first_steppable": first_steppable,
        "history": history,
        # Today's day while the running month is shown: the day every base counts to (#1568).
        "through_day": today.day if running else None,
        "has_previous_year": has_previous_year,
        "figures": (
            {"spent": now[0], "income": now[1], "over": _over(now[1], now[0])}
            if ledger
            else None
        ),
        "compare": {
            "prev": _compare(
                now, _figures_of(base_spent, base_income, prev_month), prev_month, same
            ),
            "yoy": _compare(now, _figures_of(base_spent, base_income, yoy_month), yoy_month, same),
            "norm": _compare(now, _normals(base_spent, base_income, shown), None, same),
        },
        "categories": categories,
        # The prices the thin lines are in (§3.1): the shown year's, when the index reaches every
        # year they draw.
        "earlier_prices": {
            "year": shown_year,
            "available": all(f is not None for f in factor.values()),
        },
        "default_row": default_row,
        "grid_order": grid_order,
        "findings": findings,
        "trip": trip,
        "chart_trips": chart_trips,
        "slope": slope,
        "cashflow": cashflow,
        "cashflow_summary": cashflow_summary,
        "net_worth": net_worth,
        "net_worth_high": net_worth_high,
        "net_worth_change": net_worth_change,
    }
