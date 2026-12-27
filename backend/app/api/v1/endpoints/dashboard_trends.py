"""Dashboard trends, goals, history and insights endpoints, exact in the installation's base
(#1849, #1850): each figure is `Money`, each currency's total converted once."""
from __future__ import annotations

import calendar
import logging
import math
from collections.abc import Mapping
from datetime import date, timedelta
from fractions import Fraction

from fastapi import APIRouter, Depends, Query
from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.deps import get_overlay_db as get_db
from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _categories_per_part,
    _eb_account_ids,
    _external_cashflow_filter,
    _net_worth_as_of_in_base,
    _own_ibans,
    _resolve_period_bounds,
)
from app.core.config import get_settings
from app.core.currency_sign import sign_of
from app.core.money import Money, divide, from_minor, to_minor
from app.core.timezone import local_date_of, today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.dashboard import (
    CategoryTrendMonth,
    CategoryTrendMultiItem,
    DashboardInsight,
    IncomeSource,
    NetWorthEntry,
    NetWorthHistoryPoint,
    SavingsGoal,
)
from app.schemas.money import Mixed, money_number
from app.services import (
    account_balances,
    assistant,
    card_balance,
    exact_figures,
    fx,
    money_agg,
    net_worth_entries,
    net_worth_history,
    observed_months,
    salary_cycle,
)

logger = logging.getLogger(__name__)

#: The debits a thirty-day window needs before its largest one can be called large — the floor
#: `insights._large_unusual` keeps for the same judgement (#763).
_LARGE_DEBIT_MIN_ROWS = 12

#: The whole observed months a savings pace needs before it names the month a goal is reached
#: (#1537): the forecast's first floor (#763, `observed_months`), and the floor of one the
#: income-vs-expenses card keeps (#1538).
_GOAL_ESTIMATE_MIN_WHOLE_MONTHS = 1
#: The whole months a savings pace averages at most (#1741): the six before the running one.
_GOAL_PACE_MAX_MONTHS = 6

router = APIRouter()


def _fold(totals: Mapping[str, int | None], conversion: exact_figures.Conversion) -> Money | None:
    """Whole minor units per currency in the base: each currency's total converted once
    (`money_agg._fold`); None where one is unread or has no quote."""
    return money_agg._fold(totals, conversion)


@router.get(
    "/savings-goals",
    response_model=list[SavingsGoal],
    summary="Savings goals progress",
    description="Returns progress, saving pace, required monthly amounts and forecast for all accounts with a savings goal.",
)
async def get_savings_goals(
    db: AsyncSession = Depends(get_db),
) -> list[SavingsGoal]:
    """Progress toward savings goals with pace advice (gap 14)."""
    return await savings_goals_in_base(db, today_local())


async def savings_goals_in_base(db: AsyncSession, today: date) -> list[SavingsGoal]:
    """The goal card's figures on a given day — also what the goal alert and the copilot read (#1337)."""
    from app.models.account_balance_adjustment import AccountBalanceAdjustment

    rows = await db.execute(
        select(Account).where(
            # A goal on an account the reader hid leaves the board with it (#1621).
            Account.counts_in_totals(),
            Account.savings_goal.is_not(None),
        )
    )
    accounts = list(rows.scalars().all())
    if not accounts:
        return []

    # `Account.balance` and `AccountBalanceAdjustment.delta` are in the ACCOUNT's currency;
    # `Account.savings_goal` is a target in the installation's base: each balance is converted
    # before it is set against its goal (#253). EXACT (#1849): the balance and what arrived are
    # their minor-unit twins, each currency's total converted once, a pace and an ask one division
    # rounded once (`fx.to_base(per=...)`, `divide`).
    conversion = await exact_figures.conversion(db)
    base = conversion.base

    # THE PACE IS AN AVERAGE OF WHOLE MONTHS, THE SIX BEFORE THE RUNNING ONE AT MOST (#1741). It was
    # the growth over 183 days divided by 6.0 whatever the account's age, so an account saving
    # 500 a month since 20 July read 250 on 28 September. Each account now averages the whole
    # months it was seen (`observed_months`, as the burn does, #1622): what arrived in them over
    # how many there are. The running month has not ended and counts once it has; a booking dated
    # ahead is in no whole month.
    month_start = today.replace(day=1)
    window_start = month_start
    for _ in range(_GOAL_PACE_MAX_MONTHS):
        window_start = (window_start - timedelta(days=1)).replace(day=1)
    account_ids = [a.id for a in accounts]
    # THE PACE HAS TWO SOURCES, and it used to have one. A manual account grows by hand-typed
    # corrections (the adjustments below); a synced one grows by money arriving, which is a
    # transaction. Reading only the first left every synced goal without a measurable pace —
    # `on_track` null, the card saying it could not tell — on the setup where the history is
    # richest. An account can have both, and they never describe the same euro.
    #
    # Deposits into savings are usually transfers from the reader's own current account, so
    # `is_internal_transfer` is deliberately NOT filtered: excluding those would empty the
    # window it reads. Credits only, matching what the adjustment sum has always counted.
    #
    # What arrived per account and per month ("YYYY-MM"), in the account's currency: one grouped
    # aggregate for all goal accounts, and the corrections bucketed on their local day. A booking
    # is in its OWN currency, which need not be the account's: each currency's sum is converted
    # into the account's before it is added (#1727), or 400 USD arriving on a euro account counted
    # as EUR 400. A currency with no rate makes the month's sum unanswerable (NaN), not zero.
    account_currency = {a.id: money_agg._code(a.currency, base) for a in accounts}
    arrived: dict[str, dict[str, Money | None]] = {acct_id: {} for acct_id in account_ids}

    def _arrive(acct_id: str, month: str, amount: Money | None) -> None:
        held = arrived[acct_id].get(month, from_minor(0, account_currency[acct_id]))
        arrived[acct_id][month] = None if held is None or amount is None else held + amount

    booked_month = func.strftime("%Y-%m", Transaction.booking_date)
    minor = Transaction.amount_minor
    for acct_id, month, currency, total, unread in (
        await db.execute(
            select(
                Transaction.account_id,
                booked_month,
                Transaction.currency,
                func.sum(minor),
                money_agg._unread(minor),
            )
            .where(
                Transaction.account_id.in_(account_ids),
                Transaction.amount > 0,
                Transaction.booking_date >= window_start,
                Transaction.booking_date < month_start,
                Transaction.duplicate_of_id.is_(None),
            )
            .group_by(Transaction.account_id, booked_month, Transaction.currency)
        )
    ).all():
        # Each currency's total converted once into the account's currency (#1849).
        _arrive(acct_id, month, None if unread else fx.to_base(
            from_minor(int(total or 0), money_agg._code(currency, base)),
            account_currency[acct_id],
            conversion.quotes,
            conversion.coin_prices,
        ))
    for acct_id, stamped, delta in (
        await db.execute(
            select(
                AccountBalanceAdjustment.account_id,
                AccountBalanceAdjustment.created_at,
                AccountBalanceAdjustment.delta_minor,
            ).where(
                AccountBalanceAdjustment.account_id.in_(account_ids),
                AccountBalanceAdjustment.delta > 0,
                # A day either side of the window: the column is naive UTC and the months are
                # local, so the local day below decides.
                AccountBalanceAdjustment.created_at >= window_start - timedelta(days=1),
                AccountBalanceAdjustment.created_at < month_start + timedelta(days=1),
            )
        )
    ).all():
        day = local_date_of(stamped)
        if window_start <= day < month_start:
            _arrive(
                acct_id,
                day.strftime("%Y-%m"),
                None if delta is None else from_minor(delta, account_currency[acct_id]),
            )
    # WHERE EACH GOAL ACCOUNT WAS FIRST SEEN, for the pace and `projected_completion` (#1537):
    # its first booking, or the day it was added when that is earlier, because a hand-kept account
    # grows by corrections and may have no booking at all.
    first_booked = dict(
        (
            await db.execute(
                select(Transaction.account_id, func.min(Transaction.booking_date))
                .where(
                    Transaction.account_id.in_(account_ids),
                    Transaction.duplicate_of_id.is_(None),
                )
                .group_by(Transaction.account_id)
            )
        )
        .tuples()
        .all()
    )
    goals: list[SavingsGoal] = []
    for acc in accounts:
        goal = exact_figures.stored(acc.savings_goal_minor, acc.savings_goal, base)
        if goal is None or goal.amount <= 0:
            continue
        own = account_currency[acc.id]
        held = card_balance.measured_money(
            acc.balance_minor, own, acc.manual_account_kind, is_manual=bool(acc.is_manual),
            source=acc.balance_source,
        )
        current = None if held is None else fx.to_base(held, *conversion)
        # With no rate for this account's currency every measured field below is unanswerable,
        # and `progress` would lie loudest of them all: a ring drawn FULL for a goal whose balance
        # nobody could convert. The goal is stored in the base and a calendar is a calendar, so the
        # row keeps its name, its target and its months.
        progress: float | None = None
        if current is not None:
            progress_ratio = min(max(Fraction(current.amount) / Fraction(goal.amount), Fraction(0)), Fraction(1))
            progress = round(float(progress_ratio), 4)

        # ONE WHOLE OBSERVED MONTH BEFORE A MONTH IS NAMED (#1537), AND BEFORE A PACE IS (#1741):
        # one deposit on a ledger three days old named a month where the reader's target goes. The
        # floor is the forecast's first (#763): a month counts once it has ended and the account was
        # already seen on its 1st.
        first_booking = first_booked.get(acc.id)
        added = local_date_of(acc.created_at)
        first_whole = observed_months.first_whole_month_from(
            added if first_booking is None else min(first_booking, added)
        )
        whole_months_seen = (today.year - first_whole.year) * 12 + today.month - first_whole.month

        months_counted = min(_GOAL_PACE_MAX_MONTHS, whole_months_seen)
        since = max(first_whole, window_start).strftime("%Y-%m")
        grown_by = exact_figures.add(
            (total for month, total in arrived[acc.id].items() if month >= since), own
        )
        recent_rate: Money | None = None
        if current is not None and months_counted >= 1 and grown_by is not None and grown_by.amount > 0:
            # Same account, so the same rate — but the pace is compared against `required_monthly`,
            # which is in the base, so it is in the base too: converted and divided in one rounding.
            recent_rate = fx.to_base(grown_by, base, *conversion[1:], per=months_counted)

        months_remaining: int | None = None
        required_monthly: Money | None = None
        missed = False
        if acc.savings_target_date is not None:
            months_remaining = max(
                0,
                (acc.savings_target_date.year - today.year) * 12
                + (acc.savings_target_date.month - today.month),
            )
            if current is not None:
                remaining_amount = goal - current
                if remaining_amount.amount > 0:
                    # THE TARGET MONTH ASKS THE WHOLE REMAINDER NOW (#2825, TIME-6), as an envelope
                    # target does (`budget_envelopes.months_to_target`): dividing by the months left
                    # asked nothing once they were 0, so the card and the alert went silent in the
                    # deadline month and after it.
                    required_monthly = (
                        divide(remaining_amount, months_remaining) if months_remaining > 0 else remaining_amount
                    )
                    missed = acc.savings_target_date < today

        projected_completion: date | None = None
        if (
            recent_rate is not None
            and current is not None
            and recent_rate.amount > 0
            and current.amount < goal.amount
            and whole_months_seen >= _GOAL_ESTIMATE_MIN_WHOLE_MONTHS
        ):
            months_needed = Fraction((goal - current).amount) / Fraction(recent_rate.amount)
            total_months = math.ceil(months_needed)
            y = today.year + (today.month - 1 + total_months) // 12
            m = (today.month - 1 + total_months) % 12 + 1
            projected_completion = date(y, m, 1)

        on_track: bool | None = None
        if missed:
            # A target date passed with money still missing is behind, whatever the pace.
            on_track = False
        elif required_monthly is not None and recent_rate is not None:
            on_track = recent_rate.amount >= required_monthly.amount
        elif required_monthly is not None and required_monthly.amount > 0 and months_counted >= 1 and grown_by is not None:
            on_track = False
        elif current is not None and current.amount >= goal.amount:
            on_track = True

        goals.append(
            SavingsGoal(
                base_currency=base,
                account_id=acc.id,
                name=acc.name,
                current_balance=current,
                goal=goal,
                progress=progress,
                target_date=acc.savings_target_date,
                months_remaining=months_remaining,
                required_monthly=required_monthly,
                recent_monthly_rate=recent_rate,
                projected_completion=projected_completion,
                on_track=on_track,
                unconvertible_currency=None if current is not None else acc.currency,
            )
        )
    return goals




@router.get(
    "/income-sources",
    response_model=list[IncomeSource],
    # The operation keeps the published name of the function that served it until #1849.
    name="get_income_sources",
    summary="Income sources aggregation",
    description=(
        "Every income source (counterparty) for the selected period, sorted by total amount. "
        "`limit` is a transport ceiling, not a top-N: callers draw as many rows as they have "
        "room for and total the whole list."
    ),
)
async def income_sources_in_base(
    from_date: date | None = None,
    to_date: date | None = None,
    # A CEILING, NOT A TOP-N: every consumer SUMS what comes back as the period's income and slices
    # for its own layout, so a cap of 20 made the figure wrong on four screens. A cap is a drawing
    # decision; this is only a bound on the response size, well above any real ledger.
    limit: int = Query(default=1000, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
) -> list[IncomeSource]:
    period_from, period_to = _resolve_period_bounds(from_date=from_date, to_date=to_date)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)

    name_col = func.coalesce(
        Transaction.counterparty_name,
        Transaction.description,
    )

    # THE SAME DEFINITION AS THE BANNER ABOVE IT. This list and `/dashboard/cashflow` sit on one
    # screen — the Kasstromen tab draws the banner from the second and the sources from the first —
    # so they cannot answer different questions. This endpoint carried only two of the five
    # conditions: it dropped internal transfers and excluded categories, but counted a credit on
    # ANY account and any counterparty. A repayment onto a manual credit card therefore arrived as
    # an income source named after the reader's own current account, and the list summed to more
    # than the banner it sat under. Measured on a real ledger: EUR 20.000 apart over eight months,
    # eight monthly card repayments (#642's family, on a data tab rather than in the builder).
    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    filters: list[ColumnElement[bool]] = [
        Transaction.booking_date >= period_from,
        Transaction.booking_date <= period_to,
        Transaction.amount > 0,
        *_external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids),
    ]

    # Sum per (source, currency) in whole minor units (#1849); the sources are lines of the period's
    # income, each currency's total converted once, spread over them in the order of their names
    # (V8, #1999), so every client's sum of them is the KPI's income. Ordering/limiting are Python's.
    conversion = await exact_figures.conversion(db)
    minor = Transaction.amount_minor
    result = await db.execute(
        select(
            name_col.label("name"),
            Transaction.currency.label("currency"),
            func.sum(minor).label("total"),
            func.count().label("cnt"),
            money_agg._unread(minor).label("unread"),
        )
        .where(*filters, Transaction.duplicate_of_id.is_(None))
        .group_by(name_col, Transaction.currency)
    )
    per_name: dict[str | None, dict[str, int | None]] = {}
    counts: dict[str | None, int] = {}
    # A source paid in a currency with no rate keeps its name and its transaction count — those are
    # facts — but its total is withheld, and an unknown total cannot be ranked against known ones:
    # it sorts last.
    withheld: dict[str | None, set[str]] = {}
    for row in result.all():
        code = money_agg._code(row.currency, conversion.base)
        money_agg._add(
            per_name.setdefault(row.name, {}), code, None if row.unread else int(row.total or 0)
        )
        counts[row.name] = counts.get(row.name, 0) + int(row.cnt or 0)
        if not account_balances.converts_to_base(code, *conversion):
            withheld.setdefault(row.name, set()).add(row.currency)
    by_name = money_agg._spread_fold(
        dict(sorted(per_name.items(), key=lambda kv: (kv[0] is None, kv[0] or ""))), conversion
    )
    top = sorted(
        by_name.items(),
        key=lambda kv: (kv[1] is not None, kv[1].amount if kv[1] is not None else 0),
        reverse=True,
    )[:limit]
    return [
        IncomeSource(
            base_currency=conversion.base,
            name=name or "Unknown",
            total=total,
            count=counts[name],
            unconvertible_currencies=sorted(withheld.get(name, ())),
        )
        for name, total in top
    ]




@router.get(
    "/net-worth-history",
    response_model=list[NetWorthHistoryPoint],
    summary="Net worth history",
    description=(
        "All or filtered net worth, sorted by date: the stored snapshots, and before the first "
        "one a point per month end calculated from bookings and dated valuations (`computed`)."
    ),
)
async def get_net_worth_history(
    from_date: date | None = None,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[NetWorthHistoryPoint]:
    """Returns net worth for the history chart: the stored snapshots, each with what was entered
    later, and before the first one the points calculated from dated facts (#1559)."""
    today = today_local()
    rows = await net_worth_history.net_worth_series(
        db, from_date=from_date, to_date=to_date, today=today
    )
    if not rows:
        return []

    # Today's net worth is computed LIVE — a stored snapshot for today can be stale within the
    # day (e.g. after deleting an investment before the next sync). The dashboard headline and
    # /dashboard/networth already do this; the history chart must match them or a same-day view
    # (and a report PDF) shows a stale final point that contradicts the headline.
    include_today = to_date is None or to_date >= today
    # A live point that could not be converted is not appended at all: an unmeasurable day is an
    # absence in the series, and the chart draws an absence as a break rather than as a zero.
    live_today, _live_as_of = (
        await _net_worth_as_of_in_base(db, today) if include_today else (None, None)
    )
    base = await fx.get_base_currency(db)
    # TODAY WITHHELD IS NO POINT (#1719): a snapshot stored earlier today is not today's figure when
    # the live one cannot be measured — the headline shows a dash, so the chart draws none.
    withheld_today = include_today and live_today is None

    points: list[NetWorthHistoryPoint] = []
    saw_today = False

    for row in rows:
        snapshot_day = row.day
        if withheld_today and snapshot_day == today:
            continue
        baseline: Money | None
        if live_today is not None and snapshot_day == today:
            baseline = live_today
            saw_today = True
        else:
            # A day whose figure is withheld stays an absence: the chart breaks over it.
            baseline = row.figure
        points.append(
            NetWorthHistoryPoint(
                base_currency=base, date=snapshot_day, balance=baseline, computed=row.computed
            )
        )

    # No snapshot for today yet: append the live point so the chart's last point matches the
    # dashboard headline (the same live-today override /dashboard/networth uses).
    if live_today is not None and not saw_today:
        points.append(NetWorthHistoryPoint(base_currency=base, date=today, balance=live_today))

    return points


@router.get(
    "/net-worth-entries",
    response_model=list[NetWorthEntry],
    summary="Days net worth gained a leg",
    description=(
        "Days inside the window on which an account, investment, wallet, asset or liability was "
        "recorded for the first time. A change in net worth across such a day is partly a change "
        "in what is being counted, so any surface that states growth over a window has to know."
    ),
)
async def get_net_worth_entries(
    from_date: date,
    to_date: date | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[NetWorthEntry]:
    """Entries into the net-worth total, oldest first.

    Deliberately a SECOND request rather than a field on `/net-worth-history`: that endpoint
    answers with a bare list and four callers read it (the trend card, the phone, the reports tab
    and the report builder), so wrapping it to carry one flag would rewrite all four to say the
    same thing they say now.
    """
    entries = await net_worth_entries.entries_in_window(
        db, from_date=from_date, to_date=to_date or today_local()
    )
    return [
        NetWorthEntry(date=entry.entry_date, leg=entry.leg, count=entry.count)
        for entry in entries
    ]



async def _first_observed_month(db: AsyncSession, year: int) -> int | None:
    """The first month of ``year`` the ledger covers, or None when it covers the whole of it.

    A ZERO THAT MEANS "NOTHING WAS SPENT" AND A ZERO THAT MEANS "THIS MONTH DID NOT EXIST" ARE THE
    SAME NUMBER, and the year ribbon draws them the same way. On a ledger that starts in August a
    reader sees eleven empty cells and a full one, which reads as a household that spent nothing
    for most of the year rather than as an app that has been installed for three days.

    The line is drawn on the EARLIEST TRANSACTION OF ALL, not on the category's own. A category
    with no spending in March is a real zero and must stay one — that is a fact about the reader.
    A March before any transaction existed is a fact about the ledger, and only the ledger as a
    whole can tell them apart.

    None means "the whole year is covered", which is the ordinary case and the one that needs no
    marking: either the ledger reaches back before January or it holds nothing at all.
    """
    # Of the accounts that count (#1621): a hidden account's first booking measured nothing the
    # ribbon draws, so the months before the rest of the ledger stay unobserved.
    earliest = (
        await db.execute(
            select(func.min(Transaction.booking_date)).where(Account.booking_counts_in_totals())
        )
    ).scalar_one_or_none()
    if earliest is None or earliest.year < year:
        return None
    if earliest.year > year:
        # A year entirely before the ledger begins. Every cell is unobserved; the endpoint returns
        # no rows at all in that case, so this is the belt to that braces.
        return 13
    return earliest.month


def _last_elapsed_month(year: int) -> int:
    """The last month of ``year`` that has actually happened, 1-12.

    A YEAR TOTAL MAY NOT COUNT TIME THAT HAS NOT PASSED. Both trend endpoints below looped
    ``range(1, 13)`` with no upper bound, so a transaction booked in November was summed into the
    year total in September — and the card that draws them knows better: it computes
    ``firstFutureMonth`` from today's clock and hatches the months after it. One card said, in one
    glance, that September onward had not happened and that November's spending was in the total.

    Measured on 7 September 2026: one seeded booking dated 18 November made a category's year total
    1,235,682.86 where the elapsed year held 1,114.97, and it produced the card's entire "+53,944%"
    headline. The row was a fixture, but the shape is not — a bank sends future value dates, a
    standing order arrives dated forward, and a transaction can be typed with any date.

    A PAST year is fully elapsed and keeps all twelve months; a FUTURE year has none. This is the
    same rule ``spend-pulse``'s ``coveredDays`` and the annual report's ``measured_to`` already
    apply — a figure rests on the time it can actually speak for.
    """
    today = today_local()
    if year < today.year:
        return 12
    if year > today.year:
        return 0
    return today.month


@router.get(
    "/category-trend",
    response_model=list[CategoryTrendMonth],
    summary="Category trend per month",
    description="Monthly totals for one category over the specified year.",
)
async def get_category_trend(
    category_id: str = Query(...),
    year: int = Query(..., ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
) -> list[CategoryTrendMonth]:
    """Monthly expenses for one category, 12 months."""
    base, months = await _category_spend_by_month(db, year)
    zero = from_minor(0, base)
    return [
        CategoryTrendMonth(
            base_currency=base, month=mo, total=months.get(mo, {}).get(category_id, zero)
        )
        for mo in range(1, 13)
    ]


async def _category_spend_by_month(
    db: AsyncSession, year: int
) -> tuple[str, dict[int, dict[str | None, Money | None]]]:
    """The base, and per elapsed month of `year` each category's money out in it: split-aware (a
    part counts in its own category), each currency's total converted once (#1849); None where a
    currency has no quote. One statement for the year (`category_totals_in_base_by_month`), each
    month what the month's own rows give, nothing rounded. A month without spending is absent.

    THE MONTH WE ARE IN IS ONLY ELAPSED UP TO TODAY: a booking dated into the rest of this month
    is in no cell and no year total, or it is the current side of the card's year-over-year
    comparison. A finished month is untouched — its calendar end has already passed."""
    conversion = await exact_figures.conversion(db)
    last = _last_elapsed_month(year)
    if not last:
        return conversion.base, {}
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    kpi_scope = _external_cashflow_filter(await _eb_account_ids(db), await _own_ibans(db))
    by_month = await money_agg.category_totals_in_base_by_month(
        db,
        [
            Transaction.booking_date >= date(year, 1, 1),
            Transaction.booking_date
            <= min(date(year, last, calendar.monthrange(year, last)[1]), today_local()),
            # MONEY OUT, AS THE MULTI-CATEGORY TREND BESIDE IT COUNTS IT (#1336): with `absolute` a
            # refund's magnitude was summed as spend — 180 where the multi-trend said 150.
            Transaction.amount < 0,
            # THE KPI'S OWN SCOPE (#1336, the owner's ruling: the same accounts as the KPI,
            # everywhere): linked accounts only, no transfer to an own IBAN, no internal transfer,
            # no duplicate, nothing left out one by one (#458, #604). A category left out of the
            # totals is left out PER PART (#1707): by `excluded_category_ids` below and not on the
            # parent row, so a part filed here under a left-out parent counts.
            *kpi_scope,
        ],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_cat_ids,
    )
    return conversion.base, {int(month[5:]): totals for month, totals in by_month.items()}




@router.get(
    "/multi-category-trend",
    response_model=list[CategoryTrendMultiItem],
    summary="Multiple category trends",
    description="Every expense category with monthly totals for the specified year, largest first.",
)
async def get_multi_category_trend(
    year: int = Query(..., ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
) -> list[CategoryTrendMultiItem]:
    """Every expense category with 12-month data for the specified year, largest first.

    Both this line and the route's `description` said "top 10" until #514, and the cap they
    describe was taken out with the note below — the drawing limit belongs to the card, which
    reads the whole list for its year total and its share sentence. A published description is
    read by whoever writes against the API, so it went out in the OpenAPI document too.
    """
    base, by_month = await _category_spend_by_month(db, year)
    by_cat: dict[str, dict[int, Money | None]] = {}
    for mo, totals in by_month.items():
        for cid, total in totals.items():
            if cid is not None:
                by_cat.setdefault(str(cid), {})[mo] = total

    if not by_cat:
        return []

    cat_rows = (
        await db.execute(
            select(Category.id, Category.name, Category.color)
            .where(Category.id.in_(list(by_cat.keys())))
        )
    ).all()
    cat_meta: dict[str, tuple[str, str | None]] = {
        str(r.id): (str(r.name), r.color) for r in cat_rows
    }

    # EVERY CATEGORY, ORDERED — the drawing limit belongs to the card, whose year total and share
    # sentence ("Rent alone is 45%") are about the whole year, not a top ten.
    #
    # AND A TIE IS BROKEN ON THE ID (#514), the same tiebreak `/dashboard/categories` applies, so
    # the card's `rows.slice(0, VISIBLE_ROWS)` never picks between equal totals by fill order. A
    # year a missing quote withholds ranks after every measured one.
    zero = from_minor(0, base)
    yearly_totals = {cid: exact_figures.add(months.values(), base) for cid, months in by_cat.items()}
    ordered_cats = sorted(
        by_cat,
        key=lambda c: (yearly_totals[c] is None, -(yearly_totals[c] or zero).amount, c),
    )

    # WHICH CELLS ARE A MEASUREMENT AND WHICH ARE ONLY A ZERO. Read once for the whole answer:
    # it is a property of the ledger, not of a category, so a row cannot disagree with its
    # neighbour about when the history began.
    observed_from = await _first_observed_month(db, year)

    result: list[CategoryTrendMultiItem] = []
    for cid in ordered_cats:
        name, color = cat_meta.get(cid, (cid, None))
        months = [by_cat[cid].get(mo, zero) for mo in range(1, 13)]
        result.append(CategoryTrendMultiItem(
            base_currency=base,
            category_id=cid,
            category_name=name,
            color=color,
            months=months,
            observed_from_month=observed_from,
        ))
    return result




@router.get(
    "/insights",
    response_model=list[DashboardInsight],
    summary="Natural language insights",
    description="3–5 insights derived from transaction data.",
)
async def get_insights(
    db: AsyncSession = Depends(get_db),
) -> list[DashboardInsight]:
    """Pure-Python rules that convert transaction patterns into text insights."""
    from app.core.constants import CAT_SALARY

    today = today_local()
    month_start = today.replace(day=1)
    prev_month_end = month_start - timedelta(days=1)
    prev_month_start = prev_month_end.replace(day=1)

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    # EVERY PILL COUNTS WHAT THE KPI COUNTS (#1336): `positive_month` used these filters and the
    # category and merchant windows below carried their own — a hand-kept account and a transfer to
    # an own IBAN counted, and one left-out booking raised a pill saying "200 % above average".
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids)

    # EVERY FIGURE BELOW IS IN THE BASE, and every sentence writes the base's sign (#1849): each
    # currency's total converted once, an average or a threshold kept exact as a fraction, and an
    # average that is printed rounded once.
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    sign = sign_of(base)

    insights: list[DashboardInsight] = []

    p_income = await money_agg.sum_amount_in_base(
        db,
        [
            Transaction.booking_date >= prev_month_start,
            Transaction.booking_date <= prev_month_end,
            Transaction.amount > 0,
            *cashflow_filters,
        ],
        *conversion,
    )
    p_expense = await money_agg.sum_amount_in_base(
        db,
        [
            Transaction.booking_date >= prev_month_start,
            Transaction.booking_date <= prev_month_end,
            Transaction.amount < 0,
            *cashflow_filters,
        ],
        *conversion,
        absolute=True,
    )
    p_cashflow = exact_figures.difference(p_income, p_expense)
    if p_cashflow is not None and p_cashflow.amount > 0:
        month_name = prev_month_end.strftime("%B %Y")
        insights.append(DashboardInsight(
            base_currency=base,
            id=f"positive_month_{prev_month_end.year}_{prev_month_end.month}",
            type="positive_month",
            text=f"Positive month in {month_name}: +{sign}{p_cashflow.amount:,.0f} net",
            severity="positive",
            value=money_number(p_cashflow),
            params={
                "year": prev_month_end.year,
                "month": prev_month_end.month,
                "amount": money_number(p_cashflow),
            },
        ))

    # Historical spend per (category, calendar month) over the three whole calendar months before
    # this one, split-aware; a category only contributes a month to its list when it had spending
    # that month.
    #
    # WHOLE MONTHS, AND ONLY MONTHS THE LEDGER REACHES FROM THEIR 1ST (#1568): a sliver of a month
    # entered the average as a month and raised the pill. The observed-month rule is the one
    # Insights and the KPI band's floor use (#1538), read from its one home (`observed_months`,
    # #1781) on the pill's own filters rather than spelled here a second time.
    first_whole = await observed_months.first_whole_month(
        db, [*cashflow_filters, Transaction.booking_date <= today]
    )
    hist_from = month_start
    for _ in range(3):
        hist_from = (hist_from - timedelta(days=1)).replace(day=1)
    # Per part (#1707): the left-out categories go to the sum, not on the parent. Each month's
    # categories are its spend spread over them, the figure Insights prints (V8, #1999).
    spend_scope = [Transaction.amount < 0, *_categories_per_part(cashflow_filters)]
    hist_months = (
        await money_agg.category_totals_in_base_by_month(
            db,
            [
                Transaction.booking_date >= max(hist_from, first_whole),
                Transaction.booking_date < month_start,
                *spend_scope,
            ],
            *conversion,
            absolute=True,
            excluded_category_ids=excluded_cat_ids,
            spread=True,
        )
        if first_whole is not None
        else {}
    )
    hist: dict[str, list[Money | None]] = {}
    for _month, month_totals in sorted(hist_months.items()):
        for cid, total in month_totals.items():
            if cid is not None:
                hist.setdefault(str(cid), []).append(total)

    cur_month_totals = await money_agg.category_totals_in_base(
        db,
        [Transaction.booking_date >= month_start, Transaction.booking_date <= today, *spend_scope],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_cat_ids,
        spread=True,
    )

    # A DEVIATION IS JUDGED ON THE EXACT AVERAGE, a fraction of the months' totals; the average a
    # sentence prints is it rounded once (`divide`). A month a missing quote withholds is no month
    # anything can be judged against.
    deviating: list[tuple[str, Money, Fraction, Money]] = []
    for cid_key, current in cur_month_totals.items():
        months_seen = hist.get(str(cid_key), [])
        held = exact_figures.add(months_seen, base)
        if cid_key is None or current is None or held is None or len(months_seen) < 2:
            continue
        avg = Fraction(held.amount) / len(months_seen)
        if avg > 0 and Fraction(current.amount) > avg * Fraction(115, 100):
            deviating.append((str(cid_key), current, avg, divide(held, len(months_seen))))

    if deviating:
        # A TIE IS BROKEN ON THE ID (#514): only two of the deviating categories are rendered.
        deviating.sort(key=lambda x: (-(Fraction(x[1].amount) / x[2]), x[0]))
        shown = deviating[:2]
        # THE NAMES ARE FETCHED FOR THE ROWS THAT ARE RENDERED. This asked for the first two
        # categories DISCOVERED while rendering the two with the highest RATIO. With three
        # deviating categories those are different rows, `cat_names.get(cid, cid)` fell through to
        # its own fallback, and the insight read "c_dev_c 90% above average this month" — a raw
        # category id in the sentence where the category's name belongs.
        cat_name_rows = (
            await db.execute(
                select(Category.id, Category.name).where(
                    Category.id.in_([cid for cid, *_figures in shown])
                )
            )
        ).all()
        cat_names = {str(r.id): str(r.name) for r in cat_name_rows}
        for cid, current, avg, avg_shown in shown:
            name = cat_names.get(cid, cid)
            pct = round((Fraction(current.amount) / avg - 1) * 100)
            insights.append(DashboardInsight(
                base_currency=base,
                id=f"avg_deviation_{cid}_{today.year}_{today.month}",
                type="avg_deviation",
                text=(
                    f"{name} {pct}% above average this month "
                    f"({sign}{current.amount:,.0f} vs {sign}{avg_shown.amount:,.0f})"
                ),
                severity="warning",
                value=money_number(current),
                params={
                    "category": name,
                    # THE ID TRAVELS WITH THE NAME (#912). `name` is the DATABASE name, English on
                    # every install because that is what the seeded categories are called, and the
                    # client cannot look up a translation it was never given the key for. `text`
                    # above is a whole English sentence and is a separate problem; this at least
                    # lets the pill that renders `params` say the category in the reader's word.
                    "category_id": cid,
                    "pct": pct,
                    "current": money_number(current),
                    "avg": money_number(avg_shown),
                },
            ))

    thirty_days_ago = today - timedelta(days=30)
    debit_total = await money_agg.sum_amount_in_base(
        db,
        [
            Transaction.booking_date >= thirty_days_ago,
            Transaction.booking_date <= today,
            Transaction.amount < 0,
            *cashflow_filters,
        ],
        *conversion,
        absolute=True,
    )
    large_q = select(Transaction).where(
        Transaction.booking_date >= thirty_days_ago,
        Transaction.booking_date <= today,
        Transaction.amount < 0,
        *cashflow_filters,
    )
    window_debits = (await db.execute(large_q)).scalars().all()
    # A "LARGE" NEEDS A NORMAL, AND A NORMAL NEEDS ROWS (#763). Six debits over three days made the
    # largest of them "Large debit: € 43 at ALBERT HEIJN" every time — the threshold is twice a
    # thirty-day daily average that three days of a new ledger cannot be. The floor is the one
    # `insights._large_unusual` already keeps for the same judgement: twelve debits in the window.
    if (
        debit_total is not None
        and debit_total.amount > 0
        and len(window_debits) >= _LARGE_DEBIT_MIN_ROWS
    ):
        # Twice the daily average, exactly. `Transaction.amount` is native and a WHERE clause cannot
        # compare a column with a Python-side quote: the window's debits (30 days of one person's)
        # are judged in Python, each at its exact value in the base, or a 10,000 HUF debit would be
        # judged against a EUR 40 threshold. A row's own amount is its currency total, converted
        # once where it is published.
        largest = Fraction(debit_total.amount) * 2 / 30
        large_txn: Transaction | None = None
        published: Money | None = None
        for debit_row in window_debits:
            code = (debit_row.currency or base).upper()
            debit = exact_figures.stored(debit_row.amount_minor, debit_row.amount, code)
            ratio = None if debit is None else fx.base_ratio(code, *conversion)
            if debit is None or ratio is None:
                # Whether this one is the largest is exactly what cannot be established, so it is
                # dropped on purpose (the daily average is then unanswerable too: the pill is silent).
                continue
            exact = abs(Fraction(debit.amount)) * ratio
            if exact > largest:
                largest, large_txn = exact, debit_row
                published = fx.to_base(from_minor(abs(to_minor(debit)), code), *conversion)
        if large_txn is not None and published is not None:
            name = large_txn.counterparty_name or large_txn.description or "Unknown"
            insights.append(DashboardInsight(
                base_currency=base,
                id=f"large_debit_{large_txn.id}",
                type="large_debit",
                text=f"Large debit: {sign}{published.amount:,.0f} at {name[:40]}",
                severity="warning",
                value=money_number(published),
                params={
                    "amount": money_number(published),
                    "name": name[:40],
                },
            ))

    # THE DAY BALANCE DETECTED, not the day it was configured with (#130). `SALARY_DAY` is a
    # default of 25 that nobody edits; `salary_cycle.resolve_anchor` turns history into the day the
    # salary actually lands and falls back to the setting when there is not enough of it, as every
    # other reader of this figure does.
    settings = get_settings()
    salary_day_auto = getattr(settings, "SALARY_DAY_AUTO", True)
    salary_day, salary_window = await salary_cycle.resolve_anchor(
        db,
        salary_day=getattr(settings, "SALARY_DAY", 25),
        salary_detect_window=getattr(settings, "SALARY_DETECT_WINDOW_DAYS", 5),
        salary_day_auto=salary_day_auto,
        today=today,
    )
    # NOBODY OBSERVED THE DAY, SO NOTHING CAN BE LATE FOR IT (#763). In auto mode `resolve_anchor`
    # falls back to the configured 25 until the detector has enough months to commit, so a fresh
    # install past the 25th with no salary row yet was told its salary was "3 working days" late —
    # a claim about a payment, made from a default. The day counts only when it was DETECTED, or
    # when the reader pinned it themselves (auto off), which is the reader saying it.
    day_is_known = not salary_day_auto or (
        await salary_cycle.detect_salary_profile(db, today=today)
    ).detected
    if day_is_known and salary_day and salary_day > 0:
        last_day = calendar.monthrange(today.year, today.month)[1]
        expected = today.replace(day=min(int(salary_day), last_day))
        # And the window before the day (#2012): a salary due on the 1st that booked on the 31st is
        # this month's, as `salary_cycle.effective_anchor` reads it.
        since = min(month_start, expected - timedelta(days=salary_window))
        salary_q = (
            select(Transaction)
            .where(
                Transaction.booking_date >= since,
                Transaction.booking_date <= today,
                Transaction.category_id == CAT_SALARY,
                Transaction.amount > 0,
                Transaction.duplicate_of_id.is_(None),
                # Received on an account that counts (#1621): a salary paid into one the reader
                # hid is in no figure, so it has not arrived for any of them.
                Account.booking_counts_in_totals(),
            )
            .order_by(Transaction.booking_date.desc())
            .limit(1)
        )
        last_salary = (await db.execute(salary_q)).scalars().first()
        if last_salary is None and today >= expected:
            days_late = (today - expected).days
            weekdays_late = sum(
                1 for d in range(days_late)
                if (expected + timedelta(days=d + 1)).weekday() < 5
            )
            if weekdays_late >= 3:
                insights.append(DashboardInsight(
                    base_currency=base,
                    id=f"salary_delay_{today.year}_{today.month}",
                    type="salary_delay",
                    text=f"Salary not yet received ({weekdays_late} working days after expected date)",
                    severity="warning",
                    value=weekdays_late,
                    params={"days": weekdays_late},
                ))

    # A habitual merchant where this month's spend is far above its usual level. Summed per
    # (merchant, month, currency) in whole minor units, each currency's total converted once into
    # the base (#1849); exact merchant names are kept as keys so the current→historical lookup
    # below is preserved. The same whole months as the pill above (#1568, #1781).
    merchant_from = month_start if first_whole is None else max(hist_from, first_whole)
    spent = func.abs(Transaction.amount_minor)
    spent_sums = (func.sum(spent).label("total"), money_agg._unread(spent).label("unread"))
    hist_m_q = (
        select(
            Transaction.counterparty_name,
            extract("month", Transaction.booking_date).label("mo"),
            Transaction.currency,
            *spent_sums,
        )
        .where(
            Transaction.booking_date >= merchant_from,
            Transaction.booking_date < month_start,
            Transaction.amount < 0,
            Transaction.counterparty_name.is_not(None),
            Transaction.counterparty_name != "",
            *cashflow_filters,
        )
        .group_by(Transaction.counterparty_name, "mo", Transaction.currency)
    )
    hist_by: dict[tuple[str, int], dict[str, int | None]] = {}
    for row in (await db.execute(hist_m_q)).all():
        money_agg._add(
            hist_by.setdefault((str(row.counterparty_name), int(row.mo)), {}),
            money_agg._code(row.currency, base),
            None if row.unread else int(row.total or 0),
        )
    hist_merch: dict[str, list[Money | None]] = {}
    for (name, _mo), totals in hist_by.items():
        hist_merch.setdefault(name, []).append(_fold(totals, conversion))

    cur_m_q = (
        select(Transaction.counterparty_name, Transaction.currency, *spent_sums)
        .where(
            Transaction.booking_date >= month_start,
            Transaction.booking_date <= today,
            Transaction.amount < 0,
            Transaction.counterparty_name.is_not(None),
            Transaction.counterparty_name != "",
            *cashflow_filters,
        )
        .group_by(Transaction.counterparty_name, Transaction.currency)
    )
    cur_by: dict[str, dict[str, int | None]] = {}
    for row in (await db.execute(cur_m_q)).all():
        money_agg._add(
            cur_by.setdefault(str(row.counterparty_name), {}),
            money_agg._code(row.currency, base),
            None if row.unread else int(row.total or 0),
        )

    # name, current, the exact average, the exact ratio, the average as printed
    spike: tuple[str, Money, Fraction, Fraction, Money] | None = None
    usual_floor, month_floor = (assistant.base_threshold(n, conversion).amount for n in (25, 75))
    for name, totals in cur_by.items():
        months = hist_merch.get(name)
        if not months or len(months) < 2:
            continue  # not a habitual merchant → one-offs are covered by large_debit
        current = _fold(totals, conversion)
        held = exact_figures.add(months, base)
        if current is None or held is None:
            # A merchant billing in a currency with no quote cannot be said to have spiked or not.
            continue
        avg = Fraction(held.amount) / len(months)
        # The noise floors are the same money on every base, as `insights`' are (#2117).
        if avg < usual_floor or current.amount < month_floor:
            continue  # ignore noise-level merchants
        ratio = Fraction(current.amount) / avg
        if ratio < Fraction(5, 2):
            continue
        if spike is None or Fraction(current.amount) - avg > Fraction(spike[1].amount) - spike[2]:
            spike = (name, current, avg, ratio, divide(held, len(months)))

    if spike is not None and len(insights) < 5:
        s_name, s_current, _avg, s_ratio, s_avg = spike
        ratio_shown = round(float(s_ratio), 1)
        insights.append(DashboardInsight(
            base_currency=base,
            id=f"merchant_spike_{today.year}_{today.month}",
            type="merchant_spike",
            text=f"You spent {float(s_ratio):.1f}× your usual at {s_name[:40]} "
                 f"({sign}{s_current.amount:,.0f} vs {sign}{s_avg.amount:,.0f})",
            severity="warning",
            value=ratio_shown,
            params={
                "name": s_name[:40],
                "ratio": ratio_shown,
                "current": money_number(s_current),
                "avg": money_number(s_avg),
            },
        ))


    # Fold the deterministic insights engine's NET-NEW signals into this same feed so the
    # dashboard pills surface them too. Only the kinds with no rule-based equivalent above
    # (price creep, new/dormant subscriptions, subscription creep, double charges) are taken —
    # large/unusual and category deviation are already covered by large_debit / avg_deviation.
    try:
        from app.services import insights as insights_service

        new_kinds = {"price_creep", "new_recurring", "dormant_recurring", "subscription_creep", "duplicate_charge"}
        sev_map = {"critical": "warning", "warning": "warning", "notice": "info", "info": "info"}
        def amount(evidence: Mapping[str, object], key: str, name: str) -> dict[str, Mixed]:
            """An amount of the engine's evidence, its float read once onto the base's grid; one it
            withholds leaves its key out, never a 0."""
            shown = exact_figures.read(evidence.get(key), base)
            return {} if shown is None else {name: money_number(shown)}

        discovered: list[DashboardInsight] = []
        for ins in await insights_service.detect_insights(db, reference=today, limit=10):
            if ins.kind not in new_kinds:
                continue
            ev = ins.evidence
            params: dict[str, str | Mixed | int]
            if ins.kind in ("new_recurring", "dormant_recurring"):
                params = {"name": ins.merchant or "?", **amount(ev, "monthly", "monthly")}
            elif ins.kind == "subscription_creep":
                params = {"count": int(ev.get("count") or 0), **amount(ev, "monthly_total", "monthly")}
            elif ins.kind == "duplicate_charge":
                params = {"name": ins.merchant or "?", **amount(ev, "amount", "amount")}
            else:  # price_creep
                # nan-ok: an insight metric (a percentage), not money.
                params = {"name": ins.merchant or "?", "pct": ins.metric or 0.0,
                          **amount(ev, "annual_impact", "annual")}
            discovered.append(DashboardInsight(
                base_currency=base,
                id=ins.id, type=ins.kind, text=ins.detail,
                severity=sev_map.get(ins.severity, "info"), value=ins.metric, params=params,
            ))
    except Exception:  # noqa: BLE001 — a failing engine must never break the dashboard
        logger.warning("Insights engine failed; dashboard insights degraded.", exc_info=True)
        discovered = []

    return (discovered[:5] + insights)[:9]
