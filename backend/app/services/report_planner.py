"""Render planner for report builder widgets.

Builds safe SQLAlchemy aggregation queries from validated widget config.
Only allow-listed datasources, dimensions, and metrics are accepted.
"""
from __future__ import annotations

import ast
import calendar
import json
import math
import operator
import re
import sys
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, NamedTuple

from sqlalchemy import case, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.money import (
    Money,
    Unrounded,
    _half_away_from_zero,
    decimal_from_json,
    from_minor,
    to_float_for_unconverted,
    to_minor,
)
from app.models.account import Account
from app.models.category import Category
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.schemas.figure_trace import FLAG_CRYPTO_NEVER_VALUED
from app.schemas.money import Mixed, money_number
from app.services import (
    age_of_money,
    exact_figures,
    fx,
    fx_health,
    insights_years,
    money_agg,
)
from app.services.merchant_lookup import strip_payment_metadata
from app.services.recurring_expenses import detect_recurring_expenses, effective_tab, tab_overrides
from app.services.report_scope import (
    NO_FILTER,
    ReportFilter,
    ReportScope,
    ScopeCache,
    ScopedConditions,
    categories_per_part,
    for_own_transfers,
    left_out_in_window,
    require_scope,
    scope_for_datasource,
)


class ReportPlannerValidationError(ValueError):
    """Raised when planner input is semantically invalid."""


class ReportPlannerUnsupportedDatasourceError(ValueError):
    """Raised when a datasource is valid but not implemented yet."""


_DATASOURCE_ALIASES: dict[str, str] = {
    "top_merchants_by_volume": "top_merchants",
}

_INTEGER_METRICS = {
    "transaction_count",
    "position_count",
    "snapshot_count",
    # Whole days, the natural notation for it. It is in this set so the printed report does not put
    # a euro sign on it: money is the DEFAULT there, and the exceptions are the ones that get
    # listed. `report-column-kinds.ts` mirrors this list and `check_paired_sets.py` holds the two
    # equal.
    "age_days",
    # How many times a recurring charge was seen (`_dataset_recurring`). It stood in no count list,
    # so the workbook and the page priced it: a charge seen fourteen times printed as EUR 14,00
    # under the head "Occurrences" (#788 rule 67).
    "occurrences",
}

_RE_MERCHANT_TRAILING_REF = re.compile(r"\b(?:nr|kenmerk|ref)\s*[:#].*$", re.IGNORECASE)
_RE_MERCHANT_RABO_CHANNEL = re.compile(r"\bvia\s+rabo\s+betaal\w*.*$", re.IGNORECASE)
_RE_MERCHANT_COLLAPSE_WS = re.compile(r"\s+")


def _clean_merchant_label(raw_value: str | None) -> str:
    if not raw_value:
        return "Unknown"

    cleaned = strip_payment_metadata(raw_value)
    cleaned = _RE_MERCHANT_TRAILING_REF.sub("", cleaned)
    cleaned = _RE_MERCHANT_RABO_CHANNEL.sub("", cleaned)
    cleaned = cleaned.strip(" ,;|-")
    cleaned = _RE_MERCHANT_COLLAPSE_WS.sub(" ", cleaned).strip()

    parts = cleaned.split(" ") if cleaned else []
    while parts and re.fullmatch(r"[A-Z]", parts[-1] or ""):
        parts.pop()
    cleaned = " ".join(parts).strip()

    if not cleaned:
        return "Unknown"

    if cleaned.lower().startswith("tango "):
        return "Tango"
    if cleaned.lower().startswith("j. pouw"):
        return "J. Pouw"

    return cleaned


def _normalize_datasource_key(key: str) -> str:
    return _DATASOURCE_ALIASES.get(key, key)


def _as_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in {"1", "true", "yes", "on"}:
            return True
        if raw in {"0", "false", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _as_int(value: Any, *, default: int, min_value: int, max_value: int) -> int:
    if value is None:
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(min_value, min(max_value, parsed))


def _coerce_dimension_names(
    *,
    requested: list[str],
    supported: set[str],
    defaults: list[str],
    datasource_key: str,
) -> list[str]:
    names = requested or defaults
    invalid = [name for name in names if name not in supported]
    if invalid:
        raise ReportPlannerValidationError(
            f"Unsupported dimensions for datasource '{datasource_key}': {sorted(invalid)}"
        )
    return names


def _with_category_id(dimension_names: list[str], dimension_exprs: dict[str, Any]) -> list[str]:
    """A CATEGORY RIDES WITH ITS ID. The `category` column carries the stored name — English on
    every install — and the sheet names a curated category by `categoryNames.<id>` in the reader's
    language (#912). The id rode on a row only when the block asked for it, and no preset does, so
    every preset table and pie printed `Groceries` on a Dutch sheet (measured 14 September 2026).
    Grouping by the id beside the name changes no row: one category, one id — the id is read off
    the same joined category row as the name, so a transaction whose category is gone folds into
    `cat_uncategorized` beside `Uncategorized` instead of standing on a row of its own under the
    dead id. The workbook, which reads its columns off the row keys, leaves this one out."""
    if (
        "category" in dimension_names
        and "category_id" not in dimension_names
        and "category_id" in dimension_exprs
    ):
        return [*dimension_names, "category_id"]
    return dimension_names


def _coerce_metric_names(
    *,
    requested: list[str],
    supported: set[str],
    defaults: list[str],
    datasource_key: str,
    retired: set[str] | None = None,
) -> list[str]:
    """Names the datasource no longer computes are DROPPED; names it never knew are an error.

    The difference matters. A typo is a mistake to report. A metric this app used to offer and
    has since withdrawn is in templates readers already saved, and raising on it takes the whole
    report down with it — `endpoints/reports.py` turns the error into a 422 for the entire
    request, so one retired name blanks every widget beside it. That is the "one bad widget blanks
    the report" shape, and a withdrawal must not be the thing that causes it (#643).
    """
    names = requested or defaults
    if retired:
        names = [name for name in names if name not in retired] or list(defaults)
    invalid = [name for name in names if name not in supported]
    if invalid:
        raise ReportPlannerValidationError(
            f"Unsupported metrics for datasource '{datasource_key}': {sorted(invalid)}"
        )
    return names


def _merged_widget_filters(
    *,
    runtime_filters: dict[str, Any],
    datasource_filters: dict[str, Any],
) -> dict[str, Any]:
    merged = dict(datasource_filters)
    merged.update(runtime_filters)
    return merged


_STOCK_METRICS = frozenset(
    {
        "assets",
        "liabilities",
        "net_worth",
        "value_eur",
        "balance",
        # Not money, and here for the same reason the others are: it is a READING. Twelve monthly
        # ages summed is a number with no meaning at all, and the legend under a line prints the
        # stamped total -- so this set is also what picks the CURRENT value out of the line, which
        # is the second half of the designer's ruling.
        "age_days",
    }
)
"""Metrics that are a READING at a moment, never a flow that accumulates.

Mirrored by `STOCK_METRIC_KEYS` in `report-print-document.tsx` and held equal by
`scripts/check_paired_sets.py`. The client half already existed and already refused to sum these —
`buildKpiValue` takes the last row instead — and this function did not, so a net-worth table
stamped a total of every daily snapshot in the window and the page named a remainder in the
millions for a household worth a fraction of it (#726, finding E). One fact, two files, one gate.
"""


_STOCK_SERIES_DATASOURCES = frozenset(
    {
        "net_worth_history",
        "investment_value_history",
        "age_of_money",
    }
)
"""Datasources whose figures are a LEVEL, plotted over time.

`balance_statement` is a level too and is deliberately absent: it composes net worth on one day,
the period's last (today for a running period, RPT-6), and reads no window, so it has none to widen.
"""

_TIME_AXIS_DIMENSIONS = ("month", "week", "date", "year")


def _week_of(column: Any) -> Any:
    """The Monday a booking falls in, as an ISO day — the key a `week` dimension groups on.

    SQLite's `weekday 0` steps FORWARD to the next Sunday (or stays on one), and six days back from
    that Sunday is the Monday of the same ISO week, for every day of it. Kept as a date rather than
    a year-week number so the rows sort as text like every other period key does, and so the sheet
    can print a day under the line rather than "week 37".
    """
    return func.date(column, "weekday 0", "-6 days")


def _week_key(day: date) -> str:
    """The same Monday, computed on a Python date — for the rows this module builds by hand."""
    return (day - timedelta(days=day.weekday())).isoformat()

_STOCK_WINDOW_MONTHS = 24
"""Two years — her `Vermogensverloop  K4 2024 - K3 2026`, which is eight quarters of the same span."""

_STOCK_WINDOW_MONTHS_BY_KEY = {"age_of_money": age_of_money.MONTHS_DRAWN}
"""Where a datasource's own reading of "long enough" differs from the two years above.

Age of money is the designer's twelve months (10 September 2026), and the figure it draws is a
habit rather than a fortune: two years of it would put a household's move to a new job next to a
change of bank next to a redundancy, and none of those is what the reader came to see.
"""


def _time_axis(dimensions: list[str]) -> str | None:
    """The dimension a series is plotted ALONG, or None when there is no time axis at all.

    An allocation grouped by `investment_kind` has none, and that is the case this exists to catch:
    its wedges are each holding's value on the window's last day (#1610), so widening it would
    stamp two years over a figure that one day decides.
    """
    for name in dimensions:
        if name in _TIME_AXIS_DIMENSIONS:
            return name
    return None


def _axis_buckets(*, axis: str, from_date: date, to_date: date) -> int:
    """How many points the window would give the series on that axis."""
    if axis == "date":
        return (to_date - from_date).days + 1
    if axis == "week":
        return (to_date - from_date).days // 7 + 1
    if axis == "year":
        return to_date.year - from_date.year + 1
    return (to_date.year - from_date.year) * 12 + (to_date.month - from_date.month) + 1


# HER RULING, `besluiten/ANTWOORD-blok-eigen-periode.md`: "vermogen is per definitie een verloop
# over meerdere periodes, en een maandrapport dat het vermogen van een maand toont zegt niets. Het
# blok mag afwijken; het moet het alleen zeggen."
#
# IT IS A COMMENT AND NOT THE DOCSTRING: `check_api_docs` blanks quoted spans before it looks for
# Dutch, and a docstring hands it the three opening quotes as well — so the pairing runs one quote
# out of step, the English gets blanked and the citation is reported as prose.
def _stock_window(
    *,
    datasource_key: str,
    dimensions: list[str],
    metrics: list[str],
    from_date: date,
    to_date: date,
) -> tuple[date, date]:
    """The window this widget actually reads: the report window, unless it needs a longer one.

    TWO REASONS A WIDGET READS WIDER, and they are the same reason twice. A LEVEL over time needs
    more than one point or it says nothing (her ruling, quoted above). A RECURRING CHARGE needs
    thirteen months of booking dates or it cannot be recognised as recurring at all — over a single
    month the detector sees one payment of everything and reports no fixed costs, which is not a
    quieter answer but a wrong one.

    Both land on the same stamp, which is why they land in the same function.

    HER RULING is quoted in the comment block above this function, and it says that net worth is by
    definition a course over several periods, so a monthly report showing the net worth of one month
    says nothing — a block may deviate, it only has to say so.

    A FLOW IS NEVER WIDENED. A month of income is a complete answer to a month of question; a month
    of net worth is one dot. That difference is already written down twice in this file
    (`_STOCK_METRICS`, and `buildKpiValue` on the client, which takes the last row instead of the
    sum), and this is the third place it decides something.

    THE SAYING HALF IS NOT HERE. The block prints the span it covers beside its own title, measured
    off the rows it was handed (`block-span.ts`), and `question.read_from_date` records the window
    for the inspector. Neither is a guess about what the resolver did: this function is what it did.
    """
    normalized = _normalize_datasource_key(datasource_key)
    if normalized in _RECURRING_DATASOURCES:
        # Not conditional on the metrics or the axis: there is no narrow question this datasource
        # can answer over one month. Reading less is not a smaller answer, it is no answer.
        return min(to_date - timedelta(days=_RECURRING_LOOKBACK_DAYS), from_date), to_date
    if normalized not in _STOCK_SERIES_DATASOURCES:
        return from_date, to_date
    # An empty list means the defaults of the datasource, and for both of these that is a level on a
    # month axis — so an unstated question is a stock question.
    if metrics and not any(metric in _STOCK_METRICS for metric in metrics):
        return from_date, to_date
    axis = _time_axis(dimensions) if dimensions else "month"
    if axis is None:
        return from_date, to_date
    if _axis_buckets(axis=axis, from_date=from_date, to_date=to_date) >= 2:
        return from_date, to_date

    month_start = to_date.replace(day=1)
    window = _STOCK_WINDOW_MONTHS_BY_KEY.get(normalized, _STOCK_WINDOW_MONTHS)
    months = month_start.year * 12 + (month_start.month - 1) - (window - 1)
    widened = date(months // 12, months % 12 + 1, 1)
    # `min` rather than a plain assignment: a report whose own window already starts earlier keeps
    # it. Widening must never take ground away.
    return min(widened, from_date), to_date


def _lookback_window(
    *, lookback: Any, dimensions: list[str], to_date: date
) -> tuple[date, date] | None:
    """`lookback` whole periods on the block's time axis, the last one holding `to_date`.

    None when the block carries no lookback, which is every block but her sparkline. The window
    opens on the FIRST DAY of the earliest period rather than `lookback` periods of days back, so
    a twelve-month lookback ending on 12 September reads October through September in full — the
    first point is a whole month, not the tail of one.
    """
    if isinstance(lookback, bool) or not isinstance(lookback, int) or lookback < 1:
        return None
    axis = _time_axis(dimensions) or "month"
    if axis == "week":
        monday = to_date - timedelta(days=to_date.weekday())
        return monday - timedelta(weeks=lookback - 1), to_date
    if axis == "date":
        return to_date - timedelta(days=lookback - 1), to_date
    if axis == "year":
        return date(to_date.year - (lookback - 1), 1, 1), to_date
    months = to_date.year * 12 + (to_date.month - 1) - (lookback - 1)
    return date(months // 12, months % 12 + 1, 1), to_date


#: The unrounded figures a row was built from, kept beside the rounded ones the reader sees.
#:
#: WHY A SHADOW AND NOT FULL-PRECISION ROWS. The rows ARE the page — every one of them is printed to
#: two decimals, and handing the client 333.33333333 would move the rounding to twenty-two locales'
#: formatters instead of removing it. What the total needs is the precision the builder had at the
#: moment it rounded, and this carries exactly that, no further than this module: `_forget_unrounded`
#: strips it from every dataset before the payload is assembled.
_UNROUNDED = "__unrounded"


class _InBase(NamedTuple):
    """A transaction figure exactly (#1849): its whole minor units per currency, and the conversion
    that folds them into the base, each currency's total converted once (`money_agg`). A row shows
    its own fold; a total merges the rows' currency totals and folds them once."""

    totals: dict[str, int | None]
    conversion: Any

    def money(self) -> Money | None:
        return money_agg._fold(self.totals, self.conversion)


# HER G2, IN HER OWN WORDS: "een totaal is de som van de onafgeronde waarden, een keer afgerond".
#
# IT IS A COMMENT AND NOT PART OF THE DOCSTRING, for the reason `_stock_window` above states about
# its own citation: `check_api_docs` blanks quoted spans before it looks for Dutch, and a docstring
# hands it the three opening quotes as well — so the pairing runs one quote out of step, the English
# gets blanked, and the citation is reported as prose.
def _money_cell(row: dict[str, Any], metric: str, value: _InBase | Money | Unrounded | None) -> None:
    """The figure the reader sees, and the figure a total has to be made of.

    The row sends the figure as the number `MoneyNumber` sends (#1850), an `Unrounded` rounded
    once; the exact one goes in the shadow so `_metric_totals` can add the parts before anything is
    rounded rather than after. Anything but money is refused (#1849): the float branch rounded to
    two decimals whatever the base's grid.
    """
    # A FIGURE THE CALLER COULD NOT MEASURE STAYS ABSENT, not 0.00: None is what `_metric_totals`
    # reads as a hole, so the row keeps it.
    figure = value.money() if isinstance(value, _InBase) else value
    if figure is None:
        row[metric] = None
        # AND THE SHADOW FORGETS WHAT IT HELD, or the total would add a figure under a row the
        # page draws as a dash.
        shadow = row.get(_UNROUNDED)
        if isinstance(shadow, dict):
            shadow.pop(metric, None)
        return
    if isinstance(figure, Unrounded):
        figure = figure.round()
    if not isinstance(figure, Money):
        raise TypeError(f"a report cell holds Money, not {type(value).__name__}")
    row[metric] = money_number(figure)
    shadow = row.get(_UNROUNDED)
    if not isinstance(shadow, dict):
        shadow = {}
        row[_UNROUNDED] = shadow
    shadow[metric] = value


def _forget_unrounded(*datasets: list[dict[str, Any]]) -> None:
    """Take the shadow off, so it can never reach a client, a stored run or an export.

    Called once per widget at the resolve site, AFTER the totals are taken. The datasets share row
    objects (the drawn slice is a slice of the whole), so stripping either strips both — which is
    why both are passed rather than relied on.
    """
    for dataset in datasets:
        for row in dataset:
            row.pop(_UNROUNDED, None)


def _cell_figure(row: dict[str, Any], metric: str) -> Any:
    """A row's figure for `metric`: the exact one in its shadow where it has one, else the cell."""
    shadow = row.get(_UNROUNDED)
    return shadow.get(metric, row.get(metric)) if isinstance(shadow, dict) else row.get(metric)


def _spread_over_lines(dataset: list[dict[str, Any]], metrics: list[str]) -> None:
    """V8 (#1849): a column's lines add up to its total. Converted cells share each currency's total
    converted once, exact ones their sum rounded once, lines of both signs too (#2107)."""
    for metric in metrics:
        rows = [row for row in dataset if row.get("kind") != "total"]
        figures = [_cell_figure(row, metric) for row in rows]
        if metric in _STOCK_METRICS or not figures or not all(
            isinstance(f, _InBase | Unrounded | Money) for f in figures
        ):
            continue
        parts: Sequence[Money | None]
        if all(isinstance(f, _InBase) for f in figures):
            lines: dict[str | None, dict[str, int | None]] = {str(i): f.totals for i, f in enumerate(figures)}
            parts = list(money_agg._spread_fold(lines, figures[0].conversion).values())
        else:
            exact = [f.money() if isinstance(f, _InBase) else f for f in figures]
            if any(e is None for e in exact) or all(isinstance(e, Money) for e in exact):
                continue
            unrounded = [e * 1 if isinstance(e, Money) else e for e in exact if e is not None]
            total = sum(unrounded[1:], unrounded[0])
            parts = exact_figures.spread_signed(total.round(), [Fraction(u.amount) for u in unrounded])
        for row, part in zip(rows, parts, strict=True):
            _money_cell(row, metric, part)


def _metric_totals(dataset: list[dict], metrics: list[str]) -> dict[str, Money | int | Mixed]:
    """What each metric sums to over the whole dataset, before any row limit: `Money` of the base
    for an amount (#1849), an int for a count, a number for a ratio or a formula's value.

    Skips a metric whose values are not numbers rather than coercing them: a total that quietly
    counts a missing figure as zero is the defect this file spends most of its length avoiding.

    Three things it must not add up, all of which produce a figure that is arithmetically fine and
    means nothing: a stock metric (see `_STOCK_METRICS`), a row the datasource wrote as its own
    subtotal, and a POPULATION WITH A HOLE IN IT: ten rows with three unmeasurable ones have no
    total, where the sum of the other seven was stamped as the total of all ten. The client refuses
    the same shape (`buildKpiValue`: "a sum with a hole is a hole"), and so is a metric whose rows
    mix money with plain numbers.

    Refusing is not the same as returning zero: the metric is ABSENT from the mapping, so a
    remainder line has nothing to print and says nothing, which is the honest half of the
    already-existing "the line it could not measure stays on the page".
    """
    totals: dict[str, Money | int | Mixed] = {}
    for metric in metrics:
        if metric in _STOCK_METRICS:
            continue
        exact: dict[str, int | None] = {}
        conversion = None
        # HER G2 in exact arithmetic: the parts added unrounded and the total rounded once below.
        added: Unrounded | None = None
        counted = 0
        mixed = Decimal(0)
        kinds: set[str] = set()
        hole = False
        for row in dataset:
            # A STATEMENT COUNTS ITS OWN TOTALS AS ROWS: `kind` is emitted by
            # `_statement_row(..., "total", ...)` and nothing else, so the test is exact.
            if row.get("kind") == "total":
                continue
            value = _cell_figure(row, metric)
            if isinstance(value, _InBase):
                for code, minor in value.totals.items():
                    money_agg._add(exact, code, minor)
                conversion = value.conversion
                kinds.add("money")
            elif isinstance(value, Money | Unrounded):
                part = value * 1 if isinstance(value, Money) else value
                added = part if added is None else added + part
                kinds.add("money")
            elif isinstance(value, int) and not isinstance(value, bool):
                counted += value
                kinds.add("count")
            elif isinstance(value, float) and math.isfinite(value):
                mixed += decimal_from_json(value)
                kinds.add("mixed")
            else:
                # AND A NaN IS A HOLE TOO: the page reads an ABSENT key as "no total".
                hole = True
        if hole or len(kinds) != 1:
            continue
        if kinds == {"count"}:
            totals[metric] = counted
            continue
        if kinds == {"mixed"}:
            totals[metric] = to_float_for_unconverted(mixed)
            continue
        folded = None if conversion is None else money_agg._fold(exact, conversion)
        if conversion is not None and folded is None:
            continue
        if added is not None:
            folded = (added + folded * 1 if folded is not None else added).round()
        if folded is not None:
            totals[metric] = folded
    return totals


def _metric_unsummed(dataset: list[dict], metrics: list[str]) -> dict[str, int]:
    """HOW MANY ROWS THE TOTAL REFUSED, per metric — her F13's reason line, from the planner.

    `_metric_totals` above leaves a metric out the moment one row is a hole, and the page prints
    the not-measured mark for it. F13 asks the kerncijfer to say WHY under the mark, and the page
    could only count the holes in the rows it was handed, the rows AFTER the limit on the mailed
    route. Same walk as the total, same gate, on the whole dataset: the fewest rows the total would
    have to leave out to add up, its holes and, in a column mixing kinds, the rows outside its
    largest kind (#1954). Zero is not written — absent means "nothing refused", as in `totals`.
    """
    unsummed: dict[str, int] = {}
    for metric in metrics:
        if metric in _STOCK_METRICS:
            continue
        kinds: Counter[str | None] = Counter()
        for row in dataset:
            if row.get("kind") == "total":
                continue
            value = _cell_figure(row, metric)
            # `_metric_totals`'s branches, one for one: an exact figure is money, a NaN a hole.
            if isinstance(value, _InBase | Money | Unrounded):
                kinds["money"] += 1
            elif isinstance(value, int) and not isinstance(value, bool):
                kinds["count"] += 1
            elif isinstance(value, float) and math.isfinite(value):
                kinds["mixed"] += 1
            else:
                kinds[None] += 1
        holes = kinds.pop(None, 0)
        if refused := holes + sum(kinds.values()) - max(kinds.values(), default=0):
            unsummed[metric] = refused
    return unsummed


def _metric_extremes(
    dataset: list[dict[str, Any]], dimensions: list[str], metrics: list[str]
) -> dict[str, dict[str, Any]]:
    """The largest row per metric over the WHOLE dataset, before any row limit, with its figure as
    the row shows it: `Money` for an amount (#1849), compared exactly.

    A SUPERLATIVE IS A CLAIM ABOUT THE WHOLE SET, and the page could only ever rank the rows it
    was handed. `_apply_row_limit` cuts upstream, so "Top category: Rent (EUR 11.300)" was the
    biggest of the DRAWN rows wearing a definite label. Measured here in the same breath as
    `_metric_totals`, for the same reason and against the same dataset.

    Ranked on the ABSOLUTE value: these datasets carry expenses as positives and net figures that
    cross zero, so "the biggest" is about magnitude. Skips the same two rows `_metric_totals`
    skips — a subtotal the datasource wrote itself, and a value that is not a number — because a
    superlative over a set with a hole in it is as unanswerable as a sum over one.
    """
    extremes: dict[str, dict[str, Any]] = {}
    for metric in metrics:
        if metric in _STOCK_METRICS:
            continue
        best: dict[str, Any] | None = None
        best_figure: Any = None
        best_magnitude: Decimal | None = None
        hole = False
        for row in dataset:
            if row.get("kind") == "total":
                continue
            figure = _cell_figure(row, metric)
            if isinstance(figure, _InBase):
                figure = figure.money()
            elif isinstance(figure, Unrounded):
                figure = figure.round()
            try:
                magnitude = abs(figure.amount if isinstance(figure, Money) else decimal_from_json(figure))
            except (TypeError, ValueError):
                hole = True
                continue
            if best_magnitude is None or magnitude > best_magnitude:
                best_magnitude, best, best_figure = magnitude, row, figure
        if best is not None and not hole:
            extremes[metric] = {**{d: best.get(d) for d in dimensions}, "value": best_figure}
    return extremes


#: A ranking datasource's own default cut, applied by `_apply_row_limit` beside the count and not
#: by the datasource: one that cuts its own rows is measured as holding the cut, which broke
#: `total_rows`, the whole-dataset totals and the collect line under the table (her §5).
_DEFAULT_ROW_LIMITS: dict[str, int] = {"top_merchants": 25}


#: WHAT A BLOCK MAY ASK FOR, per datasource (#1269 rule 47). The panel offers 10 · 25 · 50 · all
#: and the server applied its own bounds quietly: 1..5000 in general and 2..24 per side for the
#: money flow, so "all" on a flow was 24 and nothing said so. One table, read by the cut, the flow
#: and the stamp alike, so what was applied is what the stamp reports.
_ROW_LIMIT_BOUNDS: dict[str, tuple[int, int]] = {"money_flow": (2, 24)}
_ROW_LIMIT_BOUNDS_DEFAULT: tuple[int, int] = (1, 5_000)
_ROW_LIMIT_DEFAULTS: dict[str, int] = {**_DEFAULT_ROW_LIMITS, "money_flow": 8}


def _applied_row_limit(datasource_key: str, merged_filters: dict[str, Any]) -> tuple[int, int | None]:
    """(the row limit that applies, the one asked for when the bounds changed it — else None)."""
    key = _normalize_datasource_key(datasource_key)
    low, high = _ROW_LIMIT_BOUNDS.get(key, _ROW_LIMIT_BOUNDS_DEFAULT)
    default = _ROW_LIMIT_DEFAULTS.get(key, 500)
    raw = merged_filters.get("limit")
    applied = _as_int(raw, default=default, min_value=low, max_value=high)
    asked = _as_int(raw, default=default, min_value=-(10**9), max_value=10**9)
    return applied, (asked if raw is not None and asked != applied else None)


def _apply_row_limit(
    dataset: list[dict[str, Any]], merged_filters: dict[str, Any], *, default: int = 500
) -> list[dict[str, Any]]:
    limit_value = _as_int(merged_filters.get("limit"), default=default, min_value=1, max_value=5_000)
    return dataset[:limit_value]


# Each aggregation is grouped by currency, in whole minor units (#1849), each currency's total
# converted into the base once, and a split transaction's parts go to their own categories when a
# category dimension is selected.

_CATEGORY_DIMENSIONS = {"category", "category_id"}

# A split part's signed minor units, per standard metric (the category datasources' `metric_exprs`).
# A count goes only to the FIRST part of a parent within a group (`_split_part_records`).
_STANDARD_PART_METRIC_FNS: dict[str, Callable[[int], int]] = {
    "amount": lambda a: a,
    "net": lambda a: a,
    "income": lambda a: a if a > 0 else 0,
    "expense": lambda a: -a if a < 0 else 0,
    "volume": lambda a: abs(a),
    "transaction_count": lambda a: 1,
}


def _whole(value: Any) -> int | None:
    """A sum of minor units as SQLite returns it (a float where a CASE's `0.0` joined the sum); None
    for what is no whole number."""
    if isinstance(value, float):
        return int(value) if value.is_integer() else None
    return value if isinstance(value, int) else None


def _fold_records_in_base(
    records: list[dict[str, Any]],
    *,
    dimension_names: list[str],
    money_metrics: set[str],
    count_metrics: set[str],
    conversion: Any,
) -> list[dict[str, Any]]:
    """Collapse per-(dimensions, currency) records into per-dimension rows in whole minor units
    (#1849): each money metric's currency totals as an `_InBase`, a record with an unread twin
    (`_unread`) withholding them; ``count_metrics`` summed as integers. First-seen dimension order
    is kept; callers that need a specific ordering re-sort the result."""
    folded: dict[tuple[str, ...], dict[str, Any]] = {}
    for rec in records:
        key = tuple("" if rec.get(name) is None else str(rec.get(name)) for name in dimension_names)
        bucket = folded.get(key)
        if bucket is None:
            bucket = {name: rec.get(name) for name in dimension_names}
            bucket.update({name: _InBase({}, conversion) for name in money_metrics})
            bucket.update(dict.fromkeys(count_metrics, 0))
            folded[key] = bucket
        code = money_agg._code(rec.get("currency"), conversion.base)
        for name in money_metrics:
            minor = None if rec.get("_unread") else _whole(rec.get(name))
            money_agg._add(bucket[name].totals, code, minor)
        for name in count_metrics:
            bucket[name] += int(rec.get(name) or 0)
    return list(folded.values())


def _serialize_folded_row(
    bucket: dict[str, Any],
    *,
    dimension_names: list[str],
    metric_names: list[str],
) -> dict[str, Any]:
    """Serialize a folded bucket: string dimensions, integer counts, money cells."""
    result: dict[str, Any] = {}
    for dimension in dimension_names:
        value = bucket.get(dimension)
        result[dimension] = None if value is None else str(value)
    for metric in metric_names:
        value = bucket.get(metric)
        if metric in _INTEGER_METRICS:
            result[metric] = int(value or 0)
        else:
            _money_cell(result, metric, value)
    return result


async def _split_parts_scope(
    db: AsyncSession, scoped: ScopedConditions
) -> tuple[tuple[Any, ...], set[str]]:
    """The conditions a category block reads split parts under, and the categories whose parts it
    skips: PER PART, as the budget dataset reads them (#1707, the owner's decision of 28 September
    2026 that #1580 holds).

    The scope's category net judges a whole row by the category it is filed under, so a part filed
    under a category left out of the totals stood in the report as spending under a counted parent,
    and a counted part under a left-out parent was missing. The net is lifted for the parts
    (`categories_per_part`) and each part in a left-out category is skipped instead, as is a part in
    a category the report filter leaves out. An unsplit row keeps the whole scope.
    """
    from app.services import budget_envelopes

    left_out = set(scoped.scope.excluded_category_ids)
    if scoped.scope.excludes_cashflow_excluded_categories:
        left_out.update(await budget_envelopes.cashflow_excluded_category_ids(db))
    return categories_per_part(scoped).conditions, left_out


async def _split_part_records(
    db: AsyncSession,
    *,
    conditions: list[Any],
    dimension_names: list[str],
    metric_names: list[str],
    category_names: dict[str, str],
    base: str,
    left_out: Collection[str] = (),
) -> list[dict[str, Any]]:
    """One record per part of every split transaction matching ``conditions``, in whole minor units
    of its currency (None where unreadable), but a part filed under a category in ``left_out``
    (#1707: see `_split_parts_scope`).

    Split parents are excluded from the main aggregation; this re-adds each part under
    its own category so a category breakdown attributes correctly. Only ``month``/
    ``week``/``date`` co-dimensions are supported — the sole non-category dimensions the category
    datasources expose (a split never changes a transaction's month, account or
    counterparty). Signs match the parent (splits are validated same-sign), so the same
    ``conditions`` (e.g. ``amount < 0``) select the right parents."""
    part_fns = {
        name: _STANDARD_PART_METRIC_FNS[name]
        for name in metric_names
        if name in _STANDARD_PART_METRIC_FNS
    }
    rows = (
        await db.execute(
            select(
                Transaction.booking_date,
                Transaction.currency,
                Transaction.splits,
                Transaction.category_id,
                Transaction.amount,
            ).where(*conditions, Transaction.splits.is_not(None), Transaction.duplicate_of_id.is_(None))
        )
    ).all()
    records: list[dict[str, Any]] = []
    for booking_date, currency, splits, parent_cat_id, parent_amount in rows:
        # Treat an empty list ([], not None) as unsplit — attribute the whole amount to the
        # parent category rather than dropping the row (mirrors money_agg.category_totals_in_base).
        parts = splits or [{"category_id": parent_cat_id, "amount": parent_amount}]
        # A parent counts ONCE in each group it touches: the first part landing in a group gets the
        # count, and also carries that group's (validated non-zero) money.
        seen_groups: set[tuple[Any, ...]] = set()
        code = money_agg._code(currency, base)
        for part in parts:
            cat_id = part.get("category_id")
            if str(cat_id or "") in left_out:
                continue
            minor = money_agg._part_minor(part.get("amount"), code)
            record: dict[str, Any] = {"currency": currency}
            for dimension in dimension_names:
                if dimension == "month":
                    record[dimension] = booking_date.strftime("%Y-%m")
                elif dimension == "week":
                    record[dimension] = _week_key(booking_date)
                elif dimension == "date":
                    record[dimension] = booking_date
                elif dimension == "category":
                    record[dimension] = category_names.get(str(cat_id), "Uncategorized")
                elif dimension == "category_id":
                    # The name's id, not the part's: a part filed under a category the reader
                    # deleted (no foreign key reaches into the splits JSON) folds into
                    # `cat_uncategorized` beside its name, never onto a row of its own that the
                    # sheet would name by `categoryNames.<id>` — the deleted category back under
                    # its curated name (measured on the review instance, 14 September 2026).
                    record[dimension] = cat_id if str(cat_id) in category_names else "cat_uncategorized"
            group_key = tuple(record.get(dim) for dim in dimension_names)
            first_in_group = group_key not in seen_groups
            seen_groups.add(group_key)
            for metric, fn in part_fns.items():
                if metric in _INTEGER_METRICS:
                    record[metric] = fn(minor or 0) if first_in_group else 0
                else:
                    record[metric] = None if minor is None else fn(minor)
            records.append(record)
    return records


async def _grouped_transaction_dataset(
    db: AsyncSession,
    *,
    dimension_exprs: dict[str, Any],
    metric_exprs: dict[str, Any],
    dimension_names: list[str],
    metric_names: list[str],
    conditions: list[Any],
    extra_joins: list[tuple[Any, Any]] | None = None,
    split_aware: bool = False,
    part_conditions: list[Any] | None = None,
    parts_left_out: Collection[str] = (),
    order_metric: str | None = None,
    limit: int | None = None,
    sort: Any = None,
) -> list[dict[str, Any]]:
    """Run a grouped transaction aggregation in the base and, when a category dimension is
    selected and ``split_aware`` is set, split-aware. Each group is summed per currency in whole
    minor units (#1849) and each currency's total converted into the base once, so unlike
    currencies are never summed 1:1. The split parts are read under ``part_conditions``
    (``conditions`` when absent) and skip ``parts_left_out`` (#1707)."""
    conversion = await exact_figures.conversion(db)
    count_metrics = {name for name in metric_names if name in _INTEGER_METRICS}
    money_metrics = {name for name in metric_names if name not in _INTEGER_METRICS}

    dimension_names = _with_category_id(dimension_names, dimension_exprs)
    category_selected = split_aware and any(name in _CATEGORY_DIMENSIONS for name in dimension_names)
    main_conditions = list(conditions) + [Transaction.duplicate_of_id.is_(None)] + (
        [Transaction.splits.is_(None)] if category_selected else []
    )

    selected = (
        [dimension_exprs[name].label(name) for name in dimension_names]
        + [
            (money_agg._in_minor_units(metric_exprs[name]) if name in money_metrics else metric_exprs[name])
            .label(name)
            for name in metric_names
        ]
        + [Transaction.currency.label("currency"), money_agg._unread(Transaction.amount_minor).label("_unread")]
    )
    query = select(*selected).select_from(Transaction)
    for target, onclause in extra_joins or []:
        query = query.join(target, onclause, isouter=True)
    group_exprs = [dimension_exprs[name] for name in dimension_names] + [Transaction.currency]
    # ORDERED BY THE DIMENSIONS THE READER GROUPED BY (#742): `_apply_row_limit` keeps
    # `dataset[:limit]` and the `latest` aggregation takes the last row, so an order the engine
    # chose made both arbitrary. The tiebreak is the grouping itself.
    query = query.where(*main_conditions).group_by(*group_exprs).order_by(*group_exprs)

    records = [dict(row._mapping) for row in (await db.execute(query)).all()]

    if category_selected:
        category_names = {
            str(cid): str(name)
            for cid, name in (await db.execute(select(Category.id, Category.name))).all()
        }
        records.extend(
            await _split_part_records(
                db,
                conditions=list(conditions if part_conditions is None else part_conditions),
                dimension_names=dimension_names,
                metric_names=metric_names,
                category_names=category_names,
                base=conversion.base,
                left_out=parts_left_out,
            )
        )

    folded = _fold_records_in_base(
        records,
        dimension_names=dimension_names,
        money_metrics=money_metrics,
        count_metrics=count_metrics,
        conversion=conversion,
    )

    if order_metric and order_metric in metric_names:
        # An unmeasurable row is not a small one: it sorts last, before the `limit` below cuts.
        folded.sort(key=lambda bucket: _largest_first(bucket.get(order_metric)))
    elif dimension_names:
        folded.sort(
            key=lambda bucket: tuple(
                "" if bucket.get(name) is None else str(bucket.get(name)) for name in dimension_names
            )
        )

    # Her "Sorteren op", and it sits HERE — one statement above the cut. Below it the list is
    # already the slice, and re-ordering a slice answers a question nobody asked.
    folded = _sort_rows(
        folded,
        sort_value=sort,
        order_metric=order_metric if order_metric in metric_names else None,
        dimension_names=list(dimension_names),
    )

    if limit is not None:
        folded = folded[:limit]

    return [
        _serialize_folded_row(bucket, dimension_names=dimension_names, metric_names=metric_names)
        for bucket in folded
    ]


async def _one_category_or_all(
    merged_filters: dict[str, Any],
    dimension_names: list[str],
    run: Callable[[list[str]], Any],
) -> list[dict[str, Any]]:
    """Her sparkline's fifth series (section 30): ONE category, over time.

    NOT A WHERE-CLAUSE ON THE PARENT ROW, and the reason is the split transaction. A parent that is
    split across three categories carries the FIRST one on its own row; the other two live in its
    parts, which `_split_part_records` re-adds only when a category dimension is asked for. Filtering
    the parent by category would therefore count a split grocery run in full under whichever
    category happened to be first, and not at all under the others. So the dataset is grouped by
    `category_id` as well, the folded rows for the one category are kept, and the grouping column is
    taken off again — the rows come back in the shape the caller asked for, with every part of every
    split where it belongs.

    Absent filter, untouched call: every other block reads through here at no cost.
    """
    category_id = merged_filters.get("category_id")
    if not isinstance(category_id, str) or not category_id.strip():
        return await run(dimension_names)
    wanted = category_id.strip()
    if "category_id" in dimension_names or "category" in dimension_names:
        # Already grouped by category: keep the one and leave the column, which is the answer
        # the reader asked for by name.
        rows = await run(dimension_names)
        return [row for row in rows if str(row.get("category_id", "")) == wanted]
    rows = await run([*dimension_names, "category_id"])
    kept: list[dict[str, Any]] = []
    for row in rows:
        if str(row.get("category_id", "")) != wanted:
            continue
        kept.append({key: value for key, value in row.items() if key != "category_id"})
    return kept


async def _dataset_top_merchants(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "top_merchants"
    dimension_exprs = {
        "merchant": func.coalesce(
            func.nullif(func.trim(Transaction.counterparty_name), ""),
            "Unknown",
        ),
        "month": func.strftime("%Y-%m", Transaction.booking_date),
    }
    metric_exprs = {
        "amount": func.sum(func.abs(Transaction.amount)),
        "transaction_count": func.count(Transaction.id),
        "income": func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0)),
        "expense": func.sum(case((Transaction.amount < 0, func.abs(Transaction.amount)), else_=0.0)),
        "net": func.sum(Transaction.amount),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["merchant"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["amount", "transaction_count"],
        datasource_key=datasource_key,
    )

    query = select(
        Transaction.booking_date.label("booking_date"),
        Transaction.counterparty_name.label("merchant_raw"),
        Transaction.amount_minor.label("amount_minor"),
        Transaction.currency.label("currency"),
    # `spend` — every account, not only the payment ones. A counterparty a household paid from a
    # hand-kept card is still a counterparty it paid. THE ONE ASSIGNMENT WITH NO ANCHOR: the review
    # ledger's only manual account carries no purchases, so the difference between `spend` and
    # `cashflow` here is nil on it and cannot be measured. #642 carries what to run on real data.
    ).where(
        Transaction.booking_date >= from_date,
        Transaction.booking_date <= to_date,
        Transaction.amount < 0,
        *scoped.conditions,
    )

    conversion = await exact_figures.conversion(db)
    base_rows = (await db.execute(query.order_by(Transaction.booking_date.asc()))).all()

    # No category dimension here (merchant/month only), so splits never redistribute the amount.
    # Each row's minor units go to its currency's totals, folded into the base once (#1849).
    aggregates: dict[tuple[str, ...], dict[str, Any]] = {}
    for row in base_rows:
        booking_date = row.booking_date
        minor = row.amount_minor
        dimension_values = {
            "merchant": _clean_merchant_label(row.merchant_raw),
            "month": booking_date.strftime("%Y-%m"),
        }
        key = tuple(str(dimension_values[name]) for name in dimension_names)

        state = aggregates.setdefault(
            key,
            {
                **{name: dimension_values[name] for name in dimension_names},
                **{name: _InBase({}, conversion) for name in ("amount", "income", "expense", "net")},
                "transaction_count": 0,
            },
        )
        state["transaction_count"] += 1
        code = money_agg._code(row.currency, conversion.base)
        # A side gets the row's currency even at zero, so a currency without a rate withholds
        # `income` and `expense` together with `amount` and `net`: which side it is on is unknown.
        money_agg._add(state["amount"].totals, code, None if minor is None else abs(minor))
        money_agg._add(state["income"].totals, code, None if minor is None else max(minor, 0))
        money_agg._add(state["expense"].totals, code, None if minor is None else max(-minor, 0))
        money_agg._add(state["net"].totals, code, minor)

    if "amount" in metric_names:
        order_metric = "amount"
    elif "transaction_count" in metric_names:
        order_metric = "transaction_count"
    else:
        order_metric = metric_names[0]

    # NO CUT HERE. Every merchant goes back in order; `_apply_row_limit` takes the top 25 (or
    # the reader's `limit`) beside the count, so the collect line can say what it left out.
    sorted_states = sorted(
        aggregates.values(),
        key=lambda item: (
            *_largest_first(item.get(order_metric)),
            *[str(item.get(name, "")) for name in dimension_names],
        ),
    )
    # The same rule as the generic path: her order, then the cut. A ranking datasource has a
    # natural order of its own, which is why the default stays exactly what it was.
    sorted_states = _sort_rows(
        sorted_states,
        sort_value=merged_filters.get("sort"),
        order_metric=order_metric,
        dimension_names=list(dimension_names),
    )

    dataset: list[dict[str, Any]] = []
    for state in sorted_states:
        result_row: dict[str, Any] = {}
        for dimension in dimension_names:
            result_row[dimension] = str(state.get(dimension) or "")
        for metric in metric_names:
            value = state[metric]
            if metric in _INTEGER_METRICS:
                result_row[metric] = int(value or 0)
            else:
                _money_cell(result_row, metric, value)
        dataset.append(result_row)

    return dataset


async def _dataset_cashflow_by_category(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "cashflow_by_category"
    month_expr = func.strftime("%Y-%m", Transaction.booking_date)
    income_expr = func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0))
    expense_expr = func.sum(case((Transaction.amount < 0, func.abs(Transaction.amount)), else_=0.0))

    dimension_exprs = {
        "month": month_expr,
        "week": _week_of(Transaction.booking_date),
        "category": func.coalesce(Category.name, "Uncategorized"),
        "category_id": func.coalesce(Category.id, "cat_uncategorized"),
    }
    metric_exprs = {
        "amount": func.sum(Transaction.amount),
        "income": income_expr,
        "expense": expense_expr,
        "net": income_expr - expense_expr,
        "transaction_count": func.count(Transaction.id),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["month", "category"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["income", "expense", "net"],
        datasource_key=datasource_key,
    )

    # `cashflow`, matching `GET /dashboard/cashflow`. The scope carries the account clause, the
    # own-counterparty clause, the internal-transfer clause and the excluded categories, so this
    # list holds only what is peculiar to this figure: its window.
    window: list[Any] = [Transaction.booking_date >= from_date, Transaction.booking_date <= to_date]
    conditions: list[Any] = [*window, *scoped.conditions]
    part_scope, parts_left_out = await _split_parts_scope(db, scoped)

    return await _one_category_or_all(
        merged_filters,
        dimension_names,
        lambda names: _grouped_transaction_dataset(
            db,
            dimension_exprs=dimension_exprs,
            metric_exprs=metric_exprs,
            dimension_names=names,
            metric_names=metric_names,
            conditions=conditions,
            extra_joins=[(Category, Category.id == Transaction.category_id)],
            split_aware=True,
            part_conditions=[*window, *part_scope],
            parts_left_out=parts_left_out,
            sort=merged_filters.get("sort"),
        ),
    )


async def _dataset_cashflow_by_account(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "cashflow_by_account"
    month_expr = func.strftime("%Y-%m", Transaction.booking_date)
    income_expr = func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0))
    expense_expr = func.sum(case((Transaction.amount < 0, func.abs(Transaction.amount)), else_=0.0))

    dimension_exprs = {
        "month": month_expr,
        # The panel offers `week` on this source as on the two cash-flow ones (#2825, RPT-7).
        "week": _week_of(Transaction.booking_date),
        "account": func.coalesce(Account.name, "Unknown account"),
        "account_id": func.coalesce(Transaction.account_id, "unknown"),
    }
    metric_exprs = {
        "amount": func.sum(Transaction.amount),
        "income": income_expr,
        "expense": expense_expr,
        "net": income_expr - expense_expr,
        "transaction_count": func.count(Transaction.id),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["month", "account"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["income", "expense", "net"],
        datasource_key=datasource_key,
    )

    # `cashflow` — NOT `spend`. Scope B removes nothing here: #642's card credits carry no
    # counterparty IBAN, and both A and B treat a NULL counterparty as external on purpose, so only
    # A's account clause takes them out. The consequence is deliberate and visible: a hand-kept
    # account no longer appears in this chart at all, which is why #658's cover line has to be able
    # to name the accounts covered.
    conditions: list[Any] = [
        Transaction.booking_date >= from_date,
        Transaction.booking_date <= to_date,
        *scoped.conditions,
    ]

    # No category dimension, so splits never redistribute the total — FX conversion only.
    return await _grouped_transaction_dataset(
        db,
        dimension_exprs=dimension_exprs,
        metric_exprs=metric_exprs,
        dimension_names=dimension_names,
        metric_names=metric_names,
        conditions=conditions,
        extra_joins=[(Account, Account.id == Transaction.account_id)],
        sort=merged_filters.get("sort"),
    )


async def _dataset_top_categories_by_spend(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "top_categories_by_spend"
    month_expr = func.strftime("%Y-%m", Transaction.booking_date)
    dimension_exprs = {
        "category": func.coalesce(Category.name, "Uncategorized"),
        "category_id": func.coalesce(Category.id, "cat_uncategorized"),
        "month": month_expr,
    }
    metric_exprs = {
        "expense": func.sum(case((Transaction.amount < 0, func.abs(Transaction.amount)), else_=0.0)),
        "income": func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0)),
        "amount": func.sum(Transaction.amount),
        "transaction_count": func.count(Transaction.id),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["category"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["expense", "transaction_count"],
        datasource_key=datasource_key,
    )

    # `cashflow`, matching `GET /dashboard/categories` — whose docstring pins the invariant that
    # its slices reconcile exactly to the KPI Expenses. Under `spend` a report placing
    # `income_vs_expense_trend` beside this widget would show an expense total that does not equal
    # the sum of its own bars: #642's fault moved from between two screens to inside one page.
    window: list[Any] = [
        Transaction.booking_date >= from_date,
        Transaction.booking_date <= to_date,
        Transaction.amount < 0,
    ]
    conditions: list[Any] = [*window, *scoped.conditions]
    part_scope, parts_left_out = await _split_parts_scope(db, scoped)

    sort_metric = "expense" if "expense" in metric_names else metric_names[0]
    return await _grouped_transaction_dataset(
        db,
        dimension_exprs=dimension_exprs,
        metric_exprs=metric_exprs,
        dimension_names=dimension_names,
        metric_names=metric_names,
        conditions=conditions,
        extra_joins=[(Category, Category.id == Transaction.category_id)],
        split_aware=True,
        part_conditions=[*window, *part_scope],
        parts_left_out=parts_left_out,
        order_metric=sort_metric,
        sort=merged_filters.get("sort"),
    )


async def _dataset_income_vs_expense_trend(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "income_vs_expense_trend"
    month_expr = func.strftime("%Y-%m", Transaction.booking_date)
    income_expr = func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0))
    expense_expr = func.sum(case((Transaction.amount < 0, func.abs(Transaction.amount)), else_=0.0))

    dimension_exprs = {
        "month": month_expr,
        "week": _week_of(Transaction.booking_date),
        "date": Transaction.booking_date,
        "category": func.coalesce(Category.name, "Uncategorized"),
        "category_id": func.coalesce(Category.id, "cat_uncategorized"),
    }
    metric_exprs = {
        "income": income_expr,
        "expense": expense_expr,
        "net": income_expr - expense_expr,
        "amount": func.sum(Transaction.amount),
        "volume": func.sum(func.abs(Transaction.amount)),
        "transaction_count": func.count(Transaction.id),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["month"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["income", "expense", "net"],
        datasource_key=datasource_key,
    )

    # `cashflow`. THIS is the figure #642 measured: a hand-typed credit-card repayment counted as
    # EUR 20,000 of income across eight months, because the planner filtered on the window and the
    # internal-transfer flag alone — and that row was never flagged internal, because there is no
    # counterparty-IBAN field on the form that created it.
    window: list[Any] = [Transaction.booking_date >= from_date, Transaction.booking_date <= to_date]
    conditions: list[Any] = [*window, *scoped.conditions]
    part_scope, parts_left_out = await _split_parts_scope(db, scoped)

    return await _one_category_or_all(
        merged_filters,
        dimension_names,
        lambda names: _grouped_transaction_dataset(
            db,
            dimension_exprs=dimension_exprs,
            metric_exprs=metric_exprs,
            dimension_names=names,
            metric_names=metric_names,
            conditions=conditions,
            extra_joins=[(Category, Category.id == Transaction.category_id)],
            split_aware=True,
            part_conditions=[*window, *part_scope],
            parts_left_out=parts_left_out,
            sort=merged_filters.get("sort"),
        ),
    )


async def board_envelope_of(db: AsyncSession, *, left_out: set[str]) -> dict[str, str]:
    """Category id -> the envelope whose branch it is in, by the board's own fold (#1578).

    The board folds a budgeted category's whole branch into its envelope (`board_subtrees`, #1255)
    over the categories its walk reads, every budgeted one and every holder (`derived_boards`), so
    a category with an envelope of its own stops the fold. A category in ``left_out`` (the report
    filter's) is no envelope here, and a category in no envelope's branch is absent.
    """
    from app.services import budget_envelopes, budget_rollover

    budgeted = await budget_rollover.board_categories(db)
    holders = await budget_rollover.holding_candidates(db, budgeted)
    subtrees = await budget_envelopes.board_subtrees(
        db, [category.id for category in (*budgeted, *holders) if category.id not in left_out]
    )
    return {
        member: envelope
        for envelope, members in subtrees.items()
        for member in (envelope, *members)
    }


async def _dataset_budget_vs_actual_envelope(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "budget_vs_actual_envelope"
    # Names only: the rows are read once and folded onto the board's envelopes below (#1578).
    dimension_keys = dict.fromkeys(("month", "category", "category_id"))
    dimension_names = _with_category_id(
        _coerce_dimension_names(
            requested=dimensions,
            supported=set(dimension_keys),
            defaults=["month", "category"],
            datasource_key=datasource_key,
        ),
        dimension_keys,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported={"budget", "actual", "variance", "utilization_pct", "transaction_count"},
        defaults=["budget", "actual", "variance"],
        datasource_key=datasource_key,
    )

    from app.services import budget_envelopes, budget_rollover

    # THE BOARD'S ENVELOPE (#1578), in the three places this read the booking's category instead:
    # - the BRANCH: a booking on a subcategory of a budgeted category is in that envelope
    #   (`board_envelope_of`), where it stood on a row of its own with no budget;
    # - a split counts PER PART, each part in the envelope of the category it went to, where the
    #   whole payment counted under the category it was filed under;
    # - the budget is the board's month (`boards_with_standing_budgets`): in a month without an
    #   envelope row the standing budget AND the opening the walk carries into it, where this read
    #   the standing budget with nothing carried in.
    # What stays is her ruling of 20 September 2026 (#1236): `actual` sums what went OUT, where the
    # board's Spent is net of what came back. A category left out of the totals is left out PER
    # PART, as on the board (#1342): the scope's category net, which judges a whole row by the
    # category it is filed under, is lifted (`categories_per_part`) and those parts are skipped
    # below, as is a part the report filter leaves out. A payment counts once in every envelope a
    # part of it reaches (`transaction_count`).
    filtered_out = set(scoped.scope.excluded_category_ids)
    not_counted = set(filtered_out)
    if scoped.scope.excludes_cashflow_excluded_categories:
        not_counted.update(await budget_envelopes.cashflow_excluded_category_ids(db))
    envelope_of = await board_envelope_of(db, left_out=filtered_out)
    names = {
        str(cid): str(name)
        for cid, name in (await db.execute(select(Category.id, Category.name))).all()
    }
    conversion = await exact_figures.conversion(db)
    # `spend`, the scope the board's Spent is counted under (`_cashflow_spend_filters`).
    rows = (
        await db.execute(
            select(
                Transaction.id,
                Transaction.booking_date,
                Transaction.category_id,
                Transaction.amount_minor,
                Transaction.currency,
                Transaction.splits,
            ).where(
                Transaction.booking_date >= from_date,
                Transaction.booking_date <= to_date,
                Transaction.category_id.is_not(None),
                *categories_per_part(scoped).conditions,
            )
        )
    ).all()
    # THE BOARD OF EVERY MONTH IN THE RANGE (#1715), booked or not, so an empty one keeps its budget.
    span_months: list[str] = []
    cursor = from_date.replace(day=1)
    while cursor <= to_date:
        span_months.append(cursor.strftime("%Y-%m"))
        cursor = (cursor + timedelta(days=32)).replace(day=1)
    boards = await budget_rollover.boards_with_standing_budgets(
        db, month_keys=span_months, conversion=conversion
    )

    folded: dict[tuple[str, ...], dict[str, Any]] = {}

    def _bucket(month_key: str, envelope: str) -> dict[str, Any]:
        # A category the reader deleted folds into Uncategorized, by name and by id (#912).
        known = envelope in names
        dims = {
            "month": month_key,
            "category": names[envelope] if known else "Uncategorized",
            "category_id": envelope if known else "cat_uncategorized",
        }
        key = tuple(dims[name] for name in dimension_names)
        bucket = folded.get(key)
        if bucket is None:
            bucket = {name: dims[name] for name in dimension_names}
            # `_envelopes`: the envelopes this row holds, budgeted or reached, for the budget below.
            bucket.update(
                {"actual": _InBase({}, conversion), "_transactions": set(), "_envelopes": set()}
            )
            folded[key] = bucket
        bucket["_envelopes"].add(envelope)
        return bucket

    # A ROW IS ALSO BORN FROM A BUDGET (#1986): an envelope the board budgets above 0 in a month has
    # its row there at 0 spent, booked or not; one the report filter leaves out stays out.
    for month_key, board in boards.items():
        for envelope, month in board.items():
            planned = month.budgeted_amount
            if envelope not in filtered_out and (planned is None or planned.amount > 0):
                _bucket(month_key, envelope)
    for txn_id, booking_date, category_id, amount_minor, currency, splits in rows:
        code = money_agg._code(currency, conversion.base)
        # An empty list is unsplit, as `money_agg.category_totals_in_base` reads it.
        for part in splits or [{"category_id": category_id, "minor": amount_minor}]:
            part_category = str(part.get("category_id") or "")
            if part_category in not_counted:
                continue
            envelope = envelope_of.get(part_category, part_category)
            bucket = _bucket(booking_date.strftime("%Y-%m"), envelope)
            # What went OUT, in whole minor units of its currency (#1849); a part that cannot be
            # read withholds the bucket's actual, as a currency without a rate does. The row's
            # transactions are the ones its actual counts, the rows its drilldown lists: a refund
            # is neither (#2825, DRL-5).
            minor = part["minor"] if "minor" in part else money_agg._part_minor(part.get("amount"), code)
            if minor is None or minor < 0:
                bucket["_transactions"].add(txn_id)
                money_agg._add(bucket["actual"].totals, code, None if minor is None else -minor)

    dataset: list[dict[str, Any]] = []
    # V8: the column adds up to its total, and a row's variance is its budget less the actual shown.
    per_row: dict[str | None, dict[str, int | None]] = {str(k): b["actual"].totals for k, b in folded.items()}
    actuals = money_agg._spread_fold(per_row, conversion)
    for key in sorted(folded):
        bucket = folded[key]
        actual = actuals[str(key)]
        # WHAT WAS ASSIGNED AND WHAT CARRIED IN ARE KEPT APART (#1335): per envelope the months'
        # assignments sum, and only the FIRST month's opening is carry-in from outside the span,
        # the rule the dashboard's budget card follows. A row on no board has no budget at all,
        # which is a different statement from a budget of zero and is made as one.
        # A row per month reads its own month's board; a row over the span reads every month of it.
        months = [bucket["month"]] if "month" in dimension_names else span_months
        envelopes = [
            by_month
            for by_month in (
                {m: boards[m][env] for m in months if env in boards.get(m, {})}
                for env in bucket["_envelopes"]
            )
            if by_month
        ]
        # The board's figures, `Money` of the base, added exactly (#1849).
        budget = (
            exact_figures.total(
                [
                    figure
                    for by_month in envelopes
                    for figure in (
                        *(month.budgeted_amount for month in by_month.values()),
                        by_month[min(by_month)].opening_balance,
                    )
                ],
                conversion.base,
            )
            if envelopes
            else None
        )
        utilization_pct = (
            None
            if budget is None or budget.amount <= 0 or actual is None
            else Fraction(actual.amount) * 100 / Fraction(budget.amount)
        )
        values: dict[str, Any] = {
            "budget": budget,
            "actual": actual,
            # NOT "0 - actual". That printed as "188 over budget" for a category nobody had ever
            # set a budget on, which is a claim about the reader's spending that the data does
            # not support (her paper answer, point 6).
            "variance": exact_figures.difference(budget, actual),
            "utilization_pct": None if utilization_pct is None else round(float(utilization_pct), 2),
            "transaction_count": len(bucket["_transactions"]),
        }
        row_out: dict[str, Any] = {
            name: (None if bucket.get(name) is None else str(bucket.get(name)))
            for name in dimension_names
        }
        for metric in metric_names:
            value = values.get(metric)
            if value is None:
                # The page renders a non-number as the em-dash, exactly as it does for the row
                # whose currency has no rate. A zero here would be read as a measurement.
                row_out[metric] = None
            elif metric in _INTEGER_METRICS or metric == "utilization_pct":
                row_out[metric] = value
            else:
                _money_cell(row_out, metric, value)
        dataset.append(row_out)
    return dataset


async def _dataset_transaction_volume_trend(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    datasource_key = "transaction_volume_trend"
    dimension_exprs = {
        "month": func.strftime("%Y-%m", Transaction.booking_date),
        "date": Transaction.booking_date,
    }
    income_expr = func.sum(case((Transaction.amount > 0, Transaction.amount), else_=0.0))
    expense_expr = func.sum(case((Transaction.amount < 0, func.abs(Transaction.amount)), else_=0.0))
    metric_exprs = {
        "transaction_count": func.count(Transaction.id),
        "volume": func.sum(func.abs(Transaction.amount)),
        "income": income_expr,
        "expense": expense_expr,
        "net": func.sum(Transaction.amount),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["month"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["transaction_count", "volume"],
        datasource_key=datasource_key,
    )

    # `activity` — the one datasource that counts every account on purpose: "how many transactions
    # were there" is a question about the ledger, not about a household's cashflow, and restricting
    # it to payment accounts would answer a different question under the same name. The stamp says
    # `activity`, so a reader can see which one they got.
    conditions: list[Any] = [
        Transaction.booking_date >= from_date,
        Transaction.booking_date <= to_date,
        *scoped.conditions,
    ]

    # Dimensions are month/date only (no category), so FX conversion is the only fix.
    return await _grouped_transaction_dataset(
        db,
        dimension_exprs=dimension_exprs,
        metric_exprs=metric_exprs,
        dimension_names=dimension_names,
        metric_names=metric_names,
        conditions=conditions,
        sort=merged_filters.get("sort"),
    )


async def _dataset_net_worth_history(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
) -> list[dict[str, Any]]:
    datasource_key = "net_worth_history"
    dimension_exprs = {
        "month": func.strftime("%Y-%m", NetWorthSnapshot.snapshot_date),
        "week": _week_of(NetWorthSnapshot.snapshot_date),
        "date": NetWorthSnapshot.snapshot_date,
    }
    # NO `assets` / `liabilities` HERE: `NetWorthSnapshot` stores ONE value column, `total_balance`,
    # so there is no historical split to report. The real figures exist for NOW only
    # (`_net_worth_breakdown_in_base`, read by the formula and the statement of net worth), never
    # per month, and a metric that is not computed is not offered until the snapshot can carry the
    # split (#643).
    metric_exprs = {
        "net_worth": literal(0.0),
        "snapshot_count": literal(0),
    }

    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported=set(dimension_exprs.keys()),
        defaults=["month"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported=set(metric_exprs.keys()),
        defaults=["net_worth"],
        datasource_key=datasource_key,
        # Withdrawn, not unknown: seven shipped templates and any template a reader saved still
        # name these two. They resolve to the one figure the snapshot can actually carry.
        retired={"assets", "liabilities"},
    )

    # Today's point is computed LIVE — a stored snapshot for today can be stale within the day
    # (e.g. after an intra-day asset/investment edit before the next sync). This matches the
    # dashboard headline and /dashboard/net-worth-history, so a same-day report is internally
    # consistent (the headline net_worth vs the series' final point).
    from app.core.timezone import today_local
    from app.services import net_worth_history
    from app.services.measured_series import nothing_measured
    from app.services.net_worth import compute_net_worth_in_base

    today = today_local()
    # The history chart's series, day for day (#1559): the stored snapshots with what was entered
    # later, and before the first one the days calculated from bookings and dated valuations.
    # Only a stored day counts as a snapshot.
    rows = await net_worth_history.net_worth_series(
        db, from_date=from_date, to_date=to_date, today=today
    )
    # Each day and today's point exactly, in the base (#1849).
    live = (await compute_net_worth_in_base(db))[0] if to_date >= today else None
    if await nothing_measured(db, [*(row.figure for row in rows), live]):
        rows = []
        live = None

    # THE LIVE POINT WHEN NO SNAPSHOT EXISTS FOR TODAY (#1338): the dashboard's history adds
    # today's point in exactly that case. It is not a snapshot, so it counts as none.
    points: list[tuple[date, Money | None, bool, net_worth_history.NetWorthDay | None]] = [
        (row.day, row.figure, not row.computed, row) for row in rows
    ]
    if live is not None and from_date <= today and all(p[0] != today for p in points):
        points.append((today, None, False, None))

    grouped: dict[tuple[str, ...], dict[str, Any]] = {}
    for snapshot_date, total_balance, stored, day in points:
        # A withheld day stays None: `_money_cell` keeps it absent rather than printing 0.00.
        is_live = live is not None and snapshot_date == today
        snapshot_value = live if is_live else total_balance
        calculated = day is not None and day.computed and not is_live
        dimension_values = {
            "month": snapshot_date.strftime("%Y-%m"),
            "week": _week_key(snapshot_date),
            "date": snapshot_date.isoformat(),
        }
        key = tuple(str(dimension_values[name]) for name in dimension_names)

        state = grouped.setdefault(
            key,
            {
                **{name: dimension_values[name] for name in dimension_names},
                "_latest_date": snapshot_date,
                "_latest_balance": snapshot_value,
                "snapshot_count": 0,
            },
        )

        if stored:
            state["snapshot_count"] += 1
        if snapshot_date >= state["_latest_date"]:
            state["_latest_date"] = snapshot_date
            state["_latest_balance"] = snapshot_value
            state["computed"] = calculated
            state["unknown_legs"] = list(day.unknown_legs) if calculated and day else []

    dataset: list[dict[str, Any]] = []
    for state in grouped.values():
        metric_values = {
            "net_worth": state["_latest_balance"],
            "snapshot_count": state["snapshot_count"],
        }

        result_row: dict[str, Any] = {}
        for dimension in dimension_names:
            result_row[dimension] = str(state.get(dimension) or "")
        for metric in metric_names:
            value = metric_values[metric]
            if metric in _INTEGER_METRICS:
                result_row[metric] = int(value or 0)
            else:
                _money_cell(result_row, metric, value)
        result_row["computed"] = state["computed"]
        result_row["unknown_legs"] = state["unknown_legs"]
        dataset.append(result_row)

    dataset.sort(key=lambda item: tuple(str(item.get(name) or "") for name in dimension_names))
    return dataset


async def _dataset_age_of_money(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    """How old the money leaving this household is, one point per month.

    A FIGURE THIS APPLICATION HAD NO ANSWER FOR until 10 September 2026, and the designer put it
    here rather than on a card because it is a TREND: a trend that stands
    among standings gets read as one, and the reader then watches it daily and takes fright at
    movement that means nothing. A line has the right shape built into it, so no caption has to
    explain that it is read over time.

    ONE DIMENSION AND ONE METRIC, on purpose. There is no useful split of this figure: an age per
    category would be a queue per category, which is a different and much weaker claim (money is
    fungible; the euro that paid the rent is not the rent's euro). Offering a dimension whose answer
    would be a different statistic is the one thing a report may not do.

    THE WALK READS EVERY TRANSACTION AND ONLY THE OUTPUT IS WINDOWED, which is why the window
    arithmetic here is about which ROWS to keep rather than which rows to read. `age_of_money`
    carries the reason.

    A MONTH THAT CANNOT ANSWER SENDS None RATHER THAN ZERO. Fewer than ten outflows have ever
    happened, so there is no average yet -- and a zero on this line would say "the money we spend
    arrived the same day", which is a strong claim about a household nobody has watched yet.
    """
    datasource_key = "age_of_money"
    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported={"month"},
        defaults=["month"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported={"age_days"},
        defaults=["age_days"],
        datasource_key=datasource_key,
    )
    months = (to_date.year - from_date.year) * 12 + (to_date.month - from_date.month) + 1
    points = await age_of_money.age_of_money_by_month(
        db,
        through=to_date,
        months=max(1, months),
        conditions=list(scoped.conditions),
    )
    return [
        {
            **dict.fromkeys(dimension_names, point.month_key),
            **{
                metric: (None if point.days is None else round(point.days))
                for metric in metric_names
            },
        }
        for point in points
    ]


async def _dataset_investment_value_history(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
) -> list[dict[str, Any]]:
    """Every holding at its value on the last day of each period: a LEVEL, never a sum (#1610).

    This summed every reading dated inside a bucket, so a holding valued twice in a month
    counted twice, one valued monthly counted twelve times over a year, and one not re-valued in
    the window was missing although the dashboard counts it.

    A bucket ends on its last day (the month's, the day itself, or the window's when the block
    asks no time dimension) and never after today. There a holding stands at its latest value on
    or before that day: a reading, or its own figure (`current_value`) from the day the figure is
    true for (`last_valued`, #1341). The figure wins a tie, because a later reading of that day
    would have been promoted into it. A holding with neither by then stands at `current_value`.

    THE CURRENCY IS THE HOLDING'S. A reading is promoted into `current_value`, which is held in
    `currency`, so `value_eur` is read in that currency too (ADR-0038) and every holding is
    converted on its own, at the quotes of its period's last day, as net worth on that day is
    (`net_worth_history.quotes_as_of`). A missing rate withholds its row, never added 1:1.
    """
    from app.core.timezone import today_local

    datasource_key = "investment_value_history"
    dimension_names = _coerce_dimension_names(
        requested=dimensions,
        supported={"month", "date", "investment", "investment_kind"},
        defaults=["month", "investment"],
        datasource_key=datasource_key,
    )
    metric_names = _coerce_metric_names(
        requested=metrics,
        supported={"value_eur", "position_count"},
        defaults=["value_eur"],
        datasource_key=datasource_key,
    )

    last = min(to_date, today_local())
    if last < from_date:
        return []

    query = select(
        Investment.id,
        Investment.name,
        Investment.kind,
        Investment.currency,
        Investment.current_value_minor,
        Investment.last_valued,
    ).order_by(Investment.id)
    include_inactive = _as_bool(merged_filters.get("include_inactive"), default=False)
    if not include_inactive:
        query = query.where(Investment.is_active.is_(True))
    holdings = (await db.execute(query)).all()
    if not holdings:
        return []

    # Each holding's dated values, oldest first: its readings up to the window's end, then its own
    # figure on its day, in whole minor units of the holding's currency (#1849). The sort is
    # stable, so on a shared day the figure stays last.
    dated: dict[str, list[tuple[date, int | None]]] = {holding.id: [] for holding in holdings}
    readings = await db.execute(
        select(
            InvestmentSnapshot.investment_id,
            InvestmentSnapshot.snapshot_date,
            InvestmentSnapshot.value_eur_minor,
        )
        .where(
            InvestmentSnapshot.investment_id.in_(list(dated)),
            InvestmentSnapshot.snapshot_date <= last,
        )
        .order_by(InvestmentSnapshot.snapshot_date, InvestmentSnapshot.created_at)
    )
    for investment_id, day, value in readings.all():
        dated[investment_id].append((day, value))
    for holding in holdings:
        if holding.last_valued is not None:
            dated[holding.id].append((holding.last_valued.date(), holding.current_value_minor))
            dated[holding.id].sort(key=operator.itemgetter(0))
    days_of = {holding_id: [day for day, _value in values] for holding_id, values in dated.items()}

    ends: list[date]
    if "date" in dimension_names:
        # The window's two edges, and every day inside it that carries a dated value.
        ends = sorted(
            {from_date, last}
            | {day for days in days_of.values() for day in days if from_date <= day <= last}
        )
    elif "month" in dimension_names:
        ends = []
        month_start = from_date.replace(day=1)
        while month_start <= last:
            month_end = month_start.replace(
                day=calendar.monthrange(month_start.year, month_start.month)[1]
            )
            ends.append(min(month_end, last))
            month_start = month_end + timedelta(days=1)
    else:
        ends = [last]

    from app.services.net_worth_history import load_quote_history, quotes_as_of

    conversion = await exact_figures.conversion(db)
    quote_history = await load_quote_history(db)
    folded: list[dict[str, Any]] = []
    for end in ends:
        records: list[dict[str, Any]] = []
        for holding in holdings:
            i = bisect_right(days_of[holding.id], end)
            records.append(
                {
                    "month": end.strftime("%Y-%m"),
                    "date": end.isoformat(),
                    "investment": holding.name,
                    "investment_kind": holding.kind,
                    "currency": holding.currency,
                    "value_eur": dated[holding.id][i - 1][1] if i else holding.current_value_minor,
                    "position_count": 1,
                }
            )
        # Each bucket's holdings per currency, each currency's total converted once at the quotes
        # of the day it ends on (#1979); a holding without a rate withholds the row it lands in.
        folded += _fold_records_in_base(
            records,
            dimension_names=dimension_names,
            money_metrics={"value_eur"},
            count_metrics={"position_count"},
            conversion=conversion._replace(quotes=quotes_as_of(conversion.quotes, quote_history, end)),
        )
    folded.sort(key=lambda bucket: tuple(str(bucket[dim]) for dim in dimension_names))
    return [
        _serialize_folded_row(bucket, dimension_names=dimension_names, metric_names=metric_names)
        for bucket in folded
    ]


async def _transfers_to_own_savings(
    db: AsyncSession,
    from_date: date,
    to_date: date,
    *,
    scoped: ScopedConditions,
    conversion: exact_figures.Conversion,
) -> Money | None:
    """Money that left a scoped account and landed on one of your own savings accounts, in the base:
    whole minor units per currency, each currency's total converted once (#1849); None if withheld.

    THE LEG, NOT THE PAIR. An internal transfer is two rows; this counts the OUTGOING one
    (`amount < 0`) and reads the destination off its counterpart, so a transfer is never counted
    twice and never counted in the wrong direction.

    THE SCOPE STILL APPLIES, minus the one clause that would throw every one of these rows away
    (`for_own_transfers`, which lifts both of them). An account the report filter excluded is
    still excluded; a duplicate is still a duplicate.

    FX PER CURRENCY, never a raw sum across them — the same rule as every other figure here.
    """
    counterpart = aliased(Transaction)
    conditions = for_own_transfers(scoped).conditions
    minor = Transaction.amount_minor
    rows = (
        await db.execute(
            select(Transaction.currency, func.sum(func.abs(minor)), money_agg._unread(minor))
            .select_from(Transaction)
            .join(counterpart, counterpart.id == Transaction.matched_transfer_id)
            .join(Account, Account.id == counterpart.account_id)
            .where(
                Transaction.booking_date >= from_date,
                Transaction.booking_date <= to_date,
                Transaction.is_internal_transfer.is_(True),
                Transaction.amount < 0,
                # The same literal `_dataset_balance_statement` uses two hundred lines below,
                # which is where the kind's meaning is already settled: an account whose
                # `manual_account_kind` is "savings" is the reader's own savings account.
                Account.manual_account_kind == "savings",
                *conditions,
            )
            .group_by(Transaction.currency)
        )
    ).all()
    totals: dict[str, int | None] = {}
    for currency, total, unread in rows:
        money_agg._add(totals, money_agg._code(currency, conversion.base), None if unread else total)
    return money_agg._fold(totals, conversion)


async def _dataset_money_flow(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    """Money-flow sankey: income categories -> a central pool -> expense categories,
    plus a Savings tail carrying the MEASURED transfers to your own savings accounts
    and a Retained tail for whatever stayed on the account. The natural shape for a
    "where does the money go" household flow map. Emits ``{source, target, amount}``
    rows, the end that is a category with its id beside it (``source_category_id`` /
    ``target_category_id``); small categories roll into "Other income"/"Other spending" so nothing is
    silently dropped and the in/out flows stay balanced. A category that both received and spent
    is on both sides, with each amount, never netted (#1686)."""
    datasource_key = "money_flow"
    _coerce_dimension_names(
        requested=dimensions,
        supported={"source", "target"},
        defaults=["source", "target"],
        datasource_key=datasource_key,
    )
    _coerce_metric_names(
        requested=metrics,
        supported={"amount"},
        defaults=["amount"],
        datasource_key=datasource_key,
    )

    limit, _asked = _applied_row_limit("money_flow", merged_filters)

    # FX-aware + split-aware gross income/expense per category (shared with the P&L /
    # cashflow statements). Raw-summing unlike currencies here would mis-size the flows.
    sides, conversion = await _gross_sides(db, from_date, to_date, scoped=scoped)
    base = conversion.base

    # IN AND OUT APART (#1686, the owner's decision of 1 October 2026): what came in is a source of
    # the hub and what went out a target of it, never netted, and the hub still balances. A
    # category on both sides is not a loop through the hub: its two ends carry its id, and the
    # sheet keys a category's node by its end as well (`cellKey`, `dimension-cell-label.ts`).
    # V8 (#1849): a side's total is converted once and spread over its categories, so the legs add
    # up to the hub; a withheld leg stays off the flow, and a row without a figure marks it (#2008).
    withheld: tuple[list[str], list[str]] = ([], [])

    def _legs(side: int) -> list[tuple[str, Money]]:
        per_category: dict[str | None, dict[str, int | None]] = {c: pair[side] for c, pair in sides.items()}
        spread = money_agg._spread_fold(per_category, conversion)
        withheld[side].extend(sorted(str(c) for c, leg in spread.items() if leg is None))
        legs = [(str(c), leg) for c, leg in spread.items() if leg is not None and leg.amount > 0]
        return sorted(legs, key=lambda t: t[1].amount, reverse=True)

    incomes, expenses = _legs(0), _legs(1)
    zero = from_minor(0, base)
    total_income = sum((leg for _name, leg in incomes), zero)
    total_expense = sum((leg for _name, leg in expenses), zero)

    # Synthetic node labels (hub, rollups, savings/drawdown) are unique among themselves — a
    # `hub_label` that repeats one of them gets spaces appended. A CATEGORY IS TOLD APART BY ITS
    # ID, not by its name (#1782): the end that is a category carries it (below), and the sheet,
    # which trims a name, joins its nodes on it.
    used: set[str] = set()

    def _unique(base: str) -> str:
        label = base
        while label in used:
            label += " "
        used.add(label)
        return label

    hub = _unique(str(merged_filters.get("hub_label") or "Income").strip() or "Income")
    other_income = _unique("Other income")
    other_spending = _unique("Other spending")
    savings = _unique("Savings")
    drawdown = _unique("Drawdown")
    retained = _unique("Retained")

    # THE END THAT IS A CATEGORY CARRIES ITS ID (#1782), as `_with_category_id` puts it beside a
    # grouped category: the sheet names a curated category by `categoryNames.<id>`, and a flow row
    # has two names, one of them the hub — so the id says which end it belongs to.
    category_ids = await _category_ids_by_name(db)

    flows: list[dict[str, Any]] = []

    def _flow(source: str, target: str, amount: Money | None, **category_id: str) -> None:
        row: dict[str, Any] = {"source": source, "target": target}
        _money_cell(row, "amount", amount)
        row.update(category_id)
        flows.append(row)

    for name, leg in incomes[:limit]:
        _flow(name, hub, leg, source_category_id=category_ids.get(name, "cat_uncategorized"))
    rest = total_income - sum((leg for _name, leg in incomes[:limit]), zero)
    if rest.amount > 0:
        _flow(other_income, hub, rest)
    for name in withheld[0]:
        _flow(name, hub, None, source_category_id=category_ids.get(name, "cat_uncategorized"))

    for name, leg in expenses[:limit]:
        _flow(hub, name, leg, target_category_id=category_ids.get(name, "cat_uncategorized"))
    rest = total_expense - sum((leg for _name, leg in expenses[:limit]), zero)
    if rest.amount > 0:
        _flow(hub, other_spending, rest)
    for name in withheld[1]:
        _flow(hub, name, None, target_category_id=category_ids.get(name, "cat_uncategorized"))

    # SAVINGS IS A MEASURED TRANSFER, NOT WHAT WAS LEFT OVER: the row is drawn with the transfer
    # swatch and her footnote "Overboekingen tussen eigen rekeningen tellen niet mee als uitgave",
    # and her drawing puts "Naar eigen rekeningen" beside "Uitgaven" as a DESTINATION of money. The
    # residual that balances the hub is another number, and vanishes in a month that overspent.
    transferred = await _transfers_to_own_savings(
        db, from_date, to_date, scoped=scoped, conversion=conversion
    )
    if transferred is None:
        # Withheld: no savings leg, and no residual that would claim to balance the hub.
        return flows
    if transferred.amount > 0:
        _flow(hub, savings, transferred)
    if any(withheld):
        # Nor when a leg is withheld: the residual would balance a hub that left it off.
        return flows

    # AND THE HUB STILL BALANCES, which is not decoration: a Sankey whose in-sum and out-sum differ
    # draws a leaking node, and the reader cannot tell a leak from a category. What is left after
    # spending and transferring is a real thing — it stayed on the account — so it gets a name
    # rather than being folded into the transfers it is not.
    left = total_income - (total_expense + transferred)
    if left.amount > 0:
        _flow(hub, retained, left)
    elif left.amount < 0:
        # Spending plus transfers ran past income, so the difference came out of what was already
        # there: a Drawdown inflow.
        _flow(drawdown, hub, zero - left)

    return flows


def _shift_year(value: date, years: int) -> date:
    try:
        return value.replace(year=value.year - years)
    except ValueError:  # 29 Feb in a non-leap target year
        return value.replace(year=value.year - years, day=28)


def _months_earlier(value: date, months: int) -> date:
    """The same day ``months`` calendar months earlier; a day that month does not have takes its
    last day."""
    year, month = divmod(value.year * 12 + value.month - 1 - months, 12)
    month += 1
    return date(year, month, min(value.day, calendar.monthrange(year, month)[1]))


# HER 26.3, THIRD CLAUSE — the designer's own words: “Reikt de periode verder terug dan de
# gegevens, dan wordt er niet over die grens heen vergeleken”: a comparison never reaches back
# past the first datum. (A comment rather than the docstring below, because the English-only gate
# reads a quotation inside a docstring as the whole docstring.)
def _comparison_window(
    from_date: date, to_date: date, compare_to: str, *, data_from: date | None = None
) -> tuple[date | None, date | None]:
    """The window to compare a period against: the period before it (``previous_period``), the
    same dates a year earlier (``previous_year``), or nothing (``none``).

    The period before is the period shifted back by the fewest whole CALENDAR months that end it
    before the period starts (the owner, 9 November 2026), so it never overlaps the period. A whole
    calendar month is compared with the whole month before it, so March reads against February and
    January against December (#2752). Any other period within one month, a month so far included,
    is compared with the same days a month earlier, 1 to 7 August with 1 to 7 July, and a day the
    earlier month does not have takes its last day, so 29 to 31 March reads against February's last
    day (#2766). A pay period, 25 October to 24 November, reads against 25 September to 24 October,
    and 25 December to 5 January against 25 November to 5 December; 15 July to 15 September needs
    three months, 15 April to 15 June. Whole months, from the 1st to a month's last day, end on the
    last day of the earlier span, so a quarter reads against the quarter before and a year against
    the year before. The same holds a year back: February 2025, to the 28th, reads against all of
    February 2024, the 29th included (#2825, RPT-3).

    Her 26.3, third clause (the comment above): a window that begins before the first datum
    would count part of a period against the whole of another and print a confident percentage
    about nothing. Such a window is not opened: ``data_from`` is the source's first datum, and a
    window that starts before it answers ``(None, None)``."""
    if compare_to == "none":
        return None, None
    whole = from_date.day == 1 and (
        to_date.day == calendar.monthrange(to_date.year, to_date.month)[1]
    )
    if compare_to == "previous_year":
        prev_from, prev_to = _shift_year(from_date, 1), _shift_year(to_date, 1)
        if whole:
            prev_to = prev_to.replace(day=calendar.monthrange(prev_to.year, prev_to.month)[1])
    else:
        # At most the months the period touches: shifted that far, it always ends before it.
        months = 0
        while True:
            months += 1
            prev_from = _months_earlier(from_date, months)
            prev_to = _months_earlier(to_date, months)
            if whole:
                prev_to = prev_to.replace(day=calendar.monthrange(prev_to.year, prev_to.month)[1])
            if prev_to < from_date:
                break
    if data_from is not None and prev_from < data_from:
        return None, None
    return prev_from, prev_to


def _shape_comparison(
    rows: list[dict[str, Any]], *, compare_to: str, prev_from: date | None
) -> list[dict[str, Any]]:
    """Three states on the wire, her 26.4: a comparison nobody asked for (the block's
    ``compare_to: none`` or the report's section 9 switch off) carries NO comparison keys; one that
    was asked and does not exist — the previous window lies before the data — carries
    ``previous`` / ``delta`` / ``delta_pct`` as ``None``, which the sheet prints as its
    no-comparison sentence (her 26.4, "does not exist"); one that was asked and measured zero
    stays ``0.0``. The shadow forgets what the cells no longer hold."""
    for row in rows:
        if compare_to == "none":
            shadow = row.get(_UNROUNDED)
            for key in ("previous", "delta", "delta_pct"):
                row.pop(key, None)
                if isinstance(shadow, dict):
                    shadow.pop(key, None)
        elif prev_from is None:
            _money_cell(row, "previous", None)
            _money_cell(row, "delta", None)
            row["delta_pct"] = None
    return rows


async def _category_ids_by_name(db: AsyncSession) -> dict[str, str]:
    """Category id by stored name (#1782), for the datasets that aggregate BY NAME
    (`_gross_by_category`) and name a category on the row: a flow's end, a statement's line. A
    category's name is unique; a name that is none of them is the unfiled share, and callers fall
    back to `cat_uncategorized`, as `_with_category_id` groups it."""
    rows = (await db.execute(select(Category.id, Category.name))).all()
    return {str(name): str(cid) for cid, name in rows}


def _shares_of_the_net(
    net: Money | None,
    sides: dict[str, tuple[dict[str, int | None], dict[str, int | None]]],
    printed: set[str],
    conversion: exact_figures.Conversion,
) -> dict[str, Money | None]:
    """Signed net (income − expense) per category name, each side folded once; with `net` known, the
    categories the P&L prints take their share of what the others leave of it, by exact value (#1999)."""
    own = {
        name: exact_figures.difference(money_agg._fold(i, conversion), money_agg._fold(e, conversion))
        for name, (i, e) in sides.items()
    }
    names = [name for name in sides if name in printed]
    exact: list[Fraction] = []
    for name in names:
        income, expense = (exact_figures.exact_value(t, *conversion) for t in sides[name])
        if income is None or expense is None:
            return own
        exact.append(income - expense)
    others = exact_figures.add((own[name] for name in sides if name not in printed), conversion.base)
    shared = exact_figures.difference(net, others)
    if shared is None:
        return own
    own.update(zip(names, exact_figures.spread_signed(shared, exact), strict=True))
    return own


async def _gross_by_category(
    db: AsyncSession, start: date, end: date, *, scoped: ScopedConditions
) -> dict[str, tuple[Money | None, Money | None]]:
    """(gross income, gross expense) per category name over a window — positive
    inflows and the magnitude of outflows kept SEPARATE, so a category with both
    spend and refunds shows on both sides of a P&L rather than netting to one.

    Each side is its currency totals (`_gross_sides`) converted once into the base (#1849); None
    where withheld."""
    sides, conversion = await _gross_sides(db, start, end, scoped=scoped)
    return {
        name: (money_agg._fold(income, conversion), money_agg._fold(expense, conversion))
        for name, (income, expense) in sides.items()
    }


async def _gross_sides(
    db: AsyncSession, start: date, end: date, *, scoped: ScopedConditions
) -> tuple[dict[str, tuple[dict[str, int | None], dict[str, int | None]]], exact_figures.Conversion]:
    """(income, expense) per category name, each its currency totals in whole minor units — the
    rows' twins and the split parts read onto their grid (#1849) — with the conversion that folds
    them (`exact_figures.conversion`).

    FX-aware and split-aware (a split transaction's parts are attributed to their own categories).
    A part's side is its own sign in its currency, so a currency without a quote withholds the
    side it is on, not both."""
    conversion = await exact_figures.conversion(db)
    category = func.coalesce(Category.name, "Uncategorized")
    minor = Transaction.amount_minor
    income_sum = func.sum(case((minor > 0, minor), else_=0))
    expense_sum = func.sum(case((minor < 0, -minor), else_=0))
    conditions: list[Any] = [Transaction.booking_date >= start, Transaction.booking_date <= end]
    # ONE SCOPE, BOTH SIDES. This helper hands its callers a per-category pair, and each of them
    # computes an identity across those two sides — the sankey balances its hub, the P&L prints
    # `Net result`, the cashflow statement prints `Net cash flow`. The scope is a per-call
    # parameter, so the callers COULD diverge; they must not, and the reason lives in them.
    conditions.extend(scoped.conditions)

    sides: dict[str, tuple[dict[str, int | None], dict[str, int | None]]] = {}

    def _add(name: str, code: str, inc: int | None, exp: int | None) -> None:
        income, expense = sides.setdefault(name, ({}, {}))
        if inc != 0:
            money_agg._add(income, code, inc)
        if exp != 0:
            money_agg._add(expense, code, exp)

    unsplit = (
        select(
            category.label("c"),
            Transaction.currency.label("cur"),
            income_sum.label("inc"),
            expense_sum.label("exp"),
            money_agg._unread(minor).label("unread"),
        )
        .select_from(Transaction)
        .join(Category, Category.id == Transaction.category_id, isouter=True)
        .where(*conditions, Transaction.splits.is_(None))
        .group_by(category, Transaction.currency)
    )
    for row in (await db.execute(unsplit)).all():
        code = money_agg._code(row.cur, conversion.base)
        if row.unread:
            _add(str(row.c), code, None, None)
        else:
            _add(str(row.c), code, _whole(row.inc or 0), _whole(row.exp or 0))

    category_names = {
        str(cid): str(name)
        for cid, name in (await db.execute(select(Category.id, Category.name))).all()
    }
    # PER PART (#1707): the parts are read without the scope's clause on the parent row, and a part
    # in a category left out is skipped, as `_split_part_records` does.
    part_scope, left_out = await _split_parts_scope(db, scoped)
    split_rows = (
        await db.execute(
            select(
                Transaction.currency,
                Transaction.splits,
                Transaction.category_id,
                Transaction.amount_minor,
            ).where(
                Transaction.booking_date >= start,
                Transaction.booking_date <= end,
                *part_scope,
                Transaction.splits.is_not(None),
            )
        )
    ).all()
    for currency, splits, parent_cat_id, parent_minor in split_rows:
        code = money_agg._code(currency, conversion.base)
        # Treat an empty list ([], not None) as unsplit — attribute the whole amount to the
        # parent category rather than dropping the row (mirrors money_agg.category_totals_in_base
        # and _split_part_records; the unsplit query above only catches ``splits IS NULL``).
        parts = (
            [(part.get("category_id"), money_agg._part_minor(part.get("amount") or 0, code))
             for part in splits]
            if splits
            else [(parent_cat_id, parent_minor)]
        )
        for cat_id, part_minor in parts:
            if str(cat_id or "") in left_out:
                continue
            name = category_names.get(str(cat_id), "Uncategorized")
            if part_minor is None:
                # A part that cannot be read: which side it belongs on is the unknown, so the
                # category carries that unknown on both rather than losing the part.
                _add(name, code, None, None)
            elif part_minor > 0:
                _add(name, code, part_minor, 0)
            elif part_minor < 0:
                _add(name, code, 0, -part_minor)
    return sides, conversion


#: Her templates 8 (`Vaste lasten`) and 12 (`Abonnementen`), and which half of the detector's
#: answer each of them takes. The detector classifies a group as one or the other, never both —
#: "een grote SEPA-rekening scoort hoger op vaste last, kleine merkafschrijvingen winnen op
#: abonnement" — so the two datasources partition one detection rather than filtering it twice.
_RECURRING_DATASOURCES: dict[str, str] = {
    "fixed_costs": "fixed_cost",
    "subscriptions": "subscription",
}

#: Thirteen months, so an annual charge appears at least once. The detector's own default, restated
#: here because this file has to widen the read window by exactly as much as the detector looks
#: back — if the two ever disagree the block would state a window it did not read.
_RECURRING_LOOKBACK_DAYS = 400

#: What a recurring row can be grouped by. `item` is the charge itself; `cadence` is her "soort" on
#: the subscriptions donut; `month` draws the payments over time.
_RECURRING_DIMENSIONS = ("item", "category", "cadence", "month")
_RECURRING_METRICS = ("monthly_equivalent", "annual_cost", "amount", "occurrences")


def _recurring_bucket_add(
    bucket: dict[str, Any], metric: str, value: object, *, base: str, count: int = 1
) -> None:
    """Add one group's figure to a bucket, keeping "unmeasurable" contagious.

    A bucket holding one charge with no exchange rate has no total. Adding the others up and
    printing that under the bucket's name is a figure about a subset with the label of the whole —
    the shape of wrong number the whole scope programme exists to remove.

    EXACT (#1849): a group's figures are the detector's `Money` (`ExpenseFigures`) and a month's
    payments each currency's total converted once; they are added without rounding, the cell is
    rounded once and the total is the parts added and rounded once (her G2).
    """
    if metric == "occurrences":
        bucket[metric] = int(bucket.get(metric) or 0) + count
        return
    if metric in bucket and bucket[metric] is None:
        return
    figure = _unrounded(value, base)
    held = bucket.get(metric)
    bucket[metric] = None if figure is None else figure if held is None else held + figure


def _unrounded(value: object, base: str) -> Unrounded | None:
    """A figure as an exact `Unrounded` of the base: `Money` as it is, a float as the decimal it
    reads back as; None for what is withheld (None, NaN) or no number."""
    if isinstance(value, Unrounded):
        return value
    if isinstance(value, Money):
        return value * 1
    try:
        return Unrounded(decimal_from_json(value), base)
    except (TypeError, ValueError):
        return None


async def _dataset_recurring(
    db: AsyncSession,
    *,
    family: str,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    """Her `Vaste lasten` and `Abonnementen`, answered inside the report's own scope.

    THE SCOPE IS THE WHOLE REASON THIS FUNCTION EXISTS rather than a call to the recurring endpoint.
    The detector is a full-ledger scan by default; handed the report's conditions it answers the
    same question about the accounts and categories this report is actually about, and its cache is
    keyed on those conditions so two reports with different filters cannot read each other's answer.
    """
    dimension_names = [d for d in dimensions if d in _RECURRING_DIMENSIONS] or ["item"]
    metric_names = [m for m in metrics if m in _RECURRING_METRICS] or ["monthly_equivalent"]

    groups = await detect_recurring_expenses(
        db,
        lookback_days=_RECURRING_LOOKBACK_DAYS,
        reference=to_date,
        active_only=True,
        scope_conditions=scoped.conditions,
        # The descriptor, not the conditions: SQLAlchemy clauses have no stable identity, and the
        # descriptor is exactly the set of decisions that changed the query.
        scope_key=json.dumps(scoped.scope.as_dict(), sort_keys=True),
    )
    base = await fx.get_base_currency(db)
    # The card's tab rule, the reader's own choice included (#1338).
    overrides = await tab_overrides(db)
    chosen = [
        group
        for group in groups
        if effective_tab(group, overrides) == ("fixed" if family == "fixed_cost" else "subscriptions")
    ]

    axis = _time_axis(dimension_names)
    if axis is not None:
        # HER "LIJN PER MAAND". The payments themselves, not the monthly equivalent — an equivalent
        # is a rate and drawing a rate as a series would put the same figure on every month.
        months: dict[str, dict[str, Any]] = {}
        paid: dict[str, list[Money]] = {}
        withheld: set[str] = set()
        for group in chosen:
            for when, amount in group.payments:
                if when < from_date or when > to_date:
                    continue
                key = when.strftime("%Y-%m")
                months.setdefault(key, {axis: key})
                paid.setdefault(key, []).append(amount)
                if group.figures is None:
                    # Unconvertible: every month a payment falls in has no total, not that month
                    # without the bill.
                    withheld.add(key)
        conversion = await exact_figures.conversion(db)
        for key, amounts in paid.items():
            # A month's payments per currency (`_InBase`): each total converted once, in the cell,
            # in the column's total and in the lines it is spread over (`money_agg`).
            totals: dict[str, int | None] = {}
            for amount in amounts:
                money_agg._add(totals, amount.currency, to_minor(amount))
            bucket = months[key]
            for metric in metric_names:
                if metric == "occurrences":
                    _recurring_bucket_add(bucket, metric, None, base=base, count=len(amounts))
                elif key in withheld:
                    _recurring_bucket_add(bucket, metric, None, base=base)
                else:
                    bucket[metric] = _InBase(totals, conversion)
        rows = [months[key] for key in sorted(months)]
        _recurring_cells(rows, metric_names)
        # Uncut: the generic path counts the rows, then cuts them.
        return rows

    label_of = {
        "item": lambda g: g.label,
        "category": lambda g: g.category_name or "Uncategorized",
        "cadence": lambda g: g.cadence,
    }
    key_name = dimension_names[0]
    pick = label_of.get(key_name, label_of["item"])

    buckets: dict[str, dict[str, Any]] = {}
    for group in chosen:
        name = str(pick(group) or "")
        bucket = buckets.setdefault(
            name,
            # The id beside the name, as `_with_category_id` puts it on the grouped datasets.
            {key_name: name, "category_id": group.category_id or "cat_uncategorized"}
            if key_name == "category"
            else {key_name: name},
        )
        figures = group.figures
        for metric in metric_names:
            if metric == "occurrences":
                _recurring_bucket_add(bucket, metric, None, base=base, count=group.occurrences)
            elif figures is None:
                _recurring_bucket_add(bucket, metric, None, base=base)
            else:
                figure = figures.last if metric == "amount" else getattr(figures, metric)
                _recurring_bucket_add(bucket, metric, figure, base=base)

    ordered = sorted(buckets.values(), key=lambda row: _largest_first(row.get(metric_names[0])))
    ordered = _sort_rows(
        ordered,
        sort_value=merged_filters.get("sort"),
        order_metric=metric_names[0],
        dimension_names=dimension_names,
    )
    _recurring_cells(ordered, metric_names)
    # Uncut, for the same reason as the merchants: the generic path counts, then cuts.
    return ordered


def _recurring_cells(rows: list[dict[str, Any]], metric_names: list[str]) -> None:
    """A recurring bucket's exact figures as the cells the page reads (`_money_cell`), the `Money`
    kept in the shadow for `_metric_totals`; the month rows too, which went out as float sums."""
    for row in rows:
        for metric in metric_names:
            value = row.get(metric)
            if isinstance(value, Unrounded | _InBase):
                _money_cell(row, metric, value)


def _orderable(value: Any) -> tuple[bool, Decimal]:
    """A sort key that puts an unmeasurable figure last instead of wherever it landed: (measured,
    the figure exactly, #1849), largest first under `reverse=True`. None, NaN and a withheld fold
    are unmeasurable, never a zero in the middle of the list."""
    if isinstance(value, _InBase):
        value = value.money()
    if isinstance(value, Money | Unrounded):
        return True, value.amount
    try:
        return True, decimal_from_json(value)
    except (TypeError, ValueError):
        return False, Decimal(0)


def _largest_first(value: Any) -> tuple[bool, Decimal]:
    """`_orderable` for an ascending sort: the largest figure first, an unmeasurable one last."""
    measured, figure = _orderable(value)
    return not measured, -figure


# Her section 20, variant 1: "Sorteren op — Bedrag, hoogste eerst · Bedrag, laagste eerst ·
# Datum, nieuwste eerst · Tegenpartij, A-Z". Four, and the panel offers exactly those four.
_SORT_CHOICES = ("amount_desc", "amount_asc", "date_desc", "label_asc")


def _row_sort_key(
    sort: str,
    *,
    order_metric: str | None,
    dimension_names: list[str],
) -> Any:
    """The key function for one of her four orders, or ``None`` when this dataset cannot serve it.

    Returning ``None`` rather than falling through to a partial order is deliberate: a table asked
    to sort by date that carries no date column has not been given a worse ordering, it has been
    given a different question, and the honest answer is to keep the order it already had.
    """
    time_axis = _time_axis(dimension_names)
    label_axis = next((name for name in dimension_names if name not in _TIME_AXIS_DIMENSIONS), None)

    if sort == "amount_asc" and order_metric:
        # Unmeasurable last in BOTH directions.
        def _smallest_first(row: dict[str, Any]) -> tuple[bool, Decimal]:
            measured, figure = _orderable(row.get(order_metric))
            return not measured, figure

        return _smallest_first
    if sort == "date_desc" and time_axis:
        return lambda row: str(row.get(time_axis) or "")
    if sort == "label_asc" and label_axis:
        return lambda row: str(row.get(label_axis) or "").casefold()
    if sort == "amount_desc" and order_metric:
        return lambda row: _largest_first(row.get(order_metric))
    return None


def _sort_rows(
    rows: list[dict[str, Any]],
    *,
    sort_value: Any,
    order_metric: str | None,
    dimension_names: list[str],
) -> list[dict[str, Any]]:
    """Apply her chosen order, BEFORE any row limit. Unchanged when the choice does not apply."""
    sort = str(sort_value or "").strip().lower()
    if sort not in _SORT_CHOICES:
        return rows
    key = _row_sort_key(sort, order_metric=order_metric, dimension_names=dimension_names)
    if key is None:
        return rows
    return sorted(rows, key=key, reverse=sort == "date_desc")


def _statement_row(
    group: str,
    kind: str,
    label: str,
    amount: Money | None,
    previous: Money | None,
    *,
    signed: bool = False,
    category_id: str | None = None,
) -> dict[str, Any]:
    """One row of a financial statement (P&L, cashflow). ``signed=True`` tells the
    renderer the amount carries its own sign (inflow +, outflow −) and should be
    coloured accordingly; otherwise amounts are positive magnitudes within their
    section and only the net result is coloured.

    ``amount`` is ``None`` for a line whose currency has no exchange rate. The row is still
    written: a statement that dropped the line it could not measure would print a set of lines
    that do not add up to its own total, with nothing on the page to say why.

    ``category_id`` is given for a line that IS a category (#1782) and rides beside its name as
    ``label_category_id``: the label is the stored name, English on every install, and the sheet
    names a curated category by its id.

    EXACT (#1849): each figure is a cell (`_money_cell`) and the change their difference, which
    never rounds and is withheld with either; the percentage is a ratio (a float, ADR-0045)."""
    row: dict[str, Any] = {"group": group, "kind": kind, "label": label}
    if category_id:
        row["label_category_id"] = category_id
    delta = exact_figures.difference(amount, previous)
    _money_cell(row, "amount", amount)
    _money_cell(row, "previous", previous)
    _money_cell(row, "delta", delta)
    # Not against a previous of zero, which would blow the percentage up to millions next to
    # a "previous 0.00".
    delta_pct = (
        None
        if delta is None or previous is None or previous.amount == 0
        else Fraction(delta.amount) * 100 / abs(Fraction(previous.amount))
    )
    row["delta_pct"] = None if delta_pct is None else round(float(delta_pct), 1)
    row["signed"] = signed
    return row


_INVESTING_RE = re.compile(
    r"belegg|investerin|effecten|aandel|\betf\b|crypto|\binvest|\bstock|securit|\bfonds|verbouw|renovat",
    re.IGNORECASE,
)
_FINANCING_RE = re.compile(
    r"hypothe|lening|aflossing|krediet|\bspaar|sparen|\bloan|mortgage|repay|principal|\bsaving|bouwdepot",
    re.IGNORECASE,
)


def _cashflow_section(category_name: str) -> str:
    """Classify a category into a cashflow-statement activity by its name."""
    if _INVESTING_RE.search(category_name):
        return "investing"
    if _FINANCING_RE.search(category_name):
        return "financing"
    return "operating"


# A category is gross-split across both P&L sides only when its smaller side is
# this material — at least this many units of the base AND this fraction of its larger side.
_MATERIAL_ABS = Decimal(50)
_MATERIAL_FRAC = Decimal("0.10")

#: A side of the P&L: its lines as printed (label, amount, previous) and its total in both columns.
_PnlSide = tuple[list[tuple[str, Money | None, Money | None]], tuple[Money | None, Money | None]]


def _profit_and_loss(
    cur_sides: dict[str, tuple[dict[str, int | None], dict[str, int | None]]],
    prev_sides: dict[str, tuple[dict[str, int | None], dict[str, int | None]]],
    conversion: exact_figures.Conversion,
) -> tuple[_PnlSide, _PnlSide, list[tuple[str, Money | None]], tuple[Money | None, Money | None]]:
    """The P&L's income side, expense side, the categories on neither with their previous net
    (#2106) and its Net result, from both windows' `_gross_sides`; the cash flow nets to it (#1999)."""
    cur, prev = (
        {c: (money_agg._fold(i, conversion), money_agg._fold(e, conversion)) for c, (i, e) in s.items()}
        for s in (cur_sides, prev_sides)
    )

    # Gross-split with a materiality gate: a category is shown on BOTH sides (its
    # gross income and gross expense) only when both sides are material — the
    # smaller side is at least €50 AND 10% of the larger. Otherwise it shows once,
    # net, on its dominant side, so an incidental refund just nets down a spend
    # category instead of cluttering the income section. A refund-heavy category
    # whose refunds genuinely rival its spend still splits, so spend can't hide and
    # refunds can't masquerade as income. Previous values are kept consistent with
    # each line's measure, so the subtotals (and the net result) reconcile.
    base = conversion.base
    zero = from_minor(0, base)
    empty: tuple[dict[str, int | None], dict[str, int | None]] = ({}, {})

    def _less(left: dict[str, int | None], right: dict[str, int | None]) -> dict[str, int | None]:
        """`left` less `right`, per currency in whole minor units: a line shown net."""
        out = dict(left)
        for code, minor in right.items():
            money_agg._add(out, code, None if minor is None else -minor)
        return out

    # A line: its label, its own figure (the gate and the order read it) and both columns' currency
    # totals, which `_spread` folds.
    Line = tuple[str, Money, dict[str, int | None], dict[str, int | None]]
    income_lines: list[Line] = []
    expense_lines: list[Line] = []
    # A category whose currency has no rate belongs on neither side, yet the "Net result" sums it:
    # such categories are listed in their own right, before the result, so the blank total has
    # its reason directly above it.
    unmeasured: list[tuple[str, Money | None]] = []
    for category in set(cur) | set(prev):
        gi_cur, ge_cur = cur.get(category, (zero, zero))
        (i_cur, e_cur), (i_prev, e_prev) = cur_sides.get(category, empty), prev_sides.get(category, empty)
        gi_prev, ge_prev = prev.get(category, (zero, zero))
        if gi_cur is None or ge_cur is None:
            unmeasured.append((category, exact_figures.difference(gi_prev, ge_prev)))
            continue
        smaller, larger = sorted((gi_cur.amount, ge_cur.amount))
        if smaller > 0 and smaller >= max(_MATERIAL_ABS, _MATERIAL_FRAC * larger):
            income_lines.append((category, gi_cur, i_cur, i_prev))
            expense_lines.append((category, ge_cur, e_cur, e_prev))
            continue
        net_cur, net_prev = gi_cur - ge_cur, exact_figures.difference(gi_prev, ge_prev)
        was = Decimal(0) if net_prev is None else net_prev.amount
        if net_cur.amount > 0 or (net_cur.amount == 0 and was > 0):
            income_lines.append((category, net_cur, _less(i_cur, e_cur), _less(i_prev, e_prev)))
        elif net_cur.amount < 0 or (net_cur.amount == 0 and was < 0):
            expense_lines.append(
                (category, zero - net_cur, _less(e_cur, i_cur), _less(e_prev, i_prev))
            )

    income_lines.sort(key=lambda t: t[1].amount, reverse=True)
    expense_lines.sort(key=lambda t: t[1].amount, reverse=True)

    def _spread(lines: list[Line]) -> list[tuple[str, Money | None, Money | None]]:
        """Each column of a side its one fold spread over the side's lines (V8, #1999), so the side's
        total is that fold, the KPI's where no category nets; a line's own fold where it cannot be."""
        amounts = money_agg._spread_fold(dict(enumerate(line[2] for line in lines)), conversion)
        previous = money_agg._spread_fold(dict(enumerate(line[3] for line in lines)), conversion)
        return [(line[0], amounts[n], previous[n]) for n, line in enumerate(lines)]

    # A TOTAL IS ITS LINES ADDED EXACTLY (#1849); with a line unmeasured both are withheld (#2008).
    def _side(lines: list[Line]) -> _PnlSide:
        side = _spread(lines)
        amounts = None if unmeasured else exact_figures.add((a for _, a, _ in side), base)
        return side, (amounts, exact_figures.add((p for _, _, p in side), base))

    income, expense = _side(income_lines), _side(expense_lines)
    # The result is the two totals as printed, and a category on no line at its own net, so each
    # column holds every category, as the cash-flow statement's does (#1999); nothing rounds.
    printed = {line[0] for line in (*income_lines, *expense_lines)}
    net = [
        exact_figures.add(
            (
                exact_figures.difference(income[1][n], expense[1][n]),
                *(exact_figures.difference(*column[c]) for c in column if c not in printed),
            ),
            base,
        )
        for n, column in enumerate((cur, prev))
    ]
    return income, expense, unmeasured, (net[0], net[1])


async def _dataset_profit_loss(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
    data_from: date | None = None,
) -> list[dict[str, Any]]:
    """Income statement (P&L): income line items, expense line items, totals and
    the net result, each compared to a prior period. Categories are gross-split
    with a materiality gate: a category shows on BOTH sides (gross income and gross
    expense) only when both sides are material; otherwise it shows once, net, on
    its dominant side. So a refund-heavy spend category can't masquerade as income
    and spend is never hidden, while an incidental refund just nets a spend category
    down instead of cluttering the income section. Emits
    ``{group, kind, label, amount, previous, delta, delta_pct}`` rows (a line that is a
    category with ``label_category_id``) where
    ``group`` ∈ {income, expense, result} and ``kind`` ∈ {line, total}; amounts
    are positive magnitudes so the frontend colours direction by ``group``."""
    datasource_key = "profit_loss"
    _coerce_dimension_names(
        requested=dimensions, supported={"line"}, defaults=["line"], datasource_key=datasource_key,
    )
    _coerce_metric_names(
        requested=metrics,
        supported={"amount", "previous", "delta", "delta_pct"},
        defaults=["amount", "previous", "delta_pct"],
        datasource_key=datasource_key,
    )

    compare_to = str(merged_filters.get("compare_to") or "previous_period").strip().lower()
    prev_from, prev_to = _comparison_window(from_date, to_date, compare_to, data_from=data_from)

    cur_sides, conversion = await _gross_sides(db, from_date, to_date, scoped=scoped)
    prev_sides = (
        (await _gross_sides(db, prev_from, prev_to, scoped=scoped))[0]
        if prev_from is not None and prev_to is not None
        else {}
    )
    income, expense, unmeasured, net = _profit_and_loss(cur_sides, prev_sides, conversion)
    category_ids = await _category_ids_by_name(db)
    rows: list[dict[str, Any]] = []
    for group, label_total, (side, total) in (
        ("income", "Total income", income),
        ("expense", "Total expenses", expense),
    ):
        for label, amount, previous in side:
            rows.append(_statement_row(
                group, "line", label, amount, previous,
                category_id=category_ids.get(label, "cat_uncategorized"),
            ))
        rows.append(_statement_row(group, "total", label_total, *total))
    for label, previous in sorted(unmeasured, key=lambda line: line[0]):
        rows.append(_statement_row(
            "result", "line", label, None, previous,
            category_id=category_ids.get(label, "cat_uncategorized"),
        ))
    rows.append(_statement_row("result", "total", "Net result", *net))
    return _shape_comparison(rows, compare_to=compare_to, prev_from=prev_from)


async def _dataset_cashflow_statement(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
    data_from: date | None = None,
) -> list[dict[str, Any]]:
    """Cashflow statement: net cash flow split into operating / investing /
    financing activities, each with its line items and a subtotal, then the net
    cash flow. Amounts are signed (inflow +, outflow −) and compared to a prior
    period.

    Known limitations (heuristic, not an audited statement): the activity split is
    a best-effort classification by category NAME (`_cashflow_section`), so e.g.
    mortgage interest vs principal are not separated; and the net is transaction-based
    (sum of categorised amounts), NOT reconciled to opening/closing account
    balances. Amounts are in the base, split-aware (`_gross_sides`); the net is the
    P&L's Net result, spread over the lines (`_shares_of_the_net`, #1999)."""
    datasource_key = "cashflow_statement"
    _coerce_dimension_names(
        requested=dimensions, supported={"line"}, defaults=["line"], datasource_key=datasource_key,
    )
    _coerce_metric_names(
        requested=metrics,
        supported={"amount", "previous", "delta", "delta_pct"},
        defaults=["amount", "previous", "delta_pct"],
        datasource_key=datasource_key,
    )

    compare_to = str(merged_filters.get("compare_to") or "previous_period").strip().lower()
    prev_from, prev_to = _comparison_window(from_date, to_date, compare_to, data_from=data_from)
    cur_sides, conversion = await _gross_sides(db, from_date, to_date, scoped=scoped)
    prev_sides = (
        (await _gross_sides(db, prev_from, prev_to, scoped=scoped))[0]
        if prev_from is not None and prev_to is not None
        else {}
    )
    # A category the P&L cannot measure withholds a column's result; its lines keep their own folds.
    income, expense, _, net = _profit_and_loss(cur_sides, prev_sides, conversion)
    printed = {label for label, _, _ in income[0] + expense[0]}
    cur, prev = (
        _shares_of_the_net(n, sides, printed, conversion)
        for n, sides in zip(net, (cur_sides, prev_sides), strict=True)
    )

    # A SECTION IS ITS LINES ADDED EXACTLY (#1849).
    base = conversion.base
    zero = from_minor(0, base)
    prev_by_section = {
        section: exact_figures.add(
            (net for name, net in prev.items() if _cashflow_section(name) == section), base
        )
        for section in {_cashflow_section(name) for name in prev}
    }

    section_labels = {
        "operating": "Net operating cash flow",
        "investing": "Net investing cash flow",
        "financing": "Net financing cash flow",
    }
    category_ids = await _category_ids_by_name(db)
    rows: list[dict[str, Any]] = []
    for section in ("operating", "investing", "financing"):
        # A withheld category is a line too, unmeasured and last, so its section's net is withheld
        # with it rather than printed from the lines that are left (the P&L lists it the same way).
        members = [
            (c, n)
            for c, n in cur.items()
            if _cashflow_section(c) == section and (n is None or n.amount != 0)
        ]
        section_prev = prev_by_section.get(section, zero)
        # Render a section when it had activity in EITHER period, so a section that
        # only moved last period still shows (with a 0 current subtotal) and the
        # previous column reconciles to the net-change row.
        if not members and section_prev is not None and section_prev.amount == 0:
            continue
        for label, amount in sorted(
            members, key=lambda t: (t[1] is None, 0 if t[1] is None else -abs(t[1].amount))
        ):
            rows.append(_statement_row(
                section, "line", label, amount, prev.get(label, zero), signed=True,
                category_id=category_ids.get(label, "cat_uncategorized"),
            ))
        rows.append(_statement_row(
            section, "total", section_labels[section],
            exact_figures.add((n for _, n in members), base), section_prev, signed=True,
        ))
    rows.append(_statement_row(
        "result", "total", "Net cash flow",
        exact_figures.add(cur.values(), base), exact_figures.add(prev.values(), base), signed=True,
    ))
    return _shape_comparison(rows, compare_to=compare_to, prev_from=prev_from)


def _titleize(kind: str) -> str:
    return kind.replace("_", " ").strip().title() or kind


async def _net_worth_breakdown_in_base(db: AsyncSession, as_of: date | None = None) -> dict[str, Any]:
    """Asset lines, liability lines (per kind) and their totals in the base, exactly (#1849) —
    shared by the balance statement and the formula variables. Reads balances/values as of
    now, so it ties to the app's net-worth figure; None is a figure withheld.

    AS OF A PAST DAY (RPT-6, #2825): an `as_of` before today composes that day from each
    component's history (`net_worth_history.components_on`): an account's walk back from its
    balance, an investment's last dated value, an asset's or a debt's last valuation, at the quotes
    as they stood that day (`exact_figures.conversion_on`). A component whose value that day is not
    known (a wallet's never is: a wallet keeps no history) withholds its line and the totals with
    it, and the net worth is total assets less total liabilities, so the lines add up to it; where
    the history answers that day with another net worth (`net_worth_on`: a stored snapshot), the
    totals and the net worth are withheld rather than a second figure for one day, unless the
    bookings that arrived after that snapshot make up the difference exactly
    (`net_worth_history.arrived_after`, #2899). Today,
    a later day and None read the live figure below, so a running period's statement still ties to
    the dashboard.

    The headline ``net_worth`` total is taken from ``compute_net_worth_in_base`` — the
    single source of truth used by the daily snapshot and the dashboard — so the
    report can't silently drift from the app's figure (e.g. if a new asset class is
    later added to net worth, the report's total stays correct even if it isn't yet
    itemized as a breakdown line).

    Each line reads its rows' minor-unit twins; the wallets' `balance_eur` is in the base, as net
    worth reads it. The lines of one net-worth step are the step's figure (each currency's total
    over the step converted once, as net worth folds it) spread over them (#1999), so the totals,
    the lines added, come to the net worth: a currency on two lines of a step is rounded once."""
    from app.core.timezone import today_local
    from app.models.crypto_wallet import CryptoWallet
    from app.models.manual_asset import LIABILITY_KINDS, ManualAsset
    from app.services import card_balance, net_worth_history
    from app.services.net_worth import compute_net_worth_in_base
    from app.services.net_worth_entries import LEG_ACCOUNT, LEG_CRYPTO, LEG_INVESTMENT

    past = as_of is not None and as_of < today_local()
    components = await net_worth_history.components_on(db, as_of) if past and as_of is not None else []
    conversion = await (
        exact_figures.conversion_on(db, as_of) if past and as_of is not None
        else exact_figures.conversion(db)
    )
    base = conversion.base

    def _parts(value: Sequence[Money | None] | None) -> list[Money | None]:
        """A component's value as the amounts a line adds: one None where it is not known."""
        return [None] if value is None else list(value)

    def _held(value: list[Money | None] | None) -> list[Money] | None:
        """An account's value as its amounts, None where one of them cannot be stated."""
        return None if value is None or None in value else [a for a in value if a is not None]

    def _line(amounts: list[Money | None]) -> Money | None:
        """The amounts' sum in the base, each currency's total converted once; None where one is
        withheld (no figure, no quote)."""
        known = [amount for amount in amounts if amount is not None]
        if len(known) < len(amounts):
            return None
        return fx.sum_to_base(known, *conversion)

    zero = from_minor(0, base)

    def _step(lines: dict[str, tuple[int, list[Money | None]]]) -> dict[str, Money | None]:
        """A step's lines, label → (+1 held or -1 owed, the amounts as printed), each its share of the
        step's figure (`exact_figures.spread_signed`); each its own `_line` where one is withheld."""
        signed = {
            label: [None if a is None else from_minor(sign * to_minor(a), a.currency) for a in amounts]
            for label, (sign, amounts) in lines.items()
        }
        figure = _line([a for amounts in signed.values() for a in amounts])
        values = []
        for amounts in signed.values():
            totals: dict[str, int | None] = {}
            for a in amounts:
                if a is not None:
                    money_agg._add(totals, a.currency, to_minor(a))
            values.append(exact_figures.exact_value(totals, *conversion))
        if figure is None or None in values:
            return {label: _line(amounts) for label, (_sign, amounts) in lines.items()}
        parts = exact_figures.spread_signed(figure, [v for v in values if v is not None])
        return {
            label: part if sign > 0 else zero - part
            for (label, (sign, _amounts)), part in zip(lines.items(), parts, strict=True)
        }

    # PER ACCOUNT, NOT GROUPED, and that is the fix rather than a style change (#410). The grouped
    # query had the kind in hand one line above and threw it away into `k != "savings"`, so a card
    # was summed into "Cash & bank" — the reader's debt, printed as money held. A group also cannot
    # be asked whether ONE of the accounts inside it has an unestablished sign, which is the
    # question `card_balance.measured_money` answers. An install has a handful of accounts.
    # The accounts net worth counts, so an account the reader hid is on no line (#1621).
    # On a past day an account is its amounts that day, one per currency its walk crossed (#2273);
    # now it is its one balance.
    acct_rows: list[tuple[str | None, list[Money] | None]]
    if past:
        acct_rows = [
            (holding.kind, _held(value)) for holding, value in components if holding.leg == LEG_ACCOUNT
        ]
    else:
        acct_rows = [
            (kind, None if money is None else [money])
            for kind, money in (
                (kind, card_balance.measured_money(
                    minor, money_agg._code(currency, base), kind, is_manual=bool(is_manual), source=source
                ))
                for kind, currency, minor, is_manual, source in (await db.execute(
                    select(
                        Account.manual_account_kind,
                        Account.currency,
                        Account.balance_minor,
                        Account.is_manual,
                        Account.balance_source,
                    ).where(Account.counts_in_totals())
                )).all()
            )
        ]

    def _of_kind(test: Callable[[str | None], bool]) -> list[Money | None]:
        """The amounts of the accounts whose kind passes `test`: one None for one not stated."""
        return [a for k, held in acct_rows if test(k) for a in _parts(held)]

    def _sign(held: list[Money]) -> int | None:
        """1 where an account holds money, -1 where it owes it or stands at 0 (the debt side, as a
        card at 0 always read): its amounts' sum, converted at the day's quotes only when they are
        in two currencies; None where that cannot be."""
        codes = {a.currency for a in held}
        if len(codes) == 1:
            total = sum(to_minor(a) for a in held)
        else:
            converted = fx.sum_to_base(held, *conversion)
            if converted is None:
                return None
            total = to_minor(converted)
        return 1 if total > 0 else -1

    savings = _line(_of_kind(lambda k: k == "savings"))
    # A CARD IS A LIABILITY AND THE STATEMENT HAS TO SAY SO. Held as a negative balance and
    # reported as a positive amount owed, because that is what every other liability line in this
    # dict is: `liability_kinds` values are magnitudes and `total_liabilities` sums them.
    #
    # SPLIT PER ROW BY SIGN, because a card can also stand IN CREDIT (#594): € 250 owed on one card
    # and € 2 500 held on another are not € 2 250 of anything. So each row lands on its side.
    #
    # A WITHHELD ROW GOES TO THE DEBT SIDE: a card whose sign the wire never established keeps
    # arriving in `cards_owed` and keeps withholding the statement.
    def _owed_and_in_credit(kind: str) -> tuple[list[Money | None], list[Money | None]]:
        """Per row by its sign: the amounts owed (None where a row has no figure) and in credit."""
        owed: list[Money | None] = []
        in_credit: list[Money | None] = []
        for k, held in acct_rows:
            if k != kind:
                continue
            sign = None if held is None else _sign(held)
            if held is None or sign is None:
                owed.append(None)
            elif sign > 0:
                in_credit.extend(held)
            else:
                owed.extend(from_minor(0, a.currency) - a for a in held)
        return owed, in_credit

    cards_owed, cards_in_credit = _owed_and_in_credit(card_balance.CARD_KIND)
    # A LOAN ACCOUNT IS A LIABILITY TOO (#1021): a bank's loan or mortgage account that the sync
    # typed `debt`, or one the reader keeps by hand. Held negative, reported as the amount owed,
    # split by sign the way the cards are — and a withheld row lands on the debt side as well.
    loans_owed, loans_in_credit = _owed_and_in_credit("debt")
    # BROKER CASH IS ITS OWN LINE (#416, ruling 2). Under "Cash & bank" it reads as spendable,
    # which it is not; folded into "Investments" the label silently changes meaning — that line
    # is the Investment TABLE, and every statement label passes through the reader's locale via
    # serverLabel. So the cash side of a broker account gets the one thing that is true of it.
    accounts = _step({
        "Cash & bank": (1, _of_kind(
            lambda k: k not in ("savings", card_balance.CARD_KIND, "broker", "debt")
        )),
        "Broker cash": (1, _of_kind(lambda k: k == "broker")),
        "Cards in credit": (1, cards_in_credit),
        "Loan accounts in credit": (1, loans_in_credit),
        "Credit cards": (-1, cards_owed),
        "Loan accounts": (-1, loans_owed),
    })
    per_kind: dict[str, list[Money | None]] = {}
    if past:
        investments = _line([
            a for holding, value in components if holding.leg == LEG_INVESTMENT for a in _parts(value)
        ])
        crypto = _line([
            a for holding, value in components if holding.leg == LEG_CRYPTO for a in _parts(value)
        ])
        for holding, value in components:
            if holding.leg not in (LEG_ACCOUNT, LEG_INVESTMENT, LEG_CRYPTO):
                per_kind.setdefault(str(holding.kind), []).extend(_parts(value))
    else:
        investments = _line([
            from_minor(minor, money_agg._code(currency, base)) if minor is not None else None
            for currency, minor in (await db.execute(
                select(Investment.currency, Investment.current_value_minor)
                .where(Investment.is_active.is_(True))
            )).all()
        ])
        # The wallets' value is stored in the base (`crypto_service.sync_wallet`, #1849), and so is
        # its twin: read in the base, as net worth reads it.
        crypto = _line([
            from_minor(minor, base) if minor is not None else None
            for minor in (await db.execute(
                select(CryptoWallet.balance_eur_minor).where(CryptoWallet.is_active.is_(True))
            )).scalars()
        ])
        ma_rows = (await db.execute(
            select(ManualAsset.kind, ManualAsset.currency, ManualAsset.current_value_minor)
            .where(ManualAsset.is_active.is_(True))
        )).all()
        for kind, currency, minor in ma_rows:
            per_kind.setdefault(str(kind), []).append(
                None if minor is None else from_minor(minor, money_agg._code(currency, base))
            )
    asset_kinds = _step({k: (1, a) for k, a in per_kind.items() if k not in LIABILITY_KINDS})
    liability_kinds = _step({k: (-1, a) for k, a in per_kind.items() if k in LIABILITY_KINDS})
    # A card and a loan account land on a liability line of their own, so `total_assets` and
    # `total_liabilities` add up to the net worth the row below states.
    for label in ("Credit cards", "Loan accounts"):
        owed = accounts[label]
        if owed is None or owed.amount != 0:
            liability_kinds[label] = exact_figures.add([liability_kinds.get(label, zero), owed], base)
    asset_lines: list[tuple[str, Money | None]] = [
        ("Cash & bank", accounts["Cash & bank"]), ("Savings", savings),
        ("Investments", investments), ("Crypto", crypto),
    ]
    # Money sitting ON a card — an overpayment, or repayments recorded against spending that never
    # reached this app. Its own line, for the reason broker cash got one: under "Cash & bank" it
    # would read as spendable, and it is not (`buffer.py` excludes cards from the spendable set on
    # purpose). Only when there is any or it is withheld, so it is no permanent € 0 on a statement;
    # a loan account standing IN credit is the same shape (#1021), and so is broker cash, which most
    # installs do not have.
    for label in ("Cards in credit", "Loan accounts in credit", "Broker cash"):
        if accounts[label] is None or accounts[label] != zero:
            asset_lines.insert(2, (label, accounts[label]))
    asset_lines += [
        (_titleize(k), v)
        for k, v in sorted(asset_kinds.items(), key=lambda t: _orderable(t[1]), reverse=True)
    ]
    total_assets = exact_figures.add((v for _, v in asset_lines), base)
    total_liabilities = exact_figures.add(liability_kinds.values(), base)
    if past and as_of is not None:
        # The day's lines are the whole of it: the net worth is their totals' difference, and a
        # wallet, whose value that day is not known, withholds its line rather than flags it.
        net_worth: Money | None = exact_figures.difference(total_assets, total_liabilities)
        never_valued = False
        # ONE NET WORTH PER DAY ON ONE PAGE: where the history answers the day with another figure
        # (a stored snapshot that measured what the walk cannot see, the snapshot before a gap),
        # the totals are withheld rather than printed beside the trajectory's point as a second one.
        # Unless the bookings that arrived after that snapshot are the whole difference (#2899):
        # a booking of the day that came in the next morning is the commonest, and the lines,
        # which add up by construction, then hold what the snapshot had not seen yet.
        if net_worth is not None:
            answer = await net_worth_history.net_worth_on(db, as_of)
            figure, explained = answer.figure, False
            if (
                figure is not None and figure != net_worth
                and not answer.computed and answer.as_of is not None
            ):
                late = await net_worth_history.arrived_after(db, as_of, answer.as_of)
                moved = (
                    None if None in late
                    else fx.sum_to_base([a for a in late if a is not None], *conversion)
                )
                explained = moved is not None and figure + moved == net_worth
            if figure != net_worth and not explained:
                total_assets = total_liabilities = net_worth = None
    else:
        net_worth, trace = await compute_net_worth_in_base(db)
        never_valued = FLAG_CRYPTO_NEVER_VALUED in trace.flags
    return {
        "asset_lines": asset_lines,
        "liability_kinds": liability_kinds,
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "net_worth": net_worth,
        "crypto_never_valued": never_valued,
    }


_FORMULA_OPS: dict[type, Callable[..., Fraction]] = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv, ast.USub: operator.neg, ast.UAdd: operator.pos,
}
#: How far from zero a power's exponent or a `round()`'s decimals may be, and how many bits a
#: number may hold: exact arithmetic has no ceiling of its own, and nested powers reach billions.
_FORMULA_MAX_EXPONENT = 1000
_FORMULA_MAX_BITS = 15_000
_FORMULA_TOO_LARGE = "its numbers grow too large"


class _Withheld(Exception):
    """A variable the formula reads is withheld (no figure, no quote)."""


def _formula_whole(value: Fraction, refusal: str) -> int:
    if value.denominator != 1 or abs(value) > _FORMULA_MAX_EXPONENT:
        raise ValueError(refusal)
    return int(value)


def _formula_sized(value: Fraction, power: int = 1) -> Fraction:
    if max(value.numerator.bit_length(), value.denominator.bit_length()) * abs(power) > _FORMULA_MAX_BITS:
        raise ValueError(_FORMULA_TOO_LARGE)
    return value


def _formula_round(value: Fraction, decimals: Fraction = Fraction(0)) -> Fraction:
    """`value` to `decimals` decimals, a half away from zero: the money core's one rule."""
    scale = Fraction(10) ** _formula_whole(decimals, "round() takes a whole number of decimals")
    scaled = value * scale
    return Fraction(_half_away_from_zero(scaled.numerator, scaled.denominator)) / scale


def _safe_eval_formula(expression: str, variables: Mapping[str, Money | int | None]) -> Decimal | None:
    """Evaluate a small arithmetic formula over named variables — numbers, the
    variables, + - * / // % **, parentheses and abs/min/max/round only. No
    attribute access or other names/calls, so user input cannot run code.

    EXACT (the owner's D5, #1849): every number is a fraction, so no step rounds; the result is
    rounded once, a half away from zero, to four decimals. A power takes a whole exponent; that, a
    number past `_FORMULA_MAX_BITS` (judged before a power is taken) or a result past a double, a
    formula that cannot be parsed and anything unsupported is refused with its sentence
    (ValueError). Division by zero and a withheld variable yield None."""
    def _ev(node: ast.AST) -> Fraction:
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float) and not isinstance(node.value, bool):
            return Fraction(decimal_from_json(node.value))
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"unknown variable '{node.id}'")
            value = variables[node.id]
            if value is None:
                raise _Withheld
            return Fraction(value.amount if isinstance(value, Money) else decimal_from_json(value))
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
            power = _formula_whole(_ev(node.right), "a power takes a whole exponent, at most 1000")
            return _formula_sized(_ev(node.left), power) ** power
        if isinstance(node, ast.BinOp) and type(node.op) in _FORMULA_OPS:
            return _formula_sized(Fraction(_FORMULA_OPS[type(node.op)](_ev(node.left), _ev(node.right))))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _FORMULA_OPS:
            return Fraction(_FORMULA_OPS[type(node.op)](_ev(node.operand)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            args = [_ev(a) for a in node.args]
            if node.func.id == "abs" and len(args) == 1:
                return abs(args[0])
            if node.func.id in ("min", "max") and args:
                return min(args) if node.func.id == "min" else max(args)
            if node.func.id == "round" and 1 <= len(args) <= 2:
                return _formula_sized(_formula_round(*args))
        raise ValueError("unsupported expression")

    try:
        exact = _ev(ast.parse(expression, mode="eval").body)
    except (ZeroDivisionError, _Withheld):
        return None
    except SyntaxError as exc:
        raise ValueError(f"it could not be read ({str(exc.msg).partition(':')[0]})") from exc
    except RecursionError as exc:
        raise ValueError("it nests too deeply") from exc
    rounded = _formula_round(exact, Fraction(4))
    if abs(rounded) > sys.float_info.max:
        raise ValueError(_FORMULA_TOO_LARGE)
    return Decimal(f"{rounded * 10**4}E-4")


async def _formula_variables(
    db: AsyncSession, from_date: date, to_date: date, *, scoped: ScopedConditions
) -> dict[str, Money | int | None]:
    """Base aggregates a formula can reference: the period's income / expense / net
    / savings / transactions plus assets / liabilities / net_worth on its last day, in `Money` of
    the base (#1849), None where withheld."""
    # PER CURRENCY, NEVER RAW-ADDED: this is the datasource whose output the READER writes an
    # expression over, so a wrong total would propagate into a savings rate that looks exactly as
    # confident as a correct one. `transactions` is a count, not money, and stays a plain count.
    conditions = [
        Transaction.booking_date >= from_date,
        Transaction.booking_date <= to_date,
        *scoped.conditions,
    ]
    conversion = await exact_figures.conversion(db)
    income = await money_agg.sum_amount_in_base(db, [*conditions, Transaction.amount > 0], *conversion)
    expense = await money_agg.sum_amount_in_base(
        db, [*conditions, Transaction.amount < 0], *conversion, absolute=True
    )
    net = exact_figures.difference(income, expense)
    transactions = int(
        (await db.execute(select(func.count(Transaction.id)).where(*conditions))).scalar() or 0
    )
    # As of the period's last day (RPT-6, #2825): today's for a running period.
    nw = await _net_worth_breakdown_in_base(db, as_of=to_date)
    return {
        "income": income,
        "expense": expense,
        "net": net,
        "savings": net,
        "transactions": transactions,
        "assets": nw["total_assets"],
        "liabilities": nw["total_liabilities"],
        "net_worth": nw["net_worth"],
    }


async def _dataset_formula(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions,
) -> list[dict[str, Any]]:
    """A single derived metric from a user-written formula over the period's base
    aggregates — e.g. a savings rate ``(income - expense) / income * 100``.
    Variables: income, expense, net, savings, transactions, assets, liabilities,
    net_worth. Returns one row with the computed ``value`` (plus the raw variables,
    so a KPI widget can read the value)."""
    datasource_key = "formula"
    _coerce_dimension_names(
        requested=dimensions, supported={"line"}, defaults=["line"], datasource_key=datasource_key,
    )
    _coerce_metric_names(
        requested=metrics, supported={"value"}, defaults=["value"], datasource_key=datasource_key,
    )

    formula = str(merged_filters.get("formula") or "").strip()
    label = str(merged_filters.get("label") or "Formula").strip() or "Formula"

    variables = await _formula_variables(db, from_date, to_date, scoped=scoped)
    # The value is a mixed figure (D5): an amount or a ratio, sent at its four decimals.
    value: Mixed | None = None
    if formula:
        try:
            result = _safe_eval_formula(formula, variables)
            value = None if result is None else to_float_for_unconverted(result)
        except ValueError as exc:
            # #731: the block says why on its own place, and the blocks beside it draw.
            raise ReportPlannerValidationError(f"The formula is refused: {exc}.") from exc
    row: dict[str, Any] = {"label": label, "value": value}
    for name, variable in variables.items():
        if isinstance(variable, int):
            row[name] = variable
        else:
            _money_cell(row, name, variable)
    return [row]


async def _dataset_balance_statement(
    *,
    db: AsyncSession,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
) -> list[dict[str, Any]]:
    """Statement of net worth (balance sheet): assets (cash, savings, investments,
    crypto and any manual assets) and liabilities, with net worth = assets −
    liabilities. A point-in-time composition as of the period's last day, or now for a period that
    runs to today or later (RPT-6, #2825), in the base so it ties to the app's net-worth figure."""
    datasource_key = "balance_statement"
    _coerce_dimension_names(
        requested=dimensions, supported={"line"}, defaults=["line"], datasource_key=datasource_key,
    )
    _coerce_metric_names(
        requested=metrics, supported={"amount"}, defaults=["amount"], datasource_key=datasource_key,
    )

    breakdown = await _net_worth_breakdown_in_base(db, as_of=to_date)
    zero = from_minor(0, await fx.get_base_currency(db))

    rows: list[dict[str, Any]] = []
    # A materiality floor is for figures too small to matter, not for ones nobody measured: an
    # unconvertible line stays, and so does a wallet that never synced, at 0 with its flag (#1346).
    never_valued = bool(breakdown["crypto_never_valued"])
    for label, amount in breakdown["asset_lines"]:
        flagged = never_valued and label == "Crypto"
        if amount is None or amount.amount != 0 or flagged:
            row = _statement_row("asset", "line", label, amount, zero)
            if flagged:
                row["flags"] = [FLAG_CRYPTO_NEVER_VALUED]
                never_valued = False
            rows.append(row)
    rows.append(_statement_row("asset", "total", "Total assets", breakdown["total_assets"], zero))
    for kind, amount in sorted(
        breakdown["liability_kinds"].items(), key=lambda t: _orderable(t[1]), reverse=True
    ):
        if amount is None or amount.amount != 0:
            rows.append(_statement_row("liability", "line", _titleize(kind), amount, zero))
    rows.append(
        _statement_row("liability", "total", "Total liabilities", breakdown["total_liabilities"], zero)
    )
    # Net worth from the single source of truth, not the itemized lines: _net_worth_breakdown_in_base.
    rows.append(_statement_row("result", "total", "Net worth", breakdown["net_worth"], zero))
    return rows


async def _earliest_datum(
    *,
    db: AsyncSession,
    datasource_key: str,
    scoped: ScopedConditions | None,
    cache: dict[tuple[str, ReportScope | None], date | None],
) -> date | None:
    """The first day this source has anything at all, or None when it has nothing to say.

    HER SECTION 26.3 needs the beginning of the SOURCE, not the beginning of the dataset. A cashflow
    chart over a year whose January held no payments starts at February, and reporting that as
    "data from February" would be a claim about the history of a household made out of a quiet
    month.

    `balance_statement` returns None on purpose: it composes net worth on the period's last day and
    reads no window before it, so there is no earlier ground for a period to reach past.
    """
    key = _normalize_datasource_key(datasource_key)
    family = (
        key
        if key in {"net_worth_history", "investment_value_history", "balance_statement"}
        else "transactions"
    )
    memo = (family, scoped.scope if family == "transactions" and scoped is not None else None)
    if memo in cache:
        return cache[memo]

    earliest: date | None
    if family == "balance_statement":
        earliest = None
    elif family == "net_worth_history":
        from app.services import net_worth_history

        # The series' first point: its first snapshot, or earlier where bookings and dated
        # valuations reach back (#1559).
        earliest = (await net_worth_history.load_history(db)).first_day
    elif family == "investment_value_history":
        # The first DATED value (#1610): a reading, or a holding's own figure from the day
        # `last_valued` says it is true for (#1341), which the series counts as one. Before it a
        # holding stands at its current value, which is no datum, so that is where the stamp says
        # the data begins. Read off the readings alone, it named a day later than the series'
        # first dated point, and nothing at all for holdings that were never read.
        first_reading = (
            await db.execute(select(func.min(InvestmentSnapshot.snapshot_date)))
        ).scalar_one_or_none()
        first_figure = (
            await db.execute(select(func.min(Investment.last_valued)))
        ).scalar_one_or_none()
        stated = [first_reading, None if first_figure is None else first_figure.date()]
        earliest = min((day for day in stated if day is not None), default=None)
    else:
        # INSIDE THE WIDGET'S OWN SCOPE, and remembered per scope (#2106). A report restricted to one
        # account must not be told the data begins where some other account's first payment sits.
        statement = select(func.min(Transaction.booking_date))
        if scoped is not None and scoped.conditions:
            statement = statement.where(*scoped.conditions)
        earliest = (await db.execute(statement)).scalar_one_or_none()

    cache[memo] = earliest
    return earliest


async def _dataset_for_widget(
    *,
    db: AsyncSession,
    datasource_key: str,
    from_date: date,
    to_date: date,
    dimensions: list[str],
    metrics: list[str],
    merged_filters: dict[str, Any],
    scoped: ScopedConditions | None = None,
    scope_cache: ScopeCache | None = None,
    data_from: date | None = None,
) -> list[dict[str, Any]]:
    normalized_key = _normalize_datasource_key(datasource_key)

    # `scoped` is OPTIONAL so this stays callable on its own — the FX and split suites do exactly
    # that — and still measures the right rows. The renderer passes it in, because the renderer
    # also needs the DESCRIPTOR for the stamp, and resolving it twice would be two answers to one
    # question: the shape this whole change is about.
    if scoped is None:
        scoped = await scope_for_datasource(
            db,
            normalized_key,
            include_internal_transfers=not _as_bool(
                merged_filters.get("exclude_internal"), default=True
            ),
            cache=scope_cache,
        )

    if normalized_key in _RECURRING_DATASOURCES:
        return await _dataset_recurring(
            db=db,
            family=_RECURRING_DATASOURCES[normalized_key],
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "top_merchants":
        return await _dataset_top_merchants(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "cashflow_by_category":
        return await _dataset_cashflow_by_category(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "cashflow_by_account":
        return await _dataset_cashflow_by_account(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "top_categories_by_spend":
        return await _dataset_top_categories_by_spend(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "income_vs_expense_trend":
        return await _dataset_income_vs_expense_trend(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "budget_vs_actual_envelope":
        return await _dataset_budget_vs_actual_envelope(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "transaction_volume_trend":
        return await _dataset_transaction_volume_trend(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "age_of_money":
        return await _dataset_age_of_money(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "net_worth_history":
        return await _dataset_net_worth_history(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
        )

    if normalized_key == "investment_value_history":
        return await _dataset_investment_value_history(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
        )

    if normalized_key == "money_flow":
        return await _dataset_money_flow(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    if normalized_key == "profit_loss":
        return await _dataset_profit_loss(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
            data_from=data_from,
        )

    if normalized_key == "cashflow_statement":
        return await _dataset_cashflow_statement(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
            data_from=data_from,
        )

    if normalized_key == "balance_statement":
        return await _dataset_balance_statement(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
        )

    if normalized_key == "formula":
        return await _dataset_formula(
            db=db,
            from_date=from_date,
            to_date=to_date,
            dimensions=dimensions,
            metrics=metrics,
            merged_filters=merged_filters,
            scoped=require_scope(scoped, normalized_key),
        )

    raise ReportPlannerUnsupportedDatasourceError(
        f"Datasource '{datasource_key}' is not implemented yet; returning empty dataset for now."
    )


def _empty_reason(
    *,
    total_rows: int,
    scope: ReportScope | None,
    filtered_out: bool,
    source_deleted: bool = False,
    no_account: bool = False,
) -> str | None:
    """WHY a block draws nothing — the designer's sections 5 and 23, as one field.

    Her section 5 splits two cases that look identical on a page and are not: EMPTY means there was
    nothing, SOURCE UNAVAILABLE means we could not ask. Her section 23 adds a third, excluded by the
    report filter, and says in as many words that it takes the same division as the unconnected
    account of section 5. Three reasons, one field, and the client picks the sentence.

    THE ORDER IS HER RULING: the filter beats the block's own source. A block emptied by the filter
    says so even when its accounts would also have been out of scope, because the filter is the
    thing the reader just did and the thing they can undo.

    A scope that restricts accounts and resolved NONE is the honest producer of the second case: the
    machinery worked out which accounts this figure was allowed to read and the answer was none,
    which is "we could not ask" rather than "there was nothing".

    Her section 26.6 is the fourth: a source the block names by itself that no longer exists.
    That is her sparkline's one category (`filters.category_id`, section 30) — the only reference
    a block carries by id; accounts are excluded by the report filter, never chosen per block, and
    an excluded id that is gone excludes nothing. It stands behind the filter, for the same reason
    the filter beats the unconnected account, and before "no rows": a period on a deleted category
    was not measured and found empty, it could not be measured at all.

    NO ACCOUNT AT ALL is the second case on every block, whatever it reads (#1538). The spend and
    activity scopes restrict no account and the snapshot series reads none, so on an instance with
    nothing connected their empty blocks said the period held no payments, and sent the reader to
    change a window that could not hold any.
    """
    if total_rows > 0:
        return None
    if filtered_out:
        return "filtered_out"
    if source_deleted:
        return "source_deleted"
    if no_account or (scope is not None and scope.restricts_accounts and not scope.account_ids):
        return "source_unavailable"
    return "no_rows"


async def _names_a_deleted_category(
    db: AsyncSession, merged_filters: dict[str, Any], known: dict[str, bool]
) -> bool:
    """True when the block's own `category_id` filter names an id no category carries. Asked once
    per id per render (`known` is the render's memo), and only for a block that drew nothing."""
    category_id = merged_filters.get("category_id")
    if not isinstance(category_id, str) or not category_id.strip():
        return False
    wanted = category_id.strip()
    if wanted not in known:
        found = (await db.execute(select(Category.id).where(Category.id == wanted))).first()
        known[wanted] = found is not None
    return not known[wanted]


async def build_report_render_payload(
    *,
    db: AsyncSession,
    config_json: dict[str, Any],
    from_date: date,
    to_date: date,
    runtime_filters: dict[str, Any],
) -> dict[str, Any]:
    """Build resolved widget datasets from template config and date window."""
    resolved_widgets: list[dict[str, Any]] = []
    warnings: list[str] = []
    # ONE MEMO PER RENDER. The cashflow scope costs one account query, and a fourteen-widget report
    # would otherwise ask the same question fourteen times for an answer that cannot change inside
    # one render.
    scope_cache: ScopeCache = {}
    # One question per source family and scope per render (her 26.3, the scope's memo shape).
    earliest_cache: dict[tuple[str, ReportScope | None], date | None] = {}
    # Whether a category id a block names still exists (her 26.6), asked once per id per render.
    known_categories: dict[str, bool] = {}
    # Whether any account exists at all (#1538): without one, every block that draws nothing could
    # not ask, whatever it reads (`_empty_reason`). One question per render.
    no_account = (await db.execute(select(Account.id).limit(1))).first() is None
    # THE REPORT FILTER (§23), read once and applied to every widget — including the comparison
    # window, which `build_scope` gets for free because a scope carries no date. Her reason for
    # that is the sharpest sentence in the section: "Twee kolommen waarvan er één iets anders telt,
    # is de ergste soort fout: hij ziet er goed uit."
    #
    # IT LIVES ON THE CONFIG, not in `runtime_filters`. A filter that changes every figure on every
    # page has to travel with the report into the PDF, the workbook, the archive and a scheduled
    # send, and `runtime_filters` is per-call — `report_subscriptions` passes `{}` and always would.
    report_filter = ReportFilter.from_config(config_json.get("filters"))

    for widget in config_json["widgets"]:
        # A NOTE READS NOTHING, so there is nothing to resolve and nothing to stamp. It is absent
        # from `resolved_widgets` on purpose: the client draws it from the config, and a payload
        # entry would be an answer to a question nobody asked.
        if widget.get("type") == "note":
            continue

        # THE YEARS TABLE (#1668) IS THE INSIGHTS PAGE'S OWN TABLE, answered by the same service for
        # the lens the block asks and ending in the report's last year, so the block and the page
        # never disagree. It carries no dataset: `years` is the whole answer, and the block draws
        # it as the page does. The dashboard's cashflow over the whole ledger, as on the page, UNDER
        # THE REPORT FILTER (#1744): the head says "without" an account, and this block counted it,
        # where the category table beside it did not. The filter wins over the block's source (§23),
        # here as in every other block; refusing a filtered report would leave the block blank on
        # every report anyone filtered, where the filtered figure is known.
        if widget.get("type") == "years_table":
            lens = dict(widget["datasource"].get("filters", {})).get("lens", "year")
            view = await insights_years.build_years(
                db,
                lens if lens in ("year", "income", "month") else "year",
                to_date.year,
                report_filter=report_filter,
            )
            resolved_widgets.append(
                {
                    "widget_id": widget["id"],
                    "widget_type": "years_table",
                    "datasource_key": "insights_years",
                    "dataset": [],
                    "total_rows": len(view["all_rows"]),
                    "empty_reason": None if view["all_rows"] else "no_rows",
                    # A stored run is JSON: a `Money` the table holds goes out as its number.
                    "years": exact_figures.json_numbers(view),
                }
            )
            continue

        datasource = widget["datasource"]
        datasource_key = str(datasource["key"])
        dimensions = list(datasource.get("dimensions", []))
        metrics = list(datasource.get("metrics", []))
        merged_filters = _merged_widget_filters(
            runtime_filters=runtime_filters,
            datasource_filters=dict(datasource.get("filters", {})),
        )
        # HER §9 SWITCH, OFF: no block asks for a comparison window. It lives on the config for the
        # filter's reason above — a scheduled send passes no runtime filters — and it overrides the
        # block's own `compare_to`, because that field says WHICH window ("vergelijken met") while
        # the switch says WHETHER. Absent reads on: every report saved before the switch existed
        # printed its comparisons, and a saved report may not change shape because a control
        # appeared. A block that cannot compare is not touched, which is her second sentence.
        if config_json.get("compare") is False:
            merged_filters["compare_to"] = "none"
        # A LEVEL CARRIES ITS OWN WINDOW (her `ANTWOORD-blok-eigen-periode.md`). Every flow keeps
        # the report's; only a stock series plotted over time reads further back, and only when the
        # report window would leave it with a single point. See `_stock_window`.
        widget_from, widget_to = _stock_window(
            datasource_key=datasource_key,
            dimensions=dimensions,
            metrics=metrics,
            from_date=from_date,
            to_date=to_date,
        )
        # HER TERUGBLIK (section 30): "de periode geeft het eindpunt, de terugblik de lengte". A
        # block that carries a lookback reads that many periods back from the report's END, and
        # the report's start does not enter into it — a one-month report with a twelve-month trend
        # is the ordinary case, not a deviation. Read off the filters and not the type, so the
        # planner keeps reading the same four fields `widgetQuestion` compares on the client.
        lookback_window = _lookback_window(
            lookback=merged_filters.get("lookback"),
            dimensions=dimensions,
            to_date=to_date,
        )
        if lookback_window is not None:
            widget_from, widget_to = lookback_window
        # THE NAMES REACH AS FAR BACK AS THE BLOCK READS (#2172): its comparison, or every row.
        normalized_key = _normalize_datasource_key(datasource_key)
        names_from: date | None = widget_from
        if normalized_key in {"age_of_money", "insights_years"}:
            names_from = None
        elif normalized_key in {"profit_loss", "cashflow_statement"}:
            compare_to = str(merged_filters.get("compare_to") or "previous_period").strip().lower()
            prev_from = _comparison_window(widget_from, widget_to, compare_to)[0]
            names_from = min(widget_from, prev_from or widget_from)

        scope: ReportScope | None = None
        left_out: dict[str, bool] | None = None
        # HER THIRD STATE (26.3). Asked of the SOURCE rather than read off the rows, and asked
        # even when the block comes back empty: "the period reaches back past the data" is exactly
        # the sentence an empty net-worth chart owes its reader. Asked BEFORE the dataset since 13
        # September, because a statement's comparison window must not cross it either.
        data_from: date | None = None
        try:
            scoped = await scope_for_datasource(
                db,
                normalized_key,
                include_internal_transfers=not _as_bool(
                    merged_filters.get("exclude_internal"), default=True
                ),
                report_filter=report_filter,
                cache=scope_cache,
                period_from=names_from,
            )
            scope = None if scoped is None else scoped.scope
            # WHAT THE TWO NETS DROPPED IN THIS BLOCK'S WINDOW, for its stamp (her answer of
            # 24 September): named only when true here, never as a standing claim.
            if scoped is not None:
                left_out = await left_out_in_window(
                    db, scoped, date_from=widget_from, date_to=widget_to
                )
            try:
                data_from = await _earliest_datum(
                    db=db,
                    datasource_key=datasource_key,
                    scoped=scoped,
                    cache=earliest_cache,
                )
            except (KeyError, ReportPlannerUnsupportedDatasourceError):
                data_from = None
            dataset = await _dataset_for_widget(
                db=db,
                datasource_key=datasource_key,
                from_date=widget_from,
                to_date=widget_to,
                dimensions=dimensions,
                metrics=metrics,
                merged_filters=merged_filters,
                scoped=scoped,
                scope_cache=scope_cache,
                data_from=data_from,
            )
        except KeyError:
            # A datasource the template validator accepted and `DATASOURCE_SCOPES` does not know.
            # Reported as a warning on ONE widget, exactly like an unimplemented datasource, rather
            # than raised: the endpoint turns an exception here into a 422 for the whole request,
            # and one unassigned key must not blank every widget beside it.
            warnings.append(
                f"Datasource '{datasource_key}' has no scope assignment; "
                f"returning empty dataset for now. (widget_id={widget['id']})"
            )
            dataset = []
        except ReportPlannerUnsupportedDatasourceError as exc:
            warnings.append(f"{exc} (widget_id={widget['id']})")
            dataset = []
        except ReportPlannerValidationError as exc:
            # REPORTING AND BLANKING ARE TWO DIFFERENT DECISIONS, and #653 only settled the first.
            #
            # `_coerce_metric_names` and `_coerce_dimension_names` raise on a name the datasource
            # never knew, and #653 ruled that such a name is "a mistake worth reporting" — correct,
            # and the reason a WITHDRAWN name is merely dropped while an unknown one is not. What
            # that ruling did not decide is how much of the page a mistake takes with it. Anything
            # escaping this loop becomes a 422 for the WHOLE request, so one misspelled metric in
            # one block emptied every other block beside it, and the reader was left with no report
            # and no way to tell which block caused it — reachable not by typing (the panel offers
            # only supported names) but by opening a saved template whose datasource has since
            # changed shape.
            #
            # Owner's ruling, 2026-08-29 (#731): report per widget and leave the neighbours
            # standing, which does both. The reason travels as a warning naming the metric and the
            # widget — the same channel the two clauses above already use, and the one
            # `mapBackendWarnings` puts in front of the reader — and the block itself draws the
            # refusal #727 added instead of a figure.
            warnings.append(f"{exc} (widget_id={widget['id']})")
            dataset = []

        # BEFORE the slice, because afterwards it is gone. The document draws every row it is
        # given and names the difference; without this the reader has no way to know a limit was
        # applied at all, and a report about "the categories you overspent on" that quietly omits
        # forty of them is worse than one that admits it.
        total_rows = len(dataset)
        full_dataset = dataset
        # NOT FOR THE FLOW (#788 rule 49). `_dataset_money_flow` read `limit` already, as the count
        # PER SIDE (2..24), and rolled each side's tail into "Other income" / "Other spending": its
        # rows balance the hub, and cutting them again left the hub leaking.
        applied_limit, asked_limit = _applied_row_limit(datasource_key, merged_filters)
        if _normalize_datasource_key(datasource_key) != "money_flow":
            dataset = _apply_row_limit(dataset, {"limit": applied_limit})
        # A LIMIT THE BOUNDS CHANGED IS SAID (#1269 rule 47): "all" on a money flow asked for 5000
        # and got 24 a side, and the reader had no way to know. NAMED BY TITLE AND NOT BY
        # `(widget_id=…)`: a warning that names a block is a REFUSAL to the canvas, which draws it in
        # the chart's place — and this block did draw, it drew fewer rows than asked.
        if asked_limit is not None:
            block_name = str((widget.get("style") or {}).get("title") or widget["id"])
            warnings.append(
                f"“{block_name}”: {applied_limit} rows drawn where {asked_limit} were asked — the "
                "nearest this datasource draws."
            )

        # WAS THE FILTER WHY? — asked, not assumed, and only when it could matter.
        #
        # Her §23 promises a block emptied by the filter says so, and her §5 forbids saying "de
        # periode was leeg" about a block that was not. Those two together mean the difference has
        # to be MEASURED: with a filter on, an empty block is either an empty period or an
        # exclusion, and the dataset is the same empty list in both.
        #
        # So one extra resolve, under three conditions that keep it cheap: only when a filter is
        # active at all, only for a block that came back with nothing, and only for a datasource
        # that reads transactions (a scope of None means the filter cannot have touched it). On an
        # unfiltered report — every report today — this never runs.
        #
        # ANY FAILURE MEANS "NO". A probe that raises must not turn into a claim about why a page
        # is blank; the honest fallback is the sentence that says the least.
        filtered_out = False
        if report_filter.is_active and total_rows == 0 and scope is not None:
            try:
                unfiltered_scope = await scope_for_datasource(
                    db,
                    _normalize_datasource_key(datasource_key),
                    include_internal_transfers=not _as_bool(
                        merged_filters.get("exclude_internal"), default=True
                    ),
                    report_filter=NO_FILTER,
                    cache=scope_cache,
                )
                unfiltered = await _dataset_for_widget(
                    db=db,
                    datasource_key=datasource_key,
                    from_date=widget_from,
                    to_date=widget_to,
                    dimensions=dimensions,
                    metrics=metrics,
                    merged_filters=merged_filters,
                    scoped=unfiltered_scope,
                    scope_cache=scope_cache,
                )
                filtered_out = len(unfiltered) > 0
            except (KeyError, ReportPlannerUnsupportedDatasourceError, ReportPlannerValidationError):
                filtered_out = False

        # THE TWO FIGURES THAT NEED THE UNROUNDED SHADOW, taken before it is stripped. Her G2 is
        # the reason the shadow exists at all (`_money_cell`); this is the only place that reads it,
        # and `_forget_unrounded` on the next line is why no client, no stored run and no export
        # ever sees it.
        _spread_over_lines(full_dataset, metrics)
        widget_totals = exact_figures.json_numbers(_metric_totals(full_dataset, metrics))
        widget_unsummed = _metric_unsummed(full_dataset, metrics)
        widget_extremes = exact_figures.json_numbers(_metric_extremes(full_dataset, dimensions, metrics))
        _forget_unrounded(full_dataset, dataset)

        resolved_widgets.append(
            {
                "widget_id": widget["id"],
                "widget_type": widget["type"],
                "datasource_key": datasource_key,
                "dataset": dataset,
                "total_rows": total_rows,
                # WHY IT IS EMPTY, when it is — see `_empty_reason`. Null on a block that drew
                # something, so the client never has to ask twice.
                "empty_reason": _empty_reason(
                    total_rows=total_rows,
                    scope=scope,
                    filtered_out=filtered_out,
                    source_deleted=total_rows == 0
                    and await _names_a_deleted_category(db, merged_filters, known_categories),
                    no_account=no_account,
                ),
                # THE DATASET CARRIES THE QUESTION IT ANSWERS. The client joins config to data on
                # `widget_id` alone, so without this a dataset resolved for one set of metrics is
                # drawn under whatever the widget asks for now, and the renderer guesses which
                # columns were meant. The widget's OWN filters are stamped, not the merged ones:
                # this is the half a client can compare against what is on screen.
                "question": {
                    "datasource_key": datasource_key,
                    "dimensions": dimensions,
                    "metrics": metrics,
                    "filters": dict(datasource.get("filters", {})),
                    # THE LIMIT THAT APPLIED, not the one asked (#1269 rule 47): the panel lights
                    # the chip this names, so what it shows is what the block drew.
                    "applied_limit": applied_limit,
                    # ISO STRINGS, not `date` objects: this payload is persisted verbatim into
                    # `report_runs.output_json`, and a date does not survive `json.dumps`. The
                    # schema parses these back into dates on the way out.
                    #
                    # THESE TWO ARE THE WINDOW THAT WAS ASKED, which is the report's, and they stay
                    # that whatever the resolver read. `widgetAnswerState` compares them against the
                    # period on screen to decide a block is stale; a widened window here would mark
                    # every stock block permanently stale — a refusal to draw, on exactly the blocks
                    # the widening exists to fill.
                    "from_date": from_date.isoformat(),
                    "to_date": to_date.isoformat(),
                    # AND THESE TWO ARE THE WINDOW THAT WAS READ, when it is not the same one. Null
                    # on every block that followed the report, so the client never has to compare
                    # four dates to learn nothing happened.
                    "read_from_date": (
                        None if widget_from == from_date else widget_from.isoformat()
                    ),
                    "read_to_date": (None if widget_from == from_date else widget_to.isoformat()),
                    # WHAT THIS FIGURE COUNTED, not merely what it was asked. The six keys above
                    # are the reader's question; this is the app's answer to "over which rows",
                    # and #642 is what it cost to leave that unsaid. Null for a datasource that
                    # reads no transaction — which a reader must not read as "all accounts".
                    "scope": None if scope is None else scope.as_dict(),
                    # AND WHAT ITS TWO EXCLUSION NETS DROPPED IN THIS WINDOW — categories, single
                    # bookings, both or neither. Null where the scope excludes no category.
                    "left_out": left_out,
                    # WHERE THE DATA ITSELF BEGINS, when the window reaches back past it (her
                    # 26.3). Null on every report whose period the source can answer in full,
                    # which is the ordinary case — so the client never has to compare two dates to
                    # learn that nothing happened.
                    "data_from": (
                        data_from.isoformat()
                        if data_from is not None and data_from > widget_from
                        else None
                    ),
                    # WHAT THE CUT ROWS WERE WORTH. `total_rows` says how many the datasource held;
                    # this says what they summed to, per metric, measured on the WHOLE dataset in
                    # the same breath and before `_apply_row_limit` takes its slice. Without it a
                    # reader who is shown six of twenty-five counterparties cannot be told how much
                    # money the other nineteen were — the page can only add up what it was given.
                    "totals": widget_totals,
                    # AND HOW MANY ROWS A TOTAL REFUSED, per metric, on the same whole: the
                    # kerncijfer's reason line under the not-measured mark (her F13).
                    "unsummed": widget_unsummed,
                    # WHICH ROW WAS THE BIGGEST, measured on the same whole. The page's "Top
                    # {dimension}" line ranked the rows it was handed, which is the biggest of a
                    # slice under a label that says the biggest of everything.
                    "extremes": widget_extremes,
                },
            }
        )

    missing = await fx_health.currencies_valued_without_a_rate(db)
    return {
        "resolved_widgets": resolved_widgets,
        "warnings": warnings,
        # THE RATES THE REPORT STANDS ON, once for the whole document (#166, #2008): the held
        # currencies without a rate, whose figures are withheld, and those whose rate is out of
        # date, a withheld one not twice (#2117). The PDF's footer and the workbook's tab name both.
        "fx_estimate_currencies": sorted(missing),
        "fx_stale_currencies": sorted(await fx.stale_currencies(db) - missing),
    }
