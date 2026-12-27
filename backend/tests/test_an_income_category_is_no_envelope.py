"""An income category cannot become an envelope (#1955).

A budget is a ceiling on spending, and the board's Spent is net: a salary filed under an envelope
reads as a negative Spent, and Ready to assign falls by the same amount. The copilot refused it and
the Set budgets dialog never offered it, but the category writers took it from anyone else -- the
board's own *+ Envelope* picker among them -- and so did the envelope's allocate route. Every way
in now answers 422, judged on where the category will END UP: a budget set on it, a target set on
it, or a planned category moved under Income.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


async def test_a_budget_on_an_income_category_is_refused(client: AsyncClient) -> None:
    resp = await client.patch("/api/v1/categories/cat_salary", json={"monthly_budget": 100.0})

    assert resp.status_code == 422, resp.text
    assert "income" in resp.json()["detail"]
    salary = (await client.get("/api/v1/categories")).json()
    assert next(c for c in salary if c["id"] == "cat_salary")["monthly_budget"] == 0


async def test_a_target_on_an_income_category_is_refused(client: AsyncClient) -> None:
    resp = await client.patch(
        "/api/v1/categories/cat_income_other",
        json={"target_type": "monthly", "target_amount": 50.0},
    )

    assert resp.status_code == 422, resp.text


async def test_a_new_category_under_income_takes_no_budget(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/categories",
        json={"id": "cat_bonus", "name": "Bonus", "parent_id": "cat_income", "monthly_budget": 75.0},
    )

    assert resp.status_code == 422, resp.text


async def test_a_budgeted_category_cannot_move_under_income(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Category(id="cat_side_job", name="Side job", monthly_budget=40.0))
    await db_session.commit()

    resp = await client.patch("/api/v1/categories/cat_side_job", json={"parent_id": "cat_income"})

    assert resp.status_code == 422, resp.text


async def test_what_an_income_category_may_still_do(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """NOT EVERY WRITE IS REFUSED: a budget an older install left on an income category can be
    taken off, and the category renamed, without the refusal standing in the way."""
    salary = await db_session.get(Category, "cat_salary")
    assert salary is not None
    salary.monthly_budget = 100.0
    await db_session.commit()

    renamed = await client.patch("/api/v1/categories/cat_salary", json={"name": "Wages"})
    cleared = await client.patch("/api/v1/categories/cat_salary", json={"monthly_budget": 0})
    unbudgeted = await client.post(
        "/api/v1/categories",
        json={"id": "cat_gifts_in", "name": "Gifts received", "parent_id": "cat_income"},
    )

    assert renamed.status_code == 200, renamed.text
    assert cleared.status_code == 200, cleared.text
    assert unbudgeted.status_code == 201, unbudgeted.text


async def test_allocating_to_an_income_category_is_refused(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": _MONTH, "category_id": "cat_salary", "amount": 50.0},
    )

    assert resp.status_code == 422, resp.text


async def test_a_positive_adjust_on_an_income_category_is_refused(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/budgets/envelopes/adjust",
        json={"month_key": _MONTH, "category_id": "cat_salary", "amount": 50.0},
    )

    assert resp.status_code == 422, resp.text


async def test_moving_money_into_an_income_category_is_refused(client: AsyncClient) -> None:
    resp = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={
            "month_key": _MONTH,
            "from_category_id": "cat_groceries",
            "to_category_id": "cat_salary",
            "amount": 25.0,
        },
    )

    assert resp.status_code == 422, resp.text
