"""Disconnect keeps the local session when Enable Banking refuses to close it (#1101).

`DELETE /sync/disconnect/{id}` asked the provider to close the session and then removed the local
row whatever the provider said — 404 and 401 alike, the latter under a warning nobody reads twice.
After a key or certificate change the provider answers 401/403: the row disappeared, the consent
at the bank kept running, and the row was exactly what a later retry needed. Now only 404 (the
session is already gone at the provider) goes on to local removal; anything else is a 502 with
nothing removed, and `?force=true` is the reader's explicit way to remove it locally anyway.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.models.enable_banking_session import EnableBankingSession
from app.services.enable_banking import EnableBankingError
from app.services.session_store import upsert_session_db


def _provider_answering(status_code: int) -> type:
    class _Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def delete_session(self, session_id: str) -> None:
            raise EnableBankingError(f"provider said {status_code}", status_code=status_code)

    return _Client


async def _seed(db: AsyncSession, session_id: str) -> None:
    await upsert_session_db(
        db,
        {"session_id": session_id, "accounts": ["uid-1"], "access": {"valid_until": "2026-12-01T00:00:00Z"}},
    )
    await db.commit()


async def _row(db: AsyncSession, session_id: str) -> str | None:
    db.expire_all()
    return (
        await db.execute(select(EnableBankingSession.session_id).where(EnableBankingSession.session_id == session_id))
    ).scalar_one_or_none()


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [401, 403, 500, 502])
async def test_a_refusal_at_the_provider_keeps_the_row(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, status_code: int
) -> None:
    await _seed(db_session, "sess-refused")
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _provider_answering(status_code))

    response = await client.delete("/api/v1/sync/disconnect/sess-refused")

    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "sync.provider_error"
    assert await _row(db_session, "sess-refused") == "sess-refused"


@pytest.mark.asyncio
async def test_a_session_the_provider_no_longer_knows_is_removed(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session, "sess-gone")
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _provider_answering(404))

    response = await client.delete("/api/v1/sync/disconnect/sess-gone")

    assert response.status_code == 200
    assert "warning" not in response.json()
    assert await _row(db_session, "sess-gone") is None


@pytest.mark.asyncio
async def test_force_removes_locally_and_says_the_consent_may_still_run(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed(db_session, "sess-forced")
    monkeypatch.setattr(sync_endpoints, "EnableBankingClient", _provider_answering(401))

    response = await client.delete("/api/v1/sync/disconnect/sess-forced", params={"force": "true"})

    assert response.status_code == 200
    assert "consent could not be revoked" in response.json()["warning"]
    assert await _row(db_session, "sess-forced") is None
