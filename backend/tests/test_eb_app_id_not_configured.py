"""The backend starts without an Enable Banking app id, and says bank sync is not configured (#2251).

An installation that syncs through SimpleFIN never has an app id, and a fresh one has none until
its owner enters one in Settings. The validator refused an empty value, so every `.env` carried the
`.env.example` placeholder just to start. Now empty is a state: the backend starts, everything that
needs the id answers 400 `sync.not_configured` before anything is signed or sent to Enable Banking,
and an existing `.env` that still holds the placeholder reads the same way, unrewritten. The
SimpleFIN side of the sync button is pinned in `test_simplefin_sync.py`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import sync as sync_endpoints
from app.core.config import Settings, eb_app_id_configured, get_settings
from app.models.enable_banking_session import EnableBankingSession
from app.services import enable_banking
from app.services.session_store import upsert_session_db

PLACEHOLDER = "your-enable-banking-app-id-here"
SECRET = "9c1f4a7e2d5b8036f1a4c7e0b3d6598a2f5c8e1b4d7a0396c2e5f8b1d4a7c0e3f"
NOT_CONFIGURED = "sync.not_configured"


def _start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_text: str) -> Settings:
    """Settings as the backend builds them at start, from a `.env` holding `env_text` alone."""
    monkeypatch.delenv("ENABLE_BANKING_APP_ID", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(env_text, encoding="utf-8")
    return Settings(_env_file=env_file, ENABLE_BANKING_CERT_PATH=tmp_path / "missing.pem")  # type: ignore[call-arg]  # pydantic-settings' init-only `_env_file`


@pytest.mark.parametrize(
    "env_text",
    [
        f"SECRET_KEY={SECRET}\n",  # the variable is not there at all
        f"SECRET_KEY={SECRET}\nENABLE_BANKING_APP_ID=\n",  # a new `.env.example` copied in
        f"SECRET_KEY={SECRET}\nENABLE_BANKING_APP_ID=   \n",
    ],
    ids=["unset", "empty", "blank"],
)
def test_the_backend_starts_without_an_app_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env_text: str
) -> None:
    settings = _start(tmp_path, monkeypatch, env_text)

    assert settings.ENABLE_BANKING_APP_ID == ""
    assert eb_app_id_configured(settings.ENABLE_BANKING_APP_ID) is False


def test_an_existing_env_with_the_placeholder_starts_and_is_not_rewritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_text = f"SECRET_KEY={SECRET}\nENABLE_BANKING_APP_ID={PLACEHOLDER}\n"
    settings = _start(tmp_path, monkeypatch, env_text)

    assert eb_app_id_configured(settings.ENABLE_BANKING_APP_ID) is False
    assert (tmp_path / ".env").read_text(encoding="utf-8") == env_text


def test_a_real_app_id_is_kept_and_reads_as_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_id = "00000000-1111-4222-8333-555555555555"
    settings = _start(
        tmp_path, monkeypatch, f"SECRET_KEY={SECRET}\nENABLE_BANKING_APP_ID={app_id}\n"
    )

    assert app_id == settings.ENABLE_BANKING_APP_ID
    assert eb_app_id_configured(settings.ENABLE_BANKING_APP_ID) is True


def test_the_shipped_env_example_carries_no_placeholder() -> None:
    example = Path(__file__).resolve().parents[1] / ".env.example"
    lines = example.read_text(encoding="utf-8").splitlines()

    assert "ENABLE_BANKING_APP_ID=" in lines
    assert PLACEHOLDER not in example.read_text(encoding="utf-8")


@pytest.fixture
def no_app_id(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """No app id (or the placeholder), and a tripwire on the one step every Enable Banking request
    takes: signing. A request that got as far as the provider would have had to sign first."""
    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_APP_ID", getattr(request, "param", ""))

    def signed(*_args: Any, **_kwargs: Any) -> str:
        raise AssertionError("a request to Enable Banking was signed without an app id")

    monkeypatch.setattr(enable_banking, "_make_jwt", signed)
    sync_endpoints._trigger_history.clear()


def _assert_not_configured(response: Any) -> None:
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == NOT_CONFIGURED
    assert "Settings → Enable Banking" in detail["message"]


def test_the_client_is_never_built_without_an_app_id(no_app_id: None) -> None:
    with pytest.raises(enable_banking.EnableBankingNotConfiguredError):
        enable_banking.EnableBankingClient()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "no_app_id", ["", PLACEHOLDER], indirect=True, ids=["empty", "placeholder"]
)
@pytest.mark.parametrize("path", ["/api/v1/sync/connect", "/api/v1/sync/list-aspsps"])
async def test_linking_a_bank_says_not_configured(
    client: AsyncClient, no_app_id: None, path: str
) -> None:
    _assert_not_configured(await client.get(path))


@pytest.mark.asyncio
async def test_the_bank_return_says_not_configured(
    db_session: AsyncSession, no_app_id: None
) -> None:
    from fastapi.responses import RedirectResponse

    state = sync_endpoints._issue_oauth_state(batch=False)
    response = await sync_endpoints.callback(
        code="a-code", redirect=True, batch=False, state=state, db=db_session
    )

    assert isinstance(response, RedirectResponse)
    assert response.headers["location"] == f"/connected?failed={NOT_CONFIGURED}"


@pytest.mark.asyncio
async def test_a_sync_without_an_app_id_or_simplefin_is_not_started(
    client: AsyncClient, own_session: None, no_app_id: None
) -> None:
    _assert_not_configured(await client.post("/api/v1/sync/trigger"))

    status = (await client.get("/api/v1/sync/status")).json()
    assert status["is_syncing"] is False


@pytest.mark.asyncio
async def test_a_reload_of_one_account_says_not_configured(
    client: AsyncClient, db_session: AsyncSession, no_app_id: None
) -> None:
    db_session.add(
        EnableBankingSession(session_id="s-2251", aspsp_name="Test Bank", authorized=True)
    )
    await db_session.commit()

    _assert_not_configured(
        await client.post("/api/v1/sync/force/s-2251", params={"account_uid": "uid-2251"})
    )


@pytest.mark.asyncio
async def test_a_session_stored_without_an_app_id_carries_none(
    db_session: AsyncSession, no_app_id: None
) -> None:
    """The session's app id of #1104 is written once; with none configured it stays empty, so a later
    real id counts it as made under another one rather than under an empty string."""
    await upsert_session_db(
        db_session,
        {"session_id": "s-none", "status": "AUTHORIZED", "authorized": True, "accounts": []},
    )
    await db_session.commit()

    row = (await db_session.execute(select(EnableBankingSession))).scalar_one()
    assert row.app_id is None


@pytest.mark.asyncio
async def test_a_disconnect_without_an_app_id_says_not_configured_and_keeps_the_session(
    client: AsyncClient, db_session: AsyncSession, no_app_id: None
) -> None:
    """Nothing reached Enable Banking, so this is the machine's setting, not the provider's 502; the
    row stays, as it does for any refusal that is not a 404 (#1101)."""
    db_session.add(
        EnableBankingSession(session_id="s-keep", aspsp_name="Test Bank", authorized=True)
    )
    await db_session.commit()

    _assert_not_configured(await client.delete("/api/v1/sync/disconnect/s-keep"))
    assert await db_session.get(EnableBankingSession, "s-keep") is not None


@pytest.mark.asyncio
async def test_a_real_app_id_never_reads_as_not_configured(
    client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The configured side of the same gates: with a real id and no SimpleFIN the sync button
    starts the Enable Banking round, and a reload of one account goes on to the sync slot."""
    from app.services import sync_service

    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_APP_ID", "a-real-app-id")
    sync_endpoints._trigger_history.clear()
    rounds: list[str] = []

    async def enable_banking_round() -> None:
        # `/trigger` reserved the slot for this round; the real one lets it go when it ends.
        rounds.append("ran" if sync_service._is_syncing else "ran without the slot")
        sync_service._is_syncing = False

    async def slot_taken(*_args: Any, **_kwargs: Any) -> dict:
        raise sync_service.SyncBusyError("A sync is already in progress.")

    monkeypatch.setattr(sync_endpoints, "_run_sync", enable_banking_round)
    monkeypatch.setattr(sync_service, "force_sync_account", slot_taken)

    assert (await client.post("/api/v1/sync/trigger")).status_code == 202
    assert rounds == ["ran"]
    reload = await client.post("/api/v1/sync/force/s-real", params={"account_uid": "uid-real"})
    assert reload.status_code == 409
