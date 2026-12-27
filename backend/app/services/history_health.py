"""Is the record of the past actually complete? — read-only inspection of what was written.

A wrong figure on screen is gone at the next render. A missing day is gone for good, and the two
places that can lose one are the two this module watches.

WHY THIS EXISTS RATHER THAN A LONGER GRACE WINDOW. Every scheduled job carries a
`misfire_grace_time`, and none of them covers what actually happens: the scheduler is built
without a jobstore, so after a restart there is no record of a run that should have fired. It is
not discarded — it never existed. A box switched off across 23:55 does not miss the snapshot in
any sense the scheduler can report; the day is simply absent, and nothing anywhere says so.

TWO KINDS OF ABSENCE, and they are treated differently because only one of them is recoverable.

    A NET-WORTH DAY cannot be reconstructed, so it is reported and left alone. Net worth is
    accounts + investments + crypto + manual assets − liabilities, valued at the rates loaded now.
    Only the accounts leg has a per-day delta stream to invert; the rest are point-in-time
    observations with no ledger of daily changes. Anything a backfill produced would be today's
    holdings at today's prices under a past date, and `NetWorthSnapshot` has no provenance column,
    so that row would be indistinguishable from an observation forever after. A gap in a series is
    readable; an invented point is not.

    AN UNCLOSED MONTH can be closed later: the catch-up close after a start does it, after a copy
    (#2186, `month_catch_up`), and keeps why it could not.

Evidence only, never configuration: rows that exist and rows that do not. No writes, no session
state, and it never raises — a health check must not break a page. Consumed by
`alerts._history_health_alerts`.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import SNAPSHOT_FULL_RESOLUTION_DAYS
from app.core.timezone import today_local
from app.models.budget_envelope import BudgetEnvelope
from app.models.net_worth_snapshot import NetWorthSnapshot

logger = logging.getLogger(__name__)

# How far back a gap is worth reporting: exactly as far as the series is kept at daily resolution.
# Beyond `SNAPSHOT_FULL_RESOLUTION_DAYS` the weekly prune keeps one row per calendar month, so
# "missing" stops meaning "lost" and starts meaning "tidied" — counting those would be crying wolf
# about our own job.
#
# NOT A NUMBER OF ITS OWN: the prune only touches rows older than two years
# (`main.py::_scheduled_prune_net_worth_snapshots`), so a day lost inside that range is gone for
# good and must be reported. Deriving the bound from the prune's own constant keeps the two together.


@dataclass(frozen=True)
class MonthCost:
    """A past month still open. The catch-up close after a start closes it, after a copy (#2186);
    nothing is counted beside it, since a late close writes no plan and closes every row (#1655)."""

    month_key: str


@dataclass(frozen=True)
class HistoryHealth:
    #: Days inside the window with no snapshot row — excludes today and anything before the first.
    snapshot_gap_days: list[date] = field(default_factory=list)
    #: Months strictly before the current one still holding open envelopes, oldest first.
    unclosed_months: list[MonthCost] = field(default_factory=list)

async def snapshot_gaps(db: AsyncSession, *, today: date | None = None) -> list[date]:
    """Days with no `NetWorthSnapshot` row, within the reporting window.

    TODAY IS NEVER A GAP: the history endpoints compute it live and append it, so a missing row
    for today is structurally invisible and is not a loss — the 23:55 job has simply not run yet.
    Nor is anything before the FIRST snapshot: the series began when it began, and calling the
    years before that "missing" would report the install date as a defect.
    """
    now = today or today_local()
    first = (await db.execute(select(func.min(NetWorthSnapshot.snapshot_date)))).scalar_one_or_none()
    if first is None:
        return []

    window_start = max(first, now - timedelta(days=SNAPSHOT_FULL_RESOLUTION_DAYS))
    rows = (
        await db.execute(
            select(NetWorthSnapshot.snapshot_date).where(
                NetWorthSnapshot.snapshot_date >= window_start,
                NetWorthSnapshot.snapshot_date < now,
            )
        )
    ).scalars().all()
    have = set(rows)
    span = (now - window_start).days
    return [d for i in range(span) if (d := window_start + timedelta(days=i)) not in have]


async def unclosed_past_months(db: AsyncSession, *, today: date | None = None) -> list[MonthCost]:
    """Months before the current one that still hold open envelopes, oldest first.

    A month with NO rows is not open — it never had budgets. `BudgetEnvelope` has no per-month
    closed flag, so "closed" and "never budgeted" are the same absence and only rows say anything.
    """
    from app.services.budget_envelopes import month_key_for_date

    now = today or today_local()
    this_month = month_key_for_date(now)
    months = (
        await db.execute(
            select(BudgetEnvelope.month_key)
            .where(BudgetEnvelope.status == "open", BudgetEnvelope.month_key < this_month)
            .distinct()
            .order_by(BudgetEnvelope.month_key)
        )
    ).scalars().all()
    return [MonthCost(month_key=month) for month in months]


async def collect(db: AsyncSession, *, today: date | None = None) -> HistoryHealth:
    """One read of both signals. Never raises — a health check must not break a page."""
    try:
        return HistoryHealth(
            snapshot_gap_days=await snapshot_gaps(db, today=today),
            unclosed_months=await unclosed_past_months(db, today=today),
        )
    except Exception:  # pragma: no cover — defensive, same contract as backup_health.collect
        logger.warning("History health check failed (non-fatal).", exc_info=True)
        return HistoryHealth()
