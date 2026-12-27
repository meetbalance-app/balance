"""Performance-refactor regression tests for ``sync_service``.

These lock in two O(n) / round-trip optimizations while asserting the observable
behavior is unchanged:

1. ``_upsert_transactions`` preloads existing transaction ids in one query and
   looks them up in O(1). It must still:
   - update an existing row instead of duplicating it,
   - dedup two incoming rows with the same id within one batch,
   - namespace ids on a genuine cross-account collision.
2. ``backfill_account_balance_snapshots`` fetches snapshot dates and transactions
   for all accounts in two grouped queries (not two per account). The
   reconstructed snapshots must be identical across multiple accounts.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.services.sync_service import (
    _upsert_transactions,
    backfill_account_balance_snapshots,
)


def _raw(txn_id: str, amount: str, indicator: str, booking: str) -> dict:
    return {
        "id": txn_id,
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": indicator,
        "booking_date": booking,
    }


@pytest.mark.asyncio
async def test_upsert_updates_existing_no_duplicate(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_a", iban="NL01TEST0000000001", name="A", balance=0.0, currency="EUR", is_active=True))
    await db_session.flush()

    first = await _upsert_transactions(
        db_session, "acc_a", [_raw("t1", "10.00", "DBIT", "2026-01-05")]
    )
    await db_session.flush()
    assert first == 1

    # Re-syncing the same id updates in place — no second row. And an updated row is not a new
    # one: the count is the rows that were not there before (#1390).
    second = await _upsert_transactions(
        db_session, "acc_a", [_raw("t1", "12.50", "DBIT", "2026-01-05")]
    )
    await db_session.flush()
    assert second == 0

    rows = (
        await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_a"))
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].amount == -12.50


@pytest.mark.asyncio
async def test_upsert_within_batch_dedup(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_b", iban="NL02TEST0000000002", name="B", balance=0.0, currency="EUR", is_active=True))
    await db_session.flush()

    # Two incoming rows share the same id within the same batch -> one stored row.
    count = await _upsert_transactions(
        db_session,
        "acc_b",
        [
            _raw("dup", "5.00", "DBIT", "2026-02-01"),
            _raw("dup", "9.00", "DBIT", "2026-02-01"),
        ],
    )
    await db_session.flush()
    assert count == 1

    rows = (
        await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_b"))
    ).scalars().all()
    assert len(rows) == 1


@pytest.mark.asyncio
async def test_upsert_namespaces_cross_account_collision(db_session: AsyncSession) -> None:
    db_session.add(Account(id="acc_c", iban="NL03TEST0000000003", name="C", balance=0.0, currency="EUR", is_active=True))
    db_session.add(Account(id="acc_d", iban="NL04TEST0000000004", name="D", balance=0.0, currency="EUR", is_active=True))
    await db_session.flush()

    await _upsert_transactions(db_session, "acc_c", [_raw("shared", "1.00", "DBIT", "2026-03-01")])
    await db_session.flush()

    # acc_d delivers the same provider id; it must be namespaced, not overwrite acc_c's row.
    await _upsert_transactions(db_session, "acc_d", [_raw("shared", "2.00", "DBIT", "2026-03-01")])
    await db_session.flush()

    c_row = await db_session.get(Transaction, "shared")
    d_row = await db_session.get(Transaction, "acc_d:shared")
    assert c_row is not None and c_row.account_id == "acc_c"
    assert d_row is not None and d_row.account_id == "acc_d"


@pytest.mark.asyncio
async def test_backfill_matches_per_account_reconstruction(db_session: AsyncSession) -> None:
    today = today_local()
    db_session.add(Account(id="bf_a", iban="NL05TEST0000000005", name="BF-A", balance=100.0, currency="EUR", is_active=True))
    db_session.add(Account(id="bf_b", iban="NL06TEST0000000006", name="BF-B", balance=500.0, currency="EUR", is_active=True))

    # Account A: a debit and a credit on distinct recent days.
    db_session.add(Transaction(id="a1", account_id="bf_a", booking_date=today - timedelta(days=3), amount=-20.0, currency="EUR"))
    db_session.add(Transaction(id="a2", account_id="bf_a", booking_date=today - timedelta(days=1), amount=5.0, currency="EUR"))
    # Account B: one debit.
    db_session.add(Transaction(id="b1", account_id="bf_b", booking_date=today - timedelta(days=2), amount=-50.0, currency="EUR"))
    await db_session.flush()

    created = await backfill_account_balance_snapshots(db_session, account_ids=["bf_a", "bf_b"], days=10)
    await db_session.flush()

    # 11 days (today .. today-10 inclusive) per account, none pre-existing.
    assert created == 22

    def snap(account_id: str, snapshot_date: date) -> float:
        return db_snapshots[(account_id, snapshot_date)]

    rows = (
        await db_session.execute(
            select(
                AccountBalanceSnapshot.account_id,
                AccountBalanceSnapshot.snapshot_date,
                AccountBalanceSnapshot.balance,
            )
        )
    ).all()
    db_snapshots = {(acc, d): bal for acc, d, bal in rows}

    # Today equals the current balance for both accounts.
    assert snap("bf_a", today) == 100.0
    assert snap("bf_b", today) == 500.0

    # Walking back, each day's end-of-day balance subtracts that day's net flow.
    # bf_a: -20 booked on day-3, +5 on day-1.
    assert snap("bf_a", today - timedelta(days=1)) == 100.0  # +5 booked today? no -> day-1 itself still 100 pre that booking
    assert snap("bf_a", today - timedelta(days=2)) == 95.0   # after removing +5 booked on day-1
    assert snap("bf_a", today - timedelta(days=4)) == 115.0  # after removing -20 booked on day-3
    # bf_b: -50 on day-2.
    assert snap("bf_b", today - timedelta(days=3)) == 550.0

    # Existing snapshots are never overwritten: rerun creates nothing new.
    rerun = await backfill_account_balance_snapshots(db_session, account_ids=["bf_a", "bf_b"], days=10)
    assert rerun == 0


@pytest.mark.asyncio
async def test_backfill_empty_account_list_is_noop(db_session: AsyncSession) -> None:
    before = (await db_session.execute(select(func.count()).select_from(AccountBalanceSnapshot))).scalar_one()
    created = await backfill_account_balance_snapshots(db_session, account_ids=[], days=10)
    after = (await db_session.execute(select(func.count()).select_from(AccountBalanceSnapshot))).scalar_one()
    assert created == 0
    assert before == after
