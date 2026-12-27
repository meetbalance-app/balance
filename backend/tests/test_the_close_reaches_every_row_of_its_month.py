"""The month close reaches every row of its month (#2186, part 1).

A month counts as open while it holds ANY open row, and the close took only the board's rows and,
since #1659, those of an archived or put-aside category. Every other open row stayed open, the
close returned as if it had closed the month, and every later month refused behind it. On
production 2026-09 stayed open over two budgeted subcategories under a budgeted parent (kind A in
`month_close_kinds`).

What has to hold now:

  EVERY ROW OF THE MONTH CLOSES (1.1), whatever kind left it outside the board; a row already
  closed outside the board adds nothing to the preview or the counts.
  SUCH A ROW CLOSES IN PLACE AND CARRIES NOTHING (1.2): rollover 0, its closing balance its own
  pre-close, one `close` posting, no rollover posting and no row next month, nothing in the
  rolled-over total. A reopen and a second close give the same month back.
  THE RATE CHECK ASKS ONLY WHAT THE CLOSE FOLDS (1.3): an in-place row converts nothing, so a code
  without a rate under it does not hold the month; one the board folds still refuses.
  THE PRODUCTION SHAPE CLOSES (1.10), on its own and in the sweep with every recorded month after.

Every figure is made up.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes
from tests import month_close_kinds as kinds

pytestmark = pytest.mark.asyncio


async def _close(db: AsyncSession) -> budget_envelopes.CloseMonthResult:
    """Close `MONTH` as the scheduled close does, and commit it."""
    result = await budget_envelopes.close_month(db, month_key=kinds.MONTH, carry_deficit=True)
    await db.commit()
    return result


async def _postings(db: AsyncSession, category_id: str, month: str = kinds.MONTH) -> list[tuple[str, str]]:
    """(posting type, source type) of every posting on the row of ``category_id`` in ``month``."""
    result = await db.execute(
        select(BudgetEnvelopePosting.posting_type, BudgetEnvelopePosting.source_type)
        .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
        .where(BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id)
        .order_by(BudgetEnvelopePosting.posting_type)
    )
    return [tuple(pair) for pair in result.all()]


def _aed(category_id: str) -> Transaction:
    """A dirham spend in `MONTH`: a code the test ledger has no rate for."""
    return Transaction(
        id=f"txn_2186_aed_{category_id}", account_id=kinds.ACCOUNT, booking_date=date(2026, 9, 18),
        value_date=date(2026, 9, 18), amount=-80.0, currency="AED", category_id=category_id,
        counterparty_name="Market", is_internal_transfer=False,
    )


@pytest.mark.parametrize("kind", kinds.KINDS)
async def test_no_row_of_the_month_stays_open_after_its_close(
    kind: str, client: AsyncClient, db_session: AsyncSession
) -> None:
    """1.1 and 1.10: whichever way a row ended up outside the board, the close of its month closes
    it, and the month no longer holds the months after it."""
    with time_machine.travel(kinds.TODAY, tick=False):
        left_out = await kinds.a_ledger_with(kind, db_session, client)
        assert set(left_out) <= set(await kinds.open_rows(db_session, kinds.MONTH))

        await _close(db_session)

        assert await kinds.open_rows(db_session, kinds.MONTH) == []
        assert await budget_envelopes.oldest_open_month(db_session) in (None, kinds.NEXT)


async def test_a_closed_row_outside_the_board_adds_nothing_to_the_preview(
    db_session: AsyncSession,
) -> None:
    """1.1: a row outside the board that is closed already is not an item, so the preview, its
    totals and the close's counts are the board's alone, as before."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        db_session.add(Category(id=kinds.LAPSED, name="Lapsed", monthly_budget=0.0))
        await db_session.flush()
        db_session.add(kinds.row(kinds.MONTH, kinds.LAPSED, budgeted=0.0, status="closed"))
        await db_session.commit()

        preview = await budget_envelopes.preview_month_close(
            db_session, month_key=kinds.MONTH, carry_deficit=True
        )
        result = await _close(db_session)

    assert [item.category_id for item in preview.items] == [kinds.PARENT]
    assert (result.closed_count, result.already_closed_count) == (1, 0)


async def test_a_child_row_closes_in_place_and_carries_nothing(
    db_session: AsyncSession,
) -> None:
    """1.2, the production shape: each child row closes on its stored columns with nothing carried
    -- the parent's budget already covers that money -- while the parent closes and carries as it
    always did, and the rolled-over total is the parent's alone."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)

        preview = await budget_envelopes.preview_month_close(
            db_session, month_key=kinds.MONTH, carry_deficit=True
        )
        result = await _close(db_session)

        by_category = {item.category_id: item for item in preview.items}
        assert set(by_category) == {kinds.PARENT, kinds.CLOTHING, kinds.CARE}
        assert by_category[kinds.PARENT].folded
        for child, plan_minor in ((kinds.CLOTHING, 8000), (kinds.CARE, 4000)):
            item = by_category[child]
            assert not item.folded
            assert item.rollover_out.amount == 0
            assert item.next_opening_balance.amount == 0
            assert item.closing_balance == item.pre_close_balance

            closed = await kinds.stored(db_session, kinds.MONTH, child)
            assert closed is not None
            assert closed.status == "closed"
            assert closed.rollover_out_minor == 0
            # Opening 0 + budgeted - spent 0, from the stored columns: the 30 spent on clothing
            # is in the parent's branch, not refolded onto this row.
            assert closed.closing_balance_minor == plan_minor
            assert closed.spent_amount_minor == 0
            assert await _postings(db_session, child) == [
                ("allocate", "system"),
                ("close", "month_close"),
            ]
            assert await kinds.stored(db_session, kinds.NEXT, child) is None

        parent = by_category[kinds.PARENT]
        assert parent.rollover_out.amount > 0
        assert result.rolled_entries == [(kinds.PARENT, "Shopping", parent.rollover_out)]
        assert result.rolled_over_total == parent.rollover_out
        assert (result.closed_count, result.already_closed_count) == (3, 0)
        carried = await kinds.stored(db_session, kinds.NEXT, kinds.PARENT)
        assert carried is not None and carried.status == "open"


async def test_a_reopen_and_a_second_close_give_the_same_month_back(
    db_session: AsyncSession,
) -> None:
    """1.2: the reopen takes the close back by its own source ids, the in-place rows included, and
    the close after it writes the same month again."""

    async def state() -> list[tuple[object, ...]]:
        rows = await db_session.execute(
            select(
                BudgetEnvelope.month_key, BudgetEnvelope.category_id, BudgetEnvelope.status,
                BudgetEnvelope.rollover_out_minor, BudgetEnvelope.closing_balance_minor,
                BudgetEnvelope.opening_balance_minor,
            )
            .order_by(BudgetEnvelope.month_key, BudgetEnvelope.category_id)
            .execution_options(populate_existing=True)
        )
        postings = await db_session.execute(
            select(BudgetEnvelopePosting.source_id, func.count())
            .group_by(BudgetEnvelopePosting.source_id)
            .order_by(BudgetEnvelopePosting.source_id)
        )
        return [*rows.tuples().all(), *postings.tuples().all()]

    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)
        first = await _close(db_session)
        after_first = await state()

        reopened = await budget_envelopes.reopen_month(db_session, month_key=kinds.MONTH)
        await db_session.commit()
        assert reopened.reopened_count == 3
        assert sorted(await kinds.open_rows(db_session, kinds.MONTH)) == sorted(
            [kinds.PARENT, kinds.CLOTHING, kinds.CARE]
        )

        second = await _close(db_session)

        assert await state() == after_first
        assert second.rolled_over_total == first.rolled_over_total
        assert second.closed_count == first.closed_count == 3


async def test_a_spend_without_a_rate_under_a_child_holds_no_month_the_board_already_closed(
    db_session: AsyncSession,
) -> None:
    """1.3: the shape a start before the fix leaves -- the old close closed the board's rows of the
    month and left the two child rows open. A dirham booking on clothing does not hold the month:
    an in-place row is not converted, so no rate is asked for it, and its stored spend stays."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)
        parent = await kinds.stored(db_session, kinds.MONTH, kinds.PARENT)
        assert parent is not None
        parent.status = "closed"
        db_session.add(_aed(kinds.CLOTHING))
        await db_session.commit()

        result = await _close(db_session)

        assert (result.closed_count, result.already_closed_count) == (2, 1)
        assert await kinds.open_rows(db_session, kinds.MONTH) == []
        clothing = await kinds.stored(db_session, kinds.MONTH, kinds.CLOTHING)
        assert clothing is not None and clothing.spent_amount_minor == 0


async def test_the_same_spend_under_a_board_category_still_refuses(
    db_session: AsyncSession,
) -> None:
    """1.3: on the parent, whose row the board folds and the close carries, the dirham refuses the
    month as before (#166), and nothing of it closes."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)
        db_session.add(_aed(kinds.PARENT))
        await db_session.commit()

        with pytest.raises(ValueError, match="^No rate from AED into EUR; month not closed"):
            await budget_envelopes.close_month(db_session, month_key=kinds.MONTH, carry_deficit=True)
        await db_session.rollback()

        assert await kinds.open_rows(db_session, kinds.MONTH) == sorted(
            [kinds.PARENT, kinds.CLOTHING, kinds.CARE]
        )


async def test_a_spend_without_a_rate_under_a_child_of_an_open_parent_refuses_through_the_parent(
    db_session: AsyncSession,
) -> None:
    """1.3, where the parent's row is still open: the child's booking is in the parent's branch
    (#1255), so the parent's own figure has no rate and carrying it would carry an estimate into
    next month (#166). The month refuses on the parent, not on the child's row."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)
        db_session.add(_aed(kinds.CLOTHING))
        await db_session.commit()

        preview = await budget_envelopes.preview_month_close(
            db_session, month_key=kinds.MONTH, carry_deficit=True
        )
        with pytest.raises(ValueError, match="^No rate from AED into EUR; month not closed"):
            await budget_envelopes.close_month(db_session, month_key=kinds.MONTH, carry_deficit=True)
        await db_session.rollback()

    assert [item.category_id for item in preview.items if item.folded] == [kinds.PARENT]


async def test_the_sweep_closes_the_production_month_and_every_recorded_month_after_it(
    db_session: AsyncSession,
) -> None:
    """1.10: after 1 November 2026-10 is recorded and open behind 2026-09. The sweep closes both,
    oldest first, each committed, and leaves the running month alone."""
    with time_machine.travel("2026-11-03 12:00:00", tick=False):
        await kinds.board_ledger(db_session, later_months=(kinds.NEXT,))
        await kinds.kind_a(db_session)

        months = await budget_envelopes.past_open_months(db_session)
        outcomes = await budget_envelopes.close_months_oldest_first(db_session, months, commit=True)

        assert months == [kinds.MONTH, kinds.NEXT]
        assert [(o.month_key, o.rows, o.refusal, o.reason) for o in outcomes] == [
            (kinds.MONTH, 3, None, None),
            (kinds.NEXT, 1, None, None),
        ]
        await db_session.rollback()
        assert await kinds.open_rows(db_session, kinds.MONTH) == []
        assert await kinds.open_rows(db_session, kinds.NEXT) == []
        assert await kinds.open_rows(db_session, "2026-11") == [kinds.PARENT]
        assert await budget_envelopes.past_open_months(db_session) == []
