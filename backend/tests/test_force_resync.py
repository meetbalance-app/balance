"""
Tests for POST /sync/force/{session_id} (Sprint O).
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.enable_banking import EnableBankingError

# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_request(ip: str = "127.0.0.1"):
    """Minimal Request-like object for rate-limit extraction."""
    import types

    req = types.SimpleNamespace()
    req.client = types.SimpleNamespace(host=ip)
    # Loopback is a trusted proxy, whose forwarded address the brake reads (#2021); none here.
    req.headers = {}
    return req


# ── Rate-limit tests ───────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_force_sync_rate_limit_blocks_after_excess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /sync/force/{session_id} is blocked after more than 5 calls per 60s."""
    import time
    from collections import deque

    ip = "203.0.113.99"  # synthetic client IP for the rate-limit bucket
    # Fill this IP's history bucket with 5 recent timestamps
    sync_endpoints._trigger_history[ip] = deque(
        [time.monotonic() for _ in range(sync_endpoints._TRIGGER_RATE_LIMIT)]
    )

    db = AsyncMock()
    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.force_sync(
            session_id="s1",
            request=_make_request(ip),
            db=db,
            account_uid="uid-1",
            clear=False,
            from_date=None,
        )

    assert exc_info.value.status_code == 429


# ── 404 when the session does not exist ──────────────────────────────────────


@pytest.mark.asyncio
async def test_force_sync_returns_404_for_unknown_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """404 when session_id is not in the database."""
    db = AsyncMock()

    async def _raise_value(_session, **kwargs):
        raise ValueError("Session 's999' not found.")

    monkeypatch.setattr(sync_service, "force_sync_account", _raise_value)
    # Force the rate limit open
    monkeypatch.setattr(sync_endpoints, "_check_rate_limit", lambda _ip: True)

    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.force_sync(
            session_id="s999",
            request=_make_request(),
            db=db,
            account_uid="uid-1",
            clear=False,
            from_date=None,
        )

    assert exc_info.value.status_code == 404
    assert exc_info.value.detail["code"] == "sync.session_not_found"


@pytest.mark.asyncio
async def test_force_sync_returns_502_for_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Provider errors are returned as a 502 with a structured detail payload."""
    db = AsyncMock()

    async def _raise_provider(_session, **kwargs):
        raise EnableBankingError("upstream timeout", status_code=504)

    monkeypatch.setattr(sync_service, "force_sync_account", _raise_provider)
    monkeypatch.setattr(sync_endpoints, "_check_rate_limit", lambda _ip: True)

    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.force_sync(
            session_id="s1",
            request=_make_request(),
            db=db,
            account_uid="uid-1",
            clear=False,
            from_date=None,
        )

    assert exc_info.value.status_code == 502
    assert exc_info.value.detail == {
        "code": "sync.provider_error",
        "message": "Force resync failed at bank provider.",
    }


# ── Success path ──────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_force_sync_returns_result_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """200 with a result dict on a successful force sync."""
    db = AsyncMock()

    expected = {
        "account_id": "acc-nl01",
        "from_date": "2024-01-01",
        "cleared": False,
        "deleted": 0,
        "inserted": 42,
        "matched": 3,
        "recategorized": 5,
    }

    async def _ok(_session, **kwargs):
        return expected

    monkeypatch.setattr(sync_service, "force_sync_account", _ok)
    monkeypatch.setattr(sync_endpoints, "_check_rate_limit", lambda _ip: True)

    result = await sync_endpoints.force_sync(
        session_id="s1",
        request=_make_request(),
        db=db,
        account_uid="uid-1",
        clear=False,
        from_date=date(2024, 1, 1),
    )

    assert result.account_id == "acc-nl01"
    assert result.inserted == 42
    assert result.cleared is False


# ── Service unit: clear deletes non-override transactions ────────────────────


@pytest.mark.asyncio
async def test_force_sync_account_clear_deletes_non_override(
    db_session,
) -> None:
    """With clear=True, the non-override rows the bank sent are deleted."""
    # Set up a session + session account
    session_row = EnableBankingSession(
        session_id="s-test",
        authorized=True,
        closed=False,
    )
    db_session.add(session_row)

    session_account = EnableBankingSessionAccount(
        session_id="s-test",
        uid="uid-test",
        account_id="acc-test",
        iban="NL91ABNA0417164300",
    )
    db_session.add(session_account)

    # Set up a local account
    account_row = Account(
        id="acc-test",
        iban="NL91ABNA0417164300",
        name="Testrekening",
        balance=0.0,
        currency="EUR",
        is_manual=False,
    )
    db_session.add(account_row)

    # Two rows the bank sent (a payload each, #1706) and one manual override
    for i in range(2):
        txn = Transaction(
            id=f"txn-{i}",
            account_id="acc-test",
            amount=-10.0,
            booking_date=date(2024, 1, i + 1),
            description=f"Betaling {i}",
            raw_payload={"entry_reference": f"txn-{i}"},
            is_manual_override=False,
        )
        db_session.add(txn)

    manual_txn = Transaction(
        id="txn-manual",
        account_id="acc-test",
        amount=50.0,
        booking_date=date(2024, 1, 5),
        description="Handmatig",
        is_manual_override=True,
    )
    db_session.add(manual_txn)
    await db_session.commit()

    # Mock the EnableBankingClient so no real API calls are made
    mock_client = AsyncMock()
    mock_client.get_balances.return_value = []
    mock_client.get_transactions.return_value = []
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with (
        patch("app.services.sync_service.EnableBankingClient", return_value=mock_client),
        patch("app.services.sync_service.copy_database_aside", return_value=Path("copy.bak")),
    ):
        await sync_service.force_sync_account(
            db_session,
            session_id="s-test",
            account_uid="uid-test",
            from_date=date(2024, 1, 1),
            clear=True,
        )

    # Only the manual-override transaction must still be there
    result = await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-test")
    )
    remaining = result.scalars().all()
    assert len(remaining) == 1
    assert remaining[0].id == "txn-manual"


@pytest.mark.asyncio
async def test_force_sync_account_no_clear_keeps_transactions(
    db_session,
) -> None:
    """Without clear=True, existing transactions stay intact."""
    session_row = EnableBankingSession(
        session_id="s-test2",
        authorized=True,
        closed=False,
    )
    db_session.add(session_row)

    session_account = EnableBankingSessionAccount(
        session_id="s-test2",
        uid="uid-test2",
        account_id="acc-test2",
        iban="NL02ABNA0123456789",
    )
    db_session.add(session_account)

    account_row = Account(
        id="acc-test2",
        iban="NL02ABNA0123456789",
        name="Spaarrekening",
        balance=100.0,
        currency="EUR",
        is_manual=False,
    )
    db_session.add(account_row)

    txn = Transaction(
        id="txn-existing",
        account_id="acc-test2",
        amount=-5.0,
        booking_date=date(2024, 3, 1),
        description="Bestaand",
        is_manual_override=False,
    )
    db_session.add(txn)
    await db_session.commit()

    mock_client = AsyncMock()
    mock_client.get_balances.return_value = []
    mock_client.get_transactions.return_value = []
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=None)

    with patch("app.services.sync_service.EnableBankingClient", return_value=mock_client):
        result = await sync_service.force_sync_account(
            db_session,
            session_id="s-test2",
            account_uid="uid-test2",
            from_date=date(2024, 1, 1),
            clear=False,
        )

    assert result["cleared"] is False
    assert result["deleted"] == 0

    # The existing transaction must still be there
    remaining_result = await db_session.execute(
        select(Transaction).where(Transaction.account_id == "acc-test2")
    )
    remaining = remaining_result.scalars().all()
    assert len(remaining) == 1
    assert remaining[0].id == "txn-existing"
