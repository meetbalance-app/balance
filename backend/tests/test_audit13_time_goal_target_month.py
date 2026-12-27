"""Audit 13 (TIME-6): a savings goal goes silent in its own target month.

`savings_goals_in_base` counts `months_remaining` in calendar months, `(target.year - today.year)
* 12 + target.month - today.month`, and only sets `required_monthly` while that is above 0. In
the month the target date falls in it is 0, so `required_monthly` is null, `on_track` falls back
to null ("cannot tell") and `alerts._goal_risk_alerts` skips the goal (it needs a
`required_monthly`). The month before, the same goal was `on_track: false` with a CRITICAL risk
alert. In the deadline month -- the last chance to act -- the card stops saying "behind" and the
warning disappears, with 2,000 of 5,000 still missing.
"""
from __future__ import annotations

from datetime import date, datetime, time

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import alerts
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio

_TARGET = date(2026, 11, 30)


async def _goal_due_end_of_november(db: AsyncSession, base: str) -> None:
    """3,000 saved of 5,000, due 30 November 2026; 100 arrived on the 10th of May..October."""
    db.add(Account(
        id="acc_a13_goal", iban="NL00GOAL0013000000", name="Holiday fund", balance=3000.0,
        currency=base, is_active=True, is_manual=False, savings_goal=5000.0,
        savings_target_date=_TARGET, created_at=datetime.combine(date(2026, 1, 1), time(9, 0)),
    ))
    for month in range(5, 11):
        db.add(Transaction(
            id=f"tx_a13_goal_{month}", account_id="acc_a13_goal", booking_date=date(2026, month, 10),
            value_date=date(2026, month, 10), amount=100.0, currency=base, description="Saving",
        ))
    await db.commit()


async def _card_and_alert(client: AsyncClient, db: AsyncSession, day: str) -> tuple[dict, list]:
    with time_machine.travel(f"{day} 12:00:00", tick=False):
        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()
    goal = next(g for g in goals if g["account_id"] == "acc_a13_goal")
    risk = [a for a in await alerts._goal_risk_alerts(db, date.fromisoformat(day)) if a.account_id == "acc_a13_goal"]
    return goal, risk


async def test_a_goal_is_still_behind_in_its_target_month(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _goal_due_end_of_november(db_session, str(base_currency))

    # Control: on 20 October the goal is behind and the alert is critical.
    october, october_risk = await _card_and_alert(client, db_session, "2026-10-20")
    assert october["on_track"] is False and october_risk and october_risk[0].severity == "critical"

    november, november_risk = await _card_and_alert(client, db_session, "2026-11-13")

    assert november["on_track"] is False, (
        f"on 13 Nov, 17 days before the target of {_TARGET} with {november['current_balance']} of "
        f"{november['goal']} saved, the card says on_track={november['on_track']!r} "
        f"(required_monthly={november['required_monthly']!r}, months_remaining={november['months_remaining']}); "
        f"a month earlier it said behind"
    )
    assert november_risk, "the critical goal-risk alert of October is gone in the target month itself"


async def test_a_goal_past_its_target_date_with_money_missing_is_behind(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _goal_due_end_of_november(db_session, str(base_currency))

    december, december_risk = await _card_and_alert(client, db_session, "2026-12-05")

    assert december["on_track"] is False, december
    assert december["months_remaining"] == 0
    assert december["required_monthly"] is not None, "the whole remainder is asked, not nothing"
    assert december_risk and december_risk[0].severity == "critical"


async def test_a_goal_reached_in_its_target_month_is_on_track_and_asks_nothing(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _goal_due_end_of_november(db_session, str(base_currency))
    db_session.add(Transaction(
        id="tx_a13_goal_topup", account_id="acc_a13_goal", booking_date=date(2026, 11, 2),
        value_date=date(2026, 11, 2), amount=2000.0, currency=str(base_currency), description="Top-up",
    ))
    account = await db_session.get(Account, "acc_a13_goal")
    assert account is not None
    account.balance = 5000.0
    await db_session.commit()

    november, november_risk = await _card_and_alert(client, db_session, "2026-11-13")

    assert november["on_track"] is True, november
    assert november["required_monthly"] is None
    assert not november_risk
