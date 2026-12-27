from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.services import sync_service
from app.services.enable_banking import EnableBankingError


def _fake_request(ip: str = "127.0.0.1") -> SimpleNamespace:
    """Minimal stand-in for a Starlette Request — only .client.host is used."""
    return SimpleNamespace(client=SimpleNamespace(host=ip))


@pytest.mark.asyncio
async def test_reserve_sync_run_prevents_double_start() -> None:
    # Reset module state used by this test.
    sync_service._is_syncing = False
    sync_service._phase = None
    sync_service._progress_message = None

    first = await sync_service.reserve_sync_run(phase="queued", message="first")
    second = await sync_service.reserve_sync_run(phase="queued", message="second")

    assert first is True
    assert second is False

    status = sync_service.get_sync_status()
    assert status.is_syncing is True
    assert status.phase == "queued"
    assert status.progress_message == "first"

    # Cleanup for other tests in same process.
    sync_service._is_syncing = False
    sync_service._phase = None
    sync_service._progress_message = None


@pytest.mark.asyncio
async def test_sync_failure_sets_terminal_error_status(db_session: AsyncSession) -> None:
    sync_service._is_syncing = False
    sync_service._phase = None
    sync_service._progress_message = None
    sync_service._last_error = None

    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[])),
        pytest.raises(EnableBankingError),
    ):
        await sync_service.sync_all_accounts(db_session)

    status = sync_service.get_sync_status()
    assert status.is_syncing is False
    assert status.phase == "failed"
    assert status.progress_message == "Sync failed"
    assert status.last_error is not None


@pytest.mark.asyncio
async def test_trigger_sync_rejects_when_already_running(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync_service, "reserve_sync_run", AsyncMock(return_value=False))

    with pytest.raises(HTTPException) as exc_info:
        await sync_endpoints.trigger_sync(
            request=_fake_request("203.0.113.1"),  # synthetic client IP
            background_tasks=BackgroundTasks(),
        )

    assert exc_info.value.status_code == 409
    assert "already in progress" in str(exc_info.value.detail)


@pytest.mark.asyncio
async def test_trigger_sync_queues_background_task(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync_service, "reserve_sync_run", AsyncMock(return_value=True))

    fake_status = sync_service.SyncStatus(
        status="ok",
        days_until_expiry=10,
        expiry_date=None,
        last_sync_at=None,
        accounts_synced=2,
        is_syncing=True,
    )
    monkeypatch.setattr(sync_service, "get_sync_status", lambda: fake_status)

    background_tasks = BackgroundTasks()
    response = await sync_endpoints.trigger_sync(
        request=_fake_request("203.0.113.2"),  # synthetic client IP
        background_tasks=background_tasks,
    )

    assert response.is_syncing is True
    assert response.accounts_synced == 2
    assert len(background_tasks.tasks) == 1
