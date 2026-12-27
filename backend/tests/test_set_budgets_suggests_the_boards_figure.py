"""Suggest in the Set budgets dialog proposes the envelope board's own suggestion (#1977).

The dialog proposed a figure of its own: a top-level category's own outflows on synced accounts,
divided by its months. The envelope counts net, with every subcategory, on every counted account,
so a category that spends through its subcategories was offered next to nothing. The board only
computes its suggestion for its rows, which are the budgeted categories, so the dialog reads one
served for every top-level category: a row's own, and for a category without one what its
envelope would hold.

The ledger: Home with Rent under it, 400 a month on Rent and 20 on Home itself, March to May, the
ledger begun on 1 March. Asked for June, the board's suggestion for the branch is 420.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"
_URL = "/api/v1/budgets/plan-suggestions"


async def _branch(db: AsyncSession, *, budget: float) -> None:
    """Home with Rent under it, and three months of 400 on Rent and 20 on Home."""
    db.add(Account(
        id="acc_plan_sugg", iban="NL91PLAN0000000001", name="Payment account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    ))
    db.add(Category(id="cat_plan_home", name="Home", monthly_budget=budget))
    await db.flush()
    db.add(Category(id="cat_plan_rent", name="Rent", monthly_budget=0.0, parent_id="cat_plan_home"))
    await db.flush()
    for month in (3, 4, 5):
        for cid, amount in (("cat_plan_rent", -400.0), ("cat_plan_home", -20.0)):
            on = date(2026, month, 1)
            db.add(Transaction(
                id=f"txn_plan_{cid}_{month}", account_id="acc_plan_sugg", booking_date=on,
                value_date=on, amount=amount, currency="EUR", category_id=cid,
                counterparty_name="Shop", is_internal_transfer=False,
            ))
    await db.commit()


async def _suggested(client: AsyncClient) -> dict[str, float]:
    resp = await client.get(_URL, params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["month_key"] == _MONTH
    assert body["base_currency"] == "EUR"
    return {item["category_id"]: item["suggested_allocation"] for item in body["items"]}


async def _board(client: AsyncClient) -> dict[str, float]:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    return {item["category_id"]: item["suggested_allocation"] for item in resp.json()["items"]}


async def test_a_category_without_a_budget_is_offered_its_whole_branch(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Home has no budget, so the board has no row and no suggestion for it; the dialog still
    offers what its envelope would hold, Rent included. Neither a subcategory nor an income
    category is a line of the dialog, so neither is offered anything."""
    await _branch(db_session, budget=0.0)

    got = await _suggested(client)

    assert "cat_plan_home" not in await _board(client)
    assert got["cat_plan_home"] == pytest.approx(420.0, abs=0.001)
    assert "cat_plan_rent" not in got
    assert "cat_income" not in got
    assert "cat_salary" not in got


async def test_a_budgeted_category_is_offered_its_rows_own_suggestion(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A category on the board reads the figure its row carries, the target's top-up included:
    Savings aims at 600 and carries 100 into June, so the board suggests 500, not 600."""
    await _branch(db_session, budget=300.0)
    db_session.add(Category(
        id="cat_plan_savings", name="Savings", monthly_budget=100.0, target_amount=600.0,
        target_type="balance",
    ))
    await db_session.flush()
    for key, envelope_id in ((budget_envelopes.shift_month_key(_MONTH, -1), "env_plan_prev"),
                             (_MONTH, "env_plan_now")):
        carried = 100.0 if envelope_id == "env_plan_prev" else 0.0
        db_session.add(BudgetEnvelope(
            id=envelope_id, month_key=key, category_id="cat_plan_savings", opening_balance=0.0,
            budgeted_amount=carried, spent_amount=0.0, closing_balance=carried, status="open",
        ))
    await db_session.commit()

    got = await _suggested(client)
    board = await _board(client)

    assert board["cat_plan_home"] == pytest.approx(420.0, abs=0.001)
    assert got["cat_plan_home"] == board["cat_plan_home"]
    assert board["cat_plan_savings"] == pytest.approx(500.0, abs=0.001)
    assert got["cat_plan_savings"] == board["cat_plan_savings"]


async def test_an_envelope_deeper_in_the_branch_stays_its_own(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A budget two levels down under a budgeted root, which older data holds: the board keeps
    that envelope and leaves its spend out of the root's. Home's suggestion is the 20 booked on
    Home, as on its row, not 420 with the deeper envelope's spend counted twice."""
    await _branch(db_session, budget=300.0)
    db_session.add(Category(
        id="cat_plan_deep", name="Deep", monthly_budget=50.0, parent_id="cat_plan_rent"
    ))
    await db_session.flush()
    rows = (await db_session.execute(
        select(Transaction).where(Transaction.category_id == "cat_plan_rent")
    )).scalars().all()
    for row in rows:
        row.category_id = "cat_plan_deep"
    await db_session.commit()

    got = await _suggested(client)
    board = await _board(client)

    assert board["cat_plan_home"] == pytest.approx(20.0, abs=0.001)
    assert got["cat_plan_home"] == board["cat_plan_home"]


async def test_a_month_that_is_no_month_is_refused(client: AsyncClient) -> None:
    resp = await client.get(_URL, params={"month_key": "2026-13"})
    assert resp.status_code == 422
