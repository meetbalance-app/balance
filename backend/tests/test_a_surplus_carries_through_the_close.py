"""A surplus carries through the stored close as it does on the board, whatever the switch (#1774).

The board takes what an envelope has left into the next month in every category -- the owner's
decision of 9 September 2026 -- and #1740 took the switch "Roll over unused budget" out of the
screen because it changed nothing there. `rollover_enabled` stayed on the model and the API, and
the stored close still read it: with it off (the default) the surplus stayed behind as a positive
`closing_balance`, and a new month's row took no carry, so a stored close gave another opening
than the board. These close months in a category with the switch OFF and read the next month's
opening from the stored row and from the board: both are the surplus.
"""

from __future__ import annotations

import ast
from datetime import date
from pathlib import Path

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

_SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"
# THE MONTHS THESE RECORD ARE ONES THE RECORDING HAS NOT REACHED YET, as when it writes them: the
# clock is fixed and the marker stands before them. A recorded past month without its row reads 0
# assigned (#2260), and a recording of one writes 0.
_TODAY = "2026-06-15 12:00:00"


async def _groceries_with_the_switch_off(db: AsyncSession, month: str) -> None:
    """One envelope on the board: 300 a month, the switch off, 100 spent in ``month``."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.rollover_enabled = False
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add(
        Account(
            id="acc_carry_1774", iban="NL91ABNA0417161774", name="Carry test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    year, mon = (int(part) for part in month.split("-"))
    db.add(
        Transaction(
            id=f"txn_carry_1774_{month}", account_id="acc_carry_1774",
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
@time_machine.travel(_TODAY, tick=False)
async def test_the_close_carries_a_surplus_into_the_running_month_with_the_switch_off(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The close of the month that just ended writes the running month's row, and it opens at the
    200 left over -- the figure the board shows there."""
    running = month_key_for_date(today_local())
    ended = shift_month_key(running, -1)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=shift_month_key(ended, -1)))
    await _groceries_with_the_switch_off(db_session, ended)
    await record_month_plan(db_session, ended)
    await db_session.commit()

    preview = await preview_month_close(db_session, month_key=ended, carry_deficit=True)
    item = next(i for i in preview.items if i.category_id == "cat_groceries")
    assert float(item.rollover_out.amount) == pytest.approx(200.0)
    assert float(item.closing_balance.amount) == pytest.approx(0.0)
    assert float(item.next_opening_balance.amount) == pytest.approx(200.0)

    result = await close_month(db_session, month_key=ended, carry_deficit=True)
    await db_session.commit()
    assert float(result.rolled_over_total.amount) == pytest.approx(200.0)

    closed = await _stored(db_session, ended)
    assert (closed.status, closed.rollover_out) == ("closed", pytest.approx(200.0))
    assert closed.closing_balance == pytest.approx(0.0), "nothing stays behind for the pool"
    following = await _stored(db_session, running)
    assert following.opening_balance == pytest.approx(200.0)
    assert following.opening_balance == pytest.approx(await _board_opening(client, running))


@pytest.mark.asyncio
@time_machine.travel(_TODAY, tick=False)
async def test_the_recording_after_a_close_opens_the_next_month_at_the_surplus(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A month closed while the next one is past: the close writes no row there (#1655), and the
    recording writes it with the carry. Stored and derived then differ in nothing."""
    closed_month = shift_month_key(month_key_for_date(today_local()), -3)
    following = shift_month_key(closed_month, 1)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=shift_month_key(closed_month, -1)))
    await _groceries_with_the_switch_off(db_session, closed_month)
    await record_month_plan(db_session, closed_month)
    await close_month(db_session, month_key=closed_month, carry_deficit=True)
    await record_month_plan(db_session, following)
    await db_session.commit()

    row = await _stored(db_session, following)
    assert (row.opening_balance, row.rollover_in) == (pytest.approx(200.0), pytest.approx(200.0))
    assert row.opening_balance == pytest.approx(await _board_opening(client, following))
    assert await compare_with_stored(db_session, month_key=following) == []


@pytest.mark.asyncio
@time_machine.travel(_TODAY, tick=False)
async def test_an_assignment_after_a_close_opens_the_new_row_at_the_surplus(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A change in a month without a row writes it (`apply_manual_change`), and that row takes the
    closed month's carry like the recording's does."""
    closed_month = shift_month_key(month_key_for_date(today_local()), -3)
    following = shift_month_key(closed_month, 1)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=shift_month_key(closed_month, -1)))
    await _groceries_with_the_switch_off(db_session, closed_month)
    await record_month_plan(db_session, closed_month)
    await close_month(db_session, month_key=closed_month, carry_deficit=True)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": following, "category_id": "cat_groceries", "amount": 50.0},
    )
    assert resp.status_code == 200, resp.text

    row = await _stored(db_session, following)
    assert (row.opening_balance, row.budgeted_amount) == (pytest.approx(200.0), pytest.approx(350.0))
    assert row.opening_balance == pytest.approx(await _board_opening(client, following))


def test_only_the_export_and_the_demo_touch_the_switch_in_the_services() -> None:
    """The field stays on the model and the API (#1740); in the services only the export writes it
    out and the demo seeds it. An attribute, a keyword or a key by that name anywhere else is a
    reading the board does not share."""
    touching = []
    for path in sorted(_SERVICES.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                (isinstance(node, ast.Attribute) and node.attr == "rollover_enabled")
                or (isinstance(node, ast.keyword) and node.arg == "rollover_enabled")
                or (isinstance(node, ast.Constant) and node.value == "rollover_enabled")
            ):
                touching.append(path.relative_to(_SERVICES).as_posix())
    assert sorted(set(touching)) == ["data_export.py", "demo_data.py"]
