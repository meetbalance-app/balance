"""#2904 — a pot's hand-typed leg typed AFTER the bank's leg synced moves the pot once, and a pair held
by a pending row hidden behind its booking takes no second debit.

WHAT WAS WRONG.
- The bank's credit from a hand-kept pot synced first: the one-sided pass flagged it and moved the
  pot (1,000 to 900). The reader then typed the "transfer out" on the pot, and the endpoint moved it
  again, to 800. The pass that pairs a hand leg (#2859, item 1) took only a credit that had moved no
  pot, so the order of the two decided. The same held for a pot's leg in (#2826, APP-10).
- A pending row hidden behind its booking keeps its pair's link (the booking takes the flag, not
  the link). The credit it links to was read as free, and a rent of the same amount was linked to
  it; the booking of a paired pending credit was free the same way.

WHAT HOLDS NOW. A bank row the one-sided pass moved a pot by, still unlinked, pairs with the pot's
hand leg of its amount by the same rules (four days, one currency, the account it names), and the
pot gets the move back. A row a hidden row holds is taken.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00AUDQ0000000001"
IBAN_SAV = "NL00AUDQ0000000002"
IBAN_POT = "NL00AUDQ0000000003"
IBAN_LANDLORD = "NL99LAND0000002904"
_CREATED = datetime(2026, 1, 1, 12, 0)
_D = date(2026, 5, 8)


async def _accounts(db: AsyncSession) -> None:
    """A current account, a savings account and a hand-kept pot stated at 1,000.00."""
    for aid, iban, name, kind, manual in (
        ("chk", IBAN_CHK, "Current account", "checking", False),
        ("sav", IBAN_SAV, "Savings account", "savings", False),
        ("pot", IBAN_POT, "Holiday jar", "savings", True),
    ):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=1000.0, currency="EUR", is_active=True,
            is_manual=manual, is_own_account=True, manual_account_kind=kind, created_at=_CREATED,
            balance_as_of=date(2026, 1, 1) if manual else None,
        ))
    await db.flush()


async def _row(
    db: AsyncSession, tid: str, account_id: str, amount: float, *, day: date = _D,
    cp_iban: str | None = None, cp_name: str | None = None, internal: bool = False,
    override: bool = False, duplicate_of: str | None = None,
) -> None:
    db.add(Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_iban=cp_iban, counterparty_name=cp_name,
        is_internal_transfer=internal, is_manual_override=override, is_locked_by_user=override,
        duplicate_of_id=duplicate_of,
    ))
    await db.flush()


async def _links(db: AsyncSession, *pairs: tuple[str, str]) -> None:
    for tid, linked in pairs:
        await db.execute(update(Transaction).where(Transaction.id == tid).values(matched_transfer_id=linked))


async def _run(db: AsyncSession) -> None:
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()


async def _pot(db: AsyncSession) -> float:
    pot = await db.get(Account, "pot")
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


async def _state(db: AsyncSession, tid: str) -> tuple[bool, str | None, str | None]:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.is_internal_transfer, row.matched_transfer_id, row.moved_manual_account_id


async def _typed_on_the_pot(client: AsyncClient, db: AsyncSession, amount: float, day: date) -> str:
    """The reader types the pot's side as a transfer; the endpoint moves the pot by it."""
    response = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "pot", "booking_date": day.isoformat(), "amount": amount, "kind": "transfer"},
    )
    assert response.status_code == 201, response.text
    tid: str = response.json()["id"]
    return tid


@pytest.mark.parametrize("typed_day", [_D, _D + timedelta(days=4), _D - timedelta(days=4)],
                         ids=["same-day", "four-days-later", "four-days-before"])
async def test_a_credit_synced_before_the_hand_leg_out_moves_the_pot_once(
    client: AsyncClient, db_session: AsyncSession, typed_day: date
) -> None:
    await _accounts(db_session)
    await _row(db_session, "bank_in", "chk", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    assert (await _pot(db_session), await _state(db_session, "bank_in")) == (900.0, (True, None, "pot"))

    hand = await _typed_on_the_pot(client, db_session, -100.0, typed_day)
    assert await _pot(db_session) == 800.0
    await _run(db_session)

    assert await _state(db_session, "bank_in") == (True, hand, None)
    assert (await _state(db_session, hand))[:2] == (True, "bank_in")
    assert await _pot(db_session) == 900.0, "the pot moved twice for one transfer"


async def test_a_debit_synced_before_the_hand_leg_in_moves_the_pot_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """APP-10's side: the bank's debit into the pot synced first, then the reader typed the pot's leg in."""
    await _accounts(db_session)
    await _row(db_session, "bank_out", "chk", -100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    assert (await _pot(db_session), await _state(db_session, "bank_out")) == (1100.0, (True, None, "pot"))

    hand = await _typed_on_the_pot(client, db_session, 100.0, _D + timedelta(days=1))
    assert await _pot(db_session) == 1200.0
    await _run(db_session)

    assert await _state(db_session, "bank_out") == (True, hand, None)
    assert (await _state(db_session, hand))[:2] == (True, "bank_out")
    assert await _pot(db_session) == 1100.0


async def test_five_days_apart_the_hand_leg_is_another_transfer(client: AsyncClient, db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _row(db_session, "bank_in", "chk", 100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    hand = await _typed_on_the_pot(client, db_session, -100.0, _D + timedelta(days=5))
    await _run(db_session)

    assert await _state(db_session, "bank_in") == (True, None, "pot")
    assert (await _state(db_session, hand))[:2] == (True, None)
    assert await _pot(db_session) == 800.0


async def test_a_credit_a_hidden_pending_row_holds_takes_no_rent(db_session: AsyncSession) -> None:
    """The move to savings booked as a pending row, now hidden behind its booking, which holds the
    flag; the reader's confirmed credit links back to the pending row. A rent of the same amount a
    day later is spending: it is not linked to that credit."""
    await _accounts(db_session)
    await _row(db_session, "a_book", "chk", -500.0, cp_iban=IBAN_SAV, internal=True)
    await _row(db_session, "a_pend", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, duplicate_of="a_book")
    await _row(db_session, "b_rent", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_LANDLORD,
               cp_name="Landlord BV")
    await _row(db_session, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True)
    await _links(db_session, ("a_pend", "c_in"), ("c_in", "a_pend"))
    await _run(db_session)

    assert (await _state(db_session, "b_rent"))[:2] == (False, None)
    assert (await _state(db_session, "c_in"))[:2] == (True, "a_pend")


async def test_the_booking_of_a_paired_pending_credit_takes_no_rent(db_session: AsyncSession) -> None:
    """The savings credit booked as a pending row, paired and now hidden behind its booking, which the
    reader's confirmed flag was handed to: the booking is that transfer's leg, not a rent's."""
    await _accounts(db_session)
    await _row(db_session, "a_move", "chk", -500.0, cp_iban=IBAN_SAV, internal=True)
    await _row(db_session, "c_book", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True)
    await _row(db_session, "c_pend", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True,
               duplicate_of="c_book")
    await _row(db_session, "b_rent", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_LANDLORD,
               cp_name="Landlord BV")
    await _links(db_session, ("a_move", "c_pend"), ("c_pend", "a_move"))
    await _run(db_session)

    assert (await _state(db_session, "b_rent"))[:2] == (False, None)
    assert (await _state(db_session, "c_book"))[:2] == (True, None)


async def test_a_hidden_linker_whose_booking_is_no_transfer_leaves_the_credit_free(db_session: AsyncSession) -> None:
    """The pending row's booking the reader marked not a transfer: the hidden link holds nothing, and
    the walk pairs the credit with the real move that names it."""
    await _accounts(db_session)
    await _row(db_session, "a_book", "chk", -500.0, cp_iban=IBAN_LANDLORD, override=True)
    await _row(db_session, "a_pend", "chk", -500.0, cp_iban=IBAN_LANDLORD, internal=True, duplicate_of="a_book")
    await _row(db_session, "d_move", "chk", -500.0, cp_iban=IBAN_SAV)
    await _row(db_session, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True)
    await _links(db_session, ("a_pend", "c_in"))
    await _run(db_session)

    assert (await _state(db_session, "d_move"))[:2] == (True, "c_in")
    rows = (await db_session.execute(select(Transaction.id).where(Transaction.matched_transfer_id == "c_in"))).scalars()
    assert sorted(rows) == ["a_pend", "d_move"]
