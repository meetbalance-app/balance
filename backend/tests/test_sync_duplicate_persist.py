"""ADR-0013 — sync must respect a soft-merged duplicate. A row with ``duplicate_of_id`` set is
hidden by a user-confirmed merge; the bank keeps re-sending its ``entry_reference`` on every sync.
Without a skip, ``_upsert_transactions`` rebuilds the row and ``session.merge()`` clobbers
``duplicate_of_id`` back to NULL — un-hiding (resurrecting) the duplicate. This proves a re-sync
neither clears the flag nor re-creates the hidden row. The fix mirrors the existing
``is_manual_override`` skip in ``_upsert_transactions``.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.sync_service import _upsert_transactions

pytestmark = pytest.mark.asyncio

# Exactly what Enable Banking re-sends for this row on every sync (id = entry_reference).
_RAW = {"id": "eb_dup_ref", "booking_date": "2026-06-01", "amount": -30.0}
# The bank corrects the amount on the next sync — forces merge() to actually update the row,
# so a passing flag assertion cannot be a fluke of merge short-circuiting.
_RAW_RESENT = {"id": "eb_dup_ref", "booking_date": "2026-06-01", "amount": -35.0}


async def test_resync_preserves_merged_duplicate(db_session: AsyncSession) -> None:
    acc = Account(
        id="acc_sync", iban="NL00SYNC0000000001", name="EB account", balance=0.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    survivor = Transaction(
        id="t_survivor", account_id=acc.id, booking_date=date(2026, 6, 1),
        value_date=date(2026, 6, 1), amount=-30.0, currency="EUR",
    )
    db_session.add_all([acc, survivor])
    await db_session.flush()

    # First sync creates the row; the user then confirms it as a duplicate of the survivor.
    await _upsert_transactions(db_session, acc.id, [_RAW])
    await db_session.flush()
    dup = await db_session.get(Transaction, "eb_dup_ref")
    assert dup is not None and dup.is_manual_override is False
    dup.duplicate_of_id = "t_survivor"
    await db_session.commit()

    # The bank re-sends the entry (with a corrected amount) on the next sync.
    await _upsert_transactions(db_session, acc.id, [_RAW_RESENT])
    await db_session.commit()

    # Not re-created: still exactly one row with that id.
    n = await db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.id == "eb_dup_ref")
    )
    assert n == 1
    refreshed = await db_session.get(Transaction, "eb_dup_ref")
    await db_session.refresh(refreshed)
    # merge() genuinely ran (amount updated) yet the merge flag survived — the duplicate stays
    # hidden across re-syncs. Neither cleared nor re-created.
    assert refreshed.amount == pytest.approx(-35.0)
    assert refreshed.duplicate_of_id == "t_survivor"
