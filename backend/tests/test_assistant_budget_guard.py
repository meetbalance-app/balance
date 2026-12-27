"""The copilot may only budget a category the reader could have budgeted by hand (#460).

`execute_action("set_category_budget")` resolved a name and wrote `monthly_budget`. The budget
dialog offers three kinds of category to nobody: an income category (a budget is a spending
ceiling — on income it inverts every over/under reading on the dashboard), a SUBcategory (the
budget card rolls a parent's children up into the parent's figure, so a child's own budget is
counted nowhere and shown nowhere), and the internal/uncategorised pair (not spending at all).

Ask the copilot for one of those and it wrote it, because the rule lived in the dialog's filter
and nowhere else. The reader confirming the action sees a sentence saying the budget was set,
and then a dashboard that never mentions it again.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category


async def _act(client: AsyncClient, name: str, amount: float = 250.0) -> tuple[bool, str]:
    response = await client.post(
        "/api/v1/assistant/act",
        json={
            "kind": "set_category_budget",
            "params": {"category": name, "monthly_amount": amount},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    return body["ok"], body["message"]


async def _budget_of(db: AsyncSession, category_id: str) -> float | None:
    row = (
        await db.execute(select(Category).where(Category.id == category_id))
    ).scalar_one_or_none()
    assert row is not None
    return row.monthly_budget


@pytest.mark.asyncio
async def test_an_income_category_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A ceiling on money coming IN reads as overspending the moment you are paid.

    Salaris is also a CHILD of Inkomsten (migration 021), so this pins the order too: the
    reason a reader needs is the one about what the category holds.
    """
    ok, message = await _act(client, "Salaris")

    assert ok is False, message
    assert "income" in message.lower(), message
    assert "transfer" not in message.lower(), message
    assert "uncategori" not in message.lower(), message
    assert await _budget_of(db_session, "cat_salary") == 0.0


@pytest.mark.asyncio
async def test_a_subcategory_is_refused(client: AsyncClient, db_session: AsyncSession) -> None:
    """The budget card rolls children into their parent, so a child's budget is shown nowhere."""
    db_session.add(
        Category(
            id="cat_child_test",
            name="Weekly shop",
            color="#f59e0b",
            icon="shopping-cart",
            parent_id="cat_groceries",
        )
    )
    await db_session.flush()

    ok, message = await _act(client, "Weekly shop")

    assert ok is False, message
    assert "subcategor" in message.lower(), message
    assert await _budget_of(db_session, "cat_child_test") in (0.0, None)


@pytest.mark.asyncio
async def test_a_hidden_category_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Internal transfers are not spending; a budget on them counts your own money twice."""
    ok, message = await _act(client, "Interne Overboeking")

    assert ok is False, message
    assert "internal transfer" in message.lower(), message
    assert "income" not in message.lower(), message
    assert await _budget_of(db_session, "cat_internal") == 0.0


@pytest.mark.asyncio
async def test_the_uncategorised_bucket_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Uncategorised is the absence of a category, so the refusal says that, not income (#2068)."""
    ok, message = await _act(client, "Ongecategoriseerd")

    assert ok is False, message
    assert "uncategori" in message.lower(), message
    assert await _budget_of(db_session, "cat_uncategorized") == 0.0


@pytest.mark.asyncio
async def test_each_kind_is_refused_in_a_sentence_of_its_own(client: AsyncClient) -> None:
    """The help promises a sentence saying which of the three it is; one shared line named all.

    The name is taken out first: each line opens with its own, which made the shared one differ.
    """
    names = ("Salaris", "Interne Overboeking", "Ongecategoriseerd")
    reasons = [(await _act(client, name))[1].replace(f"'{name}'", "") for name in names]

    assert len(set(reasons)) == 3, reasons


@pytest.mark.asyncio
async def test_an_ordinary_expense_category_is_still_written(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The guard must refuse three kinds and not a fourth — the dialog offers this one."""
    ok, message = await _act(client, "Boodschappen", 375.0)

    assert ok is True, message
    assert await _budget_of(db_session, "cat_groceries") == pytest.approx(375.0)
