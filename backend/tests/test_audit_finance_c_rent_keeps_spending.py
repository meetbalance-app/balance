"""A rent paid to a stranger never takes the savings credit from the real transfer (#2826, APP-8).

One run: a rent payment to the landlord's IBAN and the real transfer to savings, the same amount on
the same day; the savings credit names the current account. The transfer debit resolves to the
savings account by its own counterparty IBAN, the rent only by the reverse cross-reference
fallback, and whichever the walk reached first took the credit: written first, the rent became the
transfer and left spending.
"""
from __future__ import annotations

from datetime import date, datetime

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


@pytest.mark.parametrize("rent_first", [True, False], ids=["rent-written-first", "transfer-written-first"])
async def test_a_rent_payment_never_takes_the_savings_credit_from_the_real_transfer(
    db_session: AsyncSession, rent_first: bool
) -> None:
    """The real transfer names the savings account's IBAN; the rent names the landlord's. The
    savings credit is the transfer's other leg, and the rent is spending, whatever order the
    rows were written in."""
    await _accounts(db_session)
    rent = ("a_rent", "chk", -500.0)
    rent_kw = {"cp_iban": IBAN_LANDLORD, "cp_name": "Landlord BV", "description": "Rent May"}
    move = ("b_move", "chk", -500.0)
    move_kw = {"cp_iban": IBAN_SAV, "cp_name": "Savings account", "description": "To savings"}
    for args, kw in ((rent, rent_kw), (move, move_kw)) if rent_first else ((move, move_kw), (rent, rent_kw)):
        await _row(db_session, *args, **kw)
    await _row(db_session, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, cp_name="Current account")
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()

    # The rent is a payment to a stranger: spending, never an internal transfer.
    got = {tid: await _state(db_session, tid) for tid in ("b_move", "c_in", "a_rent")}
    assert got == {"b_move": (True, "c_in"), "c_in": (True, "b_move"), "a_rent": (False, None)}


async def test_a_debit_without_an_iban_waits_as_long_as_one_to_a_stranger(db_session: AsyncSession) -> None:
    """A deposit of 1,000 to a broker's omnibus IBAN, written first, and a cash withdrawal of
    1,000 with no IBAN, both found only by the reverse cross-reference: they wait alike and keep
    the walk order, so the deposit stays the transfer and the withdrawal stays spending."""
    await _accounts(db_session)
    await _row(db_session, "a_deposit", "chk", -1000.0, cp_iban="NL99BROK0000000088", cp_name="Broker omnibus",
               description="Deposit")
    await _row(db_session, "b_atm", "chk", -1000.0, description="ATM 1234")
    await _row(db_session, "c_in", "sav", 1000.0, cp_iban=IBAN_CHK, cp_name="Current account")
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()

    got = {tid: await _state(db_session, tid) for tid in ("a_deposit", "c_in", "b_atm")}
    assert got == {"a_deposit": (True, "c_in"), "c_in": (True, "a_deposit"), "b_atm": (False, None)}


async def test_a_lone_debit_to_a_foreign_iban_still_pairs_after_the_wait(db_session: AsyncSession) -> None:
    """With no rival, a top-up to a broker's omnibus IBAN that only the reverse cross-reference can
    pair waits and then pairs as it did before; a second run changes nothing."""
    await _accounts(db_session)
    await _row(db_session, "a_topup", "chk", -750.0, cp_iban="NL99BROK0000000088", cp_name="Broker omnibus")
    await _row(db_session, "c_in", "sav", 750.0, cp_iban=IBAN_CHK, cp_name="Current account")
    await db_session.commit()

    for _ in range(2):
        await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
        await db_session.commit()
        got = {tid: await _state(db_session, tid) for tid in ("a_topup", "c_in")}
        assert got == {"a_topup": (True, "c_in"), "c_in": (True, "a_topup")}
