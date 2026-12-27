"""A credit the matcher flagged one-sided pairs when its debit syncs later (#2924, APP-14).

The savings account synced first: its credit from the current account named an own account, found no
debit and was flagged a transfer on its own. A run later the current account's debit arrived. The
credit pool held only unflagged credits and credits the reader confirmed, so that debit found
nothing and was flagged one-sided too, and the two never paired. Now a credit flagged so, with no
link, no pot it moved and nothing linking to it, is a candidate leg like an unflagged one. What the
reader filed by hand is still never written.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import transfer_matcher
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00APPF0000000001"
IBAN_SAV = "NL00APPF0000000002"
IBAN_LANDLORD = "NL99LAND0000002924"
_D = date(2026, 6, 1)


async def _accounts(db: AsyncSession) -> None:
    for aid, iban, name in (("chk", IBAN_CHK, "Current account"), ("sav", IBAN_SAV, "Savings account")):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=0.0, currency="EUR", is_active=True, is_manual=False,
            is_own_account=True, manual_account_kind="checking", created_at=datetime(2026, 1, 1),
        ))
    await db.flush()


async def _row(db: AsyncSession, tid: str, account_id: str, amount: float, **kw: object) -> None:
    day = kw.pop("day", _D)
    db.add(Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount, currency="EUR",
        is_internal_transfer=kw.pop("internal", False), is_manual_override=kw.pop("override", False), **kw,
    ))
    await db.flush()


async def _run(db: AsyncSession) -> int:
    await db.commit()
    found = await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=False)
    await db.commit()
    return found


async def _state(db: AsyncSession, tid: str) -> tuple[bool, str | None]:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.is_internal_transfer, row.matched_transfer_id


async def test_the_debit_that_syncs_a_run_after_a_one_sided_credit_pairs_with_it(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _row(db_session, "b_in", "sav", 300.0, counterparty_iban=IBAN_CHK, description="Deposit")
    await _run(db_session)
    assert await _state(db_session, "b_in") == (True, None), "the first run flags the credit one-sided"

    await _row(db_session, "a_out", "chk", -300.0, day=_D - timedelta(days=1), counterparty_iban=IBAN_SAV)
    assert await _run(db_session) == 1
    assert await _state(db_session, "a_out") == (True, "b_in")
    assert await _state(db_session, "b_in") == (True, "a_out")


async def test_two_legs_both_left_one_sided_pair_in_the_next_run(db_session: AsyncSession) -> None:
    """The ledger an earlier version left: both legs flagged, neither linked."""
    await _accounts(db_session)
    await _row(db_session, "a_out", "chk", -300.0, counterparty_iban=IBAN_SAV, internal=True)
    await _row(db_session, "b_in", "sav", 300.0, counterparty_iban=IBAN_CHK, internal=True)
    assert await _run(db_session) == 1
    assert await _state(db_session, "a_out") == (True, "b_in")
    assert await _state(db_session, "b_in") == (True, "a_out")


async def test_a_debit_that_names_nothing_takes_the_one_sided_credit_that_names_its_account(
    db_session: AsyncSession,
) -> None:
    await _accounts(db_session)
    await _row(db_session, "b_in", "sav", 300.0, counterparty_iban=IBAN_CHK, internal=True)
    await _row(db_session, "a_out", "chk", -300.0, description="Online banking")
    await _run(db_session)
    assert await _state(db_session, "b_in") == (True, "a_out")


@pytest.mark.parametrize("names", ["a-strangers-iban", "only-the-shop"])
async def test_a_payment_to_a_stranger_never_takes_a_one_sided_credit(db_session: AsyncSession, names: str) -> None:
    """The reverse cross-reference reads only the credit's side; a debit that names a stranger's IBAN,
    or only the shop of a card payment, is that stranger's, so a one-sided credit of the same amount
    stays one-sided and the payment spending."""
    await _accounts(db_session)
    await _row(db_session, "b_in", "sav", 300.0, counterparty_iban=IBAN_CHK, internal=True)
    if names == "a-strangers-iban":
        await _row(db_session, "rent", "chk", -300.0, counterparty_iban=IBAN_LANDLORD, description="Rent")
    else:
        await _row(db_session, "rent", "chk", -300.0, counterparty_name="Albert Heijn 1234", description="Card")
    await _run(db_session)
    assert await _state(db_session, "rent") == (False, None)
    assert await _state(db_session, "b_in") == (True, None)


@pytest.mark.parametrize("kind", ["reader-marked", "moved-a-pot", "linked-to", "hidden", "one-sided"])
async def test_only_a_plain_one_sided_credit_is_a_candidate(db_session: AsyncSession, kind: str) -> None:
    """A credit flagged internal and unlinked, and a debit to savings the day before: only the plain
    one-sided credit pairs. One the reader filed as no transfer, one that moved a hand-kept pot, one
    another row links to, and a hidden duplicate are never written."""
    await _accounts(db_session)
    await _row(db_session, "z_other", "sav", 4.5, description="Interest")
    await _row(
        db_session, "b_in", "sav", 300.0, counterparty_iban=IBAN_CHK, internal=kind != "reader-marked",
        override=kind == "reader-marked", moved_manual_account_id="chk" if kind == "moved-a-pot" else None,
        duplicate_of_id="z_other" if kind == "hidden" else None,
    )
    if kind == "linked-to":
        await _row(db_session, "p_old", "chk", -300.0, day=_D - timedelta(days=30), internal=True,
                   matched_transfer_id="b_in")
    before = await _state(db_session, "b_in")
    await _row(db_session, "a_out", "chk", -300.0, day=_D - timedelta(days=1), counterparty_iban=IBAN_SAV)
    await _run(db_session)
    if kind == "one-sided":
        assert await _state(db_session, "b_in") == (True, "a_out")
    else:
        assert await _state(db_session, "b_in") == before
        assert (await _state(db_session, "a_out"))[1] is None


async def test_a_one_sided_credit_filed_by_the_reader_while_the_walk_weighs_it_stays_filed(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader files the credit as no transfer after the pool read it: the credit's write is
    refused, and the debit, which was one-sided, keeps its flag and no link."""
    await _accounts(db_session)
    await _row(db_session, "b_in", "sav", 300.0, counterparty_iban=IBAN_CHK, internal=True)
    await _row(db_session, "a_out", "chk", -300.0, counterparty_iban=IBAN_SAV, internal=True)
    await db_session.commit()
    write_if = transfer_matcher._write_if
    filed: list[str] = []

    async def filing_lands(session: AsyncSession, row: Transaction, still: Any, **values: Any) -> bool:
        if row.id == "b_in" and not filed:
            filed.append(row.id)
            table = Transaction.__table__
            await session.execute(
                update(table).where(table.c.id == "b_in").values(is_manual_override=True, is_internal_transfer=False)
            )
        return await write_if(session, row, still, **values)

    monkeypatch.setattr(transfer_matcher, "_write_if", filing_lands)
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()
    assert filed == ["b_in"]
    assert await _state(db_session, "b_in") == (False, None)
    assert await _state(db_session, "a_out") == (True, None)
