"""An edit in a past month without a row moves the months after it by the edit (#2270, audit E item 9).

Groceries plans 400 a month and holds one row, June's, with 300 spent; July to September have no
row, and 100 is spent in August and 100 in October, the month we are in. Every month's opening is
the month before's available, floored at 0, and a +10 typed in August moves August and every month
after it by 10: never by the plan of 400 plus the 10, which made the plan real in a month that
assigned nothing.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_SHOP = "cat_groceries"
_TODAY = "2026-10-20 12:00:00"
_MONTHS = ("2026-06", "2026-07", "2026-08", "2026-09", "2026-10")


async def _ledger(db: AsyncSession) -> None:
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, _SHOP)
    assert groceries is not None
    groceries.monthly_budget = 400.0
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add(
        Account(
            id="acc_2270_e9", iban="NL91ABNA0417162270", name="Gap month test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    for n, (day, amount) in enumerate(
        [(date(2026, 6, 10), -300.0), (date(2026, 8, 10), -100.0), (date(2026, 10, 10), -100.0)]
    ):
        db.add(
            Transaction(
                id=f"txn_2270_e9_{n}", account_id="acc_2270_e9", booking_date=day, value_date=day,
                amount=amount, currency="EUR", category_id=_SHOP,
            )
        )
    await db.flush()
    db.add(
        BudgetEnvelope(
            id="env_2270_e9_jun", month_key="2026-06", category_id=_SHOP, opening_balance=0.0,
            budgeted_amount=400.0, spent_amount=300.0, rollover_in=0.0, rollover_out=0.0,
            closing_balance=100.0, status="open",
        )
    )
    await db.commit()


async def _boards(client: AsyncClient) -> dict[str, dict[str, Any]]:
    out = {}
    for month in _MONTHS:
        resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
        assert resp.status_code == 200, resp.text
        out[month] = next(i for i in resp.json()["items"] if i["category_id"] == _SHOP)
    return out


def _identity_holds(boards: dict[str, dict[str, Any]]) -> None:
    for before, after in zip(_MONTHS, _MONTHS[1:], strict=False):
        expected = max(boards[before]["available_amount"], 0.0)
        assert boards[after]["opening_balance"] == pytest.approx(expected), (before, after)


async def test_an_edit_in_a_rowless_past_month_moves_later_months_by_the_edit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    with time_machine.travel(_TODAY, tick=False):
        before = await _boards(client)
        _identity_holds(before)
        resp = await client.post(
            "/api/v1/budgets/envelopes/adjust",
            json={"month_key": "2026-08", "category_id": _SHOP, "amount": 10.0},
        )
        assert resp.status_code == 200, resp.text
        after = await _boards(client)
    _identity_holds(after)
    for month in ("2026-08", "2026-09", "2026-10"):
        moved = after[month]["available_amount"] - before[month]["available_amount"]
        assert moved == pytest.approx(10.0), month
