"""ADR-0013 — the money-writing merge/reverse endpoints. Soft-merging a duplicate hides the
losing row; for a MANUAL (cash) transaction it must also reverse the manual-account balance that
the transaction added on creation, and unmerge must restore it exactly. Synced balances are
bank-authoritative and must never be touched. Money stays Float; assertions use MONEY_EPSILON.

Each balance assertion is fail-before/pass-after: without `_reverse_manual_balance` the manual
balance stays wrong after both operations.
"""
from __future__ import annotations

from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.transactions import (
    MergeDuplicatesRequest,
    UnmergeDuplicatesRequest,
    merge_duplicate_transactions,
    unmerge_duplicate_transactions,
)
from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


def _txn(tid: str, account_id: str, amount: float) -> Transaction:
    return Transaction(
        id=tid, account_id=account_id, booking_date=date(2026, 6, 1),
        value_date=date(2026, 6, 1), amount=amount, currency="EUR",
    )


async def test_merge_and_unmerge_reverse_and_restore_manual_balance(db_session: AsyncSession):
    # Manual account whose stored balance == the sum of its two manual (cash) transactions,
    # exactly as create_manual_transaction maintains it (each did balance += amount).
    acc = Account(
        id="acc_manual", iban="MANUAL0000000001", name="Cash", balance=-60.0, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([
        _txn("manual_keep", acc.id, -30.0),
        _txn("manual_dup", acc.id, -30.0),
    ])
    await db_session.commit()

    # Merge: hide the duplicate. The manual balance must shed the hidden row's -30.
    out = await merge_duplicate_transactions(
        MergeDuplicatesRequest(keep_id="manual_keep", hide_ids=["manual_dup"]), db_session
    )
    assert out == {"merged": 1, "keep_id": "manual_keep"}
    dup = await db_session.get(Transaction, "manual_dup")
    assert dup.duplicate_of_id == "manual_keep"
    await db_session.refresh(acc)
    assert acc.balance == pytest.approx(-30.0, abs=MONEY_EPSILON)  # fail-before: -60.0

    # Unmerge: restore. The manual balance must return to exactly its pre-merge value.
    out2 = await unmerge_duplicate_transactions(
        UnmergeDuplicatesRequest(ids=["manual_dup"]), db_session
    )
    assert out2 == {"restored": 1}
    dup = await db_session.get(Transaction, "manual_dup")
    assert dup.duplicate_of_id is None
    await db_session.refresh(acc)
    assert acc.balance == pytest.approx(-60.0, abs=MONEY_EPSILON)  # fail-before: -30.0


async def test_synced_duplicate_merge_does_not_touch_balance(db_session: AsyncSession):
    # A synced account's balance is bank-authoritative — merging a synced duplicate must not move it.
    acc = Account(
        id="acc_synced", iban="NL00SYNCED000001", name="EB", balance=1000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([_txn("eb_keep", acc.id, -30.0), _txn("eb_dup", acc.id, -30.0)])
    await db_session.commit()

    await merge_duplicate_transactions(
        MergeDuplicatesRequest(keep_id="eb_keep", hide_ids=["eb_dup"]), db_session
    )
    await db_session.refresh(acc)
    assert acc.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_merge_is_idempotent_and_does_not_double_reverse(db_session: AsyncSession):
    acc = Account(
        id="acc_manual2", iban="MANUAL0000000002", name="Cash", balance=-60.0, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([_txn("manual_keep2", acc.id, -30.0), _txn("manual_dup2", acc.id, -30.0)])
    await db_session.commit()

    body = MergeDuplicatesRequest(keep_id="manual_keep2", hide_ids=["manual_dup2"])
    await merge_duplicate_transactions(body, db_session)
    # A second merge of the already-hidden row is a no-op — the balance is not reversed twice.
    out = await merge_duplicate_transactions(body, db_session)
    assert out["merged"] == 0
    await db_session.refresh(acc)
    assert acc.balance == pytest.approx(-30.0, abs=MONEY_EPSILON)


async def test_merge_rejects_mismatched_amounts_by_default(db_session: AsyncSession):
    """#165: merging two transactions whose amounts diverge beyond the
    tolerance must be rejected, not silently drop the difference from every money
    total. Live harness during the 2026-07-23 audit merged a €10 and a €950
    transaction with no guard at all."""
    acc = Account(
        id="acc_mismatch", iban="MANUAL0000000003", name="Cash", balance=-960.0, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([_txn("mismatch_keep", acc.id, -10.0), _txn("mismatch_dup", acc.id, -950.0)])
    await db_session.commit()

    with pytest.raises(HTTPException) as excinfo:
        await merge_duplicate_transactions(
            MergeDuplicatesRequest(keep_id="mismatch_keep", hide_ids=["mismatch_dup"]), db_session
        )
    assert excinfo.value.status_code == 422

    # Nothing was merged and the balance is untouched.
    dup = await db_session.get(Transaction, "mismatch_dup")
    assert dup.duplicate_of_id is None
    await db_session.refresh(acc)
    assert acc.balance == pytest.approx(-960.0, abs=MONEY_EPSILON)


async def test_merge_allows_mismatched_amounts_with_explicit_override(db_session: AsyncSession):
    acc = Account(
        id="acc_override", iban="MANUAL0000000004", name="Cash", balance=-960.0, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([_txn("override_keep", acc.id, -10.0), _txn("override_dup", acc.id, -950.0)])
    await db_session.commit()

    out = await merge_duplicate_transactions(
        MergeDuplicatesRequest(
            keep_id="override_keep", hide_ids=["override_dup"], override_amount_mismatch=True
        ),
        db_session,
    )
    assert out == {"merged": 1, "keep_id": "override_keep"}
    dup = await db_session.get(Transaction, "override_dup")
    assert dup.duplicate_of_id == "override_keep"


async def test_merge_allows_amounts_within_the_tolerance_band(db_session: AsyncSession):
    """A pending->settled 1-cent correction (card-abroad FX rounding) must still merge
    without the override flag — the tolerance exists precisely for this case."""
    acc = Account(
        id="acc_tolerance", iban="MANUAL0000000005", name="Cash", balance=-99.81, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([_txn("tol_keep", acc.id, -49.90), _txn("tol_dup", acc.id, -49.91)])
    await db_session.commit()

    out = await merge_duplicate_transactions(
        MergeDuplicatesRequest(keep_id="tol_keep", hide_ids=["tol_dup"]), db_session
    )
    assert out == {"merged": 1, "keep_id": "tol_keep"}


async def test_the_merge_takes_a_pair_two_cents_apart_at_ten_thousand(db_session: AsyncSession):
    """The duplicate screen offers a pair by whole minor units since #1849; the merge decides by the
    same twins. Two cents apart at 10,000 are inside the band in cents, and the float difference of
    the two amounts (0.0200000000004…) used to put them outside it, so the screen offered a pair the
    merge then refused with a 422."""
    acc = Account(
        id="acc_big", iban="MANUAL0000000009", name="Cash", balance=-20000.02, currency="EUR",
        is_active=True, is_manual=True, is_own_account=True,
    )
    db_session.add(acc)
    db_session.add_all([_txn("big_keep", acc.id, -10000.0), _txn("big_dup", acc.id, -10000.02)])
    await db_session.commit()

    out = await merge_duplicate_transactions(
        MergeDuplicatesRequest(keep_id="big_keep", hide_ids=["big_dup"]), db_session
    )
    assert out == {"merged": 1, "keep_id": "big_keep"}
