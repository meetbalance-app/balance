"""#2924 — two cases the pot-leg passes of #2904 left.

WHAT WAS WRONG.
- A pot in another currency than the bank's row never paired: the hand row is in the pot's
  currency and the pass compared it with the bank's amount, so the pot kept counting the money twice.
- A rent a run had linked to a credit that a hidden pending row holds (written before #2904 read
  that credit as taken) kept its link: the repair of second links counted visible linkers only.

WHAT HOLDS NOW. A bank row the one-sided pass moved a pot by is read at that move's own figure, in
the pot's currency. A hidden pending row whose booking took its flag and links nowhere counts as a
linker, one leg with that booking, and the rent's second link comes down.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00AUDR0000000001"
IBAN_SAV = "NL00AUDR0000000002"
IBAN_POT = "NL00AUDR0000000003"
IBAN_LANDLORD = "NL99LAND0000002924"
_CREATED = datetime(2026, 1, 1, 12, 0)
_D = date(2026, 5, 8)


async def _accounts(db: AsyncSession, *, pot_currency: str = "EUR") -> None:
    """A current account, a savings account and a hand-kept pot stated at 1,000."""
    for aid, iban, name, kind, manual, currency in (
        ("chk", IBAN_CHK, "Current account", "checking", False, "EUR"),
        ("sav", IBAN_SAV, "Savings account", "savings", False, "EUR"),
        ("pot", IBAN_POT, "Holiday jar", "savings", True, pot_currency),
    ):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=1000.0, currency=currency, is_active=True,
            is_manual=manual, is_own_account=True, manual_account_kind=kind, created_at=_CREATED,
            balance_as_of=date(2026, 1, 1) if manual else None,
        ))
    if pot_currency == "USD":
        db.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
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


async def _run(db: AsyncSession) -> None:
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()


async def _balance(db: AsyncSession, account_id: str = "pot") -> float:
    account = await db.get(Account, account_id)
    assert account is not None
    await db.refresh(account)
    return account.balance


async def _state(db: AsyncSession, tid: str) -> tuple[bool, str | None, str | None]:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.is_internal_transfer, row.matched_transfer_id, row.moved_manual_account_id


async def _typed(client: AsyncClient, account_id: str, amount: float, day: date) -> str:
    """The reader types a transfer on the pot, with no name; the endpoint moves it."""
    response = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": account_id, "booking_date": day.isoformat(), "amount": amount, "kind": "transfer"},
    )
    assert response.status_code == 201, response.text
    tid: str = response.json()["id"]
    return tid


async def test_a_pot_in_another_currency_pairs_at_the_moves_own_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A dollar pot at 1,000 and 0.80 EUR to the dollar: the bank's 100 EUR moved it by 125, and the
    pot's leg typed afterwards, 125 USD, is that move's other leg: the pot is back at 1,125 once."""
    await _accounts(db_session, pot_currency="USD")
    await _row(db_session, "bank_out", "chk", -100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    assert await _balance(db_session) == 1125.0

    hand = await _typed(client, "pot", 125.0, _D + timedelta(days=1))
    assert await _balance(db_session) == 1250.0
    await _run(db_session)

    assert await _state(db_session, "bank_out") == (True, hand, None)
    assert (await _state(db_session, hand))[:2] == (True, "bank_out")
    assert await _balance(db_session) == 1125.0


async def test_a_hand_leg_off_the_moves_figure_stays_unpaired(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The dollar pot again, the pot's leg typed at 100 USD, the bank's euro figure: no pair."""
    await _accounts(db_session, pot_currency="USD")
    await _row(db_session, "bank_out", "chk", -100.0, cp_iban=IBAN_POT, cp_name="Holiday jar")
    await _run(db_session)
    hand = await _typed(client, "pot", 100.0, _D + timedelta(days=1))
    await _run(db_session)

    assert await _state(db_session, "bank_out") == (True, None, "pot")
    assert (await _state(db_session, hand))[:2] == (True, None)
    assert await _balance(db_session) == 1225.0


async def test_a_rents_link_to_a_credit_a_hidden_pending_row_holds_comes_down(db_session: AsyncSession) -> None:
    """The move to savings booked as a pending row, hidden behind its booking, which took its flag;
    the credit links back to the pending row. A rent an earlier run linked to that credit as well is
    spending again."""
    await _accounts(db_session)
    await _row(db_session, "a_book", "chk", -500.0, cp_iban=IBAN_SAV, internal=True)
    await _row(db_session, "a_pend", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, duplicate_of="a_book")
    await _row(db_session, "b_rent", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_LANDLORD,
               cp_name="Landlord BV", internal=True)
    await _row(db_session, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True)
    for tid, linked in (("a_pend", "c_in"), ("c_in", "a_pend"), ("b_rent", "c_in")):
        await db_session.execute(update(Transaction).where(Transaction.id == tid).values(matched_transfer_id=linked))
    await _run(db_session)

    assert (await _state(db_session, "b_rent"))[:2] == (False, None)
    assert (await _state(db_session, "a_pend"))[:2] == (True, "c_in")
    assert (await _state(db_session, "a_book"))[:2] == (True, None)
    assert (await _state(db_session, "c_in"))[:2] == (True, "a_pend")


async def test_a_hidden_row_whose_booking_links_elsewhere_lowers_nothing(db_session: AsyncSession) -> None:
    """The pending row's booking the reader linked to another credit: the hidden link holds nothing,
    so the one debit that links to the credit keeps its pair."""
    await _accounts(db_session)
    await _row(db_session, "a_book", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, override=True)
    await _row(db_session, "a_pend", "chk", -500.0, cp_iban=IBAN_SAV, internal=True, duplicate_of="a_book")
    await _row(db_session, "d_move", "chk", -500.0, day=_D + timedelta(days=1), cp_iban=IBAN_SAV, internal=True)
    await _row(db_session, "c_in", "sav", 500.0, cp_iban=IBAN_CHK, internal=True, override=True)
    await _row(db_session, "c_other", "sav", 500.0, day=_D - timedelta(days=1), cp_iban=IBAN_CHK, internal=True,
               override=True)
    for tid, linked in (("a_pend", "c_in"), ("d_move", "c_in"), ("c_in", "d_move"), ("a_book", "c_other"),
                        ("c_other", "a_book")):
        await db_session.execute(update(Transaction).where(Transaction.id == tid).values(matched_transfer_id=linked))
    await _run(db_session)

    assert (await _state(db_session, "d_move"))[:2] == (True, "c_in")
    assert (await _state(db_session, "a_book"))[:2] == (True, "c_other")
