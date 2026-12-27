"""A change in a past month without its row moves every later month by the change alone (#2751).

Groceries plans 100 a month. July and September hold their rows of 100; August, past and recorded,
holds none, so the walk counts nothing assigned there. A change made in August used to create the
row at the standing plan and add the change to it, so +10 moved every later month by 110 while the
walk had counted 0 before it. Since #2747 a change there starts from 0: October's available rises
by exactly the 10 that was assigned.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category

pytestmark = pytest.mark.asyncio

_JUL, _AUG, _SEP, _OCT = "2026-07", "2026-08", "2026-09", "2026-10"
# October is the month we are in; with no marker the plans are recorded through September.
_TODAY = "2026-10-15 12:00:00"
_SHOP = "cat_groceries"


def _row(month: str) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2751_{month}", month_key=month, category_id=_SHOP,
        opening_balance=0.0, budgeted_amount=100.0, spent_amount=0.0,
        rollover_in=0.0, rollover_out=0.0, closing_balance=100.0, status="open",
    )


async def _plan_with_july_and_september(db: AsyncSession) -> None:
    """Groceries alone on the board at 100 a month, rows in July and September, none in August."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, _SHOP)
    assert groceries is not None
    groceries.monthly_budget = 100.0
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add_all([_row(_JUL), _row(_SEP)])
    await db.commit()


async def _board(client: AsyncClient, month: str) -> dict[str, Any]:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert resp.status_code == 200, resp.text
    return next(item for item in resp.json()["items"] if item["category_id"] == _SHOP)


def _exact(value: float) -> Decimal:
    return Decimal(str(value))


async def test_ten_assigned_to_august_raises_october_by_ten(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _plan_with_july_and_september(db_session)
    with time_machine.travel(_TODAY, tick=False):
        before = await _board(client, _OCT)
        resp = await client.post(
            "/api/v1/budgets/envelopes/allocate",
            json={"month_key": _AUG, "category_id": _SHOP, "amount": 10.0},
        )
        assert resp.status_code == 200, resp.text
        august = await _board(client, _AUG)
        after = await _board(client, _OCT)
    assert _exact(august["budgeted_amount"]) == Decimal("10")
    assert _exact(after["available_amount"]) - _exact(before["available_amount"]) == Decimal("10")
    assert _exact(after["opening_balance"]) - _exact(before["opening_balance"]) == Decimal("10")
