"""A recorded past month without a row for a category reads 0 assigned, on the board and in the walk
(#2260, item 3; the owner's decision of 9 November 2026).

Groceries plans 300 a month. January holds a row of 300 with 100 spent and is closed, so 200
carries into February; February is past, its plan recorded, and holds no groceries row. The walk
counts nothing assigned there, so March opens at 200 -- while the board drew February at the
standing plan, 300 assigned and 500 available, a figure no month after it carried. The plan is never
the realised value of such a month: the board, the readers that share its definition and a change
made there all start from 0, so the next month opens at the board's own figure. A month with its
row, the month we are in and a month whose plan is not recorded yet keep what they had.
"""

from __future__ import annotations

from datetime import date
from typing import Any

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
from app.services import budget_rollover
from app.services.budget_envelopes import PLANS_RECORDED_KEY

pytestmark = pytest.mark.asyncio

_JAN, _FEB, _MAR, _APR = "2026-01", "2026-02", "2026-03", "2026-04"
# March is the month we are in; with no marker the plans are recorded through February.
_TODAY = "2026-03-20 12:00:00"
_SHOP = "cat_groceries"


def _row(month: str, budgeted: float, spent: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2260_{month}", month_key=month, category_id=_SHOP,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _january(db: AsyncSession, *, february_row: bool = False) -> None:
    """Groceries alone on the board: 300 planned, January's row 300 with 100 spent."""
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
            id="acc_2260", iban="NL91ABNA0417162260", name="Past month test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(
        Transaction(
            id="txn_2260_jan", account_id="acc_2260",
            booking_date=date(2026, 1, 11), value_date=date(2026, 1, 11),
            amount=-100.0, currency="EUR", category_id=_SHOP,
        )
    )
    await db.flush()
    db.add(_row(_JAN, 300.0, 100.0))
    if february_row:
        db.add(_row(_FEB, 300.0, 0.0))
    await db.commit()


async def _board(client: AsyncClient, month: str) -> dict[str, Any]:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert resp.status_code == 200, resp.text
    return next(item for item in resp.json()["items"] if item["category_id"] == _SHOP)


async def _close_january(client: AsyncClient) -> dict[str, Any]:
    """Close January, returning its preview's groceries line."""
    preview = await client.get(
        "/api/v1/budgets/envelopes/close-preview", params={"month_key": _JAN, "carry_deficit": True}
    )
    assert preview.status_code == 200, preview.text
    closed = await client.post(
        "/api/v1/budgets/envelopes/close-month", json={"month_key": _JAN, "carry_deficit": True}
    )
    assert closed.status_code == 200, closed.text
    return next(item for item in preview.json()["items"] if item["category_id"] == _SHOP)


def _figures(item: dict[str, Any]) -> tuple[float, float, float]:
    return (item["opening_balance"], item["budgeted_amount"], item["available_amount"])


async def test_the_board_reads_zero_assigned_in_a_recorded_past_month_without_its_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """February opens at January's 200, assigns nothing and holds 200: not the plan's 300 and 500."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        carried = await _close_january(client)
        february = await _board(client, _FEB)
    assert carried["next_opening_balance"] == pytest.approx(200.0)
    assert _figures(february) == pytest.approx((200.0, 0.0, 200.0))
    stored = await db_session.execute(
        select(BudgetEnvelope).where(BudgetEnvelope.month_key == _FEB)
    )
    assert stored.scalars().all() == [], "the read writes no row"


async def test_the_next_month_opens_at_the_boards_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The close preview's carry, February's board and March's opening are one figure: 200."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        carried = await _close_january(client)
        february = await _board(client, _FEB)
        march = await _board(client, _MAR)
        walked = await budget_rollover.derived_board(db_session, month_key=_FEB)
    assert february["opening_balance"] == pytest.approx(carried["next_opening_balance"])
    assert march["opening_balance"] == pytest.approx(february["available_amount"])
    assert march["opening_balance"] == pytest.approx(200.0)
    assert walked[_SHOP].budgeted_amount.amount == 0
    assert float(walked[_SHOP].available.amount) == pytest.approx(february["available_amount"])


async def test_the_readers_of_the_boards_budget_read_zero_there_too(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The dashboard's card, the copilot, Welzijn and Reports read the board's month
    (`board_with_standing_budgets`): February is 0 assigned and 200 available for them as well."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        month = (await budget_rollover.board_with_standing_budgets(db_session, month_key=_FEB))[_SHOP]
    assert month.budgeted_amount.amount == 0
    assert month.available is not None
    assert float(month.available.amount) == pytest.approx(200.0)


async def test_a_change_in_that_month_starts_from_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Fifty assigned to February by hand is 50, not the plan's 300 plus 50: March opens at 250."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        resp = await client.post(
            "/api/v1/budgets/envelopes/allocate",
            json={"month_key": _FEB, "category_id": _SHOP, "amount": 50.0},
        )
        assert resp.status_code == 200, resp.text
        february = await _board(client, _FEB)
        march = await _board(client, _MAR)
    assert _figures(february) == pytest.approx((200.0, 50.0, 250.0))
    assert march["opening_balance"] == pytest.approx(250.0)


async def test_a_month_with_its_row_is_unchanged(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """With February's own row of 300 the board and the walk read 300: March opens at 500."""
    await _january(db_session, february_row=True)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        february = await _board(client, _FEB)
        march = await _board(client, _MAR)
    assert _figures(february) == pytest.approx((200.0, 300.0, 500.0))
    assert march["opening_balance"] == pytest.approx(500.0)


async def test_a_month_whose_plan_is_not_recorded_yet_keeps_the_plan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Recorded only through January, February's plan still counts in the walk (#1643, #1655): the
    board reads 300 there and March opens at 500, as before."""
    await _january(db_session)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=_JAN))
    await db_session.commit()
    with time_machine.travel(_TODAY, tick=False):
        february = await _board(client, _FEB)
        march = await _board(client, _MAR)
    assert _figures(february) == pytest.approx((200.0, 300.0, 500.0))
    assert march["opening_balance"] == pytest.approx(500.0)


async def test_the_month_we_are_in_and_a_future_month_keep_the_plan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """March, the month we are in, and April, ahead of it, still draw the standing plan of 300."""
    await _january(db_session)
    with time_machine.travel(_TODAY, tick=False):
        await _close_january(client)
        march = await _board(client, _MAR)
        april = await _board(client, _APR)
    assert march["budgeted_amount"] == pytest.approx(300.0)
    assert april["budgeted_amount"] == pytest.approx(300.0)
