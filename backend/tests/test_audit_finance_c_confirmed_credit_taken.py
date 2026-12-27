"""A credit the reader confirmed as internal is the other leg of one transfer, not of a second
debit the next run finds (#2826, APP-9).

A credit the reader confirmed as internal (#170) is linked to its debit by the first run. The next
run took it as a candidate again, because the pair walk admits every confirmed credit, linked or
not, and linked a second debit of the same amount to it: a rent paid to a stranger became an
internal transfer ("by one debit: a second debit of the same amount finds it taken and stays
unpaired", test_transfer_matcher_conditions.test_a_credit_the_reader_confirmed_takes_one_debit).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00AUDC0000000001"
IBAN_SAV = "NL00AUDC0000000002"
IBAN_LANDLORD = "NL99LAND0000000077"
_D = date(2026, 5, 1)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _accounts(db: AsyncSession) -> None:
    for aid, iban, name, kind in (
        ("chk", IBAN_CHK, "Current account", "checking"),
        ("sav", IBAN_SAV, "Savings account", "savings"),
    ):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=0.0, currency="EUR", is_active=True,
            is_manual=False, is_own_account=True, manual_account_kind=kind, created_at=_CREATED,
        ))
        await db.flush()


async def _row(
    db: AsyncSession, tid: str, account_id: str, amount: float, *, day: date = _D,
    cp_iban: str | None = None, cp_name: str | None = None, description: str | None = None,
    internal: bool = False, override: bool = False,
) -> None:
    db.add(Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_iban=cp_iban, counterparty_name=cp_name,
        description=description, is_internal_transfer=internal, is_manual_override=override,
    ))
    await db.flush()


async def _state(db: AsyncSession, tid: str) -> tuple[bool, str | None]:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.is_internal_transfer, row.matched_transfer_id


async def test_a_credit_the_reader_confirmed_is_not_linked_again_by_the_next_run(
    db_session: AsyncSession,
) -> None:
    """The reader confirmed the savings credit as internal; the first run links the transfer debit
    to it. A rent payment of the same amount a day later, to the landlord's IBAN, is spending, and
    the second run (every sync runs the matcher) must leave it so: the credit is taken."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, cp_name="Savings account")
    await _row(
        db_session, "b_rent", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_LANDLORD,
        cp_name="Landlord BV", description="Rent May",
    )
    await _row(
        db_session, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, cp_name="Current account",
        internal=True, override=True,
    )
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()
    first = (await _state(db_session, "a_move"), await _state(db_session, "b_rent"))

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()
    second = (await _state(db_session, "a_move"), await _state(db_session, "b_rent"))

    assert first == ((True, "c_in"), (False, None))
    assert second == first, f"the second run linked the rent to the taken credit: {second}"
