"""A session row knows the app-id it was made under, and a save that changes the app-id says
how many open sessions the previous one left behind (#1104).

`PUT /system/config` with a new `ENABLE_BANKING_APP_ID` wrote `.env`, said "Saved." and left
every session standing; the next sync spoke to all of them with the new key, and the row could
not even say which app-id had made it. The upsert now writes `app_id` once, on creation, and the
save answers with `enable_banking_sessions_under_previous_app_id` — the number of open sessions
whose app-id is not the one just saved — whenever the payload carried an app-id.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.models.enable_banking_session import EnableBankingSession
from app.services.session_store import upsert_session_db

pytestmark = pytest.mark.asyncio

NEW_APP_ID = "00000000-1111-4222-8333-444444444e5f"


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\nENABLE_BANKING_APP_ID=test-app-id\n", encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "CERTS_DIR", tmp_path / "certs")
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)


async def _session(db: AsyncSession, session_id: str, *, closed: bool = False) -> None:
    await upsert_session_db(
        db,
        {"session_id": session_id, "status": "AUTHORIZED", "authorized": True, "closed": closed, "accounts": []},
    )
    await db.commit()


async def test_a_new_row_carries_the_configured_app_id(db_session: AsyncSession) -> None:
    await _session(db_session, "s-1")

    row = (await db_session.execute(select(EnableBankingSession))).scalar_one()

    assert row.app_id == "test-app-id"


async def test_a_refresh_does_not_move_the_app_id_the_row_was_made_under(db_session: AsyncSession) -> None:
    await _session(db_session, "s-1")
    row = (await db_session.execute(select(EnableBankingSession))).scalar_one()
    row.app_id = "the-previous-app-id"
    await db_session.commit()

    await _session(db_session, "s-1")

    row = (await db_session.execute(select(EnableBankingSession))).scalar_one()
    assert row.app_id == "the-previous-app-id"


async def test_a_save_with_another_app_id_counts_the_open_sessions_left_behind(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _session(db_session, "s-1")
    await _session(db_session, "s-2")
    await _session(db_session, "s-closed", closed=True)

    response = await client.put("/api/v1/system/config", json={"enable_banking_app_id": NEW_APP_ID})

    assert response.status_code == 200, response.text
    assert response.json()["enable_banking_sessions_under_previous_app_id"] == 2


async def test_a_save_with_the_same_app_id_counts_none(client: AsyncClient, db_session: AsyncSession) -> None:
    await _session(db_session, "s-1")

    response = await client.put("/api/v1/system/config", json={"enable_banking_app_id": "test-app-id"})

    assert response.status_code == 200, response.text
    assert response.json()["enable_banking_sessions_under_previous_app_id"] == 0


async def test_a_save_without_an_app_id_says_nothing_about_sessions(client: AsyncClient) -> None:
    response = await client.put("/api/v1/system/config", json={"sync_interval_hours": 8})

    assert response.status_code == 200, response.text
    assert response.json()["enable_banking_sessions_under_previous_app_id"] is None
