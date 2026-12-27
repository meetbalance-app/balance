"""Shared helper functions for all dashboard endpoint modules."""
from __future__ import annotations

import calendar
import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.core.config import get_settings
from app.core.money import Money, from_minor, to_float_for_unconverted
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import KIND_INCOME, Category
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.schemas.dashboard import IncomeBasis
from app.schemas.figure_trace import (
    FLAG_UNCATEGORIZED_RESIDUAL,
    CalcStep,
    FigureTrace,
)
from app.schemas.money import TraceValue
from app.services import buffer as buffer_service
from app.services import (
    exact_figures,
    fx,
    money_agg,
    net_worth,
    net_worth_history,
    observed_months,
    recurring_expenses,
    recurring_income,
)
from app.services.forecast import ForecastInBase, MonthlyCashflowInBase, build_forecast_in_base
from app.services.net_worth_history import NetWorthDay
from app.services.own_account_ibans import own_iban_select


async def _own_ibans(db: AsyncSession) -> list[str]:
    """Every IBAN of an account the household holds.

    A cashflow filter asks "did this money leave the household", and it answers by checking the
    counterparty against this list. A card's SETTLEMENT IBAN was on it from #410 to #1553, so the
    monthly payment to the issuer stopped looking external — also on a card whose own rows never
    arrive, where that month's card spending then showed nowhere. Since the owner's decision (a)
    (ADR-0037) the payment leaves the figures only as a pair with the card's own row of it, through
    the `is_internal_transfer` flag every caller of this list also reads.

    The membership itself now lives in `own_account_ibans`, because this docstring used to promise
    that this list and `budget_envelopes._cashflow_spend_filters` agree — and a promise kept by two
    hand-copied unions is how both of them missed #416's kind guard.
    """
    rows = await db.execute(own_iban_select())
    return [value for (value,) in rows.all() if value]


async def _eb_account_ids(db: AsyncSession) -> list[str]:
    """Account IDs of active EnableBanking-linked accounts — the scope every cashflow figure uses.

    A SYNCED CARD BELONGS IN HERE, and that is a decision rather than the accident it used to be
    (#410). The filter says `is_manual == False` while the name said "payment accounts", so a card
    qualified without anyone deciding it should. It should: a purchase on the card is the moment
    the household commits the money, which is the same reading the spendable buffer already takes
    when it excludes a card's BALANCE as "money already spent". Reading it the other way — only
    the monthly settlement counts — would make this scope disagree with `budget_envelopes`, which
    deliberately drops the account restriction and therefore always sees the card's purchases.

    The settlement itself must then not count a second time. It is an internal transfer between two
    own accounts, and every filter here already excludes those — so the whole question is whether
    `transfer_matcher` can RECOGNISE it. Measured: it can, whenever the card's payment leg names
    the payer's IBAN, and it cannot when the issuer sends no counterparty at all. The unrecognised
    case is still open (#410) and is a decision, not an oversight: with no IBAN the only evidence
    left is the amount, and pairing on that alone deletes a real expense and a real refund the
    first time two amounts coincide. `test_card_settlement_double_count.py` pins both.
    """
    rows = await db.execute(
        select(Account.id).where(
            Account.is_manual.is_(False),
            # Not one hidden or left out (#1621, #1078); a closed one up to its closing day, which
            # `_external_cashflow_filter` reads beside this list.
            Account.counts_while_open(),
        )
    )
    return [r[0] for r in rows.all()]


async def _cashflow_excluded_category_ids(db: AsyncSession) -> list[str]:
    """Categories explicitly excluded from cashflow aggregations."""
    rows = await db.execute(
        select(Category.id).where(Category.is_excluded_from_cashflow.is_(True))
    )
    return [r[0] for r in rows.all()]


async def detect_income_categories(
    db: AsyncSession,
    *,
    today: date | None = None,
    lookback_months: int = 6,
    min_months: int = 3,
) -> list[str]:
    """Categories that look like recurring income — net-positive over the lookback
    AND with a positive, non-internal transaction in >= ``min_months`` distinct
    months. Lets the forecast income baseline exclude one-off receipts (refunds,
    gifts, bonuses) without the user picking categories by hand.

    ONLY CATEGORIES OF THE INCOME KIND (#1338). Which categories are income is the category's
    `kind` everywhere since #1042; this one still read it off the sign, so a regular refund or a
    reimbursement filed under a spending category became forecast income.

    THE NET IS THE INCOME PICKER'S (#1849): each currency's whole minor units, weighed in the base
    (`exact_figures.net_above_zero`). A float sum added currencies one to one, so 100 dollars in and
    85 euros out a month was income here and -5 euros to `GET /categories/income-active`."""
    today = today or today_local()
    total = today.year * 12 + (today.month - 1) - max(1, lookback_months)
    start = date(total // 12, total % 12 + 1, 1)
    rows = (
        await db.execute(
            select(
                Transaction.category_id,
                Transaction.booking_date,
                Transaction.currency,
                Transaction.amount,
                Transaction.amount_minor,
            )
            .join(Category, Category.id == Transaction.category_id)
            .where(
                Category.kind == KIND_INCOME,
                Transaction.is_internal_transfer.is_(False),
                Transaction.duplicate_of_id.is_(None),
                # Income on an account the reader hid makes no category the forecast's (#1621).
                Account.booking_counts_in_totals(),
                Transaction.category_id.is_not(None),
                Transaction.booking_date >= start,
                Transaction.booking_date <= today,
            )
        )
    ).all()
    base = await fx.get_base_currency(db)
    positive_months: dict[str, set[tuple[int, int]]] = defaultdict(set)
    totals: dict[str, dict[str, int | None]] = defaultdict(dict)
    for category_id, booking_date, currency, amount, minor in rows:
        code = (currency or base).upper()
        held = totals[category_id].get(code, 0)
        # A row whose twin is missing leaves its currency's total unread, as in the picker.
        totals[category_id][code] = None if minor is None or held is None else held + minor
        if amount > 0:
            positive_months[category_id].add((booking_date.year, booking_date.month))
    if not positive_months:
        return []
    quotes, coin_prices = await fx.load_quotes(db), await fx.load_coin_prices(db)
    return [
        cat
        for cat, months in positive_months.items()
        if len(months) >= min_months
        and exact_figures.net_above_zero(totals[cat], base, quotes, coin_prices)
    ]


def _external_cashflow_filter(
    eb_account_ids: list[str],
    own_ibans: list[str],
    excluded_category_ids: list[str] | None = None,
) -> list[ColumnElement[bool]]:
    """
    Cashflow definition:
      - Transaction must be on an EnableBanking payment account.
      - Counterparty IBAN must NOT be an own account (= external party).
        NULL counterparty IBAN counts as external party.
      - Not manually marked as internal transfer.
      - Not linked to a category explicitly excluded from cashflow.
      - Not left out of the totals on its own (#604, F13).
      - Not booked after its account's closing day (#1078).
    """
    filters: list[ColumnElement[bool]] = [
        Transaction.account_id.in_(eb_account_ids),
        Account.booked_while_open(),
        Transaction.is_internal_transfer.is_(False),
        Transaction.duplicate_of_id.is_(None),
        Transaction.excluded_from_reports.is_(False),
        or_(
            Transaction.counterparty_iban.is_(None),
            Transaction.counterparty_iban.notin_(own_ibans),
        ),
    ]
    if excluded_category_ids:
        filters.append(_excluded_category_clause(excluded_category_ids))
    return filters


def _excluded_category_clause(excluded_category_ids: Sequence[str]) -> ColumnElement[bool]:
    """The cashflow filter's category clause. A function so that `_categories_per_part` finds
    exactly what `_external_cashflow_filter` builds: with the expression written twice, a change to
    one of them would stop the lift from finding it, with nothing failing."""
    return or_(
        Transaction.category_id.is_(None),
        Transaction.category_id.notin_(excluded_category_ids),
    )


def _categories_per_part(filters: Sequence[ColumnElement[bool]]) -> list[ColumnElement[bool]]:
    """``filters`` without the category clause of `_external_cashflow_filter`, for a split-aware
    sum that leaves those categories out PER PART (#1707, the owner's decision of 28 September 2026:
    #1580 holds).

    The clause judges a whole row by the category it is filed under, so beside
    `money_agg.category_totals_in_base(excluded_category_ids=...)` it lost a counted part under an
    excluded parent, which is why `money_agg` tells every caller that passes the ids to drop it. The
    caller passes the ids to that sum, which leaves an unsplit row in them out as the clause did,
    and a part in them out wherever it is filed. Recognised by its compiled text, which does not
    carry the ids (they are bound at execution), and here because only the module that builds a
    clause may recognise it: `report_scope.categories_per_part` does the same for the report
    builder's scopes.
    """
    dropped = str(_excluded_category_clause(["-"]))
    return [clause for clause in filters if str(clause) != dropped]


def _resolve_period_bounds(
    *,
    from_date: date | None,
    to_date: date | None,
) -> tuple[date, date]:
    today = today_local()

    if from_date is None and to_date is None:
        return today.replace(day=1), today

    if from_date is None and to_date is not None:
        from_date = to_date.replace(day=1)

    if from_date is not None and to_date is None:
        to_date = today if from_date <= today else from_date

    assert from_date is not None
    assert to_date is not None

    if from_date > to_date:
        raise HTTPException(
            status_code=422,
            detail="from_date must be less than or equal to to_date.",
        )

    return from_date, to_date


def _trace_value(figure: Money | None) -> TraceValue | None:
    """An amount as a trace carries it: a number in the base, None where it is withheld (D3)."""
    return None if figure is None else to_float_for_unconverted(figure.amount)


def build_category_spend_trace(
    *,
    base: str,
    grand_total: Money | None,
    uncategorized_total: Money | None,
    total_spend: Money | None,
    category_count: int,
    uncategorized_residual: bool,
    computed_at: datetime,
) -> FigureTrace:
    """Trace for ``total_spend`` — the period's full expenses split into categorized + uncategorized.

    The signed steps are the categorized total (the sum of the donut's category slices) and, when
    non-zero, the uncategorized remainder. They reconcile to ``total_spend``, which equals the KPI
    Expenses (``DashboardSummary.total_expenses_month``) — so the donut and waterfall (categorized
    slices plus the explicit uncategorized slice/bar) tie out to the same expenses figure the KPI
    tile shows. Except where a split crosses a category left out of the totals: ``total_spend``
    counts per part, as the slices do, and the KPI by the category the row is filed under (#1707).
    ``uncategorized_residual`` fires when the remainder diverges from the actual uncategorized
    bucket (e.g. legacy split rows), warning it may not be pure uncategorized spend. Exact, in
    ``base`` (#1849): the caller's ``grand_total + uncategorized_total`` is ``total_spend``.
    """
    steps: list[CalcStep] = [
        CalcStep(
            op="categorized",
            label=f"Categorized spend across {category_count} category/categories",
            result=_trace_value(grand_total),
            count=category_count,
            currency=base,
        ),
    ]
    if uncategorized_total is not None and uncategorized_total.amount != 0:
        steps.append(
            CalcStep(
                op="uncategorized",
                label="Uncategorized spend (no category assigned)",
                result=_trace_value(uncategorized_total),
                count=0,
                currency=base,
                detail={"basis": "kpi_minus_categorized"},
            )
        )
    return FigureTrace(
        figure_id="dashboard.total_spend",
        result=_trace_value(total_spend),
        currency=base,
        computed_at=computed_at,
        spec_version="category_spend.v1",
        side="server",
        steps=steps,
        flags=[FLAG_UNCATEGORIZED_RESIDUAL] if uncategorized_residual else [],
    )


logger = logging.getLogger(__name__)


async def _net_worth_at_traced(
    db: AsyncSession, snapshot_date: date
) -> tuple[Money | None, FigureTrace | None, NetWorthDay]:
    """Like :func:`_net_worth_as_of_in_base`, but also returns the computation trace (live case
    only) and the whole answer for the day: its date, whether it was computed, and the legs it
    could not count yet (#1559).

    Historical reads return ``None`` for the trace — Phase 0 traces only the live net-worth
    headline (see docs / net_worth.compute_net_worth_in_base). The day's own answer is what says
    how a historical figure was reached instead: a stored snapshot, or a calculation from
    bookings and dated valuations."""
    if snapshot_date >= today_local():
        figure, trace = await net_worth.compute_net_worth_in_base(db)
        return figure, trace, NetWorthDay(
            day=snapshot_date, as_of=today_local(), computed=False, unknown_legs=(), figure=figure
        )
    day = await net_worth_history.net_worth_on(db, snapshot_date)
    return day.figure, None, day


async def _net_worth_as_of_in_base(
    db: AsyncSession, snapshot_date: date
) -> tuple[Money | None, date | None]:
    """Net worth on ``snapshot_date`` in the installation's base, plus the date it belongs to.

    Today and later is the live figure (`net_worth.compute_net_worth_in_base`). A past day is
    `net_worth_history`'s answer (#1559, ADR-0038): a stored snapshot plus what was entered later
    with a value already known that day; before the first snapshot, a figure calculated from
    bookings and dated valuations, dated the day asked for; in a gap between snapshots, the last
    one before it, dated with ITS day, so the caller can still say which day it is showing. ``None``
    for the value is a figure that cannot be given — a currency without a rate, a card whose sign
    was never established, or a day on which nothing was known yet — and never 0 (#1849)."""
    if snapshot_date >= today_local():
        figure, _trace = await net_worth.compute_net_worth_in_base(db)
        return figure, today_local()
    day = await net_worth_history.net_worth_on(db, snapshot_date)
    return day.figure, day.as_of


"""``_net_worth_at`` USED TO LIVE HERE and it has been removed rather than fixed.

It was a value-only wrapper over :func:`_net_worth_as_of_in_base`, kept "so the seven other call sites stay
untouched" — by then eleven, which is its own comment on how a convenience wrapper ages. What it
did was throw away the second half of the answer: `_net_worth_as_of_in_base` returns the date the figure
ACTUALLY represents, which differs from the requested date whenever the last snapshot predates it
(in a gap between two readings, since #1559).
Eleven callers therefore received a figure with no way to say when it was true, and the card
labelled it with the date the user had asked for.

That is the same defect as a date on an index instead of on time, one layer down: the value was
positioned by the question rather than by its own measurement. There is no fix that keeps the
wrapper, because the wrapper IS the loss — so callers now destructure, and a site that does not
use the date has to write `_as_of` and be visible about it.
"""


def _months_inclusive(from_date: date, to_date: date) -> int:
    return (to_date.year - from_date.year) * 12 + (to_date.month - from_date.month) + 1


def _budget_window_end(from_date: date, months: int) -> date:
    """Last day of the (months-1)-th full month after from_date."""
    total = from_date.month - 1 + max(1, months) - 1
    year = from_date.year + total // 12
    month = total % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, last_day)


def _budget_pace_pct(from_date: date, to_date: date) -> float:
    """Fraction of the (full-month) budget period elapsed.

    Serves as a pace indicator (expected spend with linear spending) independent
    of the displayed budget amount. A current month on day 15 gives ~50%.
    """
    months = _months_inclusive(from_date, to_date)
    window_end = _budget_window_end(from_date, months)
    total_days = (window_end - from_date).days + 1
    if total_days <= 0:
        return 0.0
    elapsed_days = (min(to_date, window_end) - from_date).days + 1
    # nan-ok: a percentage of elapsed days, not money.
    return max(0.0, min(100.0, elapsed_days / total_days * 100))


@dataclass(frozen=True)
class MonthForecastFigures:
    """The month's forecast, plus what the card's route reuses to draw the rest of the card.

    ``exact``, ``balance`` and ``projected`` are in the base (#1849)."""

    current_net_worth_as_of: date | None
    cashflow_filters: list[ColumnElement[bool]]
    #: Which set counted as income (#1587): the reader's pick, the detected one, or every inflow.
    income_basis: IncomeBasis
    exact: ForecastInBase
    conversion: exact_figures.Conversion
    balance: Money | None
    projected: Money | None


async def build_month_forecast(db: AsyncSession, today: date) -> MonthForecastFigures:
    """The month-end forecast for the month of ``today``: the forecast card's, and the copilot's.

    ONE PROJECTION, TWO READERS (#1398). The copilot's `forecast_month` used to make its own: every
    inflow counted as income, averaged over six calendar months, so a refund or a sale raised its
    expected income while the card beside it kept one-off receipts out. That is two answers to "how
    does this month end" for one ledger on one day. Both now read this function, so the income
    filter, the observed-months rule, the near-complete rule and the buffer under the balance cannot
    drift apart again. `forecast.build_forecast_in_base` stays pure; this is the half that reads the
    database.

    IN EXACT MONEY, IN THE BASE (#1849): `money_agg`'s, `net_worth`'s, `buffer`'s and the recurring
    bills' exact figures at one read of the conversion, as Safe to spend reads them.
    """
    month_start = today.replace(day=1)

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids)

    # Optional income category filter: when FORECAST_INCOME_CATEGORY_IDS is set,
    # only transactions in those categories count as income in the baseline.
    # This prevents one-time receipts (holiday allowance, bonuses) from inflating
    # the projected income. Expenses always use the full cashflow filter.
    settings = get_settings()
    _income_cat_ids_raw = [
        s.strip() for s in settings.FORECAST_INCOME_CATEGORY_IDS.split(",") if s.strip()
    ]
    # ONLY IDS THAT STILL NAME A CATEGORY (#1587). With every chosen category deleted, the filter
    # below kept income to categories that no longer existed, and the forecast (and the copilot,
    # which reads it) printed an expected income of 0 without a word. A list with no live id left
    # is no choice and falls through like an empty one; `income_basis` says which set counted.
    if _income_cat_ids_raw:
        _income_cat_ids_raw = list(
            (await db.execute(select(Category.id).where(Category.id.in_(_income_cat_ids_raw))))
            .scalars()
            .all()
        )
    income_basis: IncomeBasis = "chosen" if _income_cat_ids_raw else "all_inflows"
    if not _income_cat_ids_raw and settings.FORECAST_INCOME_AUTO:
        # Auto-detect the recurring-income categories so one-off receipts don't
        # inflate the baseline, without the user picking categories by hand.
        _income_cat_ids_raw = await detect_income_categories(db)
        if _income_cat_ids_raw:
            income_basis = "detected"
    income_category_filter: list = (
        [Transaction.category_id.in_(_income_cat_ids_raw)] if _income_cat_ids_raw else []
    )

    # Already-booked income/expenses this month, each currency's total converted once into the base
    # (multi-currency safe; no-op on data in the base alone). These are totals, so splits are
    # irrelevant. Income uses the optional category filter; expenses use the full cashflow filter.
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    current_income = await money_agg.sum_amount_in_base(
        db,
        [
            Transaction.booking_date >= month_start,
            Transaction.booking_date <= today,
            Transaction.amount > 0,
            *cashflow_filters,
            *income_category_filter,
        ],
        *conversion,
    )
    current_expenses = await money_agg.sum_amount_in_base(
        db,
        [
            Transaction.booking_date >= month_start,
            Transaction.booking_date <= today,
            Transaction.amount < 0,
            *cashflow_filters,
        ],
        *conversion,
        absolute=True,
    )

    # Historical series: twelve complete months before the current month.
    history_start = (month_start - timedelta(days=1)).replace(day=1)
    for _ in range(11):
        history_start = (history_start - timedelta(days=1)).replace(day=1)
    history_end = month_start - timedelta(days=1)

    month_label = func.strftime("%Y-%m", Transaction.booking_date)
    history_income_by_month = await money_agg.grouped_in_base(
        db,
        month_label,
        Transaction.amount,
        [
            Transaction.booking_date >= history_start,
            Transaction.booking_date <= history_end,
            Transaction.amount > 0,
            *cashflow_filters,
            *income_category_filter,
        ],
        *conversion,
    )
    history_expenses_by_month = await money_agg.grouped_in_base(
        db,
        month_label,
        func.abs(Transaction.amount),
        [
            Transaction.booking_date >= history_start,
            Transaction.booking_date <= history_end,
            Transaction.amount < 0,
            *cashflow_filters,
        ],
        *conversion,
    )

    def _ym(label: str) -> tuple[int, int]:
        year_str, month_str = label.split("-")
        return int(year_str), int(month_str)

    income_by_ym: dict[tuple[int, int], Money | None] = {
        _ym(label): total for label, total in history_income_by_month.items()
    }
    expenses_by_ym: dict[tuple[int, int], Money | None] = {
        _ym(label): total for label, total in history_expenses_by_month.items()
    }
    all_ym = sorted(income_by_ym.keys() | expenses_by_ym.keys())
    # A MONTH WITH ONE ROW IS NOT AN OBSERVED MONTH (#763, forecast, the first of its four). The
    # baseline averaged every month that had a transaction in it, so a ledger that began on the
    # 28th printed "Based on a 1 month average" over three days of one month — and the card said
    # the average was a month. A month counts as observed only when the ledger already existed on
    # its first day: the earliest booking on the cashflow accounts lies at or before that date.
    # Conservative on purpose — a first month whose first booking fell on the 2nd is left out too,
    # because nothing here can tell "no payment on the 1st" from "not yet syncing on the 1st".
    # The rule is `observed_months`' on the cashflow filters (#1781), not spelled here again.
    first_whole = await observed_months.first_whole_month(db, cashflow_filters)
    zero = from_minor(0, base)
    history = [
        MonthlyCashflowInBase(
            year=ym[0],
            month=ym[1],
            income=income_by_ym.get(ym, zero),
            expenses=expenses_by_ym.get(ym, zero),
        )
        for ym in all_ym
        if first_whole is not None and first_whole <= date(ym[0], ym[1], 1)
    ]

    # The date the forecast's STARTING stand is true on, and it ships: a projection whose
    # starting point is unstated cannot be checked. Shown ALWAYS, not conditionally — unlike the
    # delta's date, there is no phrasing here that already implies it.
    # NOT ZERO WHEN WITHHELD: a `0.0` here printed "€ 0,00" on the forecast card while the summary
    # card beside it showed a dash. `None` withholds what is built on it (null on the wire).
    current_net_worth, _fc_as_of = await _net_worth_as_of_in_base(db, today)

    # Known recurring bills still due before month-end, so the forecast counts the actual
    # lumpy fixed costs (e.g. a mortgage on the 28th) rather than smearing the baseline.
    _fc_month_end = today.replace(day=calendar.monthrange(today.year, today.month)[1])
    # A loan's or a mortgage's instalment among them, as Safe to spend reads it (#2859, item 3; the
    # owner's ruling of 14 November 2026, #2826 APP-6). It is no expense (the cashflow leaves a payment
    # to an own account out), so the expenses and the baseline below leave it out; it leaves the
    # payment accounts, so their balance sets it aside once (`on_payment_accounts`).
    _fc_groups = await recurring_expenses.detect_recurring_expenses(
        db, reference=today, active_only=True, loan_payments=True
    )
    # ONE PRICE PER BILL (#1578): `projected_bill`, as the card's own list and Safe to spend
    # price it — the last amount when it rose, or when the reader keeps a profile for the charge.
    _fc_profiled = {
        (row.key_kind, row.key_value)
        for row in (
            await db.execute(select(SubscriptionProfile.key_kind, SubscriptionProfile.key_value))
        ).all()
    }
    # Not a bill the reader paused or canceled (#2825, TIME-3), until the bank books it again. Its
    # past months stay out of the baseline below all the same: they were a fixed cost, not spending.
    _fc_stopped = await recurring_expenses.stopped_by_reader(db, _fc_groups)
    # Each day until the bank books it (#1608, #2006), as `monthly_recurring` below takes it out of
    # the discretionary baseline. The prices are added exactly; one withheld withholds.
    _fc_upcoming = exact_figures.add(
        (
            recurring_expenses.projected_bill(bill, has_profile=(bill.key_kind, bill.key_value) in _fc_profiled)
            for g in _fc_groups
            if (g.key_kind, g.key_value) not in _fc_stopped
            for bill, _day in recurring_expenses.bills_due(
                g,
                today=today,
                until=_fc_month_end,
                has_profile=(g.key_kind, g.key_value) in _fc_profiled,
                counts=lambda bill: not bill.pays_a_loan,
            )
            if not bill.pays_a_loan
        ),
        base,
    )
    # A lone booking (#2006), a bill counted twice or only waived in (#2656) must not flatter the baseline.
    _fc_monthly_recurring = exact_figures.add(
        (
            None if bill.figures is None else bill.figures.monthly_equivalent
            for g in _fc_groups
            for bill in recurring_expenses.monthly_as_read_whole(g)
            if bill.is_active and bill.next_expected_date is not None and not bill.pays_a_loan
        ),
        base,
    )
    # The recurring credits (#1863): a pay that comes more than once a month adds its paydays still
    # to come, where the usual month holds two and this one may hold three. Only those the income
    # above counts: in the categories it reads, when it reads a set of them.
    _fc_income_rhythms = [
        g
        for g in await recurring_income.detect_recurring_income(db, reference=today)
        if not _income_cat_ids_raw or g.category_id in _income_cat_ids_raw
    ]

    exact = build_forecast_in_base(
        base=base,
        reference=today,
        history=history,
        current_income=current_income,
        current_expenses=current_expenses,
        current_net_worth=current_net_worth,
        upcoming_fixed=_fc_upcoming,
        monthly_recurring=_fc_monthly_recurring,
        baseline_months=6,
        income_rhythms=_fc_income_rhythms,
    )

    # THE CARD'S ANSWER, since the owner's ruling of 2026-08-04: the payment-account balance
    # projected to month end, not net worth. Her two reasons, and the second is the one that
    # settles it -- net worth already has a card, so forecasting it makes one card the other plus
    # time; and "do I make it to the end of the month" is a board question you can act on today
    # where "where am I heading" belongs in a report.
    #
    # Built from the buffer safe-to-spend already computes plus the forecast's own
    # `expected_net_remaining`, so the two cards cannot disagree about what is on the accounts.
    # None rather than zero when the buffer fails: zero is a measurement.
    current_balance: Money | None
    projected_balance: Money | None
    try:
        current_balance, _buffer_trace = await buffer_service.compute_buffer_in_base(db, *conversion)
        # THE PAYMENT ACCOUNTS' SHARE OF THE BILLS (#2826, APP-3): what leaves savings, a broker or
        # a loan is the household's expense, so the projected expenses keep it, but it never leaves
        # the payment accounts. Read as Safe to spend reads it (#2006), the reading weighed over the
        # payment accounts' bills only, so the two cards set the same bills against the buffer; the
        # rest of `upcoming_fixed` is given back. A loan's instalment is counted here and never in
        # `upcoming_fixed` (#2859, item 3), so the difference takes it off the balance: no expense,
        # but it leaves the payment accounts.
        never_reach = await buffer_service.accounts_the_buffer_never_reaches(db)
        # And as Safe to spend reads them, a debit dated ahead that the buffer has already lost
        # pays its bill's day (#2826, APP-7). The projected expenses keep that bill: the month's
        # expenses do not hold the row before its day.
        paid_ahead = await buffer_service.debits_paid_ahead(db, today=today)
        on_payment_accounts = exact_figures.add(
            (
                recurring_expenses.projected_bill(bill, has_profile=(bill.key_kind, bill.key_value) in _fc_profiled)
                for g in _fc_groups
                if (g.key_kind, g.key_value) not in _fc_stopped
                for bill, _day in recurring_expenses.without_paid_ahead(
                    recurring_expenses.bills_due(
                        g,
                        today=today,
                        until=_fc_month_end,
                        has_profile=(g.key_kind, g.key_value) in _fc_profiled,
                        counts=lambda bill: bill.account_id not in never_reach,
                    ),
                    paid_ahead,
                    has_profile=(g.key_kind, g.key_value) in _fc_profiled,
                    base=base,
                )
                if bill.account_id not in never_reach
            ),
            base,
        )
        # The forecast's two balances follow the buffer: a projection built on a figure that could
        # not be converted would be an invented number wearing a projection's clothes. Exact: the
        # buffer plus what the month still brings, an addition that never rounds (#1849).
        projected_balance = (
            None
            if current_balance is None
            or exact.expected_net_remaining is None
            or _fc_upcoming is None
            or on_payment_accounts is None
            else current_balance + exact.expected_net_remaining + (_fc_upcoming - on_payment_accounts)
        )
    except Exception as exc:  # noqa: BLE001 — the card falls back to its own figures, and the failure is logged rather than folded into a None
        logger.warning("Forecast: the buffer behind the month-end projection failed: %s", exc)
        current_balance = None
        projected_balance = None

    return MonthForecastFigures(
        current_net_worth_as_of=_fc_as_of,
        cashflow_filters=cashflow_filters,
        income_basis=income_basis,
        exact=exact,
        conversion=conversion,
        balance=current_balance,
        projected=projected_balance,
    )
