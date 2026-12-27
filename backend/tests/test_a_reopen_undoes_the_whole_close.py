"""A reopen undoes the whole close, the rows the board does not show included (#2187, point 5).

`reopen_month` reopens every closed row of its month, with no category filter. Reviewed against
#2186, which made the close take every row of its month -- the board's, an archived or put-aside
category's, and every other open row in place -- and kept as it is: a reopen is the TRUE undo of a
close (R14), the close never happened. Reopening only the rows the board shows would leave the
others closed beside open ones: a half-closed month, which #2186 calls no close, and a re-close
that skips them (`already_closed`) would not be the close it undid.

So the test is a round trip over every kind of row: close, reopen, close again. After the reopen
every row is open with nothing rolled out, every posting the close wrote is gone and the month
after holds no carry; the re-close writes exactly what the first close wrote.
"""

from __future__ import annotations

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.services.budget_envelopes import close_month, reopen_month

pytestmark = pytest.mark.asyncio

_MARCH = "2026-03"
_APRIL = "2026-04"

_SHOP = "cat_2187_shop"
_HOME = "cat_2187_home"
_GIFTS = "cat_2187_gifts"
_HOBBY = "cat_2187_hobby"
_WEDDING = "cat_2187_wedding"
#: A board row, a budgeted group's, an unbudgeted child under it (closed in place), an archived
#: category's and a put-aside one's.
_KINDS = (_SHOP, _HOME, _GIFTS, _HOBBY, _WEDDING)


def _row(month: str, category_id: str, budgeted: float, spent: float = 0.0) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2187_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _march(db: AsyncSession) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2187_reopen", iban="NL91SPN2187000005", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0),
            Category(id=_HOME, name="Home", monthly_budget=300.0),
            Category(id=_GIFTS, name="Gifts", monthly_budget=0.0, parent_id=_HOME),
            Category(id=_HOBBY, name="Old hobby", monthly_budget=50.0, is_archived=True),
            Category(id=_WEDDING, name="Wedding", monthly_budget=0.0, is_hidden_from_budgets=True),
        ]
    )
    await db.flush()
    db.add_all(
        [
            _row(_MARCH, _SHOP, 400.0),
            _row(_MARCH, _HOME, 300.0),
            _row(_MARCH, _GIFTS, 25.0),
            _row(_MARCH, _HOBBY, 50.0, spent=20.0),
            _row(_MARCH, _WEDDING, 60.0),
            _row(_APRIL, _SHOP, 400.0),
            _row(_APRIL, _HOME, 300.0),
            _row(_APRIL, _WEDDING, 0.0),
        ]
    )
    await db.commit()


async def _rows(db: AsyncSession, month: str) -> dict[str, tuple[str, float, float, float]]:
    """Each row of ``month``: status, rollover in, rollover out, closing balance."""
    result = await db.execute(
        select(BudgetEnvelope)
        .where(BudgetEnvelope.month_key == month)
        .execution_options(populate_existing=True)
    )
    return {
        row.category_id: (
            row.status,
            round(row.rollover_in, 2),
            round(row.rollover_out, 2),
            round(row.closing_balance, 2),
        )
        for row in result.scalars().all()
    }


async def _close_postings(db: AsyncSession) -> list[tuple[str, str]]:
    result = await db.execute(
        select(BudgetEnvelopePosting.posting_type, BudgetEnvelopePosting.source_id)
        .where(BudgetEnvelopePosting.source_type == "month_close")
        .order_by(BudgetEnvelopePosting.source_id)
    )
    return list(result.tuples().all())


async def test_a_reopen_opens_every_row_the_close_closed_and_a_reclose_is_the_same_close(
    db_session: AsyncSession,
) -> None:
    await _march(db_session)
    march_before, april_before = await _rows(db_session, _MARCH), await _rows(db_session, _APRIL)

    with time_machine.travel("2026-04-20 12:00:00", tick=False):
        first = await close_month(db_session, month_key=_MARCH, carry_deficit=True)
        await db_session.commit()
        march_closed, april_closed = await _rows(db_session, _MARCH), await _rows(db_session, _APRIL)
        postings = await _close_postings(db_session)

        reopened = await reopen_month(db_session, month_key=_MARCH)
        await db_session.commit()
        march_reopened, april_reopened = await _rows(db_session, _MARCH), await _rows(db_session, _APRIL)
        left = await _close_postings(db_session)

        second = await close_month(db_session, month_key=_MARCH, carry_deficit=True)
        await db_session.commit()

    assert first.closed_count == len(_KINDS)
    assert {status for status, *_ in march_closed.values()} == {"closed"}
    # Every kind, the three the board does not show included, opens again.
    assert reopened.reopened_count == len(_KINDS)
    assert march_reopened == march_before
    assert april_reopened == april_before
    assert reopened.rollback_total == first.rolled_over_total
    assert left == []
    # And closing it again is the same close: the same rows, carries and postings.
    assert (second.closed_count, second.rolled_over_total) == (first.closed_count, first.rolled_over_total)
    assert await _rows(db_session, _MARCH) == march_closed
    assert await _rows(db_session, _APRIL) == april_closed
    assert await _close_postings(db_session) == postings
