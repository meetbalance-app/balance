"""A transfer into a hand-kept pot is rolled back on both sides (#1573).

`budget_money_as_of` answers an earlier date by rolling today's accounts total back over what was
booked after it. The one-sided transfer pass also moves a hand-kept pot, by minus the bank row's
amount, and records the pot in `moved_manual_account_id`, and only the bank side was rolled back.
Measured: checking at 1000 today, 500 to the pot three days ago, the pot 1200 -> 1700; five days
back read 3200, where 2700 (1500 + 1200) is right. A past month's Ready to assign was too high by
every such transfer since.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import budget_rollover
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00POTCHK0000015731"
IBAN_POT = "NL00POTSAV0000015732"


async def _accounts(db: AsyncSession, *, pot: float, kind: str = "savings", source: str = "user") -> None:
    """Checking at 1000 as the bank states it today, and a hand-kept pot stated ten days ago."""
    db.add_all([
        Account(id="chk_1573", iban=IBAN_CHK, name="Checking", balance=1000.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, balance_source="provider"),
        Account(id="pot_1573", iban=IBAN_POT, name="Savings pot", balance=pot, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, manual_account_kind=kind,
                balance_source=source, balance_as_of=today_local() - timedelta(days=10)),
    ])
    await db.flush()


async def _transfer(db: AsyncSession, *, moved: bool = False, hidden: bool = False) -> None:
    """500 from checking to the pot three days ago; `moved` as the transfer pass leaves it."""
    booked = today_local() - timedelta(days=3)
    db.add(Transaction(id="t_1573", account_id="chk_1573", booking_date=booked, value_date=booked,
                       amount=-500.0, currency="EUR", counterparty_name="Savings pot",
                       counterparty_iban=IBAN_POT, description="To the pot",
                       is_internal_transfer=moved, is_manual_override=False,
                       moved_manual_account_id="pot_1573" if moved else None,
                       duplicate_of_id="t_1573" if hidden else None))
    await db.flush()


async def _five_days_back(db: AsyncSession) -> float:
    money = await budget_rollover.budget_money_as_of(db, on=today_local() - timedelta(days=5))
    assert money.total is not None
    return float(money.total.amount)


async def test_the_move_into_the_pot_is_rolled_back_with_the_bank_row(db_session: AsyncSession) -> None:
    """The issue's example, through the transfer pass itself: 1500 on checking and 1200 in the pot."""
    await _accounts(db_session, pot=1200.0)
    await _transfer(db_session)

    await match_internal_transfers(db_session)
    await db_session.flush()

    pot = await db_session.get(Account, "pot_1573")
    row = await db_session.get(Transaction, "t_1573")
    assert pot is not None and pot.balance == pytest.approx(1700.0)
    assert row is not None and row.moved_manual_account_id == "pot_1573"
    assert await _five_days_back(db_session) == pytest.approx(2700.0)


async def test_a_hidden_bank_row_is_rolled_back_off_the_bank_only(db_session: AsyncSession) -> None:
    """Hiding the bank row took the 500 back off the pot (`_reverse_manual_balance`), while the
    bank still booked it (#1345): the pot stands at 1200 again and nothing more comes off it."""
    await _accounts(db_session, pot=1200.0, source="transfers")
    await _transfer(db_session, moved=True, hidden=True)

    assert await _five_days_back(db_session) == pytest.approx(2700.0)


async def test_a_pot_whose_bank_was_linked_since_is_not_rolled_back_twice(db_session: AsyncSession) -> None:
    """Once the pot's own bank is linked, its balance is the bank's and its own booking of the 500
    is rolled back like any row: the pass's record of the move must not take it off again."""
    await _accounts(db_session, pot=1700.0, source="provider")
    await _transfer(db_session, moved=True)
    booked = today_local() - timedelta(days=3)
    db_session.add(Transaction(id="t_1573_in", account_id="pot_1573", booking_date=booked,
                               value_date=booked, amount=500.0, currency="EUR"))
    await db_session.flush()

    assert await _five_days_back(db_session) == pytest.approx(2700.0)


async def test_a_move_into_a_broker_account_comes_off_nothing(db_session: AsyncSession) -> None:
    """A broker account is not budget money (#1333): the 500 was budget money until it left
    checking, and the broker's balance is in no total to take it off."""
    await _accounts(db_session, pot=1700.0, kind="broker", source="transfers")
    await _transfer(db_session, moved=True)

    assert await _five_days_back(db_session) == pytest.approx(1500.0)
