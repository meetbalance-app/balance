"""``budget_used_pct_rollup`` on the category breakdown: subtree spend ÷ budget.

The per-row ``budget_used_pct`` understates a parent whose budget covers its children; the rollup
is what the reports' category panels and the health score's budget component read. It never
DECREASES a category's usage, so it cannot flip an over-budget state to under. And an envelope
inside a GROUP (a budgeted child under an unbudgeted parent) is measured against its own budget —
the condition asks "carries a budget", not "is top-level" (#1037).

These claims lived in the tests of the breakdown's budget totals until #1255 took those totals off
the wire; the rollup stayed and so do its tests.
"""
from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

_PERIOD = {"from_date": "2026-06-01", "to_date": "2026-06-30"}
# Read in June itself, where the plan stands: a recorded past month without its row assigns nothing
# (#2260).
_IN_JUNE = "2026-06-20 12:00:00"


def _eb_account(account_id: str) -> Account:
    return Account(
        id=account_id, iban=f"NL91SPN{account_id[-11:].upper():0>11}", name="Spent account",
        balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_the_rollup_counts_children_and_never_decreases_usage(
    client: AsyncClient, db_session: AsyncSession
):
    account = _eb_account("acc_rollup")
    db_session.add(account)
    db_session.add_all([
        Category(id="cat_food", name="Food Test", monthly_budget=100.0),
        Category(id="cat_restaurants", name="Restaurants Test", monthly_budget=0.0, parent_id="cat_food"),
        Category(id="cat_other", name="Other Test", monthly_budget=0.0),
    ])
    await db_session.flush()
    db_session.add_all([
        Transaction(id="rp_food_own", account_id=account.id, booking_date=date(2026, 6, 5),
                    amount=-50.0, currency="EUR", category_id="cat_food", is_internal_transfer=False),
        Transaction(id="rp_food_child", account_id=account.id, booking_date=date(2026, 6, 6),
                    amount=-150.0, currency="EUR", category_id="cat_restaurants", is_internal_transfer=False),
        Transaction(id="rp_unbudgeted", account_id=account.id, booking_date=date(2026, 6, 7),
                    amount=-80.0, currency="EUR", category_id="cat_other", is_internal_transfer=False),
    ])
    await db_session.commit()

    cats = (await client.get("/api/v1/dashboard/categories", params=_PERIOD)).json()
    items = {i["category_id"]: i for i in cats["items"]}

    # Food's per-row pct (own 50 / 100 = 50%) understates; the rollup ((50+150)/100 = 200%) is the
    # real, over-budget usage.
    food = items["cat_food"]
    assert food["budget_used_pct"] == pytest.approx(50.0, abs=0.5)
    assert food["budget_used_pct_rollup"] == pytest.approx(200.0, abs=0.5)
    for item in cats["items"]:
        assert item["budget_used_pct_rollup"] >= item["budget_used_pct"] - MONEY_EPSILON


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_an_envelope_inside_a_group_is_measured_against_its_own_budget(
    client: AsyncClient, db_session: AsyncSession
):
    db_session.add(_eb_account("acc_group"))
    db_session.add_all([
        Category(id="cat_group_daily", name="Daily Group", monthly_budget=0.0),
        Category(
            id="cat_group_groceries", name="Groceries In Group",
            monthly_budget=480.0, parent_id="cat_group_daily",
        ),
    ])
    db_session.add(
        Transaction(
            id="txn_group_spend", account_id="acc_group",
            booking_date=date(2026, 6, 12), value_date=date(2026, 6, 12),
            amount=-200.0, currency="EUR", category_id="cat_group_groceries",
        )
    )
    await db_session.commit()

    cats = (await client.get("/api/v1/dashboard/categories", params=_PERIOD)).json()
    items = {i["category_id"]: i for i in cats["items"]}
    assert items["cat_group_groceries"]["budget_used_pct_rollup"] == pytest.approx(
        200.0 / 480.0 * 100, abs=0.5
    ), "an envelope inside a group is measured against its own budget"
