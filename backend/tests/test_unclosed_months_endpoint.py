"""`GET /budgets/envelopes/unclosed-months` hands the Budgets screen the open past months as figures (#409).

Until this endpoint, `history_health.unclosed_past_months` reached a screen only as the English
sentence of the `month_unclosed` alert. The screen draws one line from it — the OLDEST month, never
a picker (#273) — so the order the server sends is part of the contract.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category

pytestmark = pytest.mark.asyncio


def _open_row(month: str, category_id: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{month}_{category_id}",
        month_key=month,
        category_id=category_id,
        opening_balance=0.0,
        budgeted_amount=budgeted,
        spent_amount=0.0,
        closing_balance=budgeted,
        status="open",
    )


async def test_no_open_past_month_is_an_empty_list(client: AsyncClient) -> None:
    response = await client.get("/api/v1/budgets/envelopes/unclosed-months")
    assert response.status_code == 200, response.text
    assert response.json() == []


async def test_open_past_months_come_oldest_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    cat = (await db_session.get(Category, "cat_groceries")) or Category(
        id="cat_groceries", name="Groceries", monthly_budget=0.0
    )
    cat.monthly_budget = 250.0  # what the budget is today; the rows below recorded 200
    db_session.add(cat)
    # Three open months, added out of order: the server sorts, the screen does not.
    db_session.add(_open_row("2025-03", "cat_groceries", 200.0))
    db_session.add(_open_row("2025-01", "cat_groceries", 200.0))
    db_session.add(_open_row("2025-02", "cat_groceries", 200.0))
    await db_session.commit()

    response = await client.get("/api/v1/budgets/envelopes/unclosed-months")
    assert response.status_code == 200, response.text
    months = response.json()
    assert [m["month_key"] for m in months] == ["2025-01", "2025-02", "2025-03"]
    # The month and no count: a late close writes no plan (#1655), so 200 then and 250 now costs
    # it nothing, and it closes an archived category's rows with the rest (#1659). No reason
    # either while no catch-up close has stopped at it (#2186).
    assert months[0] == {"month_key": "2025-01", "reason": None, "currencies": []}
