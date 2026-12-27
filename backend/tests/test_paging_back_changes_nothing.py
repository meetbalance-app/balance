"""A look at a month before an envelope began changes nothing about the months after it (#1607).

THE CASE IS THE ISSUE'S. An envelope budgeted at 400 has its first row this month; last month,
before that row existed, 300 went out under its category. The running balance starts at a
category's first envelope row, and the board used to WRITE a row into any month it was shown -- so
one look at last month put the standing 400 there, moved the start back, and this month opened at
100 with Ready to assign 100 lower, for good, without the reader changing anything.

THIS MONTH'S ROW IS WRITTEN HERE, and no GET writes one since #1643: it is what makes this the
envelope's first month. `test_reading_the_board_writes_no_row.py` holds the rest of that repair --
a gap after the first row, a category with no row at all, and a month's own recording.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_rollover
from app.services.budget_envelopes import month_key_for_date, shift_month_key

pytestmark = pytest.mark.asyncio

_CID = "cat_1607_weekly_shop"


async def _seed(db: AsyncSession) -> tuple[str, str]:
    """Last month and this month, as month keys; the envelope's first row is in the second."""
    current = month_key_for_date(today_local())
    previous = shift_month_key(current, -1)
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_1607", iban="NL91SPN1607000001", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_CID, name="Weekly shop", monthly_budget=400.0))
    await db.flush()
    db.add(
        BudgetEnvelope(
            id=f"env_1607_{current}", month_key=current, category_id=_CID,
            opening_balance=0.0, budgeted_amount=400.0, spent_amount=0.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=400.0, status="open",
        )
    )
    # Last month, before the envelope began: 300 under its category.
    day = date(int(previous[:4]), int(previous[5:7]), 10)
    db.add(
        Transaction(
            id="txn_1607_before", account_id="acc_1607", booking_date=day, value_date=day,
            amount=-300.0, currency="EUR", category_id=_CID,
            counterparty_name="Supermarket", is_internal_transfer=False,
        )
    )
    await db.commit()
    return previous, current


async def _board(client: AsyncClient, month: str) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert response.status_code == 200, response.text
    return response.json()


def _row(board: dict) -> dict:
    return next(item for item in board["items"] if item["category_id"] == _CID)


async def _stored(db: AsyncSession, month: str) -> list[BudgetEnvelope]:
    result = await db.execute(
        select(BudgetEnvelope).where(
            BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == _CID
        )
    )
    return list(result.scalars().all())


async def test_back_and_forth_again_this_month_reads_as_it_did(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The issue's acceptance, figure by figure: the envelope's four and the pool above them."""
    previous, current = await _seed(db_session)
    before = await _board(client, current)
    assert _row(before)["opening_balance"] == pytest.approx(0.0), "the envelope begins this month"

    await _board(client, previous)
    after = await _board(client, current)

    for figure in ("opening_balance", "budgeted_amount", "spent_amount", "available_amount"):
        assert _row(after)[figure] == pytest.approx(_row(before)[figure]), figure
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"])


async def test_the_look_writes_no_row_and_leaves_no_month_open(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No row, so nothing open back there either: a row a look left in last month made it the
    oldest open month, and the close refuses every month after an open one."""
    previous, current = await _seed(db_session)

    await _board(client, previous)

    assert await _stored(db_session, previous) == []
    assert await budget_envelopes.oldest_open_month(db_session) == current


async def test_the_month_looked_at_still_shows_the_plan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """What the reader sees there is unchanged: the standing budget, the month's own spend, and
    what is left of the one against the other -- the reading every other surface gives a month
    without a row. Last month is a recorded past month, so since #2260 (the owner's decision of
    9 November 2026) the plan is not its realised value: it reads 0 assigned and 300 short, on the
    board as on every other surface."""
    previous, _ = await _seed(db_session)

    row = _row(await _board(client, previous))

    assert row["opening_balance"] == pytest.approx(0.0)
    assert row["budgeted_amount"] == pytest.approx(0.0)
    assert row["spent_amount"] == pytest.approx(300.0)
    assert row["available_amount"] == pytest.approx(-300.0)
    standing = await budget_rollover.board_with_standing_budgets(db_session, month_key=previous)
    assert row["available_amount"] == pytest.approx(float(standing[_CID].available.amount))


async def test_the_row_drawn_from_the_plan_keeps_its_place_on_the_board(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Beside the stored rows and in the board's own order -- `sort_order`, NULLs last, then the
    name -- because auto-assign fills in that order when the pool runs short. Appended after the
    stored rows, a placed envelope would drop below every unplaced one in a month it has no row in."""
    previous, _ = await _seed(db_session)
    placed = await db_session.get(Category, _CID)
    assert placed is not None
    placed.sort_order = 1
    db_session.add(Category(id="cat_1607_allotment", name="Allotment", monthly_budget=50.0))
    await db_session.flush()
    db_session.add(
        BudgetEnvelope(
            id=f"env_1607_allotment_{previous}", month_key=previous,
            category_id="cat_1607_allotment", opening_balance=0.0, budgeted_amount=50.0,
            spent_amount=0.0, rollover_in=0.0, rollover_out=0.0, closing_balance=50.0,
            status="open",
        )
    )
    await db_session.commit()

    board = await _board(client, previous)

    assert [item["category_id"] for item in board["items"]] == [_CID, "cat_1607_allotment"]


async def test_assigning_there_is_what_writes_the_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The row a look no longer writes is written by the reader's own change, and the change works
    through into this month the way any correction to a past month does. Last month is a recorded
    past month, so since #2260 (the owner's decision of 9 November 2026) the change's new row starts
    from 0 assigned, not from the plan: 50 there is 250 short, which does not open this month, and
    a further 400 brings it to the 450 that leaves 150."""
    previous, current = await _seed(db_session)

    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": previous, "category_id": _CID, "amount": 50.0},
    )
    assert response.status_code == 200, response.text

    assert [row.budgeted_amount for row in await _stored(db_session, previous)] == [
        pytest.approx(50.0)
    ]
    # 50 assigned, 300 spent: a shortfall does not open the next month.
    assert _row(await _board(client, current))["opening_balance"] == pytest.approx(0.0)

    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": previous, "category_id": _CID, "amount": 400.0},
    )
    assert response.status_code == 200, response.text

    assert [row.budgeted_amount for row in await _stored(db_session, previous)] == [
        pytest.approx(450.0)
    ]
    # 450 assigned, 300 spent: this month opens on the 150 left.
    assert _row(await _board(client, current))["opening_balance"] == pytest.approx(150.0)


async def test_the_close_writes_no_row_there_either(db_session: AsyncSession) -> None:
    """The close goes through the same rows, so the clock does not do what a look no longer does:
    closing last month writes nothing for an envelope that began this month."""
    previous, current = await _seed(db_session)

    result = await budget_envelopes.close_month(
        db_session, month_key=previous, carry_deficit=True
    )

    assert result.closed_count == 0
    assert await _stored(db_session, previous) == []
    walked = await budget_rollover.derived_board(db_session, month_key=current)
    assert float(walked[_CID].opening_balance.amount) == pytest.approx(0.0)
