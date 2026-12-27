"""The two absences that cannot be recovered by looking again — issue #273.

A wrong figure on screen is gone at the next render; a missing day is gone for good. These pin the
three rulings that shaped the repair:

  * a net-worth gap is REPORTED and never filled — the startup pass that filled it wrote today's
    figure under yesterday's date and consumed today's row doing it;
  * a month refuses to close while an older one is open, because closing out of order does not
    fail loudly, it loses money quietly;
  * the notice says what WAITING COSTS, not that a month is open.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import SNAPSHOT_FULL_RESOLUTION_DAYS
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import history_health


async def _snapshots(db: AsyncSession, days: list[date]) -> None:
    for day in days:
        db.add(NetWorthSnapshot(snapshot_date=day, total_balance=1000.0))
    await db.flush()


@pytest.mark.asyncio
async def test_a_complete_series_reports_nothing(db_session: AsyncSession) -> None:
    today = date(2026, 8, 14)
    await _snapshots(db_session, [today - timedelta(days=i) for i in range(1, 11)])

    assert await history_health.snapshot_gaps(db_session, today=today) == []


@pytest.mark.asyncio
async def test_a_three_day_hole_is_reported_as_three_days(db_session: AsyncSession) -> None:
    today = date(2026, 8, 14)
    present = [today - timedelta(days=i) for i in range(1, 11)]
    hole = {today - timedelta(days=4), today - timedelta(days=5), today - timedelta(days=6)}
    await _snapshots(db_session, [d for d in present if d not in hole])

    assert set(await history_health.snapshot_gaps(db_session, today=today)) == hole


@pytest.mark.asyncio
async def test_today_is_never_a_gap(db_session: AsyncSession) -> None:
    """The history endpoints compute today live and append it, so a missing row is not a loss —
    the 23:55 job has simply not run yet. Counting it would fire an alert every single day."""
    today = date(2026, 8, 14)
    await _snapshots(db_session, [today - timedelta(days=i) for i in range(1, 5)])

    assert today not in await history_health.snapshot_gaps(db_session, today=today)


@pytest.mark.asyncio
async def test_the_years_before_the_first_snapshot_are_not_missing(db_session: AsyncSession) -> None:
    """The series began when it began. Calling the time before that "missing" would report the
    install date as a defect, every day, forever."""
    today = date(2026, 8, 14)
    await _snapshots(db_session, [today - timedelta(days=1), today - timedelta(days=2)])

    gaps = await history_health.snapshot_gaps(db_session, today=today)
    assert gaps == [], f"reported {len(gaps)} day(s) that precede the first snapshot"


@pytest.mark.asyncio
async def test_an_empty_install_reports_nothing(db_session: AsyncSession) -> None:
    assert await history_health.snapshot_gaps(db_session, today=date(2026, 8, 14)) == []


@pytest.mark.asyncio
async def test_a_hole_four_months_back_is_still_lost_and_now_says_so(
    db_session: AsyncSession,
) -> None:
    """THE HOLE THE REPORTER COULD NOT SEE. The window was 60 days on the stated grounds that the
    weekly prune thins anything older — but the prune only touches rows past
    `SNAPSHOT_FULL_RESOLUTION_DAYS` (two years). A day lost at four months was therefore gone for
    good AND unreported, which is the one combination this module exists to prevent."""
    today = date(2026, 8, 14)
    missing = today - timedelta(days=120)
    present = [today - timedelta(days=i) for i in range(1, 181) if today - timedelta(days=i) != missing]
    await _snapshots(db_session, present)

    assert set(await history_health.snapshot_gaps(db_session, today=today)) == {missing}


@pytest.mark.asyncio
async def test_the_window_stops_exactly_where_the_prune_starts(db_session: AsyncSession) -> None:
    """Past the horizon the prune keeps one row per calendar month by design, so a missing day
    there means TIDIED, not LOST. Reporting those would be crying wolf about our own job — and the
    edge has to be the prune's own constant, not a number that agrees with it today."""
    today = date(2026, 8, 14)
    await _snapshots(
        db_session,
        [today - timedelta(days=SNAPSHOT_FULL_RESOLUTION_DAYS + 30), today - timedelta(days=1)],
    )

    gaps = await history_health.snapshot_gaps(db_session, today=today)

    assert min(gaps) == today - timedelta(days=SNAPSHOT_FULL_RESOLUTION_DAYS)
    assert today - timedelta(days=SNAPSHOT_FULL_RESOLUTION_DAYS + 1) not in gaps


@pytest.mark.asyncio
async def test_a_month_with_no_rows_is_not_an_open_month(db_session: AsyncSession) -> None:
    """`BudgetEnvelope` has no per-month closed flag, so "closed" and "never budgeted" are the
    same absence. Only rows say anything — otherwise every month before the first budget would be
    reported as unclosed."""
    assert await history_health.unclosed_past_months(db_session, today=date(2026, 8, 14)) == []


@pytest.mark.asyncio
async def test_an_open_past_month_is_reported_with_nothing_counted_beside_it(
    db_session: AsyncSession,
) -> None:
    """A late close writes no plan (#1655) and closes the rows of a category archived since with
    the rest (#1659), so neither the budget changed since nor the archiving is a cost: the month is
    reported on its own."""
    cat = (await db_session.get(Category, "cat_groceries")) or Category(
        id="cat_groceries", name="Groceries", monthly_budget=0.0
    )
    cat.monthly_budget = 250.0  # what the budget is TODAY
    cat.is_archived = True  # and archived since
    db_session.add(cat)
    db_session.add(
        BudgetEnvelope(
            id="env_2026_06_groceries",
            month_key="2026-06",
            category_id="cat_groceries",
            opening_balance=0.0,
            budgeted_amount=200.0,  # what that month recorded
            spent_amount=180.0,
            closing_balance=20.0,
            status="open",
        )
    )
    await db_session.flush()

    months = await history_health.unclosed_past_months(db_session, today=date(2026, 8, 14))
    assert months == [history_health.MonthCost(month_key="2026-06")]


@pytest.mark.asyncio
async def test_the_current_month_is_never_reported(db_session: AsyncSession) -> None:
    """August is open because August is not over. That is not a missed close."""
    db_session.add(
        BudgetEnvelope(
            id="env_2026_08_groceries", month_key="2026-08", category_id="cat_groceries", opening_balance=0.0,
            budgeted_amount=200.0, spent_amount=0.0, closing_balance=200.0, status="open",
        )
    )
    await db_session.flush()

    assert await history_health.unclosed_past_months(db_session, today=date(2026, 8, 14)) == []


@pytest.mark.asyncio
async def test_collect_never_raises(db_session: AsyncSession) -> None:
    """A health check must not break a page — the same contract as `backup_health.collect`."""
    health = await history_health.collect(db_session, today=date(2026, 8, 14))
    assert health.snapshot_gap_days == []
    assert health.unclosed_months == []
