"""A category's share and budget use say they are null where a figure is withheld (#2150, item 2).

`percentage` and `budget_used_pct` were typed as non-null floats, while the endpoint hands back a
NaN for either where the spend or the whole it divides by is withheld (a currency with no exchange
rate), and a NaN goes out as null. A client generated from the schema read both as always a number.
"""
from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.main import app
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


def _field(name: str) -> dict[str, Any]:
    field: dict[str, Any] = app.openapi()["components"]["schemas"]["CategoryBreakdown"]["properties"][name]
    return field


@pytest.mark.parametrize("name", ["percentage", "budget_used_pct"])
async def test_the_schema_marks_the_figure_nullable(name: str) -> None:
    assert {"type": "null"} in _field(name).get("anyOf", [])
    assert "null when a figure is withheld (no exchange rate)" in _field(name)["description"]


async def test_a_withheld_spend_sends_both_as_null(client: AsyncClient, db_session: AsyncSession) -> None:
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add(Account(id="acc_2150_pct", iban="NL91PCTS0000021502", name="Payment", balance=1000.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    db_session.add(Category(id="cat_2150_yen", name="Yen 2150", monthly_budget=400.0))
    await db_session.flush()
    today = today_local()
    first = today.replace(day=1)
    # Yen nobody has a rate for: the category's spend, and with it the period's whole, is withheld.
    db_session.add(Transaction(id="t2150_jpy", account_id="acc_2150_pct", amount=-5000.0, currency="JPY",
                               booking_date=first, description="t2150_jpy", category_id="cat_2150_yen"))
    await db_session.flush()

    body = (
        await client.get("/api/v1/dashboard/categories",
                         params={"from_date": first.isoformat(), "to_date": today.isoformat()})
    ).json()
    item = next(i for i in body["items"] if i["category_id"] == "cat_2150_yen")
    # THE INSTRUMENT: the spend itself is withheld, and the budget is a figure.
    assert item["total"] is None and item["budget"] == pytest.approx(400.0)
    assert item["percentage"] is None
    assert item["budget_used_pct"] is None
