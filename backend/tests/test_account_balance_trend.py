"""Tests for per-account daily balance snapshots and the balance-trend endpoint."""
from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.services.sync_service import (
    backfill_account_balance_snapshots,
    record_net_worth_snapshot,
)


def _txn(id_: str, account_id: str, amount: float, booking_date) -> Transaction:
    return Transaction(
        id=id_,
        account_id=account_id,
        booking_date=booking_date,
        amount=amount,
        currency="EUR",
        is_manual_override=False,
        is_internal_transfer=False,
    )


@pytest.mark.asyncio
async def test_balance_trend_returns_snapshots_oldest_first(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_trend_1",
        iban="NL01ABNA0123456789",
        name="Trend",
        balance=300.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
    )
    db_session.add(account)
    today = today_local()
    for offset, balance in [(2, 100.0), (1, 200.0), (0, 300.0)]:
        db_session.add(
            AccountBalanceSnapshot(
                account_id="acc_trend_1",
                snapshot_date=today - timedelta(days=offset),
                balance=balance,
            )
        )
    await db_session.flush()

    resp = await client.get("/api/v1/accounts/acc_trend_1/balance-trend")
    assert resp.status_code == 200
    payload = resp.json()
    assert [p["balance"] for p in payload] == [100.0, 200.0, 300.0]


@pytest.mark.asyncio
async def test_balance_trend_respects_days_window(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    account = Account(
        id="acc_trend_2",
        iban="NL02ABNA0123456789",
        name="Trend2",
        balance=50.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
    )
    db_session.add(account)
    today = today_local()
    db_session.add(
        AccountBalanceSnapshot(
            account_id="acc_trend_2",
            snapshot_date=today - timedelta(days=400),
            balance=10.0,
        )
    )
    db_session.add(
        AccountBalanceSnapshot(
            account_id="acc_trend_2",
            snapshot_date=today,
            balance=50.0,
        )
    )
    await db_session.flush()

    resp = await client.get("/api/v1/accounts/acc_trend_2/balance-trend?days=30")
    assert resp.status_code == 200
    payload = resp.json()
    assert [p["balance"] for p in payload] == [50.0]


@pytest.mark.asyncio
async def test_balance_trend_unknown_account_404(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/accounts/does_not_exist/balance-trend")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_record_snapshot_creates_per_account_rows_idempotently(
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_snap_1",
            iban="NL03ABNA0123456789",
            name="A",
            balance=125.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
        )
    )
    db_session.add(
        Account(
            id="acc_snap_2",
            iban="NL04ABNA0123456789",
            name="B",
            balance=0.0,
            currency="EUR",
            is_active=False,  # inactive → no snapshot
            is_manual=True,
        )
    )
    await db_session.flush()

    await record_net_worth_snapshot(db_session)
    await db_session.flush()

    rows = (
        (
            await db_session.execute(
                select(AccountBalanceSnapshot).where(
                    AccountBalanceSnapshot.snapshot_date == today_local()
                )
            )
        )
        .scalars()
        .all()
    )
    by_account = {r.account_id: r for r in rows}
    assert set(by_account) == {"acc_snap_1"}
    assert by_account["acc_snap_1"].balance == pytest.approx(125.0)

    # Re-running on the same day refreshes rather than duplicating.
    acc = await db_session.get(Account, "acc_snap_1")
    assert acc is not None
    acc.balance = 200.0
    await db_session.flush()

    await record_net_worth_snapshot(db_session)
    await db_session.flush()

    rows2 = (
        (
            await db_session.execute(
                select(AccountBalanceSnapshot).where(
                    AccountBalanceSnapshot.account_id == "acc_snap_1",
                    AccountBalanceSnapshot.snapshot_date == today_local(),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(rows2) == 1
    assert rows2[0].balance == pytest.approx(200.0)


@pytest.mark.asyncio
async def test_backfill_reconstructs_balance_from_transactions(
    db_session: AsyncSession,
) -> None:
    today = today_local()
    db_session.add(
        Account(
            id="acc_bf_1",
            iban="NL05ABNA0123456789",
            name="Backfill",
            balance=300.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add(_txn("bf_tx_1", "acc_bf_1", 50.0, today - timedelta(days=1)))
    db_session.add(_txn("bf_tx_2", "acc_bf_1", -20.0, today - timedelta(days=3)))
    await db_session.flush()

    created = await backfill_account_balance_snapshots(
        db_session, account_ids=["acc_bf_1"], days=4
    )
    await db_session.flush()
    assert created == 5  # today .. today-4 inclusive

    rows = (
        (
            await db_session.execute(
                select(AccountBalanceSnapshot).where(
                    AccountBalanceSnapshot.account_id == "acc_bf_1"
                )
            )
        )
        .scalars()
        .all()
    )
    by_date = {r.snapshot_date: r.balance for r in rows}
    assert by_date[today] == pytest.approx(300.0)
    assert by_date[today - timedelta(days=1)] == pytest.approx(300.0)
    assert by_date[today - timedelta(days=2)] == pytest.approx(250.0)
    assert by_date[today - timedelta(days=3)] == pytest.approx(250.0)
    assert by_date[today - timedelta(days=4)] == pytest.approx(270.0)


@pytest.mark.asyncio
async def test_backfill_never_overwrites_existing_snapshots(
    db_session: AsyncSession,
) -> None:
    today = today_local()
    db_session.add(
        Account(
            id="acc_bf_2",
            iban="NL06ABNA0123456789",
            name="Backfill2",
            balance=100.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
        )
    )
    db_session.add(
        AccountBalanceSnapshot(
            account_id="acc_bf_2",
            snapshot_date=today - timedelta(days=1),
            balance=999.0,
        )
    )
    await db_session.flush()

    await backfill_account_balance_snapshots(
        db_session, account_ids=["acc_bf_2"], days=3
    )
    await db_session.flush()

    rows = (
        (
            await db_session.execute(
                select(AccountBalanceSnapshot).where(
                    AccountBalanceSnapshot.account_id == "acc_bf_2"
                )
            )
        )
        .scalars()
        .all()
    )
    by_date = {r.snapshot_date: r.balance for r in rows}
    # Pre-existing snapshot is preserved; the rest are flat at current balance.
    assert by_date[today - timedelta(days=1)] == pytest.approx(999.0)
    assert by_date[today] == pytest.approx(100.0)
    assert by_date[today - timedelta(days=2)] == pytest.approx(100.0)
