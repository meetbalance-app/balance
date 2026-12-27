"""A month ahead without a row for a category counts the standing plan, on the board and in the walk
(#2748).

Groceries plans 300 a month; January holds a row of 300 with 100 spent and is closed, so 200 carries
into February, which is past and recorded with no row (0 assigned, #2260). March is the month we are
in: it opens at 200, counts its plan and holds 500. April and May lie ahead and hold no row. The
board drew April at the plan, 300 assigned and 800 available -- a month that has not happened yet is
planned at its budget -- while the walk counted 0 there, so May opened at 500, not at April's 800. The
walk now counts the plan in a month ahead as the board draws it, so each month opens at the board's
figure of the month before it.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover

pytestmark = pytest.mark.asyncio

_JAN, _MAR, _APR, _MAY, _JUN = "2026-01", "2026-03", "2026-04", "2026-05", "2026-06"
# March is the month we are in; with no marker the plans are recorded through February.
_TODAY = "2026-03-20 12:00:00"
_SHOP = "cat_groceries"


def _row(month: str, budgeted: float, spent: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2748_{month}", month_key=month, category_id=_SHOP,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _january(db: AsyncSession, *, april_row: float | None = None) -> None:
    """Groceries alone on the board: 300 planned, January's row 300 with 100 spent; 2000 on the
    accounts."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, _SHOP)
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add(
        Account(
            id="acc_2748", iban="NL91ABNA0417164300", name="Month ahead test account",
            balance=2000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(
        Transaction(
            id="txn_2748_jan", account_id="acc_2748",
            booking_date=date(2026, 1, 11), value_date=date(2026, 1, 11),
            amount=-100.0, currency="EUR", category_id=_SHOP,
        )
    )
    await db.flush()
    db.add(_row(_JAN, 300.0, 100.0))
    if april_row is not None:
        db.add(_row(_APR, april_row, 0.0))
    await db.commit()


async def _board(client: AsyncClient, month: str) -> dict[str, Any]:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert resp.status_code == 200, resp.text
    return next(item for item in resp.json()["items"] if item["category_id"] == _SHOP)


async def _close_january(client: AsyncClient) -> None:
    closed = await client.post(
        "/api/v1/budgets/envelopes/close-month", json={"month_key": _JAN, "carry_deficit": True}
    )
    assert closed.status_code == 200, closed.text


def _figures(item: dict[str, Any]) -> tuple[float, float, float]:
    return (item["opening_balance"], item["budgeted_amount"], item["available_amount"])


async def test_each_month_ahead_opens_at_the_boards_figure_of_the_month_before(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """March 200 + 300 = 500; April 500 + 300 = 800; May opens at April's 800, June at May's 1100."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        march = await _board(client, _MAR)
        april = await _board(client, _APR)
        may = await _board(client, _MAY)
        june = await _board(client, _JUN)
    assert _figures(march) == pytest.approx((200.0, 300.0, 500.0))
    assert _figures(april) == pytest.approx((500.0, 300.0, 800.0))
    assert _figures(may) == pytest.approx((800.0, 300.0, 1100.0))
    assert june["opening_balance"] == pytest.approx(may["available_amount"])


async def test_ready_to_assign_falls_by_the_plan_in_each_month_ahead(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The owner's ruling of 11 November 2026, option A: a month ahead counts the planned amount.
    Ready to assign is the accounts less what the envelopes hold, so with 2000 on the accounts it
    stands at 1500 in March, 1200 in April and 900 in May: each month ahead takes its plan from it,
    and each month's figure still adds up with what its envelopes hold to the accounts."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        boards = {}
        for month in (_MAR, _APR, _MAY, _JUN):
            resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
            assert resp.status_code == 200, resp.text
            boards[month] = resp.json()
    pools = {month: board["ready_to_assign"] for month, board in boards.items()}
    assert pools == pytest.approx({_MAR: 1500.0, _APR: 1200.0, _MAY: 900.0, _JUN: 600.0})
    for month, board in boards.items():
        assert board["ready_to_assign"] + board["total_available"] + board["total_overspent"] == (
            pytest.approx(2000.0)
        ), month


async def test_the_walk_counts_the_plan_in_a_month_ahead(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The walk's own April is the plan's 300, marked as the plan, and holds what the board draws;
    no read writes a row."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        april = await _board(client, _APR)
        walked = await budget_rollover.derived_board(db_session, month_key=_APR)
        standing = await budget_rollover.board_with_standing_budgets(db_session, month_key=_MAY)
    assert walked[_SHOP].from_plan
    assert float(walked[_SHOP].budgeted_amount.amount) == pytest.approx(300.0)
    assert walked[_SHOP].available is not None
    assert float(walked[_SHOP].available.amount) == pytest.approx(april["available_amount"])
    assert standing[_SHOP].available is not None
    assert float(standing[_SHOP].available.amount) == pytest.approx(1100.0)
    stored = await db_session.execute(
        select(BudgetEnvelope.month_key).where(BudgetEnvelope.month_key > _MAR)
    )
    assert stored.scalars().all() == [], "a read writes no row"


async def test_a_month_ahead_with_its_row_keeps_its_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """April's own row of 50 is 50, not the plan: April holds 550 and May opens at it."""
    await _january(db_session, april_row=50.0)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        april = await _board(client, _APR)
        may = await _board(client, _MAY)
    assert _figures(april) == pytest.approx((500.0, 50.0, 550.0))
    assert may["opening_balance"] == pytest.approx(550.0)


async def test_an_assignment_to_a_month_ahead_starts_from_the_plan_it_replaces(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Fifty assigned to April by hand writes its row from the plan, 350, and May opens at 850."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        resp = await client.post(
            "/api/v1/budgets/envelopes/allocate",
            json={"month_key": _APR, "category_id": _SHOP, "amount": 50.0},
        )
        assert resp.status_code == 200, resp.text
        april = await _board(client, _APR)
        may = await _board(client, _MAY)
    assert _figures(april) == pytest.approx((500.0, 350.0, 850.0))
    assert may["opening_balance"] == pytest.approx(850.0)


async def test_a_month_past_the_walks_horizon_still_reads_the_plan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Beyond `PLAN_AHEAD_MONTHS` the walk counts 0 again, so a board decades ahead is answered,
    not refused for its span, and draws the plan in the month it shows."""
    await _january(db_session)
    far = budget_rollover.shift_month_key(_MAR, budget_rollover.PLAN_AHEAD_MONTHS + 1)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        edge = await _board(client, budget_rollover.shift_month_key(_MAR, budget_rollover.PLAN_AHEAD_MONTHS))
        beyond = await _board(client, far)
        decades = await _board(client, "2100-12")
    assert edge["budgeted_amount"] == pytest.approx(300.0)
    assert beyond["opening_balance"] == pytest.approx(edge["available_amount"])
    assert beyond["budgeted_amount"] == pytest.approx(300.0)
    assert decades["budgeted_amount"] == pytest.approx(300.0)


async def test_a_reader_of_the_standing_budget_draws_the_plan_past_the_walks_horizon(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The copilot, Welzijn and Reports read `board_with_standing_budgets` (#3034). Past
    `PLAN_AHEAD_MONTHS` the walk counts 0 assigned in a month without its row; that reader adds the
    standing plan there, as the board draws it: assigned at the plan, available by the plan more
    than the walk's. A plan under one whole unit counts too."""
    await _january(db_session)
    other = (
        await db_session.execute(
            select(Category)
            .where(Category.id != _SHOP, Category.parent_id.is_(None))
            .order_by(Category.id)
            .limit(1)
        )
    ).scalar_one()
    other.monthly_budget = 0.5
    other.is_archived = False
    other.is_hidden_from_budgets = False
    await db_session.commit()
    far = budget_rollover.shift_month_key(_MAR, budget_rollover.PLAN_AHEAD_MONTHS + 1)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        walked = await budget_rollover.derived_board(db_session, month_key=far)
        standing = await budget_rollover.board_with_standing_budgets(db_session, month_key=far)
    for category_id, plan in ((_SHOP, "300"), (other.id, "0.5")):
        walk, read = walked[category_id], standing[category_id]
        assert not walk.from_plan
        assert walk.budgeted_amount is not None and walk.budgeted_amount.amount == 0
        assert walk.available is not None and read.available is not None
        assert read.budgeted_amount is not None and read.budgeted_amount.amount == Decimal(plan)
        assert read.available.amount == walk.available.amount + Decimal(plan), category_id


async def test_the_walk_counts_a_plan_only_for_a_budgeted_category_on_the_board(
    db_session: AsyncSession,
) -> None:
    """The month we are in counts a category's standing plan only where the category is budgeted
    (a plan above 0, half a unit included), not archived and not hidden from the budgets (#3034): a
    holder the walk is given beside the board's categories has no plan to count. No month asked
    reads no month."""
    await _january(db_session)
    picked = (
        await db_session.execute(
            select(Category)
            .where(Category.id != _SHOP, Category.parent_id.is_(None))
            .order_by(Category.id)
            .limit(4)
        )
    ).scalars().all()
    assert len(picked) == 4
    archived, hidden, unbudgeted, half = picked
    for category, budget in ((archived, 300.0), (hidden, 300.0), (unbudgeted, 0.0), (half, 0.5)):
        category.monthly_budget = budget
        category.is_archived = category is archived
        category.is_hidden_from_budgets = category is hidden
    await db_session.commit()
    with time_machine.travel(_TODAY, tick=False):
        march = (
            await budget_rollover.derived_months_for_categories(db_session, picked, month_keys=[_MAR])
        )[_MAR]
        nothing = await budget_rollover.derived_months_for_categories(db_session, picked, month_keys=[])
    assert nothing == {}
    for category in (archived, hidden, unbudgeted):
        row = march[category.id]
        assert not row.from_plan, category.id
        assert row.budgeted_amount is not None and row.budgeted_amount.amount == 0, category.id
    assert march[half.id].from_plan
    assert march[half.id].budgeted_amount is not None
    assert march[half.id].budgeted_amount.amount == Decimal("0.5")
