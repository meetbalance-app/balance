"""The copilot's brief reads the forecast and Safe-to-spend cards once per ledger version (#1597).

The brief goes to the provider with every message, and its typical month is two whole cards: the
forecast card for a normal month's income and the Safe-to-spend card for the burn. Every message
worked both out in full. They are kept under the questions' ledger version now: a second message
on the same ledger reads neither card, a commit that wrote a row reads both again, and the brief
says what it says with the memo off.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Any

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import assistant_agent, questions

pytestmark = pytest.mark.asyncio


def _spend(tid: str, day: date, amount: float) -> Transaction:
    return Transaction(
        id=f"txn_1597b_{tid}", account_id="acc_1597b", booking_date=day, value_date=day,
        amount=-amount, currency="EUR", category_id="cat_groceries", counterparty_name="Shop",
    )


@time_machine.travel("2026-06-20 12:00:00", tick=False)
async def test_the_brief_reads_the_two_cards_once_per_ledger_version(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(assistant_agent, "_TYPICAL_MONTH_MEMO", True)
    monkeypatch.setattr(assistant_agent, "_typical_month_memo", None)
    db_session.add(Account(id="acc_1597b", iban="NL91BRIF0000015971", name="Payment", balance=3000.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    # Five months from January, each booked on the 1st so the ledger saw it whole. The burn leaves
    # out the highest and the lowest and averages the rest: 500.
    for month, amount in zip(range(1, 6), (400.0, 450.0, 500.0, 550.0, 600.0), strict=True):
        db_session.add(_spend(f"m{month}", date(2026, month, 1), amount))
    await db_session.commit()

    cards: Counter[str] = Counter()
    real_forecast, real_safe_to_spend = dashboard.get_forecast, dashboard.get_safe_to_spend

    async def forecast(*args: Any, **kwargs: Any) -> Any:
        cards["forecast"] += 1
        return await real_forecast(*args, **kwargs)

    async def safe_to_spend(*args: Any, **kwargs: Any) -> Any:
        cards["safe_to_spend"] += 1
        return await real_safe_to_spend(*args, **kwargs)

    monkeypatch.setattr(dashboard, "get_forecast", forecast)
    monkeypatch.setattr(dashboard, "get_safe_to_spend", safe_to_spend)

    async def brief() -> str:
        return await assistant_agent._recent_brief(db_session, today_local(), share_transactions=False)

    first = await brief()
    assert "typical month" in first
    assert "spending €500" in first
    assert await brief() == first
    assert cards == {"forecast": 1, "safe_to_spend": 1}

    # A booking commits a new ledger version: both cards again, and the burn they give now.
    version = questions.ledger_version(db_session)
    db_session.add(_spend("extra", date(2026, 3, 1), 300.0))
    await db_session.commit()
    assert questions.ledger_version(db_session) != version

    after = await brief()
    assert cards == {"forecast": 2, "safe_to_spend": 2}
    assert "spending €533" in after
    # What the memo answers is what the cards answer.
    monkeypatch.setattr(assistant_agent, "_TYPICAL_MONTH_MEMO", False)
    assert await brief() == after
