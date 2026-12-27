"""
Dashboard endpoints — aggregated KPIs, charts and series.

All endpoints optionally accept:
    from_date=YYYY-MM-DD
    to_date=YYYY-MM-DD

Default period: current month up to today (the installation's timezone).

GET /api/v1/dashboard/summary    — KPI hero (net worth, cashflow, etc.)
GET /api/v1/dashboard/networth   — net worth development within period
GET /api/v1/dashboard/cashflow   — monthly cashflow within period
GET /api/v1/dashboard/categories — category breakdown within period
"""
from __future__ import annotations

import calendar
import json
import logging
import math
import re
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from fractions import Fraction
from typing import NamedTuple

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.deps import get_overlay_db as get_db
from app.api.v1.endpoints._dashboard_helpers import (
    _budget_pace_pct,
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _months_inclusive,
    _net_worth_as_of_in_base,
    _net_worth_at_traced,
    _own_ibans,
    _resolve_period_bounds,
    build_category_spend_trace,
    build_month_forecast,
)
from app.core.config import get_settings
from app.core.constants import CAT_SALARY, CAT_UNCATEGORIZED
from app.core.money import Money, decimal_from_json, divide, from_minor, to_minor
from app.core.timezone import now_local, now_utc, today_local
from app.models.auth import AuthUser
from app.models.category import Category
from app.models.dashboard_alert_acknowledgement import DashboardAlertAcknowledgement
from app.models.reader_preference import READER_PREFERENCE_MAX_BYTES, ReaderPreference
from app.models.recurring_tab_override import RecurringTabOverride
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.schemas.dashboard import (
    Alert,
    AlertAcknowledgeRequest,
    CardBalanceDue,
    CashflowPoint,
    CategoryBreakdown,
    CategoryBreakdownResponse,
    DailyActual,
    DailySpendDay,
    DailySpendResponse,
    DashboardSummary,
    FinancialHealthComponent,
    FinancialHealthResponse,
    FirstWholeMonth,
    InternalTransferReconciliation,
    LoanPaymentInDoubt,
    LoanPaymentMark,
    MonthForecast,
    NetWorthPoint,
    ReconciliationBreakdown,
    ReconciliationOrphan,
    RecurringDuplicate,
    RecurringDuplicateChoice,
    RecurringExpense,
    RecurringIncome,
    SafeToSpend,
    SalaryDetection,
    SalaryPeriodPoint,
    SubscriptionProfileRead,
    SubscriptionProfileUpsert,
    UpcomingRecurring,
)
from app.schemas.figure_trace import FigureTrace, codes_withheld_by
from app.schemas.money import Ratio
from app.services import (
    account_balances,
    budget_envelopes,
    budget_rollover,
    cashflow,
    exact_figures,
    financial_health,
    fx,
    fx_disclosure,
    fx_health,
    investments_trace,
    money_agg,
    net_worth_entries,
    net_worth_history,
    observed_months,
    reconciliation,
    recurring_expenses,
    recurring_income,
    safe_to_spend,
    salary_cycle,
)
from app.services import alerts as alerts_service
from app.services import buffer as buffer_service
from app.services import forecast as forecast_service
from app.services.forecast import _baseline_expenses_in_base
from app.services.net_worth_history import NetWorthDay
from app.services.sync_service import get_sync_status

logger = logging.getLogger(__name__)
router = APIRouter()


_DUPLICATE_CATEGORY_SUFFIX_RE = re.compile(r"\s*\(\d+\)\s*$")
_CAMEL_CASE_BOUNDARY_RE = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TRAILING_LEGAL_SUFFIXES = {
    "AB",
    "AG",
    "BV",
    "GMBH",
    "INC",
    "LLC",
    "LTD",
    "NV",
    "OY",
    "PLC",
    "SA",
}
_GENERIC_CANONICAL_MERCHANT_NAMES = {
    "gemeente",
    "city",
}


async def _resolve_effective_user_id(
    *,
    db: AsyncSession,
    request: Request,
    required: bool,
) -> int | None:
    state_user_id = getattr(request.state, "user_id", None)
    if isinstance(state_user_id, int):
        return state_user_id

    fallback_user_id = await db.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    if fallback_user_id is not None:
        return int(fallback_user_id)

    if required:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return None


def _category_merge_key(name: str) -> str:
    """Normalize category labels so duplicates like 'X' and 'X (2)' collapse."""
    stripped = _DUPLICATE_CATEGORY_SUFFIX_RE.sub("", (name or "").strip())
    return stripped.casefold()


def _merge_duplicate_named_categories(
    rows: list[CategoryBreakdown], base: str
) -> list[CategoryBreakdown]:
    """Same-named categories as one row; a merged figure is the exact sum of its rows' (#1849)."""
    if not rows:
        return []

    grouped: dict[str, list[CategoryBreakdown]] = {}
    for row in rows:
        key = _category_merge_key(row.category_name)
        grouped.setdefault(key, []).append(row)

    merged_rows: list[CategoryBreakdown] = []
    for bucket in grouped.values():
        canonical_name = _DUPLICATE_CATEGORY_SUFFIX_RE.sub("", bucket[0].category_name).strip() or bucket[0].category_name
        if len(bucket) == 1:
            item = bucket[0]
            if canonical_name == item.category_name:
                merged_rows.append(item)
            else:
                merged_rows.append(
                    CategoryBreakdown(
                        category_id=item.category_id,
                        category_name=canonical_name,
                        color=item.color,
                        icon=item.icon,
                        total=item.total,
                        percentage=item.percentage,
                        budget=item.budget,
                        budget_used_pct=item.budget_used_pct,
                        expected_pct=item.expected_pct,
                        parent_id=item.parent_id,
                        projected_total=item.projected_total,
                        effective_budget=item.effective_budget,
                    )
                )
            continue

        def merged(values: Iterable[Money | None]) -> Money | None:
            present = [value for value in values if value is not None]
            return exact_figures.add(present, base) if present else None

        merged_total = exact_figures.add((item.total for item in bucket), base)
        merged_budget = sum((item.budget for item in bucket[1:]), bucket[0].budget)
        merged_projected_total = merged([item.projected_total for item in bucket])
        merged_effective_budget = merged([item.effective_budget for item in bucket])

        parent_ids = {item.parent_id for item in bucket}
        merged_parent_id = bucket[0].parent_id if len(parent_ids) == 1 else None

        merged_rows.append(
            CategoryBreakdown(
                category_id=bucket[0].category_id,
                category_name=canonical_name,
                color=next((item.color for item in bucket if item.color), bucket[0].color),
                icon=next((item.icon for item in bucket if item.icon), bucket[0].icon),
                total=merged_total,
                percentage=0.0,
                budget=merged_budget,
                budget_used_pct=_percent(merged_total, merged_budget),
                expected_pct=(
                    max(item.expected_pct for item in bucket) if merged_budget.amount != 0 else 0.0
                ),
                parent_id=merged_parent_id,
                projected_total=merged_projected_total,
                effective_budget=merged_effective_budget,
            )
        )

    merged_grand_total = exact_figures.add((item.total for item in merged_rows), base)
    normalized_rows = [
        CategoryBreakdown(
            category_id=item.category_id,
            category_name=item.category_name,
            color=item.color,
            icon=item.icon,
            total=item.total,
            percentage=_percent(item.total, merged_grand_total),
            budget=item.budget,
            budget_used_pct=item.budget_used_pct,
            expected_pct=item.expected_pct,
            parent_id=item.parent_id,
            projected_total=item.projected_total,
            effective_budget=item.effective_budget,
        )
        for item in merged_rows
    ]
    normalized_rows.sort(key=lambda row: _spend_order(row.total), reverse=True)
    return normalized_rows


def _percent(part: Money | None, whole: Money | None) -> float:
    """``part`` as a percentage of ``whole``, from their exact amounts (a ratio, ADR-0045 decision
    7): 0 of a whole of zero, NaN where a figure is withheld, as the float division was."""
    if whole is None:
        return math.nan
    if whole.amount == 0:
        return 0.0
    if part is None:
        return math.nan
    pct = Fraction(part.amount) / Fraction(whole.amount) * 100
    return float(pct)


def _labels(group: recurring_expenses.RecurringExpenseGroup) -> tuple[str, ...]:
    """A detected group's labels, its parts' and those of the days' reading kept beside them (#2664)."""
    kept = group.as_one.parts if group.as_one is not None else ()
    return (group.label, *(part.label for part in (*group.parts, *kept)))


def _spend_order(figure: Money | None) -> tuple[bool, int]:
    """A sort key for a category's spend, largest first under ``reverse``: a withheld one last."""
    return (figure is not None, 0 if figure is None else to_minor(figure))


def _clean_merchant_label_fallback(
    raw_label: str, known_banks: dict[str, str] | None = None
) -> str:
    """Kept as a name at this call site; the cleaner itself now lives beside the other
    merchant-string helpers, because `transactions.py` had a second copy of it that gave a
    different answer on 216 of 1.976 real names."""
    from app.services.merchant_lookup import clean_merchant_label

    return clean_merchant_label(raw_label, known_banks)


def _merchant_letters(name: str) -> str:
    """The name reduced to its letters, so two spellings of one merchant can be compared.

    Trailing legal suffixes go too, and glued to the end rather than spaced off: the curated list
    holds `spotifyab` where the bank sends `SpotifyAB`, and only after dropping the `ab` do the
    two read as the same merchant.
    """
    letters = "".join(ch for ch in name.casefold() if ch.isalnum())
    for suffix in sorted((s.casefold() for s in _TRAILING_LEGAL_SUFFIXES), key=len, reverse=True):
        if len(letters) > len(suffix) + 2 and letters.endswith(suffix):
            return letters[: -len(suffix)]
    return letters


def _is_a_normalised_key(name: str) -> bool:
    """True for a name that is its own lookup key: no capital, no space, several words glued.

    That is a MATCHING string that was stored in a display column, not a merchant's spelling.
    A genuinely lower-case brand (burgerme, engbers, dean&david) answers true here as well, which
    is why the caller only prefers the alternative when the two are the SAME merchant and the
    other one is better presented.
    """
    return bool(name) and name == name.casefold() and " " not in name


def _prefer_merchant_display_name(*, canonical_name: str, fallback_name: str) -> str:
    canonical_clean = _clean_merchant_label_fallback(canonical_name)
    fallback_clean = _clean_merchant_label_fallback(fallback_name)

    if not canonical_clean:
        return fallback_clean
    if not fallback_clean:
        return canonical_clean

    # THE CANONICAL IS NOT ALWAYS THE BETTER SPELLING. The curated list carries rows whose
    # clean_name is a normalised lookup key — `spotifyab`, `leasegemak` — beside the properly spelled
    # merchant, and the key won because it was canonical: the safe-to-spend drawer listed
    # "spotifyab" and "leasegemak" where the bank's own label cleans up to "Spotify" and
    # "Lease Gemak". When both spellings are the same merchant, letter for letter, the one that
    # kept its capitals and its spaces is the one a reader recognises.
    #
    # The test is on the RAW label, not on the cleaned one. A cleaned fallback always looks
    # structured, because `.title()` gives it a capital — and that capital is manufactured, not
    # observed. `burgerme` really is spelled that way by the merchant and its bank label
    # `BURGERME` says nothing to the contrary, so preferring the fallback there would invent a
    # capital the brand does not use. `SpotifyAB` and `LeaseGemak` DO carry the evidence in the
    # raw string: a capital that follows a lower-case letter, or a space.
    raw_fallback_has_structure = bool(_CAMEL_CASE_BOUNDARY_RE.search(fallback_name)) or (
        " " in fallback_name.strip()
    )
    if (
        raw_fallback_has_structure
        and _merchant_letters(canonical_clean) == _merchant_letters(fallback_clean)
        and _is_a_normalised_key(canonical_clean)
        and not _is_a_normalised_key(fallback_clean)
    ):
        return fallback_clean

    canonical_tokens = canonical_clean.split()
    fallback_tokens = fallback_clean.split()
    if len(canonical_tokens) == 1 and len(fallback_tokens) >= 2:
        canonical_token = canonical_tokens[0].casefold()
        fallback_first = fallback_tokens[0].casefold()
        if (
            canonical_token == fallback_first
            and canonical_token in _GENERIC_CANONICAL_MERCHANT_NAMES
        ):
            return fallback_clean

    return canonical_clean


async def _resolve_merchant_display_maps(
    db: AsyncSession,
    raw_labels: set[str],
) -> tuple[dict[str, str], dict[str, str]]:
    """Resolve canonical merchant names and websites for display labels."""
    if not raw_labels:
        return {}, {}

    from app.models.merchant import Merchant as _Merchant
    from app.models.merchant import MerchantAlias as _MerchantAlias
    from app.services.merchant_lookup import linked_bank_names as _linked_bank_names
    from app.services.merchant_lookup import normalize_name as _normalize_name
    from app.services.merchant_lookup import phrase_windows as _phrase_windows

    # The reader's own banks, so a name that IS one of them keeps that bank's spelling.
    known_banks = await _linked_bank_names(db)
    clean_name_map: dict[str, str] = {
        label: _clean_merchant_label_fallback(label, known_banks) for label in raw_labels
    }
    website_map: dict[str, str] = {}

    name_to_phrases: dict[str, list[str]] = {}
    all_phrases: set[str] = set()
    for label in raw_labels:
        norm = _normalize_name(label)
        if not norm:
            continue
        phrases = _phrase_windows(norm)
        name_to_phrases[label] = phrases
        all_phrases.update(phrases)

    if not all_phrases:
        return clean_name_map, website_map

    alias_rows = (
        await db.execute(
            select(_MerchantAlias.search_string, _MerchantAlias.merchant_id)
            .where(
                _MerchantAlias.search_string.in_(all_phrases),
                _MerchantAlias.alias_type == "name",
            )
        )
    ).all()
    phrase_to_merchant_id: dict[str, int] = {
        row.search_string: row.merchant_id for row in alias_rows
    }

    label_to_merchant_id: dict[str, int] = {}
    for label, phrases in name_to_phrases.items():
        for phrase in phrases:
            if phrase in phrase_to_merchant_id:
                label_to_merchant_id[label] = phrase_to_merchant_id[phrase]
                break

    merchant_ids = set(label_to_merchant_id.values())
    if not merchant_ids:
        return clean_name_map, website_map

    merchant_rows = (
        await db.execute(
            select(
                _Merchant.id,
                _Merchant.clean_name,
                _Merchant.website,
            ).where(_Merchant.id.in_(merchant_ids))
        )
    ).all()

    merchant_to_clean_name: dict[int, str] = {}
    merchant_to_website: dict[int, str] = {}
    for row in merchant_rows:
        if row.clean_name:
            merchant_to_clean_name[row.id] = row.clean_name
        if row.website:
            merchant_to_website[row.id] = row.website

    for label, merchant_id in label_to_merchant_id.items():
        clean_name = merchant_to_clean_name.get(merchant_id)
        if clean_name:
            clean_name_map[label] = _prefer_merchant_display_name(
                # THE RAW LABEL, not the already-cleaned one. `_prefer_merchant_display_name`
                # cleans what it is given, so handing it the cleaned string cleaned it twice and,
                # worse, threw away the evidence the choice rests on: `SpotifyAB` shows its seam,
                # `Spotify` does not. The drawer kept printing "spotifyab" for exactly that reason
                # while the same function, called with the raw label, answered "Spotify".
                canonical_name=clean_name,
                fallback_name=label,
            )
        website = merchant_to_website.get(merchant_id)
        if website:
            website_map[label] = website

    return clean_name_map, website_map





class _NetWorthChange(NamedTuple):
    net_worth: Money | None
    trace: FigureTrace | None
    day: NetWorthDay
    delta: Money | None
    delta_pct: float | None
    since: date | None


async def _net_worth_change(
    db: AsyncSession, period_from: date, period_to: date
) -> _NetWorthChange:
    """Net worth at the end of the period and its change within it: the summary's, and the health
    score's without the rest of the summary (#2696)."""
    # Total net worth at the end of the selected period. The live headline also carries its
    # computation trace (how the figure was derived + any self-declared degraded conditions).
    net_worth, net_worth_trace, net_worth_day = await _net_worth_at_traced(db, period_to)

    # Delta = change in net worth *within* the selected period:
    # net worth at the end date minus the net worth just before the start date.
    # delta_pct expresses that change relative to the starting net worth.
    prev_period_to = period_from - timedelta(days=1)
    # THE OTHER HALF OF THE DELTA'S DATE, and it ships as `net_worth_delta_since`. A difference
    # between two differently-dated stands is itself dated: "+€ 1.240 this month" whose baseline
    # is older than the month is a change over an unstated span. The card shows this date only
    # when it differs from the period start — when the comparison really does cover the month,
    # "this month" is complete and a second date would only be one more thing to hold apart.
    prev_nw, _prev_as_of = await _net_worth_as_of_in_base(db, prev_period_to)
    # A DIFFERENCE IS ONLY AS ANSWERABLE AS ITS OPERANDS. `net_worth` is None when a held currency
    # has no rate; coercing it to zero would print a change that never happened. Both derived
    # figures follow it; the difference never rounds.
    delta = exact_figures.difference(net_worth, prev_nw)
    # OVER THE SIZE OF THE START, NOT ITS SIGN (#1623). Divided by a start below zero, a recovery
    # from -10,000 to -8,000 came out as -20%: the phone's pill pointed down in red and the health
    # score's month branch put it in its worst band. `abs()`, as the report's statement rows and
    # the health trend already divide; across zero the percentage stays, as it does there.
    delta_pct: float | None = None
    if delta is not None and prev_nw is not None and prev_nw.amount != 0:
        change_pct = Fraction(delta.amount) / abs(Fraction(prev_nw.amount)) * 100
        delta_pct = float(change_pct)
    return _NetWorthChange(net_worth, net_worth_trace, net_worth_day, delta, delta_pct, _prev_as_of)


async def _cashflow_in_period(
    db: AsyncSession,
    period_from: date,
    period_to: date,
    cashflow_filters: list[ColumnElement[bool]],
    conversion: exact_figures.Conversion,
) -> cashflow.CashflowInBase:
    """Income, expenses and cashflow booked in the period: the summary's, and the health score's
    month's income."""
    return await cashflow.compute_cashflow_in_base(
        db,
        base_conditions=[
            Transaction.booking_date >= period_from,
            Transaction.booking_date <= period_to,
            *cashflow_filters,
        ],
        base=conversion.base,
        quotes=conversion.quotes,
        coin_prices=conversion.coin_prices,
    )


@router.get(
    "/summary",
    response_model=DashboardSummary,
    summary="Dashboard KPIs",
    description=(
        "Returns net worth, cashflow delta, expenses and income for the selected period. "
        "Default: current month up to today (the installation's timezone). "
        "Internal transfers are excluded."
    ),
)
async def get_summary(
    from_date: date | None = None,
    to_date: date | None = None,
    compare: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> DashboardSummary:
    """Return dashboard KPIs (net worth, cashflow delta, expenses, income)."""
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)
    # EXACT, IN THE BASE (#1849): every figure below is `Money` at this one read of the conversion.
    conversion = await exact_figures.conversion(db)
    base = conversion.base

    change = await _net_worth_change(db, period_from, period_to)
    net_worth, net_worth_trace, net_worth_day = change.net_worth, change.trace, change.day
    delta, delta_pct, _prev_as_of = change.delta, change.delta_pct, change.since

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids)

    # THE BOOKINGS LEFT OUT ON THEIR OWN (#604) that this period's totals would otherwise hold: the
    # same sieve with only the flag turned round, so a row in an excluded category — which the
    # category net drops anyway — is not counted twice (her answer of 24 September).
    # INCOMING ONLY (#1338, her answer B7): the count stands in the eye on the Income figure, and an
    # eye that counts more than its figure contradicts it. Income is `amount > 0`, as in the KPI.
    counted = str(Transaction.excluded_from_reports.is_(False))
    left_out_bookings = int(
        await db.scalar(
            select(func.count(Transaction.id)).where(
                Transaction.booking_date >= period_from,
                Transaction.booking_date <= period_to,
                Transaction.excluded_from_reports.is_(True),
                Transaction.amount > 0,
                *[condition for condition in cashflow_filters if str(condition) != counted],
            )
        )
        or 0
    )

    # Income/expenses/cashflow, each currency's total converted once into the base (multi-currency
    # safe). These are totals, so splits are irrelevant (parts sum to the parent amount).
    # Each figure also carries its computation trace (per-currency steps that reconcile to it plus
    # any self-declared degraded conditions); the authoritative totals are still money_agg's.
    cashflow_kpis = await _cashflow_in_period(
        db, period_from, period_to, cashflow_filters, conversion
    )
    income_trace: FigureTrace | None = cashflow_kpis.income_trace
    expense_trace: FigureTrace | None = cashflow_kpis.expense_trace
    cashflow_trace: FigureTrace | None = cashflow_kpis.cashflow_trace

    # Investments total (current value of active holdings, in the base) — the same figure the
    # dashboard widget renders, now server-authoritative and carrying its own reconciling trace.
    investments_total, _inv_trace = await investments_trace.compute_investments_total_in_base(
        db, conversion
    )
    investments_total_trace: FigureTrace | None = _inv_trace

    # Year-over-year comparison: same date range shifted 1 year back
    yoy_income: Money | None = None
    yoy_expenses: Money | None = None
    yoy_cashflow: Money | None = None
    yoy_net_worth_delta: Money | None = None

    if compare == "yoy":
        # Shift the same date range back by exactly 1 year (calendar-aware)
        import calendar as _cal
        def _shift_year_back(d: date) -> date:
            y = d.year - 1
            last_day = _cal.monthrange(y, d.month)[1]
            return d.replace(year=y, day=min(d.day, last_day))

        yoy_from = _shift_year_back(period_from)
        yoy_to = _shift_year_back(period_to)
        # Whole months read against the same whole months a year earlier, as the report's
        # previous_year does: February 2025 (to the 28th) against all of February 2024, 29th included.
        if period_from.day == 1 and period_to.day == _cal.monthrange(period_to.year, period_to.month)[1]:
            yoy_to = yoy_to.replace(day=_cal.monthrange(yoy_to.year, yoy_to.month)[1])
        # Each currency's total converted once, the net a subtraction that never rounds.
        yoy_income = await money_agg.sum_amount_in_base(
            db,
            [
                Transaction.booking_date >= yoy_from,
                Transaction.booking_date <= yoy_to,
                Transaction.amount > 0,
                *cashflow_filters,
            ],
            *conversion,
        )
        yoy_expenses = await money_agg.sum_amount_in_base(
            db,
            [
                Transaction.booking_date >= yoy_from,
                Transaction.booking_date <= yoy_to,
                Transaction.amount < 0,
                *cashflow_filters,
            ],
            *conversion,
            absolute=True,
        )
        yoy_cashflow = exact_figures.difference(yoy_income, yoy_expenses)
        yoy_prev_to = yoy_from - timedelta(days=1)
        nw_yoy_start, start_as_of = await _net_worth_as_of_in_base(db, yoy_prev_to)
        nw_yoy_end, end_as_of = await _net_worth_as_of_in_base(db, yoy_to)
        # A year-over-year delta always reads two PAST dates. In a gap between two readings an
        # end is the reading before it, dated with that reading's day (#1559), and a comparison
        # whose ends are not the days it names is not this comparison: the field is already
        # nullable and the KPI renders nothing for null, so drop the figure instead of inventing it.
        # One end that could not be converted is no comparison either: `difference` withholds it.
        if start_as_of == yoy_prev_to and end_as_of == yoy_to:
            yoy_net_worth_delta = exact_figures.difference(nw_yoy_end, nw_yoy_start)

    # D3, disclosure only: a stale rate marks the aggregates that fold currencies, a rate converting
    # nothing being missing instead (#2150), and a stale coin price net worth alone (#1984).
    missing = await fx_health.currencies_valued_without_a_rate(db)
    fx_disclosure.mark_stale_fx(
        [net_worth_trace, income_trace, expense_trace, cashflow_trace, investments_total_trace],
        await fx.stale_currencies(db) - missing,
    )
    fx_disclosure.mark_stale_fx([net_worth_trace], await fx.stale_currencies(db, coins=True))
    # DID A FIGURE ARRIVE, OR DID IT MOVE? The day a house is typed in is the day net worth gains
    # its value. The arithmetic is right and the reading is not: a delta of +1230% says the reader
    # got twelve times richer when what happened is that the app was told about something they
    # already owned. The card drops its percentage on that, keeps the amount, and says so.
    #
    # ALL FIVE LEGS, not the one table this could see. It asked for the earliest
    # `ManualAssetValuation.as_of`, so it answered for assets and liabilities and stayed silent
    # for an account, an investment or a wallet — and linking a bank late is by far the most
    # common of the four. Same defect, three more entry routes, one card.
    #
    # `net_worth_entries` puts the marker on the first point of the line that counts the leg
    # (`net_worth_history.entry_day`, #1559): its first known day when that comes before the
    # stored snapshots, otherwise the first snapshot that holds it. A house entered today with a
    # valuation from 2020 entered in 2020, because every reading since then holds it.
    entry_in_period = await net_worth_entries.any_entry_in_window(
        db, from_date=period_from, to_date=period_to
    )

    # What is sitting on the accounts, in the base -- the empty Spaardoelen card names it ("a goal
    # gives your savings a destination"), and a destination is only worth naming when there is
    # something to send. NOT summed here: `_net_worth_at_traced` already walked those rows and
    # recorded the total as its `sum_accounts` step, so reading the step (once, onto the grid)
    # reuses the audited conversion instead of adding a second one that could drift from it. Absent
    # rather than zero when the trace is missing, because zero is a measurement and this a gap.
    accounts_balance_total = next(
        (
            exact_figures.read(step.result, base)
            for step in (net_worth_trace.steps if net_worth_trace else [])
            if step.op == "sum_accounts"
        ),
        None,
    )

    # And the same figure split (#262). NOT a second sum: `account_balances_in_base` is the walk
    # the `sum_accounts` step above is itself built from, so the halves reconcile to it by
    # construction rather than by coincidence. `savings` and `non_savings` are COMPLEMENTS -- an
    # untyped account lands in the second, never in neither -- and a value that could not be
    # measured (no rate, or a card whose sign the wire never established) is withheld, None,
    # exactly like the total beside it.
    _balances = await account_balances.account_balances_in_base(db, *conversion)

    return DashboardSummary(
        base_currency=base,
        net_worth=net_worth,
        net_worth_delta_month=delta,
        net_worth_delta_pct=delta_pct,
        total_income_month=cashflow_kpis.income,
        total_expenses_month=cashflow_kpis.expenses,
        cashflow_month=cashflow_kpis.cashflow,
        investments_total=investments_total,
        accounts_balance_total=accounts_balance_total,
        accounts_balance_savings=_balances.savings,
        accounts_balance_non_savings=_balances.non_savings,
        entry_in_period=entry_in_period,
        exclude_internal=True,
        left_out_bookings=left_out_bookings,
        yoy_income=yoy_income,
        yoy_expenses=yoy_expenses,
        yoy_cashflow=yoy_cashflow,
        yoy_net_worth_delta=yoy_net_worth_delta,
        net_worth_as_of=net_worth_day.as_of,
        net_worth_computed=net_worth_day.computed,
        net_worth_unknown_legs=list(net_worth_day.unknown_legs),
        net_worth_late_entry=net_worth_day.late_entry,
        net_worth_less_hidden=net_worth_day.less_hidden,
        net_worth_delta_since=_prev_as_of,
        net_worth_trace=net_worth_trace,
        income_trace=income_trace,
        expense_trace=expense_trace,
        cashflow_trace=cashflow_trace,
        investments_total_trace=investments_total_trace,
        # GLOBAL: whether a held currency has a rate does not depend on the period asked.
        fx_estimate_currencies=sorted(missing),
    )


@router.get(
    "/financial-health",
    response_model=FinancialHealthResponse,
    summary="Financial health score",
    description="0–100 financial-health score with a composite derivation trace (server-side).",
)
async def get_financial_health(
    from_date: date | None = None,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> FinancialHealthResponse:
    """Financial-health score, moved server-side (auditable numbers). Verbatim mirror of the former
    client hook: it reuses the summary's helpers and the categories / recurring / savings-goal /
    net-worth-history endpoint functions, so the number cannot drift from what those surfaces show,
    and emits a composite derivation trace of the four component scores + the net-worth branch taken."""
    from app.api.v1.endpoints.dashboard_trends import get_savings_goals

    # THE SUMMARY'S FIGURES, NOT TWO WHOLE SUMMARIES (#2696): the period's net-worth change and one
    # month's income come from the helpers the summary is built from, at one read of the conversion.
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)
    conversion = await exact_figures.conversion(db)
    change = await _net_worth_change(db, period_from, period_to)
    # The breakdown, and the usage of every envelope it has no row for (#1578).
    categories, unlisted_usages = await _category_breakdown(
        from_date=from_date, to_date=to_date, db=db
    )
    recurring = await get_recurring_expenses(db=db)
    goals = await get_savings_goals(db=db)
    # Net-worth history over the last ~4 calendar months (same window as the client trend).
    today = today_local()
    month_index = today.year * 12 + (today.month - 1) - 4
    nw_from = date(month_index // 12, month_index % 12 + 1, min(today.day, 28))
    nw_history = await get_networth(from_date=nw_from, to_date=today, db=db)

    # ONE LIST, COUNTED AND SUMMED. The count has to come from the same filtered sequence as the
    # sum, or "no fixed costs found" and "fixed costs total zero" could disagree — and telling
    # those two apart is the whole reason the count is passed (financial_health, component 4).
    scored_recurring = [r for r in recurring if r.is_active and r.confidence >= 0.5]

    # WHAT THE LEDGER HAS SEEN WHOLE (#763, financial_health.v2) — the forecast's first floor, "a
    # month with one row is not an observed month", applied to the two parts that read time. A month
    # counts only when the earliest booking on the cashflow accounts lies at or before its first day:
    # `observed_months`' rule on the cashflow filters (#1781), not spelled here again.
    cashflow_filters = _external_cashflow_filter(
        await _eb_account_ids(db),
        await _own_ibans(db),
        await _cashflow_excluded_category_ids(db),
    )
    first_whole = await observed_months.first_whole_month(db, cashflow_filters)
    # The income side of the fixed-cost ratio: the last calendar month that has ENDED by the end
    # of the period (or by yesterday, for a period still running), read whole.
    reference = min(period_to, today - timedelta(days=1))
    if reference == reference.replace(day=calendar.monthrange(reference.year, reference.month)[1]):
        income_month_start = reference.replace(day=1)
    else:
        income_month_start = (reference.replace(day=1) - timedelta(days=1)).replace(day=1)
    income_month_end = income_month_start.replace(
        day=calendar.monthrange(income_month_start.year, income_month_start.month)[1]
    )
    observed_month_income = (
        (
            await _cashflow_in_period(
                db, income_month_start, income_month_end, cashflow_filters, conversion
            )
        ).income
        if first_whole is not None and first_whole <= income_month_start
        else None
    )
    # The trend: the oldest snapshot must lie at or before the first day of the month before the
    # newest one's, so that a whole month is inside the line it is scored from.
    nw_sorted = sorted(nw_history, key=lambda p: p.date)
    trend_spans_a_month = False
    if len(nw_sorted) >= 2:
        newest = nw_sorted[-1].date
        month_before = (newest.replace(day=1) - timedelta(days=1)).replace(day=1)
        trend_spans_a_month = nw_sorted[0].date <= month_before
    # THE BOARD'S ENVELOPES ONLY (#1716). The breakdown gives a row a ceiling from its category's
    # budget whatever the category is, so an archived envelope and one put aside counted in the
    # budget part while the board leaves both out: an archived 100 that spent 150 scored as over.
    # What the board can show is `board_categories` and the holders beside them.
    board = await budget_rollover.board_categories(db)
    on_board = {c.id for c in [*board, *await budget_rollover.holding_candidates(db, board)]}
    # THE MONEY INPUTS AS MONEY IN THE BASE (#1849): the figures this endpoint has always reused,
    # so the score cannot drift from the surfaces, and a withheld one is None.
    result = financial_health.compute_financial_health(
        goals=[(g.on_track, g.progress) for g in goals],
        # EVERY ENVELOPE WITH A CEILING (#1578), not only the ones with a row: one that spent
        # nothing is within its budget, and it counts.
        budget_usages=(
            [
                math.nan if c.budget_used_pct_rollup is None else c.budget_used_pct_rollup
                for c in categories.items
                if c.budget.amount > 0 and c.category_id in on_board
            ]
            + unlisted_usages
        ),
        monthly_recurring=exact_figures.add(
            (r.monthly_equivalent for r in scored_recurring), conversion.base
        ),
        recurring_count=len(scored_recurring),
        # DOES THE "CHANGE THIS PERIOD" ACTUALLY COVER A SPAN? `net_worth_delta_since` is the date
        # of the stand the delta subtracts. With a single snapshot it is the SAME stand as
        # `net_worth_as_of`, and the delta is today minus today — a real, finite, meaningless 0.0.
        # Strictly earlier, so the two dates being equal is the case that fails.
        # AND IT HAS TO SPAN THE PERIOD (#763). A ledger that began inside the period has its first
        # snapshot as the baseline, so on day two the "change this period" was one day's change,
        # scored as the period's. The baseline must be a stand from before the period began.
        net_worth_delta_spans_time=(
            change.since is not None
            and change.day.as_of is not None
            and change.since < change.day.as_of
            and change.since < period_from
        ),
        net_worth_delta_pct=change.delta_pct,
        net_worth=change.net_worth,
        observed_month_income=observed_month_income,
        nw_balances=[p.balance for p in nw_sorted],
        trend_spans_a_month=trend_spans_a_month,
    )
    return FinancialHealthResponse(
        total=result.total,
        grade=result.grade,
        components=[
            FinancialHealthComponent(
                key=c.key,
                score=c.score,
                max=25.0,
                available=c.available,
                # The measurement and its threshold, so the drawer can say what would move it.
                measured=c.measured,
                measured_kind=c.measured_kind,
                full_at=c.full_at,
                better_is=c.better_is,
            )
            for c in result.components
        ],
        financial_health_trace=financial_health.build_health_traced(result, now_local()),
    )




@router.get(
    "/networth",
    response_model=list[NetWorthPoint],
    summary="Net worth trend",
    description=(
        "Returns the daily net-worth points for the selected period, today's as the live figure. "
        "A period without a point returns an empty list, as the history chart does."
    ),
)
async def get_networth(
    from_date: date | None = None,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[NetWorthPoint]:
    """Return the daily net-worth trend for the selected period."""
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)

    base = await fx.get_base_currency(db)

    # Today's net worth is computed LIVE — a stored snapshot for today can be stale within
    # the day (e.g. after deleting an investment), so the most recent point must reflect the
    # current value, not a snapshot taken earlier today.
    today = today_local()
    # The stored snapshots with what was entered later, and before the first one the points
    # calculated from bookings and dated valuations (#1559): the history chart's series, each
    # point the history's exact figure in the base (#1849), None where it is withheld.
    snapshots = await net_worth_history.net_worth_series(
        db, from_date=period_from, to_date=period_to, today=today
    )
    # `_live_as_of` is always today here (the branch only runs for a live read), so there is
    # nothing to show — but it destructures rather than dropping, so the site stays greppable.
    live_today, _live_as_of = (
        await _net_worth_as_of_in_base(db, today) if period_to >= today else (None, None)
    )
    # TODAY WITHHELD IS NO POINT (#1719): not a snapshot stored earlier today, and not a null point
    # on today's date either — the headline shows a dash, and the chart breaks there.
    withheld_today = period_to >= today and live_today is None

    if snapshots:
        points = [
            NetWorthPoint(
                base_currency=base,
                date=s.day,
                balance=live_today if (live_today is not None and s.day == today) else s.figure,
                computed=s.computed,
            )
            for s in snapshots
            if not (withheld_today and s.day == today)
        ]
        # Period includes today but no snapshot exists for it yet → append the live point.
        if live_today is not None and snapshots[-1].day < today:
            points.append(NetWorthPoint(base_currency=base, date=today, balance=live_today))
        return points

    # NO POINT AT ALL IS NO SERIES (#1578), the history chart's rule and Insights': a period with
    # no stored or calculated day answered one live point here, where those two draw none.
    return []




@router.get(
    "/daily-spend",
    response_model=DailySpendResponse,
    summary="Per-day spending for the heatmap",
    description=(
        "Per-day expense totals (absolute) over the period, server-aggregated for the "
        "spending-pulse heatmap — so the client renders from a few KB instead of fetching the "
        "full transaction list to sum it. Counts what the Expenses KPI counts (linked accounts, no "
        "transfers, nothing left out) and on the date it counts it: grouped by booking_date, the "
        "date the period is chosen on, so every day returned lies inside the period and a month's "
        "days sum to that month's Expenses. A day holding an amount no exchange rate converts has "
        "a null total."
    ),
)
async def get_daily_spend(
    from_date: date | None = None,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> DailySpendResponse:
    """Per-day expense totals for the spending-pulse heatmap."""
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)
    # THE KPI'S OWN DATE (#1708). The day was `coalesce(transaction_date, booking_date)` while the
    # period was chosen on `booking_date`, so a purchase made on the 30th and booked on the 1st
    # came back as a day outside the period it was fetched for — drawn in no month, and the month
    # summed to less than Expenses. One date for both, the one the KPI uses.
    spend_day = Transaction.booking_date
    # THE KPI'S OWN SCOPE (#1336, the owner's ruling: the same accounts as the KPI, everywhere).
    # This carried part of it and counted a hand-kept account and a transfer to an own IBAN as
    # spending: 140 on a day the KPI said 100. `_external_cashflow_filter` is the whole definition —
    # linked accounts only, no own-IBAN transfer, no internal transfer or duplicate, nothing left
    # out one by one (#604) or by category (#458).
    conditions = [
        Transaction.amount < 0,
        Transaction.booking_date >= period_from,
        Transaction.booking_date <= period_to,
        *_external_cashflow_filter(
            await _eb_account_ids(db), await _own_ibans(db), await _cashflow_excluded_category_ids(db)
        ),
    ]
    # Per-day expense total in the installation's base, EXACT (#1849). The days are lines of the
    # period's Expenses (V8): the period's currency totals converted once and spread over the days,
    # so they add up to the KPI to the cent with a foreign currency too (#2826, APP-2). The
    # transaction count is currency-independent, so it stays a plain query.
    conversion = await exact_figures.conversion(db)
    total_by_day = await money_agg.grouped_in_base(
        db, spend_day, func.abs(Transaction.amount), conditions, *conversion, spread=True
    )
    count_rows = (
        await db.execute(
            select(spend_day.label("day"), func.count(Transaction.id).label("cnt"))
            .where(*conditions)
            .group_by(spend_day)
        )
    ).all()
    count_by_day = {str(row.day): int(row.cnt or 0) for row in count_rows}
    days = [
        DailySpendDay(
            day=date.fromisoformat(day_key[:10]),
            # A currency without a rate withholds the day's sum, sent as null (#1708).
            total=total,
            count=count_by_day.get(day_key, 0),
        )
        for day_key, total in sorted(total_by_day.items())
    ]
    return DailySpendResponse(base_currency=conversion.base, days=days)


@router.get(
    "/cashflow",
    response_model=list[CashflowPoint],
    summary="Monthly cashflow",
    description="Returns monthly income/expenses for the selected period. External transactions on payment accounts only; internal transfers excluded.",
)
async def get_cashflow(
    from_date: date | None = None,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[CashflowPoint]:
    """Return monthly income and expenses for the selected period."""
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids)

    # Monthly income/expenses in the installation's base, EXACT (#1849), grouped by "YYYY-MM" so the
    # series shape is byte-identical to before. The months are lines of the period's Income and
    # Expenses (V8): each period total converted once and spread over the months, so they add up to
    # the KPIs to the cent with a foreign currency too (#2826, APP-2).
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    month_label = func.strftime("%Y-%m", Transaction.booking_date)
    period_conditions = [
        Transaction.booking_date >= period_from,
        Transaction.booking_date <= period_to,
        *cashflow_filters,
    ]
    income_by_month = await money_agg.grouped_in_base(
        db,
        month_label,
        Transaction.amount,
        [*period_conditions, Transaction.amount > 0],
        *conversion,
        spread=True,
    )
    expenses_by_month = await money_agg.grouped_in_base(
        db,
        month_label,
        func.abs(Transaction.amount),
        [*period_conditions, Transaction.amount < 0],
        *conversion,
        spread=True,
    )
    zero = from_minor(0, base)
    by_month: dict[str, dict[str, Money | None]] = {
        month: {
            "income": income_by_month.get(month, zero),
            "expenses": expenses_by_month.get(month, zero),
        }
        for month in income_by_month.keys() | expenses_by_month.keys()
    }

    # Per figure, not per month: only what the currency actually touches goes blank. A month whose
    # income is unanswerable can still have a real expense total, and `net` follows both — a
    # difference is only as answerable as its operands, and it never rounds.
    return [
        CashflowPoint(
            base_currency=base,
            month=month,
            income=values["income"],
            expenses=values["expenses"],
            net=exact_figures.difference(values["income"], values["expenses"]),
        )
        for month, values in sorted(by_month.items())
    ]




@router.get(
    "/categories",
    response_model=CategoryBreakdownResponse,
    summary="Category spending breakdown",
    description="Returns spending per category for the selected period with percentage, budget and budget usage.",
)
async def get_categories(
    from_date: date | None = None,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> CategoryBreakdownResponse:
    """Return the spending breakdown per category for the selected period.

    ``items`` are the categorized slices; ``total_spend`` is the period's full expenses (the same
    figure as ``DashboardSummary.total_expenses_month``), split into ``grand_total`` (categorized)
    and ``uncategorized_total`` (the remainder), so the donut and waterfall — categorized slices
    plus an explicit uncategorized slice/bar — reconcile exactly to the KPI Expenses (R1).
    """
    breakdown, _ = await _category_breakdown(from_date=from_date, to_date=to_date, db=db)
    return breakdown


async def _category_breakdown(
    *,
    from_date: date | None,
    to_date: date | None,
    db: AsyncSession,
) -> tuple[CategoryBreakdownResponse, list[Ratio]]:
    """`get_categories`, and beside it the budget usage of every envelope it has no row for (#1578).

    The health score counted the breakdown's budgeted rows, and a category gets a row only once it
    spent on a linked account in the period: an envelope that stayed at zero, or spent only on a
    hand-kept account, was not in its budget part at all. Empty for a period longer than two years,
    where the board is not read.
    """
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)
    months_in_period = _months_inclusive(period_from, period_to)
    pace_pct = _budget_pace_pct(period_from, period_to)

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    # PER PART (#1707): the categories left out of the totals go to the split-aware sums below and
    # not onto the parent row, so a counted part under a left-out parent counts.
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans)

    # Expenses per category — in the base, exactly, and split-aware (a split expense is attributed
    # to its parts' categories, not the whole amount to the parent). Uncategorized (None)
    # is dropped, matching the previous category_id-not-null filter.
    conversion = await exact_figures.conversion(db)
    currency = conversion.base
    zero = from_minor(0, currency)
    cat_totals = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= period_from,
            Transaction.booking_date <= period_to,
            Transaction.amount < 0,
            *cashflow_filters,
        ],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_cat_ids,
        # THE LINES ADD UP TO THEIR TOTAL (V8, the owner's decision of 1 October 2026): the
        # period's spend, each currency's total converted once, is spread over the categories by
        # the largest-remainder method, where each category converted on its own could leave the
        # bars a cent off the total they stand under.
        spread=True,
    )
    # The uncategorized (None) bucket and the period's full expenses back the explicit
    # uncategorized remainder, so the donut/waterfall reconcile to the expenses they are split from.
    # THOSE EXPENSES ARE THE CATEGORIES' OWN SUM, PER PART (#1707). They were the Expenses KPI,
    # which judges a split by the category it is filed under: a part left out under a counted parent
    # stayed in it, and the remainder then drew that part as "Uncategorized". Wherever no split
    # crosses a left-out category the two are the same figure.
    uncategorized_bucket = cat_totals.get(None, zero)
    spent_per_part = exact_figures.add(cat_totals.values(), currency)
    baseline_by_category = {
        str(cid): total for cid, total in cat_totals.items() if cid is not None
    }

    # THE BUDGET PERCENTAGE IS THE BOARD'S (#1335, the owner's ruling: one definition). Welzijn and
    # Reports read `budget_used_pct_rollup` from here, and it was computed its own way — gross spend
    # on linked accounts only, over `monthly_budget` × months — so three screens gave three figures
    # for one month. It is now what the envelope board says: spent over the period's months, against
    # the first month's carry-in plus every month's assignment. A category the board cannot figure
    # (no envelope, a capacity at or below zero) keeps the old reading, and so does a period longer
    # than two years; one whose capacity the board withheld has no percentage either (#1954).
    #
    # ONE WALK FOR THE WHOLE PERIOD (#1532): every month, and the carry-in, is read from it. The
    # walk's floats are each read once onto the base's grid and added exactly (#1849).
    board_spent: dict[str, Money | None] = {}
    board_budget: dict[str, Money | None] = {}
    first_month_key = budget_envelopes.month_key_for_date(period_from)
    month_keys = [
        budget_envelopes.shift_month_key(first_month_key, offset)
        for offset in range(max(1, months_in_period))
    ]
    board_months = month_keys if months_in_period <= 24 else []
    # A MONTH THE BOARD CANNOT NAME IS THE CALLER'S TO CORRECT (#1801): a month key's year lies
    # between 1900 and 2100, and the board's ValueError for one outside it was a 500. A period
    # longer than two years reads the board's first month and, below, its envelopes through the
    # last one, so both ends are checked.
    try:
        for month_key in board_months or [first_month_key, month_keys[-1]]:
            budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"from_date and to_date must lie in months the budget board can read: {exc}",
        ) from exc
    boards = await budget_rollover.boards_with_standing_budgets(
        db, month_keys=board_months or [first_month_key], conversion=conversion
    )
    for index, month_key in enumerate(board_months):
        for category_id, month in boards[month_key].items():
            board_spent[category_id] = exact_figures.add(
                [board_spent.get(category_id, zero), exact_figures.read(month.spent_amount, currency)],
                currency,
            )
            board_budget[category_id] = exact_figures.add(
                [
                    board_budget.get(category_id, zero),
                    exact_figures.read(month.budgeted_amount, currency),
                    exact_figures.read(month.opening_balance, currency) if index == 0 else zero,
                ],
                currency,
            )

    # AN ENVELOPE WITHOUT A ROW STILL HAS A CEILING (#1578). A category gets a row once it spent on
    # a linked account in the period; the board's envelopes that did not are read here, at a row's
    # spent over capacity, a withheld one a NaN, unmeasured (#2107). The health score reads them.
    def _usage_without_a_row(listed: set[str]) -> list[Ratio]:
        return [
            _percent(board_spent[category_id], capacity)
            for category_id, capacity in board_budget.items()
            if category_id not in listed and (capacity is None or capacity.amount > 0)
        ]

    def _finalize(rows: list[CategoryBreakdown]) -> CategoryBreakdownResponse:
        # ``grand_total`` is always the categorized total; ``uncategorized_total`` the remainder, so
        # ``grand_total + uncategorized_total == total_spend`` and the donut/waterfall reconcile to
        # the KPI Expenses: the dropped bucket is re-derived as an explicit remainder. The client
        # draws that remainder, the uncategorized row inside it, as its one Uncategorized slice and
        # leaves the row out (#2011), so the two never double-count.
        # Every sum below adds the rows' figures exactly (#1849).
        grand_total = exact_figures.add(
            (r.total for r in rows if r.category_id != CAT_UNCATEGORIZED), currency
        )
        # Subtree spend (own + child-category spend) under each category THAT CARRIES A BUDGET
        # drives budget_used_pct_rollup — the per-row budget_used_pct understates a parent whose
        # budget is meant to cover its children. (The breakdown's own `budget_total` and
        # `budgeted_spent_total` left the wire with #1255: the dashboard's Budgets card reads the
        # envelope board, and nothing else read them.)
        #
        # "CARRIES A BUDGET" RATHER THAN "IS TOP-LEVEL", and the difference is a whole arrangement.
        # This read `r.parent_id is None and r.budget > 0` until the designer's Budgets screen
        # needed a GROUP — a parent that carries no money, holding envelopes that carry theirs.
        # Under that shape the budgeted row is a CHILD, so the old condition computed its rollup as
        # its own spend over its own budget. The subtree sum is still right for both: the invariant
        # is one budget per branch, and a child cannot have children (one level deep), so
        # `children_total` for a budgeted child is zero and for a budgeted parent is what it always
        # was.
        children_total: dict[str, Money | None] = {}
        for r in rows:
            if r.parent_id is not None:
                children_total[r.parent_id] = exact_figures.add(
                    [children_total.get(r.parent_id, zero), r.total], currency
                )
        for r in rows:
            if r.budget.amount > 0:
                r.budget_used_pct_rollup = _percent(
                    exact_figures.add([r.total, children_total.get(r.category_id, zero)], currency),
                    r.budget,
                )
            else:
                r.budget_used_pct_rollup = r.budget_used_pct
            capacity = board_budget.get(r.category_id, zero)
            if r.budget.amount > 0 and (capacity is None or capacity.amount > 0):
                r.board_spent = board_spent[r.category_id]
                r.board_budget = capacity
                r.budget_used_pct_rollup = _percent(r.board_spent, capacity)
        # The uncategorized bucket is not in ``rows``; re-derive it as an explicit remainder against
        # the period's spend per part (#1707), so the donut/waterfall tie out to it. The floor
        # swallows a negative remainder; a remainder nobody could compute stays withheld, never
        # a zero that would read as "every transaction is categorised".
        raw_uncat = exact_figures.difference(spent_per_part, grand_total)
        uncategorized_total = raw_uncat if raw_uncat is None or raw_uncat.amount > 0 else zero
        total_spend = exact_figures.add([grand_total, uncategorized_total], currency)
        # The remainder should be the real uncategorized bucket; a divergence (e.g. legacy
        # split rows) makes the figure self-declare it rather than hide it. A withheld
        # remainder declares nothing here — the withholding is itself the disclosure.
        residual = (
            uncategorized_total is not None
            and uncategorized_bucket is not None
            and uncategorized_total != uncategorized_bucket
        )
        trace = build_category_spend_trace(
            base=currency,
            grand_total=grand_total,
            uncategorized_total=uncategorized_total,
            total_spend=total_spend,
            category_count=len(rows),
            uncategorized_residual=residual,
            computed_at=now_local(),
        )
        return CategoryBreakdownResponse(
            base_currency=currency,
            items=rows,
            grand_total=grand_total,
            uncategorized_total=uncategorized_total,
            total_spend=total_spend,
            total_spend_trace=trace,
        )

    cat_ids = sorted(baseline_by_category)
    if not cat_ids:
        return _finalize([]), _usage_without_a_row(set())

    # Load categories for metadata
    cats_result = await db.execute(
        select(Category).where(Category.id.in_(cat_ids))
    )
    cats = {c.id: c for c in cats_result.scalars().all()}

    # Ensure parents are present in the payload when only subcategories have spend.
    parent_ids = {
        cat.parent_id
        for cat in cats.values()
        if cat.parent_id is not None
    }
    if parent_ids:
        parent_result = await db.execute(
            select(Category).where(Category.id.in_(parent_ids))
        )
        for parent in parent_result.scalars().all():
            cats[parent.id] = parent
        for parent_id in parent_ids:
            baseline_by_category.setdefault(parent_id, zero)
        cat_ids = sorted(set(cat_ids) | parent_ids)

    grand_total = exact_figures.add(
        (baseline_by_category.get(category_id, zero) for category_id in cat_ids), currency
    )

    # ROLLOVER IS NOT ADDED TWICE. Summing `effective_budget` (opening + budgeted) over months
    # would count May's leftover again inside June's opening. What a period was ASSIGNED is the sum
    # of `budgeted_amount`; what was AVAILABLE in it is that sum plus the opening balance of the
    # first month, which is the only carry-in from outside the period. For one month both reduce to
    # exactly the old figures.
    #
    # A month with no envelope for a category still falls back to `monthly_budget`, for that month
    # alone — a period that is half budgeted in envelopes and half not says so per month rather
    # than picking one of the two readings for the whole span.
    #
    # THE CARRY-IN IS THE DERIVED OPENING, THE ONE THE BOARD SHOWS (#1020, owner's decision of
    # 12 September 2026). The stored `opening_balance` column left the board in B2; this card read
    # it anyway and printed an effective budget the board did not, so the carry-in is the first
    # month's derived opening, read from the period's one walk above, ALSO WHERE NO ROW IS STORED
    # (#2186, the owner's (a) of 9 October 2026), so a close's carry writing that row moves no
    # budget; a standing budget moves a month's assignment, never its opening (#1532). The envelope
    # rows of every month of the period come in one statement, month by month.
    #
    # EXACT (#1849): assignments are their minor-unit twins; a fallback month is the plan times the
    # months, never rounded. A withheld carry-in withholds the effective budget (the assigned shows).
    envelope_budget_map: dict[str, tuple[Money | None, Money | None]] = {}
    assigned_per_category: dict[str, list[Money | None]] = defaultdict(list)
    months_covered: dict[str, set[str]] = defaultdict(set)
    # A RECORDED PAST MONTH WITHOUT ITS ROW ASSIGNS NOTHING (#2260), as on the board: the plan
    # stands only in the months `months_the_plan_stands_in` names.
    plan_months = await budget_envelopes.months_the_plan_stands_in(db, month_keys)
    derived_first = boards[first_month_key]
    carried_in_per_category: dict[str, Money | None] = {
        category_id: exact_figures.read(month.opening_balance, currency)
        for category_id, month in derived_first.items()
    }
    for row in await budget_envelopes.read_month_envelopes(
        db, first_month_key, through=month_keys[-1]
    ):
        envelope = row.envelope
        assigned_per_category[row.category.id].append(
            exact_figures.stored(envelope.budgeted_amount_minor, envelope.budgeted_amount, currency)
        )
        months_covered[row.category.id].add(envelope.month_key)
        if envelope.month_key == first_month_key and row.category.id not in derived_first:
            carried_in_per_category[row.category.id] = exact_figures.stored(
                envelope.opening_balance_minor, envelope.opening_balance, currency
            )
    for category_id_key, assigned in assigned_per_category.items():
        uncovered = len(plan_months - months_covered[category_id_key])
        fallback_category = cats.get(category_id_key)
        if uncovered and fallback_category is not None:
            monthly = exact_figures.stored(
                fallback_category.monthly_budget_minor, fallback_category.monthly_budget, currency
            )
            assigned = [*assigned, None if monthly is None else (monthly * uncovered).round()]
        budget_figure = exact_figures.add(assigned, currency)
        carried_in = carried_in_per_category.get(category_id_key, zero)
        envelope_budget_map[category_id_key] = (
            budget_figure,
            exact_figures.add([budget_figure, carried_in], currency),
        )

    result = []
    for category_id in sorted(
        cat_ids,
        key=lambda cid: _spend_order(baseline_by_category.get(cid, zero)),
        reverse=True,
    ):
        cat = cats.get(category_id)
        amount_figure = baseline_by_category.get(category_id, zero)
        parent_of_row = cats.get(cat.parent_id) if cat and cat.parent_id else None
        # `monthly_budget` is NOT NULL with a 0.0 default and never passes through FX -- it is the
        # ceiling the reader typed, so there is no withheld figure here to preserve; its twin is
        # read (#1849).
        parent_budget = (
            None
            if parent_of_row is None
            else exact_figures.stored(
                parent_of_row.monthly_budget_minor, parent_of_row.monthly_budget, currency
            )
        )
        if parent_budget is not None and parent_budget.amount > 0:
            # A CHILD UNDER A BUDGETED PARENT CARRIES NO BUDGET OF ITS OWN, because the parent's
            # ceiling is what this endpoint already rolls the child's spending into: giving the
            # child one as well reads the same euro in both. The parent wins, which is the same
            # tie-break `budget_envelopes._without_budgeted_descendants` makes for the envelope
            # board -- one level per branch, and the parent is the level the budget dialog writes.
            #
            # A GROUP -- a parent carrying no money, holding envelopes that carry theirs -- keeps
            # its children's budgets: only a budgeted parent takes the branch's ceiling.
            base_budget: Money | None = zero
            effective_budget: Money | None = zero
        elif category_id in envelope_budget_map:
            base_budget, effective_budget = envelope_budget_map[category_id]
        else:
            monthly = (
                exact_figures.stored(cat.monthly_budget_minor, cat.monthly_budget, currency)
                if cat
                else zero
            )
            base_budget = None if monthly is None else (monthly * len(plan_months)).round()
            effective_budget = exact_figures.add(
                [base_budget, carried_in_per_category.get(category_id, zero)], currency
            )
        # A budget the columns cannot state (NOT NULL, so only a stored infinity) is no ceiling.
        budget = (
            effective_budget
            if effective_budget is not None and effective_budget.amount > 0
            else base_budget if base_budget is not None else zero
        )

        # Spending velocity: projected end-of-period total (U8)
        projected_total: Money | None = None
        if budget.amount > 0 and 0.0 < pace_pct < 100.0 and amount_figure is not None:
            # One division, rounded once by the money core (#1849).
            projected_total = divide(amount_figure * 100, decimal_from_json(pace_pct))

        result.append(
            CategoryBreakdown(
                category_id=category_id,
                category_name=(
                    cat.name
                    if cat
                    else ("Uncategorized" if category_id == CAT_UNCATEGORIZED else category_id)
                ),
                color=cat.color if cat else None,
                icon=cat.icon if cat else None,
                total=amount_figure,
                percentage=_percent(amount_figure, grand_total),
                budget=budget,
                budget_used_pct=_percent(amount_figure, budget),
                expected_pct=pace_pct if budget.amount != 0 else 0.0,
                parent_id=cat.parent_id if cat else None,
                projected_total=projected_total,
                effective_budget=(
                    effective_budget
                    if effective_budget is not None
                    and base_budget is not None
                    and effective_budget != base_budget
                    else None
                ),
            )
        )
    # `cat_ids` before the merge: a category folded into a same-named row is counted with it.
    return (
        _finalize(_merge_duplicate_named_categories(result, currency)),
        _usage_without_a_row(set(cat_ids)),
    )




@router.get(
    "/salary-periods",
    response_model=list[SalaryPeriodPoint],
    summary="Recent financial months (salary cycle)",
    description="Returns financial periods based on the salary anchor day, newest first. Empty when `SALARY_CYCLE_ENABLED=false`.",
)
async def get_salary_periods(
    count: int = Query(default=24, ge=1, le=120),
    db: AsyncSession = Depends(get_db),
) -> list[SalaryPeriodPoint]:
    """Recent financial months (salary cycle), newest first.

    Empty when the salary cycle is disabled; the period selector then falls
    back to calendar months.
    """
    settings = get_settings()
    if not settings.SALARY_CYCLE_ENABLED:
        return []

    day, window = await salary_cycle.resolve_anchor(
        db,
        salary_day=settings.SALARY_DAY,
        salary_detect_window=settings.SALARY_DETECT_WINDOW_DAYS,
        salary_day_auto=settings.SALARY_DAY_AUTO,
    )
    periods = await salary_cycle.recent_periods(
        db,
        salary_day=day,
        window=window,
        count=count,
    )
    return [
        SalaryPeriodPoint(
            key=p.key,
            anchor=p.anchor,
            from_date=p.from_date,
            to_date=p.to_date,
        )
        for p in periods
    ]


@router.get(
    "/salary-detection",
    response_model=SalaryDetection,
    summary="Auto-detected salary anchor",
    description=(
        "Returns the salary day auto-detected from the salary transaction history "
        "(plus a tolerance window) and the value currently in effect. Lets the "
        "settings UI show the detected day instead of asking the user to enter it."
    ),
)
async def get_salary_detection(
    db: AsyncSession = Depends(get_db),
) -> SalaryDetection:
    """The auto-detected salary anchor and the value currently in effect."""
    settings = get_settings()
    profile = await salary_cycle.detect_salary_profile(db)
    eff_day, eff_window = await salary_cycle.resolve_anchor(
        db,
        salary_day=settings.SALARY_DAY,
        salary_detect_window=settings.SALARY_DETECT_WINDOW_DAYS,
        salary_day_auto=settings.SALARY_DAY_AUTO,
    )
    return SalaryDetection(
        auto=settings.SALARY_DAY_AUTO,
        detected=profile.detected,
        detected_day=profile.day,
        months_observed=profile.months_observed,
        effective_day=eff_day,
        effective_window=eff_window,
    )




@router.get(
    "/recurring-income",
    response_model=list[RecurringIncome],
    summary="Recurring income (salary, benefits, rent received)",
    description=(
        "Detects recurring credits from existing transactions — the income-side sibling of "
        "`/recurring`. Read-only derived; internal transfers excluded; sorted by monthly "
        "equivalent (largest first). The forecast reads the paydays of a pay that comes more than "
        "once a month from it: those still to come this month (#1863), and a salary's next one "
        "(#1865)."
    ),
)
async def get_recurring_income(db: AsyncSession = Depends(get_db)) -> list[RecurringIncome]:
    """Detected recurring credits, largest monthly equivalent first."""
    from app.services.recurring_income import detect_recurring_income

    groups = await detect_recurring_income(db, reference=today_local())
    base = await fx.get_base_currency(db)
    # The group's exact figures in the base (#1849), withheld together.
    return [
        RecurringIncome(
            base_currency=base,
            key_kind=g.key_kind,
            key_value=g.key_value,
            label=g.label,
            counterparty_iban=g.counterparty_iban,
            category_id=g.category_id,
            category_name=g.category_name,
            cadence=g.cadence,
            average_amount=None if g.figures is None else g.figures.average,
            last_amount=None if g.figures is None else g.figures.last,
            monthly_equivalent=None if g.figures is None else g.figures.monthly_equivalent,
            annual_amount=None if g.figures is None else g.figures.annual,
            occurrences=g.occurrences,
            first_date=g.first_date,
            last_date=g.last_date,
            next_expected_date=g.next_expected_date,
            is_active=g.is_active,
            confidence=g.confidence,
            unconvertible_currency=g.unconvertible_currency,
        )
        for g in groups
    ]




@router.get(
    "/recurring",
    response_model=list[RecurringExpense],
    summary="Recurring expenses (fixed costs)",
    description="Detects subscriptions and fixed costs from existing transactions. Read-only derived; sorted by monthly equivalent (most expensive first).",
)
async def get_recurring_expenses(
    db: AsyncSession = Depends(get_db),
) -> list[RecurringExpense]:
    """Detected recurring expenses (subscriptions/fixed costs).

    Read-only, derived from existing transactions; sorted by monthly equivalent
    (most expensive first).
    """
    today = today_local()
    groups = await recurring_expenses.detect_recurring_expenses(db, reference=today)
    # A bill the reader stopped has no next charge (#2825, TIME-3), as nothing sets it aside.
    stopped = await recurring_expenses.stopped_by_reader(db, groups)
    unique_labels = {g.label for g in groups if g.label}
    clean_name_map, website_map = await _resolve_merchant_display_maps(
        db,
        unique_labels,
    )

    # Load tab overrides
    override_rows = (await db.execute(select(RecurringTabOverride))).scalars().all()
    overrides: dict[tuple[str, str], str] = {
        (r.key_kind, r.key_value): r.tab for r in override_rows
    }

    profile_rows = (await db.execute(select(SubscriptionProfile))).scalars().all()
    profiles: dict[tuple[str, str], SubscriptionProfile] = {
        (row.key_kind, row.key_value): row for row in profile_rows
    }
    base = await fx.get_base_currency(db)

    items: list[RecurringExpense] = []
    for g in groups:
        profile = profiles.get((g.key_kind, g.key_value))
        notice_warning_days: int | None = None
        if (
            profile
            and profile.status == "active"
            and profile.contract_end_date
            and profile.notice_period_days is not None
        ):
            # To the CANCEL-BY day (TIME-2), within the notice alert's window, as the alert and the
            # desktop card count: counted to the contract end, the phone said nothing while
            # cancelling still worked and "Cancel within N days" once the day had passed.
            cancel_by = profile.contract_end_date - timedelta(days=profile.notice_period_days)
            days_left = (cancel_by - today).days
            if 0 <= days_left <= alerts_service.NOTICE_WINDOW_DAYS:
                notice_warning_days = days_left

        # The group's exact figures in the base (#1849), withheld together.
        figures = g.figures
        items.append(
            RecurringExpense(
                base_currency=base,
                key_kind=g.key_kind,
                key_value=g.key_value,
                label=clean_name_map.get(g.label, g.label),
                counterparty_iban=g.counterparty_iban,
                category_id=g.category_id,
                category_name=g.category_name,
                cadence=g.cadence,
                average_amount=None if figures is None else figures.average,
                last_amount=None if figures is None else figures.last,
                monthly_equivalent=None if figures is None else figures.monthly_equivalent,
                annual_cost=None if figures is None else figures.annual_cost,
                occurrences=g.occurrences,
                first_date=g.first_date,
                last_date=g.last_date,
                next_expected_date=None if (g.key_kind, g.key_value) in stopped else g.next_expected_date,
                is_active=g.is_active,
                amount_trend=g.amount_trend,
                monthly_equivalent_year_ago=(
                    None if figures is None else figures.monthly_equivalent_year_ago
                ),
                confidence=g.confidence,
                website_url=website_map.get(g.label),
                tab_override=overrides.get((g.key_kind, g.key_value)),
                is_subscription=g.is_subscription,
                is_fixed_cost=g.is_fixed_cost,
                subscription_start_date=profile.start_date if profile else None,
                contract_end_date=profile.contract_end_date if profile else None,
                notice_period_days=profile.notice_period_days if profile else None,
                subscription_billing_cycle=profile.billing_cycle if profile else None,
                subscription_billing_cycle_by_reader=bool(profile and profile.billing_cycle_by_reader),
                subscription_status=profile.status if profile else None,
                stopped_by_reader=(g.key_kind, g.key_value) in stopped,
                notice_warning_days=notice_warning_days,
            )
        )
    return items


_VALID_TABS = {"subscriptions", "fixed"}


class _PinRequest(BaseModel):
    """Request to pin a recurring expense to a dashboard tab (subscriptions or fixed costs)."""

    tab: str = Field(
        description="Target tab to pin the recurring expense to; one of 'subscriptions' or 'fixed'."
    )
    label: str | None = Field(
        default=None,
        description="Optional human-readable label shown for the pinned recurring expense.",
    )
    counterparty_iban: str | None = Field(
        default=None,
        description="Optional IBAN of the counterparty used to identify the recurring expense.",
    )
    counterparty_name: str | None = Field(
        default=None,
        description="Optional counterparty name used to identify the recurring expense when no IBAN is available.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "tab": "subscriptions",
                "label": "Spotify Premium",
                "counterparty_iban": "NL91ABNA0417164300",
                "counterparty_name": "Spotify AB",
            }
        }
    )


@router.post(
    "/recurring/pin",
    status_code=204,
    summary="Pin a counterparty as subscription or fixed cost (force_detect)",
)
async def pin_recurring_counterparty(
    body: _PinRequest,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Force a counterparty into the recurring list regardless of detection.

    Supply either ``counterparty_iban`` or ``counterparty_name``. The entry is
    stored with ``force_detect=True`` so the detection engine always includes it.
    """
    from app.services.category_memory import normalize_iban, normalize_name

    if body.tab not in _VALID_TABS:
        raise HTTPException(status_code=400, detail=f"tab must be one of {_VALID_TABS}")
    iban = normalize_iban(body.counterparty_iban)
    if iban:
        key_kind, key_value = "iban", iban
    elif body.counterparty_name:
        normalized = normalize_name(body.counterparty_name)
        if not normalized:
            raise HTTPException(status_code=400, detail="counterparty_name could not be normalized")
        key_kind, key_value = "name", normalized
    else:
        raise HTTPException(status_code=400, detail="Supply counterparty_iban or counterparty_name")

    existing = await db.get(RecurringTabOverride, (key_kind, key_value))
    if existing:
        existing.tab = body.tab
        existing.force_detect = True
        if body.label:
            existing.label = body.label
    else:
        db.add(RecurringTabOverride(
            key_kind=key_kind,
            key_value=key_value,
            tab=body.tab,
            force_detect=True,
            label=body.label,
        ))
    await db.commit()

    # Refresh detection flags so the pinned transactions reflect the new type immediately. The
    # detector's kept answer predates the pin, which it reads (`force_detect`): it goes first, or
    # the refresh and every reader after it are answered without the pin (#2826, APP-1).
    from app.services.recurring_expenses import _refresh_flags, invalidate_recurring_cache

    invalidate_recurring_cache()
    await _refresh_flags(db)
    await db.commit()


@router.put(
    "/recurring/overrides/{key_kind}/{key_value}",
    status_code=204,
    summary="Set tab override for a recurring item",
)
async def set_recurring_tab_override(
    key_kind: str,
    key_value: str,
    tab: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Pin a recurring item to a specific tab (subscription or fixed cost)."""
    if tab not in _VALID_TABS:
        raise HTTPException(status_code=400, detail=f"tab must be one of {_VALID_TABS}")
    existing = await db.get(RecurringTabOverride, (key_kind, key_value))
    if existing:
        existing.tab = tab
    else:
        db.add(RecurringTabOverride(key_kind=key_kind, key_value=key_value, tab=tab))
    await db.commit()


@router.delete(
    "/recurring/overrides/{key_kind}/{key_value}",
    status_code=204,
    summary="Remove tab override for a recurring item",
)
async def delete_recurring_tab_override(
    key_kind: str,
    key_value: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove the tab override for a recurring item."""
    existing = await db.get(RecurringTabOverride, (key_kind, key_value))
    if existing:
        await db.delete(existing)
        await db.commit()
        # Refresh flags so is_subscription / is_fixed_cost reflect the removal: a pin taken away is
        # no longer read by the detector, whose kept answer goes first (#2826, APP-1).
        from app.services.recurring_expenses import _refresh_flags, invalidate_recurring_cache

        invalidate_recurring_cache()
        await _refresh_flags(db)
        await db.commit()


@router.put(
    "/recurring/loan-payments/{transaction_id}",
    response_model=LoanPaymentMark,
    summary="Say what a loan payment was",
)
async def mark_loan_payment(
    transaction_id: str,
    body: LoanPaymentMark,
    db: AsyncSession = Depends(get_db),
) -> LoanPaymentMark:
    """The reader's answer about a loan payment the data cannot tell from an extra repayment (#2953,
    #2962): the instalment, an extra, or null to let Balance read it again. Marks on payments that are
    gone are dropped as one is written."""
    txn = await db.get(Transaction, transaction_id)
    if txn is None or txn.amount is None or txn.amount >= 0:
        raise HTTPException(status_code=404, detail="No such payment.")
    marks = await recurring_expenses.loan_payment_marks(db)
    marks.pop(transaction_id, None)
    if marks:
        marks = {
            tx_id: marks[tx_id]
            for tx_id in (await db.scalars(select(Transaction.id).where(Transaction.id.in_(list(marks))))).all()
        }
    if body.mark is not None:
        marks[transaction_id] = body.mark
    value = json.dumps(marks, sort_keys=True)
    if len(value.encode("utf-8")) > READER_PREFERENCE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Too many marked payments.")
    existing = await db.get(ReaderPreference, recurring_expenses.LOAN_PAYMENT_MARKS_KEY)
    if existing is None:
        db.add(ReaderPreference(key=recurring_expenses.LOAN_PAYMENT_MARKS_KEY, value=value))
    else:
        existing.value = value
    await db.commit()
    recurring_expenses.invalidate_recurring_cache()
    return body


@router.put(
    "/recurring/duplicates",
    response_model=RecurringDuplicateChoice,
    summary="Say whether bills told apart under one payee are one bill",
)
async def choose_recurring_duplicate(
    body: RecurringDuplicateChoice,
    db: AsyncSession = Depends(get_db),
) -> RecurringDuplicateChoice:
    """The reader's answer about bills told apart under one payee that may be one plan read twice
    (#2991): the same bill, set aside once; different bills, each set aside; or null to ask again. The
    answer holds for the bills it names (``streams``) and the day it was given; a bill that comes or goes,
    or starts after that day, asks again."""
    choices = await recurring_expenses.duplicate_choices(db)
    choices.pop((body.key_kind, body.key_value), None)
    if body.choice is not None:
        # Stamped with the day: a bill whose first payment comes after it is one the reader was not asked about.
        choices[(body.key_kind, body.key_value)] = (body.streams, body.choice, today_local())
    value = json.dumps(sorted(
        [kind, key, streams, choice, given.isoformat()] for (kind, key), (streams, choice, given) in choices.items()
    ))
    if len(value.encode("utf-8")) > READER_PREFERENCE_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Too many answers about bills.")
    existing = await db.get(ReaderPreference, recurring_expenses.DUPLICATE_CHOICES_KEY)
    if existing is None:
        db.add(ReaderPreference(key=recurring_expenses.DUPLICATE_CHOICES_KEY, value=value))
    else:
        existing.value = value
    await db.commit()
    recurring_expenses.invalidate_recurring_cache()
    return body


def _serialize_subscription_profile(profile: SubscriptionProfile) -> SubscriptionProfileRead:
    return SubscriptionProfileRead(
        key_kind=profile.key_kind,
        key_value=profile.key_value,
        start_date=profile.start_date,
        contract_end_date=profile.contract_end_date,
        notice_period_days=profile.notice_period_days,
        billing_cycle=profile.billing_cycle,
        billing_cycle_by_reader=profile.billing_cycle_by_reader,
        status=profile.status,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )


@router.get(
    "/subscriptions/profiles",
    response_model=list[SubscriptionProfileRead],
    summary="List subscription profile metadata",
)
async def list_subscription_profiles(
    db: AsyncSession = Depends(get_db),
) -> list[SubscriptionProfileRead]:
    """List all subscription contract profiles."""
    rows = (await db.execute(select(SubscriptionProfile))).scalars().all()
    return [_serialize_subscription_profile(row) for row in rows]


@router.get(
    "/subscriptions/profiles/{key_kind}/{key_value}",
    response_model=SubscriptionProfileRead,
    summary="Get subscription profile metadata",
)
async def get_subscription_profile(
    key_kind: str,
    key_value: str,
    db: AsyncSession = Depends(get_db),
) -> SubscriptionProfileRead:
    """Get the contract profile for a single subscription key."""
    row = await db.get(SubscriptionProfile, (key_kind, key_value))
    if row is None:
        raise HTTPException(status_code=404, detail="Subscription profile not found")
    return _serialize_subscription_profile(row)


@router.put(
    "/subscriptions/profiles/{key_kind}/{key_value}",
    response_model=SubscriptionProfileRead,
    summary="Create or update subscription profile metadata",
)
async def upsert_subscription_profile(
    key_kind: str,
    key_value: str,
    body: SubscriptionProfileUpsert,
    db: AsyncSession = Depends(get_db),
) -> SubscriptionProfileRead:
    """Create or update the contract profile for a subscription key."""
    if key_kind not in {"iban", "name"}:
        raise HTTPException(status_code=400, detail="key_kind must be 'iban' or 'name'")
    if body.notice_period_days is not None and body.notice_period_days < 0:
        raise HTTPException(status_code=422, detail="notice_period_days must be >= 0")

    row = await db.get(SubscriptionProfile, (key_kind, key_value))
    sent = body.model_fields_set
    start_date = body.start_date if row is None or "start_date" in sent else row.start_date
    cycle = body.billing_cycle if row is None or "billing_cycle" in sent else row.billing_cycle
    if start_date is not None and body.contract_end_date is not None and start_date > body.contract_end_date:
        raise HTTPException(status_code=422, detail="start_date must be <= contract_end_date")
    if row is None:
        row = SubscriptionProfile(
            key_kind=key_kind,
            key_value=key_value,
            start_date=start_date,
            contract_end_date=body.contract_end_date,
            notice_period_days=body.notice_period_days,
            billing_cycle=cycle,
            billing_cycle_by_reader=(
                cycle is not None if body.billing_cycle_by_reader is None else body.billing_cycle_by_reader
            ),
            status=body.status,
        )
        db.add(row)
    else:
        status_before, stamp = row.status, row.updated_at
        row.start_date = start_date
        row.contract_end_date = body.contract_end_date
        row.notice_period_days = body.notice_period_days
        row.billing_cycle_by_reader = (
            row.billing_cycle_by_reader or row.billing_cycle != cycle
            if body.billing_cycle_by_reader is None
            else body.billing_cycle_by_reader
        )
        row.billing_cycle = cycle
        row.status = body.status
        # The day a bill was stopped stays the day it was stopped (#2825, TIME-3).
        recurring_expenses.keep_the_stop_stamp(row, status_before=status_before, stamp=stamp)

    await db.commit()
    await db.refresh(row)
    return _serialize_subscription_profile(row)


@router.delete(
    "/subscriptions/profiles/{key_kind}/{key_value}",
    status_code=204,
    summary="Delete subscription profile metadata",
)
async def delete_subscription_profile(
    key_kind: str,
    key_value: str,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the contract profile for a subscription key."""
    row = await db.get(SubscriptionProfile, (key_kind, key_value))
    if row is not None:
        await db.delete(row)
        await db.commit()




@router.get(
    "/alerts",
    response_model=list[Alert],
    summary="Dashboard alerts",
    description="Returns active notifications: budget overrun (≥90%), low balance (above threshold), sync errors. Critical first.",
)
async def get_alerts(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[Alert]:
    """Active dashboard alerts (budget, low balance, sync errors).

    Read-only, derived; critical alerts first.
    """
    settings = get_settings()
    alerts = await alerts_service.detect_alerts(
        db,
        low_balance_threshold=settings.LOW_BALANCE_THRESHOLD,
        sync_status=get_sync_status(),
        reference=today_local(),
    )
    alerts_service.attach_alert_fingerprints(alerts)

    if not alerts:
        return alerts

    user_id = await _resolve_effective_user_id(db=db, request=request, required=False)
    if user_id is None:
        return alerts

    acknowledgements = (
        await db.execute(
            select(DashboardAlertAcknowledgement).where(
                DashboardAlertAcknowledgement.user_id == user_id,
                DashboardAlertAcknowledgement.alert_id.in_([a.id for a in alerts]),
            )
        )
    ).scalars().all()
    acknowledged_map = {
        row.alert_id: row.alert_fingerprint
        for row in acknowledgements
    }
    return alerts_service.filter_acknowledged_alerts(alerts, acknowledged_map)


@router.post(
    "/alerts/{alert_id}/ack",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Acknowledge dashboard alert",
    description="Stores alert acknowledgement for the current user until alert content changes.",
)
async def acknowledge_alert(
    alert_id: str,
    payload: AlertAcknowledgeRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Acknowledge a dashboard alert for the current user."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)

    row = await db.get(DashboardAlertAcknowledgement, (user_id, alert_id))
    if row is None:
        db.add(
            DashboardAlertAcknowledgement(
                user_id=user_id,
                alert_id=alert_id,
                alert_fingerprint=payload.fingerprint,
                acknowledged_at=now_utc(),
            )
        )
    else:
        row.alert_fingerprint = payload.fingerprint
        row.acknowledged_at = now_utc()

    await db.commit()




@router.get(
    "/forecast",
    response_model=MonthForecast,
    summary="Monthly forecast",
    description=(
        "Projects the end-of-month balance based on already-booked cashflow "
        "and a robust historical baseline (default 6 months). "
        "`based_on_months=0` when there is insufficient historical data."
    ),
)
async def get_forecast(
    db: AsyncSession = Depends(get_db),
) -> MonthForecast:
    """Forward view of the end of the current month.

    Combines the already-booked cashflow of this month with a robust historical
    baseline; read-only.
    """
    today = today_local()
    month_start = today.replace(day=1)
    settings = get_settings()

    # The projection itself is shared with the copilot's `forecast_month` (#1398), so the two
    # cannot answer different month ends; this route adds only what the card draws beside it.
    figures = await build_month_forecast(db, today)
    result = figures.exact
    cashflow_filters = figures.cashflow_filters
    conversion = figures.conversion
    base = conversion.base
    zero = from_minor(0, base)

    # Per-day income/expenses, each currency's total converted once into the base (multi-currency
    # safe), grouped by booking_date so the shape is unchanged.
    daily_conditions = [
        Transaction.booking_date >= month_start,
        Transaction.booking_date <= today,
        *cashflow_filters,
    ]
    daily_income = await money_agg.grouped_in_base(
        db, Transaction.booking_date, Transaction.amount,
        [*daily_conditions, Transaction.amount > 0], *conversion,
    )
    daily_expenses = await money_agg.grouped_in_base(
        db, Transaction.booking_date, func.abs(Transaction.amount),
        [*daily_conditions, Transaction.amount < 0], *conversion,
    )
    daily_actuals = [
        DailyActual(
            date=date.fromisoformat(day_key),
            income=daily_income.get(day_key, zero),
            expenses=daily_expenses.get(day_key, zero),
            net=exact_figures.difference(
                daily_income.get(day_key, zero), daily_expenses.get(day_key, zero)
            ),
        )
        for day_key in sorted(daily_income.keys() | daily_expenses.keys())
    ]

    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    recurring_groups = await recurring_expenses.detect_recurring_expenses(db, reference=today)
    profile_rows = (await db.execute(select(SubscriptionProfile))).scalars().all()
    profiles: dict[tuple[str, str], SubscriptionProfile] = {
        (row.key_kind, row.key_value): row for row in profile_rows
    }
    recurring_label_map, _ = await _resolve_merchant_display_maps(
        db,
        {label for g in recurring_groups for label in _labels(g) if label},
    )
    # Not a bill the reader paused or canceled (#2825, TIME-3), until the bank books it again.
    stopped = await recurring_expenses.stopped_by_reader(db, recurring_groups)
    upcoming: list[UpcomingRecurring] = []
    for g in recurring_groups:
        if (g.key_kind, g.key_value) in stopped:
            continue
        # Each day still due until the bank books it, not only until its predicted day (#1608).
        for bill, exp in recurring_expenses.bills_due(
            g, today=today, until=month_end, has_profile=(g.key_kind, g.key_value) in profiles
        ):
            # An amount nobody could convert is not a bill of zero, and it is not a bill that
            # can be left out either: the reader still owes it. The row keeps its label and its
            # date, its amount is withheld, and the total below goes unanswerable with it.
            # The one price rule of Safe to spend and the projection above (#1578).
            upcoming.append(UpcomingRecurring(
                label=recurring_label_map.get(bill.label, bill.label),
                amount=recurring_expenses.projected_bill(
                    bill, has_profile=(bill.key_kind, bill.key_value) in profiles
                ),
                expected_date=exp,
                category_id=bill.category_id,
            ))
    upcoming.sort(key=lambda u: u.expected_date)

    salary_expected_date: date | None = None
    if getattr(settings, "SALARY_CYCLE_ENABLED", False):
        salary_day, window = await salary_cycle.resolve_anchor(
            db,
            salary_day=getattr(settings, "SALARY_DAY", 25),
            salary_detect_window=getattr(settings, "SALARY_DETECT_WINDOW_DAYS", 5),
            salary_day_auto=getattr(settings, "SALARY_DAY_AUTO", True),
            today=today,
        )
        # Next salary = the first month's anchor after today, read as the salary periods read it
        # (#2904): a salary already booked early for next month, on the 30th for a 1st that is a
        # Sunday, is next month's, so the next one expected is the month after's. This month's,
        # next month's and the month after's: one deposit anchors one month, so one of the three
        # lies after today.
        candidate = salary_cycle.clamp_day(today.year, today.month, salary_day)
        for step in range(3):
            ny, nm = salary_cycle._add_month(today.year, today.month, step)
            candidate = await salary_cycle.effective_anchor(db, ny, nm, salary_day=salary_day, window=window)
            if candidate > today:
                break
        # A salary that comes more than once a month names its next payday by its own rhythm
        # (#1865): a month on from the salary day is the month's first payday a month on, where paid
        # twice a month or every two weeks the next one comes within weeks, so within a month.
        # After today, as the salary day above; a monthly salary has no paydays here and keeps it.
        rhythm_paydays = [
            day
            for group in await recurring_income.detect_recurring_income(db, reference=today)
            if group.category_id == CAT_SALARY
            for day in recurring_income.paydays_until(group, today=today, until=today + timedelta(days=31))
            if day > today
        ]
        salary_expected_date = min(rhythm_paydays, default=candidate)

    return MonthForecast(
        base_currency=base,
        month=result.month,
        days_total=result.days_total,
        days_elapsed=result.days_elapsed,
        actual_income=result.actual_income,
        actual_expenses=result.actual_expenses,
        actual_net=result.actual_net,
        baseline_income=result.baseline_income,
        baseline_expenses=result.baseline_expenses,
        based_on_months=result.based_on_months,
        projected_income=result.projected_income,
        projected_expenses=result.projected_expenses,
        projected_net=result.projected_net,
        current_net_worth=result.current_net_worth,
        current_net_worth_as_of=figures.current_net_worth_as_of,
        projected_net_worth=result.projected_net_worth,
        current_balance=figures.balance,
        projected_balance=figures.projected,
        remaining_days=result.remaining_days,
        remaining_fraction=result.remaining_fraction,
        expected_income_remaining=result.expected_income_remaining,
        expected_expenses_remaining=result.expected_expenses_remaining,
        expected_net_remaining=result.expected_net_remaining,
        confidence_score=result.confidence_score,
        confidence_level=result.confidence_level,
        confidence_factors=[
            {
                "key": factor.key,
                "score": factor.score,
                "weight": factor.weight,
            }
            for factor in result.confidence_factors
        ],
        confidence_trace=forecast_service.build_confidence_traced(
            result.confidence_factors, result.confidence_score, now_local()
        ),
        daily_actuals=daily_actuals,
        upcoming_recurring=upcoming,
        salary_expected_date=salary_expected_date,
        income_basis=figures.income_basis,
    )


@router.get(
    "/first-whole-month",
    response_model=FirstWholeMonth,
    summary="First whole month per scope",
    description=(
        "The 1st of the first month the ledger saw from its first day, on the dashboard's cashflow "
        "filter and on the envelope board's spend filters. A month before it is not a month of zero."
    ),
)
async def get_first_whole_month(db: AsyncSession = Depends(get_db)) -> FirstWholeMonth:
    """THE RULE OF #1538 IN ONE PLACE, PER SCOPE (#1744). The client applied it in eight places, to
    `/transactions/date-range`, which counts every account, and so called a month whole that the
    cashflow figures had seen only part of. They read this now, and the first day too (#1975)."""
    cashflow_filters = _external_cashflow_filter(
        await _eb_account_ids(db), await _own_ibans(db), await _cashflow_excluded_category_ids(db)
    )
    first_day: date | None = (
        await db.execute(select(func.min(Transaction.booking_date)).where(*cashflow_filters))
    ).scalar_one_or_none()
    first_spend_day: date | None = (
        await db.execute(
            select(func.min(Transaction.booking_date)).where(*cashflow_filters, Transaction.amount < 0)
        )
    ).scalar_one_or_none()
    return FirstWholeMonth(
        cashflow=None if first_day is None else observed_months.first_whole_month_from(first_day),
        spend=await observed_months.first_whole_month(db, budget_envelopes._cashflow_spend_filters()),
        cashflow_first_day=first_day,
        cashflow_first_spend_day=first_spend_day,
    )


@router.get(
    "/safe-to-spend",
    response_model=SafeToSpend,
    summary="Safe to spend + runway",
    description=(
        "How much can be spent now without falling short on known upcoming bills this "
        "month or on the credit cards (buffer minus those bills minus what is open on the cards), "
        "plus how long the buffer lasts at the robust monthly burn rate. Buffer = payment-account "
        "balances; savings, cards and broker cash are excluded."
    ),
)
async def get_safe_to_spend(db: AsyncSession = Depends(get_db)) -> SafeToSpend:
    today = today_local()
    month_start = today.replace(day=1)
    month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    remaining_days = (month_end - today).days + 1  # include today

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids)

    # EXACT, IN THE BASE (#1849): every amount below is `Money` at this one read of the conversion.
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    # Buffer = balance of active payment accounts (savings, card and broker excluded), each
    # currency's total converted once, returned with its per-currency composition trace. The
    # trace's balance steps' counts give the source-account count.
    buffer, buffer_trace = await buffer_service.compute_buffer_in_base(db, *conversion)
    buffer_account_count = sum(
        step.count for step in buffer_trace.steps if step.op != buffer_service.OP_UNBOOKED_DEBITS
    )
    # The currencies the buffer could not convert, read back off its own trace — one source for
    # the withheld figures below and for the sentence the card prints beside the em-dash.
    buffer_unconvertible = codes_withheld_by(buffer_trace)
    # What is open on the credit cards (#1824): money already spent, set aside beside the bills.
    cards = await buffer_service.compute_card_balances_due_in_base(db, *conversion)
    # THE PAYMENT THAT SETTLES A CARD IS THAT CARD'S BALANCE, not a bill as well. The detector reads
    # three monthly payments to a card's issuer as a recurring charge whenever the card's own row
    # of them is not in Balance, so the same money would go off twice. It is recognised by the
    # card's settlement IBAN (#410), the one fact that names the issuer. A card that names none (one
    # kept by hand in the United States, #2000) is paid by a payment only its category names: filed
    # as a card payment, by the engine or the reader, it is no bill, whether or not the reader keeps
    # card payments in cash flow, as long as there are no more such payees than such cards. One
    # payee more is a card that is not in Balance, and nothing says which payment is which: then
    # each stays a bill, as every payment does that the matcher did not pair as a transfer. A payee
    # that stopped (a closed card, a changed payee text) is no group that can yield a bill: not counted.
    # A PAYEE THE READER NAMED for a card (#2507) is that card's payment before any of this: a group
    # whose name key or label is that payee is no bill, whatever its category, and the card is no
    # longer one only a category can name, so it does not count in `without_issuer` either, as
    # long as its payee matches a recurring payment that still pays: one that matches none (mistyped,
    # not yet paid twice, or a payee that stopped) is counted back, so naming it never makes the payment a bill again.
    # A CARD IS PAID ONCE A CYCLE: each group keeps the number of cards it settles, and a group
    # with more parts (#2006) than that holds a payment that settles none of them, a card not in
    # Balance or a bill to the same payee, which stays a bill. Nothing says which part is which, so
    # the parts that still set the least aside this month are taken as the cards': whichever part
    # is really a card's, the bills never come out lower than the truth.
    card_settlements: dict[tuple[str, str], int] = {
        ("iban", iban): count for iban, count in cards.cards_per_issuer.items()
    }

    # Known recurring bills still due before month end (same logic as forecast). A loan's or a
    # mortgage's instalment among them, set aside once: it leaves the buffer for good (#2826, APP-6,
    # the owner's ruling of 14 November 2026). The burn below keeps it out, as every transfer.
    recurring_groups = await recurring_expenses.detect_recurring_expenses(
        db, reference=today, loan_payments=True
    )
    # The cards are counted on the groups as the days read them, as before the bills by rank (#2664).
    as_read = [b for g in recurring_groups if (b := recurring_expenses.as_the_days_read(g)) is not None]
    matched_payees: set[str] = set()
    if cards.settlement_payees:
        from app.services.category_memory import normalize_name

        for g in as_read:
            label_key = normalize_name(g.label)
            named = {
                key
                for key in (g.key_value if g.key_kind == "name" else None, label_key)
                if key is not None and key in cards.settlement_payees
            }
            if not named:
                continue
            # The cards that name its payee; a card that names its issuer as well is not paid twice.
            group_key = (g.key_kind, g.key_value)
            card_settlements[group_key] = max(
                card_settlements.get(group_key, 0),
                sum(cards.settlement_payees[key] for key in named),
            )
            # Only a payee that still pays counts as matched: one that stopped (a changed payee
            # text) leaves the card to #2000's fallback, as an unmatched payee does.
            if g.is_active:
                matched_payees |= named
    without_issuer = cards.without_issuer + sum(
        1 for key in cards.payees_by_hand if key not in matched_payees
    )
    card_payees = {
        # Bills the reader called one are one card's payments (#3060).
        (g.key_kind, g.key_value): recurring_expenses.bills_set_aside(g)
        for g in as_read
        if g.is_active
        and g.category_id == buffer_service.CARD_PAYMENT_CATEGORY
        and (g.key_kind, g.key_value) not in card_settlements
    }
    # Counted in payments, not payees: one payee paid on two days is two cards' payments.
    if sum(card_payees.values()) <= without_issuer:
        card_settlements |= card_payees
    profile_rows = (await db.execute(select(SubscriptionProfile))).scalars().all()
    profiles: dict[tuple[str, str], SubscriptionProfile] = {
        (row.key_kind, row.key_value): row for row in profile_rows
    }
    label_map, _ = await _resolve_merchant_display_maps(
        db, {label for g in recurring_groups for label in _labels(g) if label}
    )
    # Not what leaves savings, a broker or a loan (#2006): a bill paid from savings came off a
    # buffer that holds none. A card's stays: once booked it is in the card balances due.
    never_reach = await buffer_service.accounts_the_buffer_never_reaches(db)
    # A debit dated ahead that the buffer has already lost pays its bill's day (#2826, APP-7).
    paid_ahead = await buffer_service.debits_paid_ahead(db, today=today)

    def card_bills(g: recurring_expenses.RecurringExpenseGroup) -> list[UpcomingRecurring]:
        settled = card_settlements.get((g.key_kind, g.key_value), 0)

        def own(part: recurring_expenses.RecurringExpenseGroup) -> set[int]:
            # A plan read both ways about its new price off its step owns either reading's bills (#3071):
            # where both readings still run, the part kept wraps the higher one (`_higher_reading`).
            readings = (*part.parts, part.as_one) if part.off_step else ()
            return {id(part), *(id(reading) for reading in readings if reading is not None)}

        # Each day until the bank books it, not only until its predicted day (#1608, #2006).
        due = recurring_expenses.without_paid_ahead(
            recurring_expenses.bills_due(
                g,
                today=today,
                until=month_end,
                has_profile=(g.key_kind, g.key_value) in profiles,
                counts=lambda bill: bill.account_id not in never_reach,
            ),
            paid_ahead,
            has_profile=(g.key_kind, g.key_value) in profiles,
            base=base,
        )
        # A plan read both ways about its new price off its step with nothing left to pay this month is no
        # bill for a card to cover (review of #3071): on the day its old price had lapsed it took the card's
        # one payment, and the payee's other bill was set aside beside the card balance that pays it.
        idle = sum(
            1
            for part in g.parts
            if part.off_step
            and not any(id(bill) in own(part) and bill.account_id not in never_reach for bill, _ in due)
        )
        # Bills the reader called one are one bill, which one card's payment covers (#3060).
        covered = bool(settled) and recurring_expenses.bills_set_aside(g) - idle <= settled
        # A row the card covers stays only for the reader's answer on it, "same" or "separate" (#3065, #3071).
        if covered and g.duplicate not in ("same", "separate"):
            return []
        if covered:
            # The answer stays where the reader can change it (#3065): one row on the bill's first day, at
            # nothing, since its card's balance is what is set aside for it.
            owed = [(exp, bill) for bill, exp in due if bill.account_id not in never_reach]
            if not owed:
                return []
            exp, bill = min(owed, key=lambda item: item[0])
            return [UpcomingRecurring(
                label=label_map.get(bill.label, bill.label),
                amount=from_minor(0, base),
                expected_date=exp,
                category_id=bill.category_id,
                covered_by_card=True,
            )]
        # The cards' parts are taken to be those that still set the least aside this month: a part
        # with nothing left to pay first, one whose amount could not be converted last.
        still_owed: list[tuple[bool, int, int]] = []
        for i, part in enumerate(g.parts):
            times = sum(1 for bill, _ in due if id(bill) in own(part) and bill.account_id not in never_reach)
            amount = recurring_expenses.projected_bill(
                part, has_profile=(part.key_kind, part.key_value) in profiles
            )
            withheld = times > 0 and amount is None
            # nan-ok: sort key only; the withheld flag is carried beside it
            still_owed.append((withheld, 0 if amount is None else to_minor(amount) * times, i))
        cards_paid = {paid for _, _, i in sorted(still_owed)[:settled] for paid in own(g.parts[i])}
        rows: list[UpcomingRecurring] = []
        # The loan payment read as an extra, asked about on the first instalment after it (#2953, #2962).
        doubt = g.payment_in_doubt or next((p.payment_in_doubt for p in g.parts if p.payment_in_doubt), None)
        for bill, exp in due:
            if bill.account_id in never_reach or id(bill) in cards_paid:
                continue
            asked = doubt is not None and bill.pays_a_loan and exp > doubt[1]
            # An amount nobody could convert is not a bill of zero, and it is not a bill that can
            # be left out either: the reader still owes it. The row keeps its label and its date,
            # its amount is withheld, and the total below goes unanswerable with it.
            rows.append(
                UpcomingRecurring(
                    label=label_map.get(bill.label, bill.label),
                    amount=recurring_expenses.projected_bill(
                        bill, has_profile=(bill.key_kind, bill.key_value) in profiles
                    ),
                    expected_date=exp,
                    category_id=bill.category_id,
                    payment_in_doubt=LoanPaymentInDoubt(
                        transaction_id=doubt[0], booking_date=doubt[1], amount=doubt[2]
                    ) if asked and doubt is not None else None,
                )
            )
            if asked:
                doubt = None
        return rows

    def set_aside(rows: list[UpcomingRecurring]) -> tuple[bool, int]:
        return (
            any(row.amount is None for row in rows),
            sum(to_minor(row.amount) for row in rows if row.amount is not None),
        )

    # Not a bill the reader paused or canceled (#2825, TIME-3), until the bank books it again.
    stopped = await recurring_expenses.stopped_by_reader(db, recurring_groups)
    bills: list[UpcomingRecurring] = []
    for g in recurring_groups:
        if (g.key_kind, g.key_value) in stopped:
            continue
        rows = card_bills(g)
        if g.ranked:
            # The cards come out of both readings; the one that leaves more set aside stands (#2664).
            before = recurring_expenses.as_the_days_read(g)
            rows = max(rows, card_bills(before) if before else [], key=set_aside)
        if g.duplicate is not None and rows:
            # Bills that may be one plan read twice: asked, or the answer shown, on the payee's first row (#2991).
            first = min(range(len(rows)), key=lambda i: rows[i].expected_date)
            rows[first] = rows[first].model_copy(update={"duplicate": RecurringDuplicate(
                key_kind=g.key_kind, key_value=g.key_value, streams=recurring_expenses.duplicate_streams(g), state=g.duplicate,
            )})
        bills.extend(rows)
    bills.sort(key=lambda b: b.expected_date)
    # Withheld, never zero, when one bill is: a total that skipped the bill it could not convert
    # would be lower than the truth, and on this card a lower bill total means MORE room to spend.
    upcoming_bills = exact_figures.add((b.amount for b in bills), base)
    bills_unconvertible = sorted(
        {g.unconvertible_currency for g in recurring_groups if g.unconvertible_currency}
    )

    # Robust monthly burn over the last 6 complete months (reuses forecast baseline).
    # Per-month expenses, each currency's total converted once into the base.
    burn_start = month_start
    for _ in range(6):
        burn_start = (burn_start - timedelta(days=1)).replace(day=1)
    # ONLY MONTHS THE LEDGER SAW WHOLE (#1622). The month the first booking falls in holds only
    # part of a month, and averaged as one it lowered the burn and lengthened the runway: 100 from
    # the 27th of June, then 1000 in July and in August, read a burn of 700 and 10.0 months where
    # 1000 and 7.0 were true. With no whole month yet the window is empty and the burn 0, which
    # the runway reads as day one's dash.
    first_whole = await observed_months.first_whole_month(db, cashflow_filters)
    burn_start = max(burn_start, first_whole or month_start)
    burn_conditions = [
        Transaction.booking_date >= burn_start,
        Transaction.booking_date < month_start,
        Transaction.amount < 0,
        *cashflow_filters,
    ]
    burn_by_month = await money_agg.grouped_in_base(
        db,
        func.strftime("%Y-%m", Transaction.booking_date),
        func.abs(Transaction.amount),
        burn_conditions,
        *conversion,
    )
    monthly_burn = _baseline_expenses_in_base(list(burn_by_month.values()), base)
    # NO ONE-TO-ONE FLAG ON THE BURN (#1729). A currency with no rate withholds its month in
    # `money_agg`, the baseline refuses the series, and the burn and the runway are withheld;
    # nothing is valued 1:1.

    now = now_local()
    res, safe_to_spend_trace = safe_to_spend.build_safe_to_spend_traced_in_base(
        base=base,
        buffer=buffer,
        upcoming_bills=upcoming_bills,
        remaining_days=remaining_days,
        monthly_burn=monthly_burn,
        computed_at=now,
        buffer_account_count=buffer_account_count,
        # The row a card covers carries an answer, not a bill (#3065).
        bills_count=sum(1 for b in bills if not b.covered_by_card),
        unconvertible=[*buffer_unconvertible, *bills_unconvertible, *cards.unconvertible],
        card_balances_due=cards.total,
        card_count=len(cards.cards),
        cards_sign_unestablished=cards.sign_unestablished,
        cards_never_measured=cards.never_measured,
        cards_unreadable=cards.unreadable,
        buffer_trace=buffer_trace,
    )
    # Derivation traces for the card's secondary figures. These are ratios / a trimmed-mean
    # statistic, not additive sums, so each is a DerivationTrace whose recorded operation
    # recomputes the emitted number. runway depends on both operands; only the buffer side is
    # threaded in, since the burn side never counts an amount 1:1 (above). The withheld figures
    # name every currency responsible, the bills' (`unconvertible_currency`) as the buffer's.
    runway_trace = safe_to_spend.build_runway_traced(
        base=base,
        buffer=buffer,
        monthly_burn=monthly_burn,
        runway_months=res.runway_months,
        computed_at=now,
    )
    per_day_trace = safe_to_spend.build_per_day_traced(
        base=base,
        safe=res.safe_to_spend,
        remaining_days=remaining_days,
        per_day=res.per_day,
        computed_at=now,
    )
    monthly_burn_trace = safe_to_spend.build_monthly_burn_traced(
        base=base,
        monthly_values=burn_by_month,
        monthly_burn=monthly_burn,
        computed_at=now,
    )
    # D3: disclose a stale FX rate on the buffer/burn-derived figures, never one converting nothing.
    fx_disclosure.mark_stale_fx(
        [buffer_trace, safe_to_spend_trace, runway_trace, per_day_trace, monthly_burn_trace],
        await fx.stale_currencies(db) - await fx_health.currencies_valued_without_a_rate(db),
    )
    return SafeToSpend(
        base_currency=base,
        as_of=today,
        # The base the figures are in; it said "EUR" whatever the base was (#1850).
        currency=base,
        buffer=res.buffer,
        upcoming_bills=res.upcoming_bills,
        card_balances_due=res.card_balances_due,
        safe_to_spend=res.safe_to_spend,
        remaining_days=res.remaining_days,
        per_day=res.per_day,
        monthly_burn=res.monthly_burn,
        runway_months=res.runway_months,
        bills=bills,
        cards=[
            CardBalanceDue(
                account_id=card.account_id,
                name=card.name,
                currency=card.currency,
                native_amount=card.native_amount,
                amount=card.amount,
            )
            for card in cards.cards
        ],
        buffer_trace=buffer_trace,
        safe_to_spend_trace=safe_to_spend_trace,
        runway_trace=runway_trace,
        per_day_trace=per_day_trace,
        monthly_burn_trace=monthly_burn_trace,
    )


@router.get(
    "/internal-transfer-reconciliation",
    response_model=InternalTransferReconciliation,
    summary="Internal-transfer reconciliation",
    description=(
        "Surfaces orphan one-sided internal transfers — a transaction flagged internal with no "
        "reconciling counterpart, i.e. a real transaction that may have been dropped from cashflow. "
        "Read-only; excludes manual-account legs, cross-currency pairs and imported statements so it "
        "does not fire on legitimate transfers (#47)."
    ),
)
async def get_internal_transfer_reconciliation(
    db: AsyncSession = Depends(get_db),
) -> InternalTransferReconciliation:
    """Read-only net-to-zero reconciliation of internal transfers, exactly, in the base (#1849)."""
    conversion = await exact_figures.conversion(db)
    result = await reconciliation.reconciliation_in_base(
        db,
        base=conversion.base,
        quotes=conversion.quotes,
        coin_prices=conversion.coin_prices,
        today=today_local(),
    )
    return InternalTransferReconciliation(
        base_currency=conversion.base,
        residual_base=result.residual,
        orphan_count=len(result.orphans),
        orphans=[
            ReconciliationOrphan(
                txn_id=o.txn_id,
                account_id=o.account_id,
                amount=o.amount,
                amount_base=o.amount_base,
                currency=o.currency,
                method=o.method,
                resolved_target_id=o.resolved_target_id,
                age_days=o.age_days,
            )
            for o in result.orphans
        ],
        paired_total=result.paired_total,
        one_sided_total=result.one_sided_total,
        breakdown=ReconciliationBreakdown(
            iban=result.breakdown.iban,
            name=result.breakdown.name,
            text=result.breakdown.text,
            manual_target=result.breakdown.manual_target,
            unresolved=result.breakdown.unresolved,
        ),
        downgrade_candidates=result.downgrade_candidates,
        unconvertible_count=result.unconvertible_count,
        unconvertible_currencies=result.unconvertible_currencies,
    )




from app.api.v1.endpoints import dashboard_reports as _dashboard_reports_module
from app.api.v1.endpoints import dashboard_trends as _dashboard_trends_module

router.include_router(_dashboard_reports_module.router)
router.include_router(_dashboard_trends_module.router)
