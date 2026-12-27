"""No pace, no warning on pace (#1781).

A goal account on which nothing arrived in the whole months it was seen has no pace: the card's
row showed a dash, and `on_track` was None. The goal alert read that as a pace of zero and warned,
naming the account beside "Behind schedule" while the card said it could not tell. Since #2106 such
a goal with a target date is `on_track: false` (behind), and the pace, which the alert reads, stays
None. Every calendar day is derived from `today_local()`.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services import alerts
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio


def _first_of(months_back: int) -> date:
    """The 1st of the month ``months_back`` months before the running one."""
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


async def _goal_account(db: AsyncSession, account_id: str, deposits: list[date], base: str) -> None:
    """A synced goal account added on the 1st three months back, holding 1,000 of the base against a
    goal of 10,000 two years out, with 100 arriving on each of ``deposits``."""
    today = today_local()
    db.add(Account(
        id=account_id, iban=f"NL00GOAL{account_id[-4:]}000000", name="Holiday fund",
        balance=1000.0, currency=base, is_active=True, is_manual=False, savings_goal=10000.0,
        savings_target_date=today.replace(day=1) + timedelta(days=731),
        created_at=datetime.combine(_first_of(3), time(9, 0)),
    ))
    await db.flush()
    db.add_all([
        Transaction(id=f"txn_{account_id}_{n}", account_id=account_id, booking_date=day,
                    value_date=day, amount=100.0, currency=base, description="Transfer",
                    is_internal_transfer=True)
        for n, day in enumerate(deposits)
    ])
    await db.commit()


async def _card(client: AsyncClient, account_id: str) -> dict:
    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()
    return next(goal for goal in goals if goal["account_id"] == account_id)


async def test_nothing_arrived_in_three_whole_months_is_no_pace_and_no_alert(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Seen three whole months, nothing arrived in them: the card has no pace, so the alert has
    nothing to set against the required one. It warned at a pace of 0."""
    await _goal_account(db_session, "acc_idle_1781", [], str(base_currency))

    goal = await _card(client, "acc_idle_1781")
    assert goal["required_monthly"] > 0
    assert goal["recent_monthly_rate"] is None
    # Behind since #2106, measured over three months; the pace the alert reads stays unmeasured.
    assert goal["on_track"] is False

    risk = await alerts._goal_risk_alerts(db_session, today_local())
    assert [a for a in risk if a.account_id == "acc_idle_1781"] == []


async def test_a_pace_below_the_required_one_still_warns(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Control: 100 arrived last month, a pace the card measures and finds short."""
    await _goal_account(db_session, "acc_slow_1781", [_first_of(1)], str(base_currency))

    goal = await _card(client, "acc_slow_1781")
    assert goal["on_track"] is False

    (alert,) = [a for a in await alerts._goal_risk_alerts(db_session, today_local())
                if a.account_id == "acc_slow_1781"]
    assert money_number(alert.amount) == pytest.approx(goal["recent_monthly_rate"])
    assert alert.base_currency == str(base_currency)
