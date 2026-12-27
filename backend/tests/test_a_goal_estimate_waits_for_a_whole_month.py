"""A savings goal names no estimated month before one whole observed month (#1537).

`projected_completion` divided what is still missing by six months of arrivals and put no floor
under what had been seen: one deposit on a ledger three days old already named a month, in the
place on the card where the reader's own target month goes. The floor is the forecast's first
(#763): a month counts once it has ended and the account was already seen on its 1st. An account is
seen from its first booking, or from the day it was added when that is earlier, because a hand-kept
account grows by corrections and may have no booking at all.

Every case reads EUR 4,000 of a EUR 10,000 goal, and a case with a pace has one of EUR 100 a month:
sixty months on from September 2026, so the month an estimate names is September 2031. The pace
averages the whole months seen, so below one there is no pace either (#1741).
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.transaction import Transaction
from app.schemas.dashboard import SavingsGoal

pytestmark = pytest.mark.asyncio

#: The day the card is read. September has not ended, so August is the newest month that can be
#: whole.
_TODAY = date(2026, 9, 20)
#: What EUR 6,000 still missing at EUR 100 a month names, sixty months on from September 2026.
_ESTIMATE = date(2031, 9, 1)


def _goal_account(
    account_id: str, iban: str, *, added: datetime, is_manual: bool = False
) -> Account:
    return Account(
        id=account_id, iban=iban, name="Emergency fund", balance=4000.0, currency="EUR",
        is_active=True, is_manual=is_manual,
        manual_account_kind="savings" if is_manual else None,
        savings_goal=10000.0,
        # Stamped (naive UTC, as the column holds it), not left to the database's clock: the day
        # an account was added is part of what the floor reads.
        created_at=added,
    )


def _deposit(tid: str, account_id: str, on: date, amount: float) -> Transaction:
    return Transaction(
        id=tid, account_id=account_id, booking_date=on, value_date=on, amount=amount,
        currency="EUR", description="Monthly transfer", is_internal_transfer=True,
    )


async def _goal(db: AsyncSession, account_id: str) -> SavingsGoal:
    return next(g for g in await savings_goals_in_base(db, _TODAY) if g.account_id == account_id)


async def test_one_deposit_on_a_three_day_ledger_names_no_month(db_session: AsyncSession) -> None:
    db_session.add(
        _goal_account("acc_goal_young", "NL91WAIT0000001537", added=datetime(2026, 9, 17, 9, 0))
    )
    db_session.add(_deposit("txn_goal_young", "acc_goal_young", date(2026, 9, 18), 600.0))
    await db_session.flush()

    goal = await _goal(db_session, "acc_goal_young")

    # No whole month, so no pace (#1741) and no month.
    assert goal.recent_monthly_rate is None
    assert goal.projected_completion is None, (
        f"three days and one deposit named {goal.projected_completion}"
    )


async def test_a_month_that_has_not_ended_is_not_whole(db_session: AsyncSession) -> None:
    """Seen from the 1st of September, the ledger has no whole month on the 20th: it still runs."""
    db_session.add(
        _goal_account("acc_goal_running", "NL92WAIT0000001537", added=datetime(2026, 9, 1, 7, 0))
    )
    db_session.add(_deposit("txn_goal_running", "acc_goal_running", date(2026, 9, 1), 600.0))
    await db_session.flush()

    goal = await _goal(db_session, "acc_goal_running")

    assert goal.recent_monthly_rate is None
    assert goal.projected_completion is None, (
        f"a month that has not ended named {goal.projected_completion}"
    )


async def test_one_whole_observed_month_names_the_month(db_session: AsyncSession) -> None:
    """Linked last week, with history from 20 July: August was seen whole, EUR 100 arrived in it,
    so the month is named. The first booking, not the day of linking, is where the account was
    first seen."""
    db_session.add(
        _goal_account("acc_goal_whole", "NL93WAIT0000001537", added=datetime(2026, 9, 15, 9, 0))
    )
    db_session.add_all(
        [
            _deposit("txn_goal_whole_jul", "acc_goal_whole", date(2026, 7, 20), 300.0),
            _deposit("txn_goal_whole_aug", "acc_goal_whole", date(2026, 8, 18), 100.0),
        ]
    )
    await db_session.flush()

    goal = await _goal(db_session, "acc_goal_whole")

    assert goal.projected_completion == _ESTIMATE


async def test_a_hand_kept_account_is_seen_from_the_day_it_was_added(
    db_session: AsyncSession,
) -> None:
    """No booking at all, a correction of EUR 200 in August, and the account kept since June: the
    corrections are its pace and June its first day, so July and August are whole, EUR 100 each."""
    db_session.add(
        _goal_account(
            "acc_goal_manual", "NL94WAIT0000001537", added=datetime(2026, 6, 10, 9, 0),
            is_manual=True,
        )
    )
    await db_session.flush()
    db_session.add(
        AccountBalanceAdjustment(
            account_id="acc_goal_manual", old_balance=3800.0, new_balance=4000.0, delta=200.0,
            reason="correction", created_at=datetime(2026, 8, 18, 9, 0),
        )
    )
    await db_session.flush()

    goal = await _goal(db_session, "acc_goal_manual")

    assert goal.recent_monthly_rate is not None
    assert float(goal.recent_monthly_rate.amount) == pytest.approx(100.0)
    assert goal.projected_completion == _ESTIMATE
