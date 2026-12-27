"""The answer to allocate, adjust and move is the row the board draws (#2012).

WHAT THIS PINS. After a write, the endpoint answers with the envelope's new figures
(`_serialize_one`). It walked the envelope's category on its own, and on its own a group folds in
every category under it. The board walks its categories together, and a subcategory with a budget
of its own keeps its spend on its own row (`board_subtrees`). So when the budget had moved from
a group to its child, the group's answer counted the child's spend that the board leaves out:
the screen drew one figure after the write and another on the next read.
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
from app.services.budget_envelopes import month_key_for_date, shift_month_key

pytestmark = pytest.mark.asyncio

_FIGURES = ("opening_balance", "budgeted_amount", "spent_amount", "available_amount", "branch_lines")


async def _group_whose_budget_moved_to_its_child(db: AsyncSession) -> str:
    """Home held 120 from last month and has no budget now; Garden, under it, has 200 and spent 80
    this month. Returns the current month."""
    current = month_key_for_date(today_local())
    previous = shift_month_key(current, -1)
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_home", iban="NL91SPNA0000002012", name="Payment account", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id="cat_group_2012", name="Home", monthly_budget=0.0))
    db.add(Category(id="cat_child_2012", name="Garden", monthly_budget=200.0, parent_id="cat_group_2012"))
    await db.flush()
    db.add(
        BudgetEnvelope(
            id=f"env_cat_group_2012_{previous}", month_key=previous, category_id="cat_group_2012",
            opening_balance=0.0, budgeted_amount=300.0, spent_amount=180.0, rollover_in=0.0,
            rollover_out=0.0, closing_balance=120.0, status="closed",
        )
    )
    last_month = date(int(previous[:4]), int(previous[5:7]), 12)
    # On the 1st: a booking spends from its own day, and that day has come on every day of a month.
    this_month = date(int(current[:4]), int(current[5:7]), 1)
    for txn_id, day, amount, category_id in (
        ("txn_home_prev", last_month, -180.0, "cat_group_2012"),
        ("txn_garden_now", this_month, -80.0, "cat_child_2012"),
    ):
        db.add(
            Transaction(
                id=txn_id, account_id="acc_home", booking_date=day, value_date=day, amount=amount,
                currency="EUR", category_id=category_id, counterparty_name="Tuincentrum",
                is_internal_transfer=False,
            )
        )
    await db.commit()
    return current


async def _board_row(client: AsyncClient, month: str, category_id: str) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["category_id"] == category_id)


def _figures(row: dict) -> dict:
    return {name: row[name] for name in _FIGURES}


async def test_the_answer_to_an_allocation_leaves_a_budgeted_child_on_its_own_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    month = await _group_whose_budget_moved_to_its_child(db_session)

    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": month, "category_id": "cat_group_2012", "amount": 10},
    )

    assert response.status_code == 200, response.text
    answer = response.json()
    assert answer["spent_amount"] == pytest.approx(0.0), "Garden's 80 is on Garden's row"
    assert answer["available_amount"] == pytest.approx(130.0)
    assert answer["branch_lines"] == []
    assert _figures(answer) == _figures(await _board_row(client, month, "cat_group_2012"))


async def test_both_answers_of_a_move_are_the_board_rows(client: AsyncClient, db_session: AsyncSession) -> None:
    month = await _group_whose_budget_moved_to_its_child(db_session)

    response = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={"month_key": month, "from_category_id": "cat_group_2012", "to_category_id": "cat_child_2012", "amount": 20},
    )

    assert response.status_code == 200, response.text
    moved = response.json()
    assert _figures(moved["from_envelope"]) == _figures(await _board_row(client, month, "cat_group_2012"))
    assert _figures(moved["to_envelope"]) == _figures(await _board_row(client, month, "cat_child_2012"))
    assert moved["from_envelope"]["available_amount"] == pytest.approx(100.0)
