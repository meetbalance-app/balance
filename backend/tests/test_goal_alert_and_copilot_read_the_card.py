"""The goal alert and the copilot read the goal card's own figures (#1337).

The card converts a foreign account's balance to EUR before setting it against a goal stored in EUR,
and counts arriving money in its pace. The alert compared the NATIVE balance with the goal and read
its pace from hand-typed corrections alone; the copilot divided the native balance by the goal. A
dollar account with USD 3000 at 0.5 against a EUR 10000 goal is 15 % there, not 30 %.
"""
from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.schemas.money import money_number
from app.services import alerts, assistant

pytestmark = pytest.mark.asyncio


async def _seed(db: AsyncSession) -> None:
    # Added a year ago: an account seen less than one whole month has no pace to warn about (#1741).
    db.add(Account(id="acc_goal_1337", iban="NL05TEST0000013371", name="Dollar fund", balance=3000.0,
                   currency="USD", is_active=True, is_manual=False, savings_goal=10000.0,
                   savings_target_date=today_local() + timedelta(days=300),
                   created_at=datetime.combine(today_local() - timedelta(days=365), time(9, 0))))
    db.add(ExchangeRate(currency="USD", rate=0.5, source="test"))
    await db.flush()
    # USD 60 arrived last month: a pace to set against the required one, since no pace raises no
    # alert (#1781).
    last_month = (today_local().replace(day=1) - timedelta(days=1)).replace(day=1)
    db.add(Transaction(id="txn_goal_1337", account_id="acc_goal_1337", booking_date=last_month,
                       value_date=last_month, amount=60.0, currency="USD", description="Transfer",
                       is_internal_transfer=True))
    await db.flush()


async def test_the_alert_measures_the_goal_in_euro(db_session: AsyncSession) -> None:
    await _seed(db_session)
    found = [a for a in await alerts._goal_risk_alerts(db_session, today_local()) if a.account_id == "acc_goal_1337"]
    assert len(found) == 1
    months = alerts._months_remaining(today_local(), today_local() + timedelta(days=300))
    assert money_number(found[0].limit) == pytest.approx(round((10000.0 - 1500.0) / months, 2))


async def test_the_copilot_reports_the_progress_in_euro(db_session: AsyncSession) -> None:
    await _seed(db_session)
    today = today_local()
    answer = await assistant.execute_query(
        db_session, AssistantQuery(intent="goal_progress", date_from=today.replace(day=1), date_to=today), source="test"
    )
    row = next(r for r in answer.rows if r.label == "Dollar fund")
    assert row.amount == pytest.approx(15.0)
