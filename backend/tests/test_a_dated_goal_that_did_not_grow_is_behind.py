"""A dated savings goal whose balance did not grow over the months seen is behind (#2106, item 5).

WHAT WAS WRONG. `on_track` was only answered with a pace, and a pace only where something arrived,
so a goal with a target date, a required monthly amount and three whole months in which nothing
arrived came back `on_track: null`: the card printed its dash and the well-being score left the goal
out as unmeasured, where the months were measured and the goal fell behind in every one of them.

WHAT HOLDS NOW. Such a goal is `on_track: false`. The pace stays null, so the projection names no
month and the pace alert stays silent (#1781: no pace, no warning on pace). Before one whole month,
and without a target date, `on_track` stays null as before. Every calendar day is derived from
`today_local()`.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.services import alerts
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio


def _first_of(months_back: int) -> date:
    """The 1st of the month ``months_back`` months before the running one."""
    first = today_local().replace(day=1)
    for _ in range(months_back):
        first = (first - timedelta(days=1)).replace(day=1)
    return first


async def _idle_goal(db: AsyncSession, account_id: str, base: str, *, months_back: int, dated: bool) -> None:
    """A synced goal account holding 1,000 of the base against a goal of 10,000, added on the 1st
    ``months_back`` months back, nothing arriving since; due two years out when ``dated``."""
    db.add(Account(
        id=account_id, iban=f"NL00IDLE{account_id[-4:]}000000", name="Holiday fund",
        balance=1000.0, currency=base, is_active=True, is_manual=False, savings_goal=10000.0,
        savings_target_date=today_local().replace(day=1) + timedelta(days=731) if dated else None,
        created_at=datetime.combine(_first_of(months_back), time(9, 0)),
    ))
    await db.commit()


async def _goal(client: AsyncClient, account_id: str) -> dict:
    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()
    return next(goal for goal in goals if goal["account_id"] == account_id)


async def test_a_dated_goal_with_nothing_arriving_in_three_months_is_behind(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _idle_goal(db_session, "acc_idle_2106", str(base_currency), months_back=3, dated=True)

    goal = await _goal(client, "acc_idle_2106")
    assert goal["required_monthly"] > 0
    assert goal["on_track"] is False, "three measured months without growth are no unknown pace"
    assert goal["recent_monthly_rate"] is None
    assert goal["projected_completion"] is None

    health = (await client.get("/api/v1/dashboard/financial-health")).json()
    goals = next(part for part in health["components"] if part["key"] == "goals")
    assert goals["available"] is True, "the score left a measured goal out as unmeasured"
    assert goals["measured"] == 0, "none of one measured goal is on track"
    assert goals["score"] == 0

    # No pace, no warning on pace (#1781): the alert reads the pace, which stays unmeasured.
    risk = await alerts._goal_risk_alerts(db_session, today_local())
    assert [a for a in risk if a.account_id == "acc_idle_2106"] == []


@pytest.mark.parametrize(
    ("months_back", "dated"), [(0, True), (3, False)], ids=["no whole month yet", "no target date"]
)
async def test_without_a_measured_month_or_a_date_it_stays_unknown(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency,
    months_back: int, dated: bool,
) -> None:
    await _idle_goal(db_session, "acc_none_2106", str(base_currency), months_back=months_back, dated=dated)

    assert (await _goal(client, "acc_none_2106"))["on_track"] is None
