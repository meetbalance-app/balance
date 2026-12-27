"""
Derived dashboard notifications (read-only).

Produces a list of :class:`~app.schemas.dashboard.Alert` from three sources:

  * **budget_overrun** — category spending in the current month relative to the
    configured monthly budget (warning from 90%, critical from 100%).
  * **low_balance** — payment accounts with a balance below the threshold
    (``LOW_BALANCE_THRESHOLD``; 0 = off).
  * **sync_error** — token expiry and sync/account errors from the supplied
    :class:`~app.schemas.dashboard.SyncStatus`.

Purely derived — no write actions, no extra table. Called by
``GET /api/v1/dashboard/alerts``.

THE MONEY DECISIONS ARE MADE IN WHOLE MINOR UNITS OF THE BASE (#1849, ADR-0045). A balance against
its threshold, a debit against the large-debit line, a category's spend against 90 % and 100 % of
its budget, spend plus what is still planned against 110 %: each compares `Money` in the
installation's base, the percentage lines as ``spend × 100`` against ``budget × line``. The
thresholds are amounts in the base (plan #1811, point 7): an account's own is its `_minor` twin,
``LOW_BALANCE_THRESHOLD`` and ``LARGE_DEBIT_THRESHOLD`` are read as `Money` once. A balance or a
debit in another currency is converted once (`fx.to_base`), and one no quote converts is not
compared. An alert carries the `Money` it decided on (#1850); its percentage is a ratio of the
numbers those send, as before, so a fingerprint an acknowledgement holds does not move.
`test_alerts_parity.py` names every decision that changed.
"""
from __future__ import annotations

import hashlib
import json
import os
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.constants import PAYMENT_SERVICE_KIND
from app.core.money import (
    CurrencyMismatchError,
    Money,
    divide,
    from_minor,
    to_minor,
)
from app.core.month_bounds import month_bounds_inclusive
from app.core.timezone import today_local
from app.data.shipped_categories import english_name
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.transaction import Transaction
from app.schemas.dashboard import Alert, SyncStatus
from app.schemas.money import Mixed, money_number
from app.services import (
    backup_health,
    backup_recovery_key,
    budget_envelopes,
    budget_planned,
    budget_rollover,
    card_balance,
    disk_space,
    exact_figures,
    fx,
    money_agg,
    month_catch_up,
    same_booking,
    sync_service,
)

_BUDGET_WARN_PCT = 90.0
_BUDGET_CRITICAL_PCT = 100.0
# Pace alert: the spend so far plus the charges still planned this month would land above this %
# of budget — while you're still below the overrun line, so the two alerts never fire for the same
# category at the same time. No day floor: the projection adds known charges, not a run-rate (#1044).
_PACE_PROJECTED_PCT = 110.0
_GOAL_RISK_CRITICAL_PACE_PCT = 80.0
# Subscription cancel-by nudge: warn within this window before the deadline,
# critical once it is this close.
NOTICE_WINDOW_DAYS = 45
_NOTICE_CRITICAL_DAYS = 7


def _month_bounds(reference: date) -> tuple[date, date]:
    # Inclusive last-day convention (booking_date <= last). Single source: core.month_bounds.
    return month_bounds_inclusive(reference)


class _BudgetSpendRow:
    """One category's spend for the budget alerts, aggregated once for both passes.

    ``spent_full`` is the month's total as the board counts it (``booking_date <= period_to``,
    and never past today: the board's spend filters stop there, #1578) used by the overrun pass;
    ``spent_to_ref`` is the run-rate cutoff total (``booking_date <= reference``) used by the
    pace pass. With ``reference`` today the two are equal; the split keeps the result
    byte-identical for any historical ``reference``. Each is `Money` in the base, ``None`` where
    withheld (#1849).
    """

    __slots__ = ("category_id", "category_name", "budget", "spent_full", "spent_to_ref")

    def __init__(
        self,
        category_id: str,
        category_name: str,
        budget: Money | None,
        spent_full: Money | None,
        spent_to_ref: Money | None,
    ) -> None:
        self.category_id = category_id
        self.category_name = category_name
        self.budget = budget
        self.spent_full = spent_full
        self.spent_to_ref = spent_to_ref


def _pct(part: Money, whole: Money) -> float:
    """`part` as a percentage of `whole`: a ratio of the numbers the alert sends, as it always was."""
    return money_number(part) / money_number(whole) * 100


def _negated(total: Money | None) -> Money | None:
    return None if total is None else from_minor(-to_minor(total), total.currency)


def _magnitude(figure: Money) -> Money:
    return from_minor(abs(to_minor(figure)), figure.currency)


def _in_base(
    minor: int | None,
    currency: str | None,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None,
) -> Money | None:
    """An amount's twin, in its own currency (a row without one is in the base, as the triggers
    read it), converted into the base once; None where there is no twin, no ISO code or no quote."""
    if minor is None:
        return None
    try:
        amount = from_minor(minor, (currency or base).upper())
    except ValueError:
        return None
    return fx.to_base(amount, base, quotes, coin_prices)


def _below(part: Money, whole: Money, pct: float) -> bool:
    """``part`` under ``pct`` % of ``whole``, in whole minor units of one currency: no quotient."""
    if part.currency != whole.currency:
        raise CurrencyMismatchError(f"{part.currency} against {whole.currency} is no share")
    return to_minor(part) * 100 < to_minor(whole) * Fraction(pct)


async def _load_budget_spend(
    session: AsyncSession, reference: date
) -> tuple[list[_BudgetSpendRow], dict[str, Money | None]]:
    """Aggregate per-category spend + load the month's envelopes ONCE.

    Both budget passes (overrun + pace) need the same Category⋈Transaction sum-per-category and
    the same board month. Running them once here halves the work on the frequently-polled
    ``/dashboard/alerts`` endpoint. Returns the per-category rows and the
    effective-budget map (envelope carry-over + this month's allocation) the dashboard also uses.
    """
    from app.services import budget_envelopes, budget_rollover

    period_from, period_to = _month_bounds(reference)
    # THE SAME WINDOW THE BOARD READS (#1020), AND IN THE RUNNING MONTH IT ENDS TODAY (#1578): the
    # bound is in the spend filters below, which the board reads too, so a booking dated ahead — a
    # bank's scheduled debit, a standing order arriving pre-booked — counts on both from its own
    # day. `spent_to_ref` below is still the run-rate cut for the pace pass.

    # FX-aware, split-aware spend per envelope, each branch one figure as on the board (#1999). Two
    # passes: the board's month total (overrun) and the run-rate cutoff (pace).
    # NET, WITH THE SIGN, like the board's Spent (#1236), so the alert and the row say one number.
    base_conditions = [
        Transaction.booking_date >= period_from,
        Transaction.booking_date <= period_to,
        # Same cashflow exclusions as the budget envelope (internal transfers / own-account
        # transfers / excluded categories), so the overspend/pace alert spend equals the
        # envelope's Spent and the dashboard's category spend for EnableBanking-account spend.
        *budget_envelopes._cashflow_spend_filters(categories_per_part=True),
    ]
    # Excluded categories per split part, as the envelope counts them (#1342).
    excluded = await budget_envelopes.cashflow_excluded_category_ids(session)
    conversion = await exact_figures.conversion(session)
    base = conversion.base

    # THE BOARD'S OWN CATEGORIES, AND THE BOARD'S OWN BRANCHES (#1255): an alert on a row the board
    # does not show, or on a figure it does not print, is the two-figures defect of #1020.
    # ORDERED, BECAUSE THIS ORDER IS READ (#514): two overruns of the same severity and kind tie in
    # `detect_alerts`' own stable sort, and the digest keeps `alerts[:3]` and the alert e-mail
    # prints them in this order.
    board = sorted(await budget_rollover.board_categories(session), key=lambda c: (c.name, c.id))
    budgeted = [
        (c.id, english_name(c.id, c.name), exact_figures.stored(c.monthly_budget_minor, c.monthly_budget, base))
        for c in board
    ]
    subtrees = await budget_envelopes.board_subtrees(session, [c.id for c in board])
    full_per_envelope = await money_agg.category_totals_in_base(
        session, base_conditions, *conversion, excluded_category_ids=excluded, branches=subtrees
    )
    to_ref_per_envelope = await money_agg.category_totals_in_base(
        session, [*base_conditions, Transaction.booking_date <= reference], *conversion,
        excluded_category_ids=excluded, branches=subtrees,
    )
    full_by_cat = {str(cid): _negated(total) for cid, total in full_per_envelope.items()}
    to_ref_by_cat = {str(cid): _negated(total) for cid, total in to_ref_per_envelope.items()}
    zero = from_minor(0, base)
    rows = [
        _BudgetSpendRow(
            category_id=cat_id,
            category_name=name,
            budget=budget,
            spent_full=full_by_cat.get(cat_id, zero),
            spent_to_ref=to_ref_by_cat.get(cat_id, zero),
        )
        for cat_id, name, budget in budgeted
        if cat_id in full_by_cat
    ]
    if not rows:
        return [], {}

    # THE SAME EFFECTIVE BUDGET THE BOARD SHOWS: the DERIVED opening plus this month's assignment
    # (#1020) — the running balance in `budget_rollover` is what the reader sees, not the stored
    # `opening_balance` column.
    # ON THE 1ST AS WELL (#1578): a month without a row is read at the standing budget, as the
    # board draws it (`board_with_standing_budgets`, #1334), so the ceiling keeps the carry-over
    # before the board's GET writes the month's rows. The opening and the assignment are each read
    # onto the base's grid once and added.
    month_key = budget_envelopes.month_key_for_date(period_from)
    board_month = await budget_rollover.board_with_standing_budgets(
        session, month_key=month_key, conversion=conversion
    )
    effective_by_cat: dict[str, Money | None] = {}
    for row in rows:
        if (month := board_month.get(row.category_id)) is not None:
            opening = exact_figures.read(month.opening_balance, base)
            assigned = exact_figures.read(month.budgeted_amount, base)
            effective_by_cat[row.category_id] = (
                None if opening is None or assigned is None else opening + assigned
            )
    return rows, effective_by_cat


def _measured(row: _BudgetSpendRow, budget: Money | None) -> Money | None:
    """The budget when a row's spend and its budget were measured (#1709), else None: a withheld
    spend leaves both budget passes before any comparison, as the board shows it. A budget of zero
    or below has no line to cross."""
    if row.spent_full is None or row.spent_to_ref is None or budget is None:
        return None
    return budget if budget.amount > 0 else None


def _budget_alerts(
    rows: list[_BudgetSpendRow], effective_by_cat: dict[str, Money | None]
) -> list[Alert]:
    alerts: list[Alert] = []
    for row in rows:
        spent = row.spent_full
        budget = _measured(row, effective_by_cat.get(row.category_id, row.budget))
        if spent is None or budget is None or _below(spent, budget, _BUDGET_WARN_PCT):
            continue
        severity = "warning" if _below(spent, budget, _BUDGET_CRITICAL_PCT) else "critical"
        alerts.append(
            Alert(
                id=f"budget:{row.category_id}",
                kind="budget_overrun",
                severity=severity,
                label=row.category_name,
                base_currency=budget.currency,
                amount=spent,
                limit=budget,
                pct=_pct(spent, budget),
                category_id=row.category_id,
            )
        )
    return alerts


def _budget_pace_alerts(
    rows: list[_BudgetSpendRow],
    effective_by_cat: dict[str, Money | None],
    planned_by_cat: dict[str, budget_planned.PlannedCharges],
) -> list[Alert]:
    """Course-correction (A6): the spend so far plus what is still PLANNED this month, against the
    budget — warn when the two together would land ≥110% while actual spend is still BELOW the
    overrun line, so you can react while it matters. Distinct from `budget_overrun` (which fires on
    actual spend ≥90%).

    THE PROJECTION IS THE ENVELOPE DETAIL'S (#1044, her answer of 20 September 2026): the planned
    charges `budget_planned.planned_for_month` detects, not a run-rate. A run-rate on the 5th said
    something was bought on the 5th, not where the month lands; the planned charges are known
    facts. The price, accepted with it: a category with nothing planned has no projection and
    raises no pace alert. `budget_planned.expected_end_of_month_in_base` is the row's rule (#1709):
    with a planned charge no rate prices, where the month lands is unknown. A charge only adds, so
    the priced ones are the least it lands at, and past the line that is a warning for certain:
    `pct` is that least, and `amount`, the projection, is withheld (#1984)."""
    alerts: list[Alert] = []
    for row in rows:
        spent = row.spent_to_ref
        budget = _measured(row, effective_by_cat.get(row.category_id, row.budget))
        if spent is None or budget is None:
            continue
        if not _below(spent, budget, _BUDGET_WARN_PCT):
            continue  # already covered by budget_overrun — don't tell twice
        planned = planned_by_cat.get(row.category_id)
        if planned is None or planned.count == 0:
            continue  # nothing planned → no projection → no warning
        expected = budget_planned.expected_end_of_month_in_base(budget - spent, planned)
        at_least = expected is None
        projected = spent + planned.total_in_base if expected is None else budget - expected
        if _below(projected, budget, _PACE_PROJECTED_PCT):
            continue
        alerts.append(
            Alert(
                id=f"budget_pace:{row.category_id}",
                kind="budget_pace",
                severity="warning",
                label=row.category_name,
                base_currency=budget.currency,
                amount=None if at_least else projected,
                limit=budget,
                pct=round(_pct(projected, budget), 1),
                category_id=row.category_id,
            )
        )
    return alerts


async def budget_overrun_alerts(session: AsyncSession, reference: date) -> list[Alert]:
    """The `budget_overrun` subset of `detect_alerts`, for TRIGGER_BUDGET's own dispatch
    — not `budget_pace`, which is a distinct, softer heads-up the daily digest
    already covers rather than an immediate per-category notification."""
    budget_rows, effective_by_cat = await _load_budget_spend(session, reference)
    return _budget_alerts(budget_rows, effective_by_cat)


async def _duplicate_charge_alerts(session: AsyncSession, reference: date) -> list[Alert]:
    """Promote the duplicate-charge detector (A2) from a passive insight to an actionable,
    dismissible notification ("possible double charge €X at Y")."""
    from app.services import insights

    base = await fx.get_base_currency(session)
    signals = await insights.duplicate_charge_signals(session, reference=reference)
    return [
        Alert(
            id=ins.id,
            kind="duplicate_charge",
            severity="warning",
            label=ins.merchant or ins.title,
            base_currency=base,
            amount=exact_figures.read(ins.metric, base),
            message=ins.detail,
        )
        for ins in signals
    ]


async def detect_low_balance_thresholds(
    session: AsyncSession,
    *,
    today: date | None = None,
    lookback_months: int = 3,
) -> dict[str, Money]:
    """Auto-suggest a per-account low-balance threshold ≈ one week of that
    account's own typical (non-internal) outflow, so alerts fire before money runs
    short without the user configuring numbers. In the base: at least 50, to the nearest 10."""
    today = today or today_local()
    months = max(1, lookback_months)
    start = today - timedelta(days=months * 31)
    # Per-account outflow in the base, each currency's total converted once. Splits don't matter.
    conversion = await exact_figures.conversion(session)
    outflow_by_account = await money_agg.grouped_in_base(
        session,
        Transaction.account_id,
        func.abs(Transaction.amount),
        [
            Transaction.amount < 0,
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
            Transaction.booking_date >= start,
            Transaction.booking_date <= today,
        ],
        *conversion,
    )
    ten = to_minor(Money(Decimal(10), conversion.base))
    thresholds: dict[str, Money] = {}
    for account_id, total in outflow_by_account.items():
        # Skip a NULL account_id (stringified "None"), a zero total and a withheld one.
        if not account_id or account_id == "None" or total is None or not total.amount:
            continue
        # A week is a quarter of a month; a half rounds to the even ten, as the float's round() did.
        tens = round(Fraction(to_minor(total), months * 4 * ten))
        thresholds[account_id] = from_minor(max(5, tens) * ten, conversion.base)
    return thresholds


async def _card_settlement_unknown_alerts(session: AsyncSession) -> list[Alert]:
    """Say out loud that a card's spending is being counted twice.

    WHY THIS IS AN ALERT AND NOT A NOTE IN THE DOCS. A card whose settlement IBAN is unset counts
    its purchases as expenses AND the monthly payment that settles them again, so expenses, burn,
    runway, the forecast and every envelope are all overstated by the same amount. That is the state
    the reader has to be able to see and fix: a figure that is wrong without saying so is worse than
    one that is missing.

    It fires only where the double count is actually happening: an active card the sync typed,
    holding transactions, with no settlement IBAN recorded. A card with nothing on it yet has
    nothing to count twice.

    Never on a hand-kept card (#600): nothing syncs its purchases, and what is typed on it is in no
    cashflow figure, so nothing on it counts twice.
    """
    rows = (
        await session.execute(
            select(Account.id, Account.name)
            .where(
                # Not a card the reader hid (#1621): its purchases count nowhere, the envelopes
                # included, so nothing on it counts twice.
                Account.counts_in_totals(),
                Account.is_own_account.is_(True),
                Account.is_manual.is_(False),
                Account.manual_account_kind == card_balance.CARD_KIND,
                Account.settlement_iban.is_(None),
                select(Transaction.id)
                .where(Transaction.account_id == Account.id)
                .exists(),
            )
            .order_by(Account.name)
        )
    ).all()
    return [
        Alert(
            id=f"card_settlement_unknown:{account_id}",
            kind="card_settlement_unknown",
            severity="warning",
            label=str(name),
            account_id=account_id,
        )
        for account_id, name in rows
    ]


#: How far either side of a loose leg its other half may be booked to count as a candidate. Wider
#: than the matcher's own pairing window on purpose: the matcher already failed inside that window,
#: and a leg that missed by a few days is exactly the case this alert exists to show.
_LOOSE_LEG_COUNTERPART_WINDOW_DAYS = 7


async def _transfer_leg_loose_alerts(session: AsyncSession, reference: date) -> list[Alert]:
    """One leg of a transfer stands alone, and the figures count it as spending (#603).

    `reconciliation.reconciliation_in_base` (#47) finds every row flagged internal with no
    counterpart; a leg marked on one side only sits in expenses, the envelopes and the cashflow.

    ONE ALERT PER ACCOUNT, her form of 20 September 2026: the largest loose leg on the account
    with its amount, and how many more stand there. Two handlings ride on it in the pill — mark the
    other leg, or say this is not a transfer — so the alert also carries what it can find of the
    other half: the unmarked row on the resolved target account with the mirrored amount, booked
    within a week. No candidate is an honest null, never a guess.

    Gone at zero: the reconciliation returns no orphans, and no alert is built.
    """
    from app.services import reconciliation

    base, quotes, coin_prices = await exact_figures.conversion(session)
    result = await reconciliation.reconciliation_in_base(
        session, base=base, quotes=quotes, coin_prices=coin_prices, today=reference
    )
    if not result.orphans:
        return []

    account_names: dict[str, str | None] = {
        row[0]: row[1] for row in (await session.execute(select(Account.id, Account.name))).all()
    }
    by_account: dict[str, list[reconciliation.OrphanInBase]] = defaultdict(list)
    for orphan in result.orphans:
        if orphan.account_id is not None:
            by_account[orphan.account_id].append(orphan)

    alerts: list[tuple[int, Alert]] = []
    for account_id, legs in by_account.items():
        largest = max(legs, key=lambda o: abs(to_minor(o.amount_base)))
        counterpart_id: str | None = None
        # The mirrored amount in whole minor units of the leg's own currency (#1849): the twin of
        # the leg, negated, where a half-cent tolerance on the float stood for float noise.
        if largest.resolved_target_id is not None:
            leg_minor = to_minor(largest.amount)
            window = timedelta(days=_LOOSE_LEG_COUNTERPART_WINDOW_DAYS)
            candidates = (
                await session.execute(
                    select(Transaction.id)
                    .where(
                        Transaction.account_id == largest.resolved_target_id,
                        Transaction.is_internal_transfer.is_(False),
                        Transaction.duplicate_of_id.is_(None),
                        Transaction.currency == largest.currency,
                        Transaction.amount_minor == -leg_minor,
                        Transaction.booking_date >= reference - timedelta(days=largest.age_days) - window,
                        Transaction.booking_date <= reference - timedelta(days=largest.age_days) + window,
                    )
                    .order_by(Transaction.booking_date)
                    .limit(2)
                )
            ).scalars().all()
            # Exactly one look-alike is a candidate; two are a question the reader answers in the list.
            if len(candidates) == 1:
                counterpart_id = candidates[0]
        magnitude = _magnitude(largest.amount_base)
        alert = Alert(
            id=f"transfer_leg_loose:{account_id}",
            kind="transfer_leg_loose",
            severity="warning",
            label=str(account_names.get(account_id) or account_id),
            base_currency=base,
            amount=magnitude,
            count=len(legs),
            account_id=account_id,
            transaction_id=largest.txn_id,
            counterpart_id=counterpart_id,
            message=(
                "Flagged as a transfer between your own accounts, but no matching leg was "
                "found, so the figures count it as spending or income."
            ),
        )
        alerts.append((to_minor(magnitude), alert))
    # The largest leg first, by its magnitude in the base: an unconvertible leg is no orphan.
    return [alert for _size, alert in sorted(alerts, key=lambda sized: -sized[0])]


async def _card_sign_unestablished_alerts(session: AsyncSession) -> list[Alert]:
    """Name the card that is holding the net worth back.

    A synced card whose balance arrived positive with no credit/debit indicator is refused by
    ``card_balance.is_unverified`` (#410): the sign cannot be established, so every figure built
    on it — net worth and the daily snapshot first of all — is withheld rather than guessed; this
    names the cause and the cure on the board, against the account.

    Same shape as ``_card_settlement_unknown_alerts``: only cards the sync typed, because a card
    the reader typed is their own authority and is never withheld. Judged on the balance's twin
    (``is_unverified_minor``, #1849), as the figures it holds back are.
    """
    rows = (
        await session.execute(
            select(Account.id, Account.name, Account.balance_minor, Account.balance_source)
            .where(
                # A card the reader hid holds no figure back, so there is nothing to name (#1621).
                Account.counts_in_totals(),
                Account.is_own_account.is_(True),
                Account.is_manual.is_(False),
                Account.manual_account_kind == card_balance.CARD_KIND,
            )
            .order_by(Account.name)
        )
    ).all()
    return [
        Alert(
            id=f"card_sign_unestablished:{account_id}",
            kind="card_sign_unestablished",
            severity="warning",
            label=str(name),
            account_id=account_id,
        )
        for account_id, name, balance_minor, source in rows
        if card_balance.is_unverified_minor(
            balance_minor, card_balance.CARD_KIND, is_manual=False, source=source
        )
    ]


async def _low_balance_alerts(
    session: AsyncSession, global_threshold: float
) -> list[Alert]:
    # Fetch all own accounts that count (#1621: active, not hidden); evaluate threshold per account
    q = select(Account).where(
        Account.counts_in_totals(),
        Account.is_own_account.is_(True),
    )
    accounts = (await session.execute(q)).scalars().all()

    # Auto-detected per-account thresholds are the fallback when neither an
    # explicit per-account threshold nor a global one is set.
    auto_thresholds = (
        await detect_low_balance_thresholds(session)
        if get_settings().LOW_BALANCE_AUTO
        else {}
    )

    # THE THRESHOLD IS IN THE BASE, SO THE BALANCE IS TOO (#1709; plan #1811, point 7). An account's
    # own threshold is its `_minor` twin in the base, the global setting is read as Money of the
    # base once, and the balance, in the account's currency, is converted
    # once. The comparison is in whole minor units of the base (#1849).
    conversion = await exact_figures.conversion(session)
    base = conversion.base
    global_limit = exact_figures.read(global_threshold, base)
    alerts: list[Alert] = []
    for acc in accounts:
        # Savings is not what you pay bills from. A card is BELOW zero by design (#410), so this
        # `critical` would fire every day it owes anything. A LOW cash stand at a broker is normal
        # (#416): the money is meant to be invested.
        # A loan account (#1021) is money owed: a low stand there is not a low balance.
        # A payment service (#1395) holds nothing by design: PayPal draws each payment from the bank
        # as it is made, so a balance of zero is its ordinary day, not a warning.
        if acc.manual_account_kind in (
            "savings", card_balance.CARD_KIND, "broker", "debt", PAYMENT_SERVICE_KIND,
        ):
            continue
        # A positive per-account threshold wins; empty or 0 falls back to the global one, then the
        # auto-detected one.
        own = exact_figures.stored(acc.low_balance_threshold_minor, acc.low_balance_threshold, base)
        threshold = next(
            (line for line in (own, global_limit, auto_thresholds.get(acc.id)) if line is not None and line.amount > 0),
            None,
        )
        if threshold is None:
            continue
        # A BALANCE NOBODY MEASURED IS BELOW NO THRESHOLD (#412): the stored figure is a NOT NULL
        # placeholder. Skipping is right for a per-account judgement, wrong for a total.
        if card_balance.is_unverified_minor(
            acc.balance_minor, acc.manual_account_kind, is_manual=bool(acc.is_manual),
            source=acc.balance_source,
        ):
            continue
        balance = _in_base(acc.balance_minor, acc.currency, *conversion)
        # A balance no rate converts is not below the threshold either: nothing is known of it.
        if balance is None or to_minor(balance) >= to_minor(threshold):
            continue
        severity = "critical" if balance.amount < 0 else "warning"
        alerts.append(
            Alert(
                id=f"low_balance:{acc.id}",
                kind="low_balance",
                severity=severity,
                label=acc.name,
                base_currency=base,
                amount=balance,
                limit=threshold,
                account_id=acc.id,
            )
        )
    return alerts


def _low_disk_alerts() -> list[Alert]:
    """Warn when the partition holding the app/DB is filling up — full disk breaks DB writes,
    backups and sync. The measurement and both floors (a share used, an absolute amount free)
    live in `disk_space.measure` (#1111), which `/health` and `/metrics` read too."""
    space = disk_space.measure()
    if space is None or not space.warning:
        return []
    free_mb = round(space.free_bytes / 1_048_576, 1)
    return [
        Alert(
            id="low_disk",
            kind="low_disk",
            severity="critical" if space.critical else "warning",
            label="Disk space low",
            amount=space.used_pct,
            limit=float(space.threshold_pct),
            pct=space.used_pct,
            message=f"{space.used_pct:.0f}% used, {free_mb:.0f} MB free",
        )
    ]


def _double_import_alerts() -> list[Alert]:
    """A statement was imported twice, and the second copies are still counting (#847).

    READS THE STORED FIGURE, never scans: `duplicate_import.warm_count` measures in a background
    task at start and after every import, merge, unmerge and repair; this reads what it stored.
    Nothing to say while no measurement exists — a notice that guesses is worse than none. The
    number is ROWS A REPAIR WOULD HIDE, not pairs: a ledger whose only pairs sit in one insert
    moment (one statement listing a payment twice) is not a re-import and gets no notice.
    Acknowledgeable like the rest, and it retires itself the day the count reaches zero.
    """
    from app.services import duplicate_import

    count = duplicate_import.current_count()
    if count is None or count.hidden_rows <= 0:
        return []
    return [
        Alert(
            id="double_import",
            kind="double_import",
            severity="warning",
            label="A statement looks imported twice",
            amount=count.hidden_rows,
            limit=count.pairs,
            message=(
                f"{count.hidden_rows} transactions appear a second time; the duplicates screen "
                "can hide the second copies in one go, and nothing is deleted."
            ),
        )
    ]


def _backup_health_alerts() -> list[Alert]:
    """Say out loud when the safety net is missing, stale, or unproven.

    The daily backup catches its own failure with ``logger.exception`` and keeps the service
    healthy, so no unit fails and nothing on screen changes; since #2453 no alert channel
    outside the app exists to catch it either. On a self-hosted box nobody reads that journal, which means a backup can stop working and
    stay stopped — the worst state of all, because you still believe you have one.

    Three separate things have to be true, and each fails independently:

    * a snapshot was taken recently (``backup_stale``);
    * it was proven to restore (``backup_unverified``);
    * a copy of it exists on another machine (``backup_offsite_missing``).

    Off-host copying stays opt-in — it needs a destination only the operator can supply — but
    its absence does not, because every local snapshot lives on the same disk as the
    database. One dead disk takes the data and all seven copies together.

    Reads only what actually happened (see ``backup_health``), never what was configured, with one
    exception: AUTO_BACKUP_ENABLED off stands every warning down; it never raises one.
    """
    settings = get_settings()
    health = backup_health.collect()
    alerts: list[Alert] = []

    stale_days = settings.BACKUP_STALE_ALERT_DAYS
    age_days = health.latest_backup_age_days
    if settings.AUTO_BACKUP_ENABLED and stale_days > 0 and age_days is not None and age_days >= stale_days:
        critical = age_days >= max(settings.AUTO_BACKUP_RETAIN_DAYS, stale_days)
        alerts.append(
            Alert(
                id="backup_stale",
                kind="backup_stale",
                severity="critical" if critical else "warning",
                label="Backup out of date",
                amount=age_days,
                limit=stale_days,
                message=(
                    f"The newest automatic backup is {age_days} day(s) old. The daily backup may "
                    f"have stopped — check the service log."
                ),
            )
        )

    drill_stale_days = settings.BACKUP_DRILL_STALE_ALERT_DAYS
    if settings.AUTO_BACKUP_ENABLED and drill_stale_days > 0:
        # THE LAST DRILL THAT PASSED, not the last started (#1364): a failing one re-runs nightly.
        drill_age_days = health.latest_passed_drill_age_days
        status = health.latest_drill_status
        alert: Alert | None = None
        if status == "failed":
            alert = Alert(
                id="backup_unverified",
                kind="backup_unverified",
                severity="critical",
                label="Backup did not restore",
                message=(
                    "The last restore drill FAILED — the newest backup could not be restored "
                    "and verified. Do not rely on it."
                ),
            )
        elif status == "no_backup":
            alert = Alert(
                id="backup_unverified",
                kind="backup_unverified",
                severity="critical",
                label="No backup to verify",
                message=(
                    "The restore drill found no automatic backup at all. Check that the daily "
                    "backup is enabled and its directory is writable."
                ),
            )
        elif health.latest_backup is not None and drill_age_days is None:
            alert = Alert(
                id="backup_unverified",
                kind="backup_unverified",
                severity="warning",
                label="Backup never verified",
                message=(
                    "No restore drill has passed yet, so no backup has been proven restorable."
                    if health.latest_drill_status is None
                    else "No restore drill has passed yet — the last one ended in "
                    f"'{health.latest_drill_status}' — so no backup has been proven restorable."
                ),
            )
        elif drill_age_days is not None and drill_age_days >= drill_stale_days:
            alert = Alert(
                id="backup_unverified",
                kind="backup_unverified",
                severity="warning",
                label="Backup verification out of date",
                amount=drill_age_days,
                limit=drill_stale_days,
                message=f"The last successful restore drill was {drill_age_days} day(s) ago.",
            )
        if alert is not None:
            alerts.append(alert)

    offsite_days = settings.BACKUP_OFFSITE_STALE_ALERT_DAYS
    # Nothing to copy yet on a brand-new install, so stay quiet until a snapshot exists.
    if settings.AUTO_BACKUP_ENABLED and offsite_days > 0 and health.latest_backup is not None:
        offsite_age_days = health.latest_offsite_age_days
        # A REFUSED RUN IS A MISSING COPY (#1124, #2081): a destination that does not encrypt, or a
        # copy with no recovery slot to leave with; the stamp is fresh and nothing left the host.
        refused = health.latest_offsite_status == "refused"
        keyless = health.latest_offsite_status == "no_recovery_key"
        if offsite_age_days is None or refused or keyless or health.latest_offsite_status == "not_configured":
            alerts.append(
                Alert(
                    id="backup_offsite_missing",
                    kind="backup_offsite_missing",
                    severity="warning",
                    label="No off-site backup",
                    message=(
                        "The off-host copy was refused: its destination is not an rclone crypt "
                        "remote, and the database does not leave this host unencrypted."
                        if refused
                        else "No copy left this host: the copy that leaves opens only with a recovery "
                        "key, and this installation has none yet. Make one under Settings → System."
                        if keyless
                        else "Every backup is on the same disk as the database, so one disk "
                        "failure loses both. Set up an off-host copy."
                    ),
                )
            )
        elif offsite_age_days >= offsite_days:
            alerts.append(
                Alert(
                    id="backup_offsite_missing",
                    kind="backup_offsite_missing",
                    severity="warning",
                    label="Off-site backup out of date",
                    amount=offsite_age_days,
                    limit=offsite_days,
                    message=f"The last off-host copy completed {offsite_age_days} day(s) ago.",
                )
            )

    return alerts


async def _recovery_key_alerts(session: AsyncSession) -> list[Alert]:
    """No recovery key yet (#2081): until there is one, every copy opens only with the server's key.
    A database in memory makes no copies."""
    if backup_health.database_path() is None or await backup_recovery_key.made_at(session) is not None:
        return []
    return [
        Alert(
            id="backup_recovery_key_missing",
            kind="backup_recovery_key_missing",
            severity="warning",
            label="No recovery key for the backups",
            message=(
                "Until there is one, a copy of the database opens only with this server's .env: "
                "without it, no copy can be restored. Make one under Settings → System."
            ),
        )
    ]


def _months_remaining(reference: date, target: date) -> int:
    return max(
        0,
        (target.year - reference.year) * 12 + (target.month - reference.month),
    )


async def _goal_risk_alerts(session: AsyncSession, reference: date) -> list[Alert]:
    """Predictive savings-goal risk alerts (pace below required trajectory).

    READ FROM THE GOAL CARD'S OWN FIGURES (#1337). This computed its own pace from hand-typed
    corrections alone and compared an account's NATIVE balance with a goal stored in EUR, while the
    card beside it counts arriving money too and converts first: a dollar account's goal read one
    way on the card and another in the alert. `savings_goals_in_base` is the one computation; the
    alert only decides when a pace below the required one is worth saying, in whole minor units.
    """
    from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base

    alerts: list[Alert] = []
    for goal in await savings_goals_in_base(session, reference):
        required = goal.required_monthly
        if goal.target_date is None or required is None or required.amount <= 0:
            continue
        if goal.progress is not None and goal.progress >= 1.0:
            continue
        # NO PACE, NO WARNING ON PACE (#1781). The card has none, and a dash, before the account was
        # seen one whole month (#1741); none either when nothing arrived in the months it was seen,
        # where it reads behind (#2106); neither is a pace of zero.
        pace = goal.recent_monthly_rate
        if pace is None or not _below(pace, required, 100.0):
            continue
        months_left = _months_remaining(reference, goal.target_date)
        critical = _below(pace, required, _GOAL_RISK_CRITICAL_PACE_PCT) or months_left <= 1
        alerts.append(
            Alert(
                id=f"goal_risk:{goal.account_id}",
                kind="goal_risk",
                severity="critical" if critical else "warning",
                label=goal.name,
                base_currency=goal.base_currency,
                amount=pace,
                limit=required,
                pct=round(_pct(pace, required), 1),
                message=f"target:{goal.target_date.isoformat()}",
                account_id=goal.account_id,
            )
        )

    return alerts


_SUBSCRIPTION_ANOMALY_THRESHOLD = Fraction(15, 100)  # a deviation of MORE than 15% warns
_SUBSCRIPTION_MIN_HISTORY = 3  # need at least this many prior charges to detect anomaly


async def _subscription_anomaly_alerts(
    session: AsyncSession, reference: date
) -> list[Alert]:
    """Detect subscription charges that deviate significantly from their historical average.

    Groups the last 6 months of subscription transactions by the canonical
    recurring key (normalized IBAN, else normalized name) so spelling drift in
    the counterparty name ("Netflix AB" vs "NETFLIX AB") cannot split one
    subscription into two. Compares the most recent charge to the median of
    prior charges; warns when it differs by more than
    ``_SUBSCRIPTION_ANOMALY_THRESHOLD``. Each charge is its twin converted into the base once, the
    median and the deviation exact; a group with a charge no quote converts says nothing (#1849).
    """
    from app.services.recurring_expenses import recurring_key

    six_months_ago = reference - timedelta(days=180)
    q = (
        select(
            Transaction.counterparty_name,
            Transaction.counterparty_iban,
            Transaction.amount_minor,
            Transaction.currency,
            Transaction.booking_date,
            Transaction.id,
        )
        .where(
            Transaction.is_subscription.is_(True),
            Transaction.amount < 0,
            Transaction.booking_date >= six_months_ago,
            # A CHARGE THAT HAS NOT BEEN DEBITED IS NOT "THE LATEST CHARGE": a forward-dated row
            # would raise an anomaly about a price nobody has paid.
            Transaction.booking_date <= reference,
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
            Transaction.counterparty_name.isnot(None),
            # Not a row on an account the reader hid (#1621): it keeps its flag for the
            # transaction list, and counts nowhere else.
            Account.booking_counts_in_totals(),
        )
        .order_by(Transaction.booking_date.desc())
    )
    rows = (await session.execute(q)).all()
    if not rows:
        return []
    conversion = await exact_figures.conversion(session)

    # Group prior charges by the canonical recurring key; rows arrive newest-first,
    # so the first seen per key is the latest charge. Keep a display label per key.
    groups: dict[tuple[str, str], list[Money | None]] = defaultdict(list)
    latest: dict[tuple[str, str], tuple[str, Money | None, str]] = {}  # key → (txn_id, charge, label)
    for row in rows:
        key = recurring_key(row.counterparty_iban, row.counterparty_name)
        if key is None:
            continue
        minor = None if row.amount_minor is None else abs(row.amount_minor)
        charge = _in_base(minor, row.currency, *conversion)
        if key not in latest:
            latest[key] = (row.id, charge, row.counterparty_name)
        else:
            groups[key].append(charge)

    alerts: list[Alert] = []
    for group_key, prior_charges in groups.items():
        if len(prior_charges) < _SUBSCRIPTION_MIN_HISTORY:
            continue
        txn_id, charge, label = latest[group_key]
        prior = sorted(to_minor(c) for c in prior_charges if c is not None)
        if charge is None or len(prior) < len(prior_charges):
            continue
        # The median of the prior charges, in minor units: the middle one, or half the middle two.
        mid = len(prior) // 2
        doubled = 2 * prior[mid] if len(prior) % 2 == 1 else prior[mid - 1] + prior[mid]
        if doubled == 0:
            continue
        signed_deviation = Fraction(2 * to_minor(charge) - doubled, doubled)
        if abs(signed_deviation) <= _SUBSCRIPTION_ANOMALY_THRESHOLD:
            continue
        deviation_pct = signed_deviation * 100
        alerts.append(
            Alert(
                id=f"subscription_anomaly:{txn_id}",
                kind="subscription_anomaly",
                severity="warning",
                label=label,
                base_currency=conversion.base,
                amount=charge,
                limit=divide(from_minor(doubled, conversion.base), 2),
                pct=round(float(deviation_pct), 1),
            )
        )
    return alerts


async def _subscription_notice_alerts(session: AsyncSession, reference: date) -> list[Alert]:
    """Nudge to cancel a subscription before its notice deadline passes.

    For each detected subscription that has a contract end date and a notice
    period, the cancel-by date is ``contract_end_date - notice_period_days``.
    When that deadline is approaching (within the window and not yet passed),
    surface an actionable "cancel before X or it renews" alert.
    """
    from app.models.subscription_profile import SubscriptionProfile
    from app.services.recurring_expenses import detect_recurring_expenses

    profile_rows = (await session.execute(select(SubscriptionProfile))).scalars().all()
    profiles = {(p.key_kind, p.key_value): p for p in profile_rows}
    if not profiles:
        return []

    base = await fx.get_base_currency(session)
    groups = await detect_recurring_expenses(session, reference=reference)
    alerts: list[Alert] = []
    for g in groups:
        if not g.is_subscription:
            continue
        profile = profiles.get((g.key_kind, g.key_value))
        if profile is None or profile.status != "active":
            continue
        if profile.contract_end_date is None or profile.notice_period_days is None:
            continue
        cancel_by = profile.contract_end_date - timedelta(days=profile.notice_period_days)
        days_until = (cancel_by - reference).days
        if days_until < 0 or days_until > NOTICE_WINDOW_DAYS:
            continue
        severity = "critical" if days_until <= _NOTICE_CRITICAL_DAYS else "warning"
        annual_cost = None if g.figures is None else g.figures.annual_cost
        alerts.append(
            Alert(
                id=f"subscription_notice:{g.key_kind}:{g.key_value}",
                kind="subscription_notice",
                severity=severity,
                label=g.label,
                base_currency=base,
                amount=annual_cost if annual_cost is not None and annual_cost.amount else None,
                deadline=cancel_by,
            )
        )
    return alerts


# Notice window for an "upcoming bill" nudge. Deliberately short: a heads-up, not a decision
# deadline like the cancel-by notice, so a long window is noise every day it stays true.
_UPCOMING_BILL_WINDOW_DAYS = 3


async def upcoming_bill_alerts(session: AsyncSession, reference: date) -> list[Alert]:
    """A recurring expense (any cadence, not just subscriptions) is expected to book within
    `_UPCOMING_BILL_WINDOW_DAYS`. Distinct from `subscription_notice`, which is about a cancellation
    deadline, not the next occurrence of an ongoing expense. Priced as on the card (#1956)."""
    from app.models.subscription_profile import SubscriptionProfile
    from app.services.recurring_expenses import (
        RecurringExpenseGroup,
        bills_due,
        detect_recurring_expenses,
        projected_bill,
        stopped_by_reader,
    )

    base = await fx.get_base_currency(session)
    groups = await detect_recurring_expenses(session, reference=reference)
    # Not a bill the reader paused or canceled (#2825, TIME-3), until the bank books it again.
    stopped = await stopped_by_reader(session, groups)
    profile_keys = select(SubscriptionProfile.key_kind, SubscriptionProfile.key_value)
    profiled = {(row.key_kind, row.key_value) for row in (await session.execute(profile_keys)).all()}
    alerts: list[Alert] = []
    window = reference + timedelta(days=_UPCOMING_BILL_WINDOW_DAYS)

    def near(bill: RecurringExpenseGroup) -> date | None:
        day = bill.next_expected_date
        return day if day is not None and 0 <= (day - reference).days <= _UPCOMING_BILL_WINDOW_DAYS else None

    for g in groups:
        if not g.is_active or (g.key_kind, g.key_value) in stopped:
            continue
        # A payee's bills alert apart, each its own amount on its own day (#2656); none near: the whole's.
        # A bill read two ways (#2784); a test's stand-in of a group may carry no such field.
        # Bills the reader called one (#2991) are one bill too (#3060): the alert names one, as Safe to spend sets it aside.
        both_ways = getattr(g, "read_both_ways", False) or getattr(g, "duplicate", None) == "same"
        bills = [(bill, day) for bill in g.parts or (g,) if (day := near(bill))]
        if both_ways:
            # Two readings of one bill (#2784), or bills called one: the alert names the first day in its
            # window of the reading Safe to spend sets aside for the rest of the month its window ends in,
            # and no day another reading alone expects.
            month_end = (window.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
            due = bills_due(
                g,
                today=reference,
                until=month_end,
                has_profile=(g.key_kind, g.key_value) in profiled,
            )
            named = [(bill, day) for bill, day in due if reference <= day <= window][:1]
            # A plan read both ways about its new price off its step (#3071) may leave the reading set aside
            # with no day in the window where the payee's other bill has one (review of #3071: after "same",
            # 67.48 owed since 2 September and next on the 30th, the 15.00 of 6 September alerted no more).
            # Read before #3071 the payee had one bill, which alerted: each bill's own next day still does.
            apart = not named and any(getattr(part, "off_step", False) for part in g.parts)
            bills = bills if apart else named
            both_ways = not apart
        elif not bills and g.parts and g.as_one is not None and (day := near(g.as_one)):
            bills = [(g.as_one, day)]
        if not bills and not both_ways and any(
            bill is not None and bill.next_expected_date is not None and bill.next_expected_date < reference
            for bill in (g, getattr(g, "as_one", None))
        ):
            # A next date that passed unpaid is still owed, and the bill's next day may lie in the window
            # (#2991): nothing named it, so the alert names each bill Safe to spend sets aside in the window,
            # on its first day there and at its price, as `bills_due` answers for the whole group.
            due = bills_due(g, today=reference, until=window, has_profile=(g.key_kind, g.key_value) in profiled)
            ahead = [(bill, day) for bill, day in due if day >= reference]
            bills = [(bill, day) for i, (bill, day) in enumerate(ahead) if all(other is not bill for other, _ in ahead[:i])]
        for bill, deadline in bills:
            # Its day too: 28 February is the next date of a 28th and a 30th alike.
            of_the_part = f":{deadline.isoformat()}:{bill.usual_day}" if g.parts and bill is not g.as_one and not both_ways else ""
            alerts.append(
                Alert(
                    id=f"upcoming_bill:{g.key_kind}:{g.key_value}{of_the_part}",
                    kind="upcoming_bill",
                    severity="warning",
                    label=bill.label,
                    base_currency=base,
                    amount=projected_bill(bill, has_profile=(g.key_kind, g.key_value) in profiled),
                    deadline=deadline,
                )
            )
    return alerts


async def detect_large_debit_transactions(
    session: AsyncSession, reference: date, threshold: float, *, since: date | None = None
) -> list[Transaction]:
    """Real spend booked on `reference` (or from `since`) at or past `threshold`, each converted into
    the base once and compared in minor units (#1849); one no quote converts is not compared."""
    from app.services import budget_envelopes

    conversion = await exact_figures.conversion(session)
    line = exact_figures.read(abs(threshold), conversion.base)
    if line is None:
        return []
    conditions = [
        Transaction.booking_date >= (since or reference),
        Transaction.booking_date <= reference,
        Transaction.amount_minor <= 0,
        *budget_envelopes._cashflow_spend_filters(),
    ]
    rows = (
        await session.execute(select(Transaction).where(*conditions).order_by(Transaction.amount))
    ).scalars().all()
    large = []
    for row in rows:
        debit = _in_base(row.amount_minor, row.currency, *conversion)
        if debit is not None and -to_minor(debit) >= to_minor(line):
            large.append(row)
    return large


#: What the large-debit notice told (#1973): {"since": the first day it read, "told": {id: day}}.
LARGE_DEBITS_TOLD_KEY = "alerts.large_debits_told"
#: How far back a debit still gets its notice: a booking the bank listed late, a morning missed.
LARGE_DEBIT_CATCH_UP_DAYS = 7


async def _large_debits_told(session: AsyncSession) -> tuple[AppSetting | None, dict]:
    row = await session.get(AppSetting, LARGE_DEBITS_TOLD_KEY)
    try:
        stored = json.loads(row.value) if row is not None else {}
    except ValueError:
        stored = {}
    return row, stored if isinstance(stored, dict) else {}


async def large_debits_to_tell(session: AsyncSession, today: date) -> list[Transaction]:
    """The large debits of the week up to yesterday no notice named yet (#1973); a first run reads
    yesterday only, as the check before it did. A booking a told row points at counts as told."""
    row, stored = await _large_debits_told(session)
    yesterday = today - timedelta(days=1)
    try:
        since = date.fromisoformat(str(stored["since"]))
    except (KeyError, ValueError):
        since = yesterday
        value = json.dumps({**stored, "since": since.isoformat()})
        if row is None:
            session.add(AppSetting(key=LARGE_DEBITS_TOLD_KEY, value=value))
        else:
            row.value = value
        await session.flush()
    since = max(since, today - timedelta(days=LARGE_DEBIT_CATCH_UP_DAYS))
    found = await detect_large_debit_transactions(
        session, yesterday, get_settings().LARGE_DEBIT_THRESHOLD, since=since
    )
    told = set(stored.get("told") or {})
    if found and told:
        replaced = await session.execute(
            select(Transaction.duplicate_of_id).where(
                Transaction.id.in_(told), Transaction.duplicate_of_id.in_([txn.id for txn in found])
            )
        )
        told |= set(replaced.scalars())
    return [txn for txn in found if txn.id not in told]


async def note_large_debit_told(session: AsyncSession, today: date, txn: Transaction) -> None:
    """Note `txn` as told; keep a mark while a booking that replaces its row can still be found."""
    row, stored = await _large_debits_told(session)
    first = today - timedelta(days=LARGE_DEBIT_CATCH_UP_DAYS + same_booking.PENDING_WINDOW_DAYS)
    told = {
        txn_id: day
        for txn_id, day in dict(stored.get("told") or {}).items()
        if str(day) >= first.isoformat()
    }
    told[txn.id] = txn.booking_date.isoformat()
    value = json.dumps({**stored, "told": told}, sort_keys=True)
    if row is None:
        session.add(AppSetting(key=LARGE_DEBITS_TOLD_KEY, value=value))
    else:
        row.value = value
    await session.commit()


def _sync_alerts(status: SyncStatus | None, gap_notes: Mapping[str, str]) -> list[Alert]:
    if status is None:
        return []

    alerts: list[Alert] = []
    if status.status == "expired":
        alerts.append(
            Alert(
                id="sync:token",
                kind="sync_error",
                severity="critical",
                label="alert.label.bankConnection",
                message="alert.msg.tokenExpired",
            )
        )
    elif status.status == "warning":
        days = status.days_until_expiry
        msg = "alert.msg.tokenExpiringSoon"
        if days is not None:
            msg = f"alert.msg.tokenExpiringDays:{days}"
        alerts.append(
            Alert(
                id="sync:token",
                kind="sync_error",
                severity="warning",
                label="alert.label.bankConnection",
                message=msg,
            )
        )

    if status.last_error:
        alerts.append(
            Alert(
                id="sync:last_error",
                kind="sync_error",
                severity="critical",
                label="alert.label.sync",
                message=status.last_error,
            )
        )

    for account_id, error in status.account_errors.items():
        # A stored gap's note alone stays on the account, no warning: it may stay for good (#1988).
        if gap_notes.get(account_id) == error:
            continue
        alerts.append(
            Alert(
                id=f"sync:account:{account_id}",
                kind="sync_error",
                severity="warning",
                label="alert.label.sync",
                message=error,
                account_id=account_id,
            )
        )

    return alerts


_SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}
_KIND_ORDER = {
    "low_disk": 0,
    # Backup health sits with the other infrastructure signals, above anything derived from
    # the user's money: losing the data outranks any conclusion drawn from it.
    "backup_unverified": 1,
    "backup_stale": 2,
    "backup_offsite_missing": 3,
    "backup_recovery_key_missing": 3,
    # History loss, for the same reason: a day never recorded outranks any conclusion from the rest.
    "history_gap": 5,
    "month_unclosed": 6,
    "sync_error": 7,
    "low_balance": 8,
    # A card whose sign nobody established WITHHOLDS the headline figure (#1182); a double-counted
    # card overstates the figures. Both are facts about the FIGURES, not conclusions drawn from
    # them, so they outrank every alert below that is computed from those same figures.
    "card_sign_unestablished": 9,
    "card_settlement_unknown": 10,
    # A transfer leg standing alone is counted as spending by every figure below it (#603).
    "transfer_leg_loose": 11,
    # Every figure below is computed over rows that a re-imported statement counts twice (#847).
    "double_import": 12,
    "goal_risk": 13,
    "budget_overrun": 14,
    "budget_pace": 15,
    "duplicate_charge": 16,
    "subscription_notice": 17,
    "subscription_anomaly": 18,
    "upcoming_bill": 19,
    "months_closed": 20,
}


async def _history_health_alerts(session: AsyncSession) -> list[Alert]:
    """The record of the past has a hole in it, or a month never closed: silent by construction,
    since the scheduler keeps no jobstore and a run that did not happen is recorded nowhere.

    Warning, never critical: something is already gone, or waiting. After the catch-up closed
    months (#2186), an info notice for `month_catch_up.NOTICE_DAYS` days.
    """
    from app.services import history_health

    health = await history_health.collect(session)
    outcome = await month_catch_up.read_outcome(session)
    alerts: list[Alert] = []

    gaps = health.snapshot_gap_days
    if gaps:
        # The COUNT and the newest date, never a value: this is about which days exist.
        alerts.append(
            Alert(
                id="history_gap",
                kind="history_gap",
                severity="warning",
                label="Net-worth history has gaps",
                amount=len(gaps),
                message=(
                    f"{len(gaps)} day(s) since {min(gaps).isoformat()} have no net-worth "
                    f"record — the box was probably off at 23:55. Those days cannot be "
                    f"reconstructed, so the line simply skips them."
                ),
            )
        )

    months = health.unclosed_months
    if months:
        # ONE NOTICE, its amount the count, so an acknowledgement shows again when it grows (#2186).
        oldest = months[0].month_key
        reason, codes = outcome.why_open(oldest) if outcome else (None, [])
        alerts.append(
            Alert(
                id="month_unclosed",
                kind="month_unclosed",
                severity="warning",
                label=f"{len(months)} past month(s) never closed",
                amount=len(months),
                message=(
                    f"{oldest} {_WHY_OPEN[reason].format(codes=', '.join(codes))}"
                    if reason
                    else "Balance closes them itself, after a copy, at its next start."
                ),
            )
        )
    if outcome is not None and outcome.told_on(today_local()):
        alerts.append(
            Alert(
                id=f"months_closed:{outcome.at}",
                kind="months_closed",
                severity="info",
                label=f"{outcome.closed} past month(s) closed",
                amount=outcome.closed,
                message=(
                    f"Balance closed the past months still open, {outcome.first} to {outcome.last}, "
                    "after a copy of the database. Envelopes and Ready to assign do not change."
                ),
            )
        )

    return alerts


_WHY_OPEN = {
    "no_rate": "spends in a currency with no exchange rate for {codes}; Balance closes it once there is one.",
    "no_backup": "stays open: no copy of the database could be made. Balance tries again at its next start.",
    "left_open": "stays open: its close left rows open, which is a fault in Balance. Please report it.",
    "not_recorded": "stays open until its budget is recorded; Balance does that, then closes it.",
}


def _fingerprinted(figure: Money | Mixed | None) -> Mixed | None:
    """`amount` or `limit` as a fingerprint holds it: money as `MoneyNumber` sends it, a box's
    percentage, days or rows to two decimals, as both were before #1850."""
    if figure is None or isinstance(figure, Money):
        return None if figure is None else money_number(figure)
    quantity: Mixed = figure
    return round(quantity, 2)


def build_alert_fingerprint(alert: Alert) -> str:
    """Build a stable digest for one alert payload.

    When any user-visible alert detail changes, the digest changes too so a
    previously acknowledged alert becomes visible again.
    """

    payload = {
        "id": alert.id,
        "kind": alert.kind,
        "severity": alert.severity,
        "label": alert.label,
        "amount": _fingerprinted(alert.amount),
        "limit": _fingerprinted(alert.limit),
        "pct": None if alert.pct is None else round(alert.pct, 1),
        "message": alert.message,
        "category_id": alert.category_id,
        "account_id": alert.account_id,
    }
    canonical = json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# Asked until the cause is gone: no fingerprint, so no "Mark as seen", and no acknowledgement hides
# it (#2171). The recovery key's text never changes, so one mark ended the asking for good.
_UNTIL_RESOLVED = frozenset({"backup_recovery_key_missing"})


def attach_alert_fingerprints(alerts: list[Alert]) -> None:
    """Mutate alerts in-place by populating the ``fingerprint`` field."""

    for alert in alerts:
        alert.fingerprint = None if alert.kind in _UNTIL_RESOLVED else build_alert_fingerprint(alert)


def filter_acknowledged_alerts(
    alerts: list[Alert],
    acknowledged: Mapping[str, str],
) -> list[Alert]:
    """Remove alerts whose current fingerprint matches stored acknowledgement."""

    visible: list[Alert] = []
    for alert in alerts:
        if alert.kind in _UNTIL_RESOLVED:
            visible.append(alert)
            continue
        fingerprint = alert.fingerprint or build_alert_fingerprint(alert)
        alert.fingerprint = fingerprint
        if acknowledged.get(alert.id) == fingerprint:
            continue
        visible.append(alert)
    return visible


async def detect_alerts(
    session: AsyncSession,
    *,
    low_balance_threshold: float,
    sync_status: SyncStatus | None = None,
    reference: date | None = None,
) -> list[Alert]:
    """Collect all active notifications, critical first."""
    ref = reference or today_local()

    # The per-category spend and the month's envelopes, loaded ONCE: both budget passes share them.
    budget_rows, effective_by_cat = await _load_budget_spend(session, ref)
    # THE CHARGES STILL PLANNED THIS MONTH, the pace pass's projection (#1044) — the same detector
    # read the board reads, once, and only when there is a budgeted row to project. Folded over the
    # board's branches, the set `_load_budget_spend` folds Spent over (#1611), so a bill on a
    # subcategory is projected on the envelope it will be spent from.
    planned_by_cat = (
        await budget_planned.planned_for_month(
            session,
            month_key=budget_envelopes.month_key_for_date(ref),
            category_ids=[c.id for c in await budget_rollover.board_categories(session)],
            today=ref,
        )
        if budget_rows
        else {}
    )

    # THE DEMO IS NOT AN INSTALLATION (#1360): its backups and its disk are the operator's, and its
    # monthly snapshots have history gaps by construction. A month left open IS the product's, so
    # `month_unclosed` stays.
    # THE SUBPROCESS, NOT THE FLAG: `DEMO_INSTANCE` is true in the operator's own backend too.
    in_demo = get_settings().DEMO_INSTANCE and bool(os.environ.get("BALANCE_DEMO_SUBPROCESS"))
    history = [
        alert for alert in await _history_health_alerts(session)
        if not (in_demo and alert.kind == "history_gap")
    ]
    alerts = (
        (
            []
            if in_demo
            else _low_disk_alerts() + _backup_health_alerts() + await _recovery_key_alerts(session)
        )
        + history
        + _sync_alerts(
            sync_status,
            await sync_service.listing_gap_notes(session) if sync_status and sync_status.account_errors else {},
        )
        + await _low_balance_alerts(session, low_balance_threshold)
        + await _card_sign_unestablished_alerts(session)
        + await _card_settlement_unknown_alerts(session)
        + await _transfer_leg_loose_alerts(session, ref)
        + _double_import_alerts()
        + await _goal_risk_alerts(session, ref)
        + _budget_alerts(budget_rows, effective_by_cat)
        + _budget_pace_alerts(budget_rows, effective_by_cat, planned_by_cat)
        + await _duplicate_charge_alerts(session, ref)
        + await _subscription_notice_alerts(session, ref)
        + await _subscription_anomaly_alerts(session, ref)
        + await upcoming_bill_alerts(session, ref)
    )
    alerts.sort(
        key=lambda a: (_SEVERITY_ORDER[a.severity], _KIND_ORDER[a.kind])
    )
    return alerts
