"""A target does not cap what the stored close carries, as it does not on the board (#1783, #408).

The board takes an envelope's whole surplus into the next month, target or not, and the glossary
says so. The stored close kept #408's cap: above the target the surplus stayed behind as a positive
`closing_balance` and went back to Ready to assign, so with a target set a stored close gave
another opening than the board -- the same kind of gap #1774 closed for the switch. The owner's
decision of 30 September 2026: no cap anywhere. These close a month in a category whose target
sits below its surplus and read the next month's opening from the stored row and from the board.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import (
    PLANS_RECORDED_KEY,
    close_month,
    month_key_for_date,
    preview_month_close,
    record_month_plan,
    shift_month_key,
)
from app.services.budget_rollover import compare_with_stored

# THE MONTHS THESE RECORD ARE ONES THE RECORDING HAS NOT REACHED YET, as when it writes them: the
# clock is fixed and the marker stands before them. A recorded past month without its row reads 0
# assigned (#2260), and a recording of one writes 0.
_TODAY = "2026-06-15 12:00:00"


async def _groceries_with_a_target(db: AsyncSession, month: str, target: float) -> None:
    """One envelope on the board: 300 a month, 100 spent in ``month``, a target of ``target``."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.target_amount = target
    groceries.target_type = "refill"
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add(
        Account(
            id="acc_cap_1783", iban="NL91ABNA0417161783", name="Cap test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    year, mon = (int(part) for part in month.split("-"))
    db.add(
        Transaction(
            id=f"txn_cap_1783_{month}", account_id="acc_cap_1783",
            booking_date=date(year, mon, 11), value_date=date(year, mon, 11),
            amount=-100.0, currency="EUR", category_id="cat_groceries",
        )
    )
    await db.commit()


async def _stored(db: AsyncSession, month: str) -> BudgetEnvelope:
    db.expire_all()
    return (
        await db.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == "cat_groceries"
            )
        )
    ).scalars().one()


async def _board_opening(client: AsyncClient, month: str) -> float:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert resp.status_code == 200, resp.text
    row = next(i for i in resp.json()["items"] if i["category_id"] == "cat_groceries")
    return float(row["opening_balance"])


@pytest.mark.asyncio
@pytest.mark.parametrize("target", [50.0, 0.0])
@time_machine.travel(_TODAY, tick=False)
async def test_the_close_carries_the_whole_surplus_past_a_target(
    client: AsyncClient, db_session: AsyncSession, target: float
) -> None:
    """Target below the 200 left over, and a target of zero: the running month opens at 200 on
    the stored row, as it does on the board, and nothing stays behind for the pool."""
    running = month_key_for_date(today_local())
    ended = shift_month_key(running, -1)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=shift_month_key(ended, -1)))
    await _groceries_with_a_target(db_session, ended, target)
    await record_month_plan(db_session, ended)
    await db_session.commit()

    preview = await preview_month_close(db_session, month_key=ended, carry_deficit=True)
    item = next(i for i in preview.items if i.category_id == "cat_groceries")
    assert float(item.rollover_out.amount) == pytest.approx(200.0), "the whole surplus, not the target"
    assert float(item.closing_balance.amount) == pytest.approx(0.0)
    assert float(item.next_opening_balance.amount) == pytest.approx(200.0)

    result = await close_month(db_session, month_key=ended, carry_deficit=True)
    await db_session.commit()
    assert float(result.rolled_over_total.amount) == pytest.approx(200.0)

    closed = await _stored(db_session, ended)
    assert closed.closing_balance == pytest.approx(0.0), "nothing stays behind for the pool"
    following = await _stored(db_session, running)
    assert following.opening_balance == pytest.approx(200.0)
    assert following.opening_balance == pytest.approx(await _board_opening(client, running))


@pytest.mark.asyncio
@time_machine.travel(_TODAY, tick=False)
async def test_stored_and_derived_agree_after_a_close_with_a_target(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A month closed while the next one is past, with a target below the surplus: the recording
    writes the next row with the whole carry, and the comparison names no rule."""
    closed_month = shift_month_key(month_key_for_date(today_local()), -3)
    following = shift_month_key(closed_month, 1)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=shift_month_key(closed_month, -1)))
    await _groceries_with_a_target(db_session, closed_month, 50.0)
    await record_month_plan(db_session, closed_month)
    await close_month(db_session, month_key=closed_month, carry_deficit=True)
    await record_month_plan(db_session, following)
    await db_session.commit()

    row = await _stored(db_session, following)
    assert (row.opening_balance, row.rollover_in) == (pytest.approx(200.0), pytest.approx(200.0))
    assert row.opening_balance == pytest.approx(await _board_opening(client, following))
    assert await compare_with_stored(db_session, month_key=following) == []
