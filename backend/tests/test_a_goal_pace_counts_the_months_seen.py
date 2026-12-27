"""A savings goal's pace averages the whole months its account was seen, six at most (#1741).

`recent_monthly_rate` was the growth over 183 days divided by 6.0, so a goal account younger than
six months read a pace too low: one that saves EUR 500 a month since 20 July read EUR 250 on
28 September, `on_track` said False, and the goal alert read the same low pace. Below one whole
month there is no pace at all. Every calendar day is derived from `today_local()`.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import alerts

pytestmark = pytest.mark.asyncio


def _first_of(months_back: int) -> date:
    """The 1st of the month ``months_back`` months before the running one."""
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


async def _goal_account(db: AsyncSession, account_id: str, deposits: list[date]) -> None:
    """A synced goal account first seen on its first deposit: EUR 500 on each of ``deposits``,
    a goal of EUR 10,000 two years out."""
    today = today_local()
    kept = [day for day in deposits if day <= today]
    db.add(Account(
        id=account_id, iban=f"NL00PACE{account_id[-4:]}000000", name="Holiday fund",
        balance=500.0 * len(kept), currency="EUR", is_active=True, is_manual=False,
        savings_goal=10000.0, savings_target_date=today.replace(day=1) + timedelta(days=731),
        created_at=datetime.combine(deposits[0], time(9, 0)),
    ))
    await db.flush()
    db.add_all([
        Transaction(id=f"txn_{account_id}_{n}", account_id=account_id, booking_date=day,
                    value_date=day, amount=500.0, currency="EUR", description="Monthly transfer",
                    is_internal_transfer=True)
        for n, day in enumerate(kept)
    ])
    await db.commit()


async def _card(client: AsyncClient, account_id: str) -> dict:
    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()
    return next(goal for goal in goals if goal["account_id"] == account_id)


async def test_an_account_saving_500_since_the_20th_two_months_back_has_a_pace_of_500(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """EUR 500 on the 20th of each month from two months back (20 July on 28 September): one
    month was seen whole, it holds EUR 500, and that is the pace. It read EUR 250, off track."""
    await _goal_account(
        db_session, "acc_pace_1741", [_first_of(k).replace(day=20) for k in (2, 1, 0)]
    )

    goal = await _card(client, "acc_pace_1741")

    assert goal["recent_monthly_rate"] == pytest.approx(500.0, abs=0.01)
    assert goal["required_monthly"] < 500.0
    assert goal["on_track"] is True
    risk = await alerts._goal_risk_alerts(db_session, today_local())
    assert [a for a in risk if a.account_id == "acc_pace_1741"] == [], "the alert reads that pace"


async def test_an_account_not_yet_seen_a_whole_month_has_no_pace(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """First seen today: no month was seen whole, so there is no pace, and no goal alert built on
    one. It read a sixth of the deposit."""
    today = today_local()
    await _goal_account(db_session, "acc_young_1741", [today])

    goal = await _card(client, "acc_young_1741")

    assert goal["recent_monthly_rate"] is None
    assert goal["on_track"] is None
    risk = await alerts._goal_risk_alerts(db_session, today)
    assert [a for a in risk if a.account_id == "acc_young_1741"] == []
