"""The two transitions of the category routes that leave a row outside the board (#2187, point 3).

#2186 named the open rows the month close used to leave behind. Two of them the category routes
still make, and that is allowed: a budget is the reader's to change. What each does is stated here
and pinned -- on the board, on Ready to assign and at the close -- with the money followed through:

  B  A child's budget set to 0, then its parent budgeted: the child is no envelope under a group
     that carries the budget for its branch, its row leaves the board, its spend is the group's,
     and the close closes the row in place, carrying nothing.
  C  A budget set to 0 in the middle of a month: the month's row follows the plan to 0 (the bridge,
     `resync_default_budget`). With nothing spent the envelope holds nothing, leaves the board and
     its money goes back to Ready to assign; the close closes the row in place. With a spend it
     stays on the board as a red envelope budgeted at 0, and the close carries the shortfall.

Every figure is made up.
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
from app.services.budget_envelopes import (
    PLANS_RECORDED_KEY,
    close_month,
    record_the_month_that_ended,
)

pytestmark = pytest.mark.asyncio

_MONTH = "2026-09"
_NEXT = "2026-10"
_TODAY = "2026-09-15 12:00:00"
_AFTER = "2026-10-02 12:00:00"

_SHOPPING = "cat_2187_shopping"
_GIFTS = "cat_2187_gifts"
_HOBBY = "cat_2187_hobby"
_CRAFTS = "cat_2187_crafts"


async def _ledger(db: AsyncSession) -> None:
    """2000 on the account. Shopping, a group without a budget, holds Gifts (25 a month, 10 spent);
    Hobby (50, nothing spent) and Crafts (40, 20 spent) stand alone. September's rows are written as
    the board's recording writes them, and the plan is recorded through August."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2187_kinds", iban="NL91SPN2187000003", name="Payment account",
            balance=2000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_SHOPPING, name="Shopping", monthly_budget=0.0, sort_order=1),
            Category(id=_GIFTS, name="Gifts", monthly_budget=25.0, parent_id=_SHOPPING, sort_order=2),
            Category(id=_HOBBY, name="Hobby", monthly_budget=50.0, sort_order=3),
            Category(id=_CRAFTS, name="Crafts", monthly_budget=40.0, sort_order=4),
        ]
    )
    await db.flush()
    for category_id, plan in ((_GIFTS, 25.0), (_HOBBY, 50.0), (_CRAFTS, 40.0)):
        db.add(
            BudgetEnvelope(
                id=f"env_2187_{category_id}", month_key=_MONTH, category_id=category_id,
                opening_balance=0.0, budgeted_amount=plan, spent_amount=0.0, rollover_in=0.0,
                rollover_out=0.0, closing_balance=plan, status="open",
            )
        )
    for txn_id, category_id, amount in (("txn_2187_gifts", _GIFTS, -10.0), ("txn_2187_crafts", _CRAFTS, -20.0)):
        db.add(
            Transaction(
                id=txn_id, account_id="acc_2187_kinds", booking_date=date(2026, 9, 5),
                value_date=date(2026, 9, 5), amount=amount, currency="EUR", category_id=category_id,
                counterparty_name="Shop", is_internal_transfer=False,
            )
        )
    db.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-08"))
    await db.commit()


async def _board(client: AsyncClient) -> tuple[dict[str, dict], float]:
    """The board's rows by category, and Ready to assign."""
    with time_machine.travel(_TODAY, tick=False):
        response = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert response.status_code == 200, response.text
    board = response.json()
    return {item["category_id"]: item for item in board["items"]}, board["ready_to_assign"]


async def _patch(client: AsyncClient, category_id: str, body: dict) -> None:
    with time_machine.travel(_TODAY, tick=False):
        response = await client.patch(f"/api/v1/categories/{category_id}", json=body)
    assert response.status_code == 200, response.text


async def _close_september(db: AsyncSession) -> None:
    """What the scheduled close does on the 2nd: record the month that ended, then close it."""
    with time_machine.travel(_AFTER, tick=False):
        assert await record_the_month_that_ended(db) == [_MONTH]
        await db.commit()
        await close_month(db, month_key=_MONTH, carry_deficit=True)
        await db.commit()


async def _stored(db: AsyncSession, month: str, category_id: str) -> BudgetEnvelope | None:
    result = await db.execute(
        select(BudgetEnvelope)
        .where(BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def _open_rows(db: AsyncSession, month: str) -> list[str]:
    result = await db.execute(
        select(BudgetEnvelope.category_id).where(
            BudgetEnvelope.month_key == month, BudgetEnvelope.status == "open"
        )
    )
    return sorted(result.scalars().all())


async def test_kind_b_a_child_unbudgeted_and_then_its_parent_budgeted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    rows, before = await _board(client)
    assert rows[_GIFTS]["available_amount"] == pytest.approx(15.0)

    # The child's budget to 0: the bridge takes the month's row with it, and the 10 spent leaves
    # Gifts 10 short -- still an envelope, a red one budgeted at 0. Its 15 went back to the pool,
    # and the shortfall is counted where the board counts every shortfall, not off the pool.
    await _patch(client, _GIFTS, {"monthly_budget": 0})
    rows, unbudgeted = await _board(client)
    assert (rows[_GIFTS]["budgeted_amount"], rows[_GIFTS]["available_amount"]) == (
        pytest.approx(0.0),
        pytest.approx(-10.0),
    )
    assert unbudgeted - before == pytest.approx(15.0)

    # The parent budgeted: Gifts is no envelope under a group that carries the budget, so it leaves
    # the board, and its 10 is the group's spend (one booking, one envelope). The pool pays the
    # group's 300 less what the branch spent.
    await _patch(client, _SHOPPING, {"monthly_budget": 300})
    rows, grouped = await _board(client)
    assert _GIFTS not in rows
    assert (rows[_SHOPPING]["spent_amount"], rows[_SHOPPING]["available_amount"]) == (
        pytest.approx(10.0),
        pytest.approx(290.0),
    )
    assert grouped - unbudgeted == pytest.approx(-290.0)

    # The close takes Gifts' row in place and carries nothing out of it; the group carries its 290.
    await _close_september(db_session)
    gifts = await _stored(db_session, _MONTH, _GIFTS)
    shopping = await _stored(db_session, _MONTH, _SHOPPING)
    assert gifts is not None and shopping is not None
    assert (gifts.status, gifts.rollover_out) == ("closed", pytest.approx(0.0))
    assert (shopping.status, shopping.rollover_out) == ("closed", pytest.approx(290.0))
    assert await _open_rows(db_session, _MONTH) == []


async def test_kind_c_a_budget_set_to_zero_in_the_middle_of_the_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    rows, before = await _board(client)
    assert rows[_HOBBY]["available_amount"] == pytest.approx(50.0)
    assert rows[_CRAFTS]["available_amount"] == pytest.approx(20.0)

    # Hobby, nothing spent: its row follows the plan to 0, it holds nothing and is no envelope this
    # month. Its 50 is back in Ready to assign.
    await _patch(client, _HOBBY, {"monthly_budget": 0})
    rows, after_hobby = await _board(client)
    assert _HOBBY not in rows
    assert after_hobby - before == pytest.approx(50.0)
    hobby = await _stored(db_session, _MONTH, _HOBBY)
    assert hobby is not None and hobby.budgeted_amount == pytest.approx(0.0)

    # Crafts, 20 spent: at 0 it is 20 short, and a red envelope is an envelope -- it stays on the
    # board budgeted at 0. The 20 it still held goes back to the pool.
    await _patch(client, _CRAFTS, {"monthly_budget": 0})
    rows, after_crafts = await _board(client)
    assert (rows[_CRAFTS]["budgeted_amount"], rows[_CRAFTS]["available_amount"]) == (
        pytest.approx(0.0),
        pytest.approx(-20.0),
    )
    assert after_crafts - after_hobby == pytest.approx(20.0)

    # The close: Hobby's row in place, carrying nothing; Crafts carries its shortfall into October.
    await _close_september(db_session)
    hobby = await _stored(db_session, _MONTH, _HOBBY)
    crafts = await _stored(db_session, _MONTH, _CRAFTS)
    assert hobby is not None and crafts is not None
    assert (hobby.status, hobby.rollover_out) == ("closed", pytest.approx(0.0))
    assert (crafts.status, crafts.rollover_out) == ("closed", pytest.approx(-20.0))
    october = await _stored(db_session, _NEXT, _CRAFTS)
    assert october is not None and october.rollover_in == pytest.approx(-20.0)
    assert await _open_rows(db_session, _MONTH) == []
