"""The duplicate band holds its own edge, and a duplicate is in one currency (#1344).

Measured before the change: -49.97 and -49.99 are two cents apart, and in binary floating point
49.99 - 49.97 is 0.020000000000003126 — outside a two-cent band tested with a bare `<=`. About 29 %
of pairs exactly two cents apart fell out that way. And the merge refused an amount mismatch but not
a currency mismatch: EUR 100 and USD 100 merged as the same money.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.transactions import MergeDuplicatesRequest, merge_duplicate_transactions
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.duplicate_pairs import same_movement, within_duplicate_band_minor

pytestmark = pytest.mark.asyncio

DAY = date(2026, 3, 10)


def _txn(tid: str, amount: float, currency: str = "EUR") -> Transaction:
    return Transaction(
        id=tid, account_id="acc_1344", booking_date=DAY, value_date=DAY, amount=amount, currency=currency,
        counterparty_name="Bakery", counterparty_iban=None, description="Order 1344",
        is_internal_transfer=False, is_manual_override=False, duplicate_of_id=None,
    )


async def _pairs(db: AsyncSession) -> set[tuple[str, str]]:
    t1 = Transaction.__table__.alias("t1")
    t2 = Transaction.__table__.alias("t2")
    rows = (await db.execute(select(t1.c.id, t2.c.id).where(same_movement(t1, t2), t1.c.id < t2.c.id))).all()
    return {(str(a), str(b)) for a, b in rows}


def test_two_cents_apart_is_inside_the_band() -> None:
    assert 49.99 - 49.97 > 0.02, "the float fact the band no longer has to allow for (#1849)"
    assert within_duplicate_band_minor(-4997, -4999, "EUR")
    assert not within_duplicate_band_minor(-4997, -5000, "EUR")


async def test_the_screen_pairs_two_cents_apart_but_not_two_currencies(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_1344", iban="NL00DUPS0000013441", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    db_session.add_all([
        _txn("a_band", -49.97), _txn("b_band", -49.99),
        _txn("c_fx", 120.0, "EUR"), _txn("d_fx", 120.0, "USD"),
    ])
    await db_session.flush()
    pairs = await _pairs(db_session)
    assert ("a_band", "b_band") in pairs
    assert ("c_fx", "d_fx") not in pairs


async def test_the_merge_refuses_two_currencies(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_1344", iban="NL00DUPS0000013442", name="Cash", balance=0.0,
                           currency="EUR", is_active=True, is_manual=True, is_own_account=True))
    await db_session.flush()
    db_session.add_all([_txn("keep_fx", -100.0, "EUR"), _txn("dup_fx", -100.0, "USD")])
    await db_session.commit()
    with pytest.raises(HTTPException) as excinfo:
        await merge_duplicate_transactions(MergeDuplicatesRequest(keep_id="keep_fx", hide_ids=["dup_fx"]), db_session)
    assert excinfo.value.status_code == 422
    dup = await db_session.get(Transaction, "dup_fx")
    assert dup is not None and dup.duplicate_of_id is None
