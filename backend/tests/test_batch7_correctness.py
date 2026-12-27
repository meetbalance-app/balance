"""Batch 7 — backend correctness items 3.4, 4.4, 5.4, 5.5, plus constants smoke."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.timezone import today_local
from app.schemas.transaction import TransactionFilter
from app.services import sync_service
from app.services.transfer_matcher import match_internal_transfers
from tests.test_engine import _account, _txn

# ── 2.2 — central constants module ───────────────────────────────────────────

def test_constants_module_exports_expected_ids() -> None:
    assert CAT_INTERNAL == "cat_internal"
    assert CAT_UNCATEGORIZED == "cat_uncategorized"


# ── 5.4 — a future-date filter answers 422 ───────────────────────────────────

def test_transaction_filter_rejects_future_from_date() -> None:
    tomorrow = today_local() + timedelta(days=1)
    with pytest.raises(ValueError, match="in the future"):
        TransactionFilter(from_date=tomorrow)


def test_transaction_filter_rejects_future_to_date() -> None:
    tomorrow = today_local() + timedelta(days=1)
    with pytest.raises(ValueError, match="in the future"):
        TransactionFilter(to_date=tomorrow)


def test_transaction_filter_rejects_inverted_range() -> None:
    with pytest.raises(ValueError, match="from_date must be"):
        TransactionFilter(from_date=date(2025, 6, 1), to_date=date(2025, 5, 1))


def test_transaction_filter_accepts_valid_past_range() -> None:
    f = TransactionFilter(from_date=date(2025, 1, 1), to_date=date(2025, 6, 1))
    assert f.from_date == date(2025, 1, 1)
    assert f.to_date == date(2025, 6, 1)


# ── 4.4 — leap-year match window ─────────────────────────────────────────────

@pytest.mark.asyncio
async def test_transfer_matcher_handles_leap_day(db_session: AsyncSession) -> None:
    """A debit on 28 Feb and a credit on 1 Mar in a leap year must match within the 2-day window."""
    acct_a = _account("lp_a", "NL01LEAP0000000001")
    acct_b = _account("lp_b", "NL02LEAP0000000002")
    db_session.add_all([acct_a, acct_b])

    debet = _txn(
        "lp_d",
        account_id="lp_a",
        amount=-100.0,
        booking_date=date(2024, 2, 28),  # 2024 = leap-year
        counterparty_iban="NL02LEAP0000000002",
    )
    credit = _txn(
        "lp_c",
        account_id="lp_b",
        amount=100.0,
        booking_date=date(2024, 3, 1),
        counterparty_iban="NL01LEAP0000000001",
    )
    db_session.add_all([debet, credit])
    await db_session.commit()

    matched = await match_internal_transfers(db_session, timeframe_days=2)
    assert matched >= 1


# ── 5.5 — net-worth dashboard with empty snapshots ───────────────────────────

@pytest.mark.asyncio
async def test_net_worth_empty_snapshots_returns_empty_list(
    db_session: AsyncSession,
) -> None:
    """No NetWorthSnapshot rows → the endpoint gives an empty list, not a 500."""
    from app.api.v1.endpoints.dashboard import get_networth

    result = await get_networth(
        from_date=date(2025, 1, 1),
        to_date=date(2025, 6, 1),
        db=db_session,
    )
    assert result == []


@pytest.mark.asyncio
async def test_net_worth_today_point_is_live_not_stale_snapshot(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Today's net-worth point must reflect the LIVE value (e.g. right after deleting an
    investment), not a snapshot taken earlier today that has since gone stale."""
    from app.api.v1.endpoints.dashboard import get_networth
    from app.models.account import Account
    from app.models.net_worth_snapshot import NetWorthSnapshot

    today = date(2026, 6, 22)
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: today)
    monkeypatch.setattr("app.api.v1.endpoints._dashboard_helpers.today_local", lambda: today)

    db_session.add(Account(
        id="acc_nw_live", iban="NL00NWLIVE0000001", name="Main", balance=1000.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    ))
    # A snapshot recorded earlier today, now stale (e.g. before an investment was removed).
    db_session.add(NetWorthSnapshot(snapshot_date=today, total_balance=9999.0))
    await db_session.commit()

    pts = await get_networth(from_date=date(2026, 6, 1), to_date=today, db=db_session)
    assert pts[-1].date == today
    assert float(pts[-1].balance.amount) == pytest.approx(1000.0)  # live, not the stale 9999


# ── 3.4 — per-IP rate limit op /sync/trigger ─────────────────────────────────

@pytest.mark.asyncio
async def test_trigger_sync_rate_limit_blocks_burst(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Reset state.
    sync_endpoints._trigger_history.clear()
    monkeypatch.setattr(sync_service, "reserve_sync_run", AsyncMock(return_value=True))
    monkeypatch.setattr(
        sync_service,
        "get_sync_status",
        lambda: sync_service.SyncStatus(
            status="ok",
            days_until_expiry=10,
            expiry_date=None,
            last_sync_at=None,
            accounts_synced=0,
            is_syncing=True,
        ),
    )

    req = SimpleNamespace(client=SimpleNamespace(host="9.9.9.9"))

    # 5 get through (limit = 5/60s).
    for _ in range(sync_endpoints._TRIGGER_RATE_LIMIT):
        await sync_endpoints.trigger_sync(
            request=req,
            background_tasks=BackgroundTasks(),
        )

    # The 6th must be 429.
    with pytest.raises(HTTPException) as exc:
        await sync_endpoints.trigger_sync(
            request=req,
            background_tasks=BackgroundTasks(),
        )
    assert exc.value.status_code == 429
    sync_endpoints._trigger_history.clear()
