"""A late close writes no plan, its preview counts what it closes, and a missed recording is
caught up (#1655, after #1643).

A check of #1643 found its three cases in order -- the first budget month, a close waiting on an
older open month, looking ahead -- and four remainders, each reached by a month closed by hand or
a recording that did not run:

1. the close still wrote next month's row from today's plan. On the 1st that is the month we are
   in and the plan is its own; closing an old stuck month by hand put it into a past gap instead,
   and the walk carried it into every month after;
2. the preview counted a category without a row in the month, and the close skipped it;
3. a recording that failed on the 1st with no restart that month, or a box off for a whole month,
   recorded the latest month only: the one between fell out of the walk's window with no row, and
   a figure the reader had already seen moved;
4. the line under the board still named costs a late close no longer has.

And the board read while last month's plan is not recorded yet, the ordinary state on the 1st.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_rollover
from app.services.alerts import _history_health_alerts

pytestmark = pytest.mark.asyncio

_CID = "cat_1655_weekly_shop"
_OTHER = "cat_1655_petrol"
_ARCHIVED = "cat_1655_old_hobby"


async def _one_envelope(db: AsyncSession) -> None:
    """An account, and a board holding one envelope of 400 that carries its surplus."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_1655", iban="NL91SPN1655000001", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_CID, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    await db.flush()


def _row_in(month: str, category_id: str = _CID, budgeted: float = 400.0) -> BudgetEnvelope:
    """A stored, open envelope row with nothing spent."""
    return BudgetEnvelope(
        id=f"env_1655_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted, status="open",
    )


def _spend(tid: str, day: date, amount: float) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_1655", booking_date=day, value_date=day, amount=-amount,
        currency="EUR", category_id=_CID, counterparty_name="Supermarket",
        is_internal_transfer=False,
    )


def _recorded_through(month: str) -> AppSetting:
    """The marker as the recording leaves it once it has written ``month``."""
    return AppSetting(key=budget_envelopes.PLANS_RECORDED_KEY, value=month)


async def _board(client: AsyncClient, month: str) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert response.status_code == 200, response.text
    return response.json()


def _row(board: dict) -> dict:
    return next(item for item in board["items"] if item["category_id"] == _CID)


async def _stored(db: AsyncSession, month: str, category_id: str = _CID) -> list[BudgetEnvelope]:
    result = await db.execute(
        select(BudgetEnvelope).where(
            BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id
        )
    )
    return list(result.scalars().all())


_FIGURES = ("opening_balance", "budgeted_amount", "spent_amount", "available_amount")


async def test_closing_a_stuck_month_writes_no_row_into_the_gap_after_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Point 1, the check's example. June is still open in September and is closed by hand. July
    has no row: the close wrote one from today's plan to carry June's 400 into, and the walk then
    counted those 400 in July and in every month after -- this month opened on 800, not 400. It
    writes none there now; the month we are in is the only one it may write a row into."""
    await _one_envelope(db_session)
    db_session.add(_row_in("2026-06"))
    db_session.add(_recorded_through("2026-08"))
    await db_session.commit()

    with time_machine.travel("2026-09-15 12:00:00", tick=False):
        before = _row(await _board(client, "2026-09"))
        closed = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": "2026-06", "carry_deficit": True},
        )
        assert closed.status_code == 200, closed.text
        after = _row(await _board(client, "2026-09"))

    assert closed.json()["closed_count"] == 1
    assert await _stored(db_session, "2026-07") == []
    # June's 400 carried in, and this month's own plan on top of it.
    assert before["opening_balance"] == pytest.approx(400.0)
    for figure in _FIGURES:
        assert after[figure] == pytest.approx(before[figure]), figure


async def test_closing_the_month_that_just_ended_still_writes_this_month_s_row(
    db_session: AsyncSession,
) -> None:
    """The other side of point 1. On the 1st the month after the one closed is the month we are
    in; its row is seeded from its own plan, and the close still writes it and carries into it."""
    await _one_envelope(db_session)
    db_session.add(_row_in("2026-08"))
    await db_session.commit()

    with time_machine.travel("2026-09-01 12:00:00", tick=False):
        await budget_envelopes.close_month(db_session, month_key="2026-08", carry_deficit=True)

    (carried,) = await _stored(db_session, "2026-09")
    assert carried.budgeted_amount == pytest.approx(400.0)
    assert carried.opening_balance == pytest.approx(400.0)


async def test_the_preview_counts_the_rows_the_close_closes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Point 2, the check's example. June holds a row for the weekly shop and none for petrol. The
    preview drew petrol from its plan and carried its 150 forward; the close, which writes no plan,
    skipped it -- the preview promised 550 and the close rolled 400. Both count the stored row."""
    await _one_envelope(db_session)
    db_session.add(Category(id=_OTHER, name="Petrol", monthly_budget=150.0, rollover_enabled=True))
    db_session.add(_row_in("2026-06"))
    await db_session.commit()

    with time_machine.travel("2026-09-15 12:00:00", tick=False):
        preview = await client.get(
            "/api/v1/budgets/envelopes/close-preview",
            params={"month_key": "2026-06", "carry_deficit": True},
        )
        closed = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": "2026-06", "carry_deficit": True},
        )

    assert preview.status_code == 200, preview.text
    assert closed.status_code == 200, closed.text
    assert [item["category_id"] for item in preview.json()["items"]] == [_CID]
    assert closed.json()["closed_count"] == 1
    assert preview.json()["total_rollover_out"] == pytest.approx(closed.json()["rolled_over_total"])
    assert closed.json()["rolled_over_total"] == pytest.approx(400.0)


async def test_a_missed_recording_is_caught_up_and_moves_no_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Point 3, the check's example. The recording last wrote February. March's failed on 1 April
    and the box did not restart in April, so all month April opened on what March's plan left: 300.
    On 1 May the walk's window moved past March before any recording ran, the recording wrote April
    alone, and April opened on nothing -- a figure the reader had seen, gone. The walk counts every
    month the recording has not reached now, and the recording writes every month it missed."""
    await _one_envelope(db_session)
    db_session.add(_spend("txn_1655_march", date(2026, 3, 10), 100.0))
    db_session.add(_recorded_through("2026-02"))
    await db_session.commit()

    with time_machine.travel("2026-04-15 12:00:00", tick=False):
        seen = _row(await _board(client, "2026-04"))
    with time_machine.travel("2026-05-01 12:00:00", tick=False):
        # Before the recording runs, March is still counted at its plan.
        waiting = _row(await _board(client, "2026-04"))
        recorded = await budget_envelopes.record_the_month_that_ended(db_session)
        await db_session.commit()
        april = _row(await _board(client, "2026-04"))
        may = _row(await _board(client, "2026-05"))

    assert recorded == ["2026-03", "2026-04"]
    assert seen["opening_balance"] == pytest.approx(300.0)
    for figure in _FIGURES:
        assert waiting[figure] == pytest.approx(seen[figure]), figure
        assert april[figure] == pytest.approx(seen[figure]), figure
    # March's 300 and April's 400, carried into May.
    assert may["opening_balance"] == pytest.approx(700.0)
    for month in ("2026-03", "2026-04"):
        assert [row.budgeted_amount for row in await _stored(db_session, month)] == [
            pytest.approx(400.0)
        ]
    marker = await db_session.get(AppSetting, budget_envelopes.PLANS_RECORDED_KEY)
    assert marker is not None and marker.value == "2026-04"


async def test_the_catch_up_is_bounded_and_runs_once(db_session: AsyncSession) -> None:
    """A marker left far behind -- a box off for over a year -- records the last
    `PLAN_CATCH_UP_MONTHS` months and no more, the walk counted exactly those before it ran, and a
    second run writes nothing."""
    await _one_envelope(db_session)
    db_session.add(_recorded_through("2024-01"))
    await db_session.commit()

    with time_machine.travel("2026-05-01 12:00:00", tick=False):
        before = (await budget_rollover.derived_board(db_session, month_key="2026-05"))[_CID]
        first = await budget_envelopes.record_the_month_that_ended(db_session)
        second = await budget_envelopes.record_the_month_that_ended(db_session)
        await db_session.commit()
        after = (await budget_rollover.derived_board(db_session, month_key="2026-05"))[_CID]

    months = (
        await db_session.execute(
            select(BudgetEnvelope.month_key)
            .where(BudgetEnvelope.category_id == _CID)
            .order_by(BudgetEnvelope.month_key)
        )
    ).scalars().all()
    assert list(months) == budget_rollover.month_range("2025-05", "2026-04")
    assert len(months) == budget_envelopes.PLAN_CATCH_UP_MONTHS
    assert (first, second) == (list(months), [])
    # Twelve months of 400 before May, counted before the recording and written by it.
    assert float(before.opening_balance.amount) == pytest.approx(4800.0)
    assert after.opening_balance == before.opening_balance


async def test_the_board_reads_last_month_at_its_plan_until_it_is_recorded(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The board on 1 April, before March's plan is recorded: March reads its standing plan less
    what it spent, April opens on what that leaves, and recording March changes none of it."""
    await _one_envelope(db_session)
    db_session.add(_spend("txn_1655_march", date(2026, 3, 10), 100.0))
    db_session.add(_recorded_through("2026-02"))
    await db_session.commit()

    with time_machine.travel("2026-04-01 12:00:00", tick=False):
        march_before = await _board(client, "2026-03")
        april_before = await _board(client, "2026-04")
        assert await _stored(db_session, "2026-03") == []
        await budget_envelopes.record_the_month_that_ended(db_session)
        await db_session.commit()
        march_after = await _board(client, "2026-03")
        april_after = await _board(client, "2026-04")

    assert _row(march_before)["budgeted_amount"] == pytest.approx(400.0)
    assert _row(march_before)["available_amount"] == pytest.approx(300.0)
    assert _row(april_before)["opening_balance"] == pytest.approx(300.0)
    for before, after in ((march_before, march_after), (april_before, april_after)):
        for figure in _FIGURES:
            assert _row(after)[figure] == pytest.approx(_row(before)[figure]), figure
        assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"])


async def test_the_line_names_only_what_a_late_close_still_costs(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Point 4. June is open in September: the weekly shop's budget has changed since (200 then,
    400 now), petrol is budgeted with no row in June, and a hobby with a row there was archived
    since. The line named all three as the price of closing late. The close writes no plan, so it
    leaves the 200 and the missing row as they are, and it closes the archived row with the others
    (#1659): no count is left, on the wire or in the alert."""
    await _one_envelope(db_session)
    db_session.add(Category(id=_OTHER, name="Petrol", monthly_budget=150.0))
    db_session.add(Category(id=_ARCHIVED, name="Old hobby", monthly_budget=0.0, is_archived=True))
    await db_session.flush()
    db_session.add(_row_in("2026-06", budgeted=200.0))
    db_session.add(_row_in("2026-06", _ARCHIVED, budgeted=50.0))
    await db_session.commit()

    with time_machine.travel("2026-09-15 12:00:00", tick=False):
        response = await client.get("/api/v1/budgets/envelopes/unclosed-months")
        (alert,) = [
            a for a in await _history_health_alerts(db_session) if a.kind == "month_unclosed"
        ]
        closed = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": "2026-06", "carry_deficit": True},
        )

    assert response.status_code == 200, response.text
    assert response.json() == [{"month_key": "2026-06", "reason": None, "currencies": []}]
    # Nor the rates any more: the catch-up close takes the month after a start (#2186).
    assert alert.message is not None and "today's exchange rates" not in alert.message
    assert "archived" not in alert.message
    assert "changed since" not in alert.message and "no row" not in alert.message
    # What that rests on: the close kept June's 200, wrote no row for petrol, and closed the
    # archived row.
    assert closed.status_code == 200, closed.text
    (kept,) = await _stored(db_session, "2026-06")
    assert kept.status == "closed"
    assert kept.budgeted_amount == pytest.approx(200.0)
    assert await _stored(db_session, "2026-06", _OTHER) == []
    (archived_row,) = await _stored(db_session, "2026-06", _ARCHIVED)
    assert archived_row.status == "closed"
