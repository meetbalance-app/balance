"""A transfer's credit leg that syncs a run after its debit still pairs (#2826, APP-14).

The first run found the debit to the savings IBAN without its other leg and flagged it one-sided;
the debit walk reads only unflagged debits, so no later run walked it to the credit that synced a
run later. Sent without a counterparty, that credit has nothing the one-sided check reads, so it
stayed income.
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


@pytest.mark.parametrize("credit_first_run", [True, False], ids=["both-legs-in-one-run", "credit-a-run-later"])
async def test_a_credit_leg_that_syncs_a_run_after_its_debit_still_pairs(
    db_session: AsyncSession, credit_first_run: bool
) -> None:
    """The savings bank sends the incoming leg without a counterparty (the pair path's rank 2). In
    one run the two legs pair; when the savings account syncs a run later, the same credit must
    still be the transfer's other leg, not income."""
    await _accounts(db_session)
    await _row(db_session, "a_out", "chk", -300.0, cp_iban=IBAN_SAV, cp_name="Savings account")

    async def credit() -> None:
        await _row(db_session, "b_in", "sav", 300.0, day=_D + timedelta(days=1), description="Deposit")
        await db_session.commit()

    if credit_first_run:
        await credit()
    await db_session.commit()
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()
    if not credit_first_run:
        await credit()
        await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
        await db_session.commit()

    got = {tid: await _state(db_session, tid) for tid in ("a_out", "b_in")}
    assert got["b_in"][0] is True, f"the incoming leg counts as income: {got}"
    assert got == {"a_out": (True, "b_in"), "b_in": (True, "a_out")}


async def test_the_booking_of_a_paired_pending_transfer_takes_no_other_credit(db_session: AsyncSession) -> None:
    """A pending transfer paired with its savings credit, then booked under a new id: the booking
    carries the flag and the hidden pending row the link. A genuine 300 on savings the day after
    stays income; the booking is not walked as one-sided."""
    await _accounts(db_session)
    await _row(db_session, "a_booked", "chk", -300.0, cp_iban=IBAN_SAV, internal=True)
    db_session.add(Transaction(
        id="a_pending", account_id="chk", booking_date=_D, value_date=_D, amount=-300.0, currency="EUR",
        counterparty_iban=IBAN_SAV, is_internal_transfer=True, duplicate_of_id="a_booked",
    ))
    await db_session.flush()
    db_session.add(Transaction(
        id="c_in", account_id="sav", booking_date=_D, value_date=_D, amount=300.0, currency="EUR",
        is_internal_transfer=True, matched_transfer_id="a_pending",
    ))
    await db_session.flush()
    pending = await db_session.get(Transaction, "a_pending")
    assert pending is not None
    pending.matched_transfer_id = "c_in"
    await _row(db_session, "d_gift", "sav", 300.0, day=_D + timedelta(days=1), description="Gift")
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()

    got = {tid: await _state(db_session, tid) for tid in ("a_booked", "d_gift")}
    assert got == {"a_booked": (True, None), "d_gift": (False, None)}


@pytest.mark.parametrize("kind", ["reader-marked", "moved-a-pot", "a-hidden-duplicate", "one-sided"])
async def test_only_a_plain_one_sided_debit_is_walked_again(db_session: AsyncSession, kind: str) -> None:
    """A debit flagged internal and unlinked on 1 May, and a credit of 300 with no counterparty on
    savings the next day: only the plain one-sided debit pairs with it. One the reader marked, one
    that moved a hand-kept pot, and a hidden duplicate stay as they are, and the credit is income."""
    await _accounts(db_session)
    await _row(db_session, "z_other", "chk", -12.34, description="Unrelated")
    db_session.add(Transaction(
        id="a_out", account_id="chk", booking_date=_D, value_date=_D, amount=-300.0, currency="EUR",
        counterparty_iban=IBAN_SAV, is_internal_transfer=True,
        is_manual_override=kind == "reader-marked",
        moved_manual_account_id="sav" if kind == "moved-a-pot" else None,
        duplicate_of_id="z_other" if kind == "a-hidden-duplicate" else None,
    ))
    await db_session.flush()
    await _row(db_session, "b_in", "sav", 300.0, day=_D + timedelta(days=1), description="Deposit")
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()

    pairs = kind == "one-sided"
    assert await _state(db_session, "b_in") == ((True, "a_out") if pairs else (False, None))


async def test_the_booking_of_an_unpaired_pending_transfer_still_pairs(db_session: AsyncSession) -> None:
    """A pending transfer that never paired, booked under a new id: the hidden pending row holds no
    link, so the booking is walked as one-sided and takes the credit that syncs the day after."""
    await _accounts(db_session)
    await _row(db_session, "a_booked", "chk", -300.0, cp_iban=IBAN_SAV, internal=True)
    db_session.add(Transaction(
        id="a_pending", account_id="chk", booking_date=_D, value_date=_D, amount=-300.0, currency="EUR",
        counterparty_iban=IBAN_SAV, is_internal_transfer=True, duplicate_of_id="a_booked",
    ))
    await _row(db_session, "c_in", "sav", 300.0, day=_D + timedelta(days=1), description="Deposit")
    await db_session.commit()

    assert await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False) == 1
    await db_session.commit()
    assert await _state(db_session, "c_in") == (True, "a_booked")


async def test_a_pair_elsewhere_and_an_unlinked_duplicate_hold_back_no_one_sided_debit(
    db_session: AsyncSession,
) -> None:
    """Another transfer already paired, and a hidden duplicate with no link: neither keeps a plain
    one-sided debit from the credit a later run finds."""
    await _accounts(db_session)
    await _row(db_session, "p_out", "chk", -50.0, cp_iban=IBAN_SAV, internal=True)
    db_session.add(Transaction(
        id="p_in", account_id="sav", booking_date=_D, value_date=_D, amount=50.0, currency="EUR",
        is_internal_transfer=True, matched_transfer_id="p_out",
    ))
    await db_session.flush()
    paired = await db_session.get(Transaction, "p_out")
    assert paired is not None
    paired.matched_transfer_id = "p_in"
    await _row(db_session, "k_kept", "chk", -7.0, description="Coffee")
    db_session.add(Transaction(
        id="k_hidden", account_id="chk", booking_date=_D, value_date=_D, amount=-7.0, currency="EUR",
        description="Coffee", is_internal_transfer=False, duplicate_of_id="k_kept",
    ))
    await _row(db_session, "a_out", "chk", -300.0, cp_iban=IBAN_SAV, internal=True)
    await _row(db_session, "c_in", "sav", 300.0, day=_D + timedelta(days=1), description="Deposit")
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()
    assert await _state(db_session, "c_in") == (True, "a_out")
    assert await _state(db_session, "p_in") == (True, "p_out")


async def _run_once(db: AsyncSession) -> None:
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=False)
    await db.commit()


async def test_a_rent_to_a_stranger_waits_behind_a_one_sided_debit_for_the_credit(db_session: AsyncSession) -> None:
    """The deferral (APP-8) across the one-sided walk: an unflagged rent to the landlord's IBAN
    resolves to no own account and waits behind the one-sided debit that names savings, which takes
    the late savings credit; the rent stays spending."""
    await _accounts(db_session)
    await _row(db_session, "rent", "chk", -300.0, cp_iban=IBAN_LANDLORD)
    await _row(db_session, "a_out", "chk", -300.0, cp_iban=IBAN_SAV, internal=True)
    await _row(db_session, "c_in", "sav", 300.0, cp_iban=IBAN_CHK)
    await _run_once(db_session)
    assert await _state(db_session, "a_out") == (True, "c_in")
    assert await _state(db_session, "c_in") == (True, "a_out")
    assert await _state(db_session, "rent") == (False, None)


async def test_a_one_sided_debit_to_a_stranger_waits_behind_an_unflagged_transfer(db_session: AsyncSession) -> None:
    """A one-sided debit that names no own account (a stranger's IBAN) is deferred too: the
    unflagged transfer to savings takes the credit, and the one-sided debit keeps its flag alone."""
    await _accounts(db_session)
    await _row(db_session, "os_rent", "chk", -300.0, cp_iban=IBAN_LANDLORD, internal=True)
    await _row(db_session, "a_out", "chk", -300.0, cp_iban=IBAN_SAV)
    await _row(db_session, "c_in", "sav", 300.0, cp_iban=IBAN_CHK)
    await _run_once(db_session)
    assert await _state(db_session, "c_in") == (True, "a_out")
    assert await _state(db_session, "os_rent") == (True, None)


async def test_a_deferred_one_sided_debit_alone_pairs_in_the_second_round(db_session: AsyncSession) -> None:
    """With nothing ahead of it, the deferred one-sided debit takes the credit by the reverse
    cross-reference in the second round."""
    await _accounts(db_session)
    await _row(db_session, "os_x", "chk", -300.0, cp_iban=IBAN_LANDLORD, internal=True)
    await _row(db_session, "c_in", "sav", 300.0, cp_iban=IBAN_CHK)
    await _run_once(db_session)
    assert await _state(db_session, "c_in") == (True, "os_x")
    assert await _state(db_session, "os_x") == (True, "c_in")
