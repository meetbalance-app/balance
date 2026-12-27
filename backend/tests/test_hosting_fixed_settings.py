"""A setting a cloud tenant's hosting side fixes cannot be replaced from the database (#2331).

`BALANCE_FIXED_SETTINGS` names DB-managed settings. On `BALANCE_DEPLOYMENT=cloud` such a key keeps
the environment's value: a saved or restored `app_settings` row is ignored, the setter refuses it,
`PUT /system/config` answers 403 and `GET /system/config` names it so the screen draws it read-only.
Self-hosted, the list means nothing and the database still wins over the environment.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as app_config
from app.core.config import get_settings
from app.models.app_setting import AppSetting
from app.services.settings_store import (
    DB_MANAGED_KEYS,
    load_settings_overrides,
    set_setting_overrides,
)
from tests.test_cloud_deployment import OPERATOR_TOKEN, PROXY_NET, STATUS_TOKEN, _cloud

CLOUD_ENV = {
    "BALANCE_DEPLOYMENT": "cloud",
    "ENVIRONMENT": "production",
    "CORS_ORIGINS": "[]",
    "API_TOKEN": OPERATOR_TOKEN,
    "CLOUD_STATUS_TOKEN": STATUS_TOKEN,
    "TRUSTED_PROXY_IPS": PROXY_NET,
    "ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com/api/v1/sync/callback",
}


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    """The process environment a tenant starts with, the hosting side fixing the sync interval and
    setting it to 4; the settings are built from it as the app's start builds them."""
    monkeypatch.setenv("SYNC_INTERVAL_HOURS", "4")
    monkeypatch.setenv("BALANCE_FIXED_SETTINGS", "SYNC_INTERVAL_HOURS")
    monkeypatch.delenv("ASSISTANT_MODEL", raising=False)
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


def _as_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in CLOUD_ENV.items():
        monkeypatch.setenv(name, value)


async def _restore_rows(db: AsyncSession) -> None:
    """The rows a restored backup brings: the customer's own sync interval and model."""
    db.add(AppSetting(key="SYNC_INTERVAL_HOURS", value="12"))
    db.add(AppSetting(key="ASSISTANT_MODEL", value="customer-model"))
    await db.commit()


# ── The list itself ──────────────────────────────────────────────────────────────────────


def test_the_list_is_read_as_names(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BALANCE_FIXED_SETTINGS", " sync_interval_hours , ASSISTANT_MODEL,, ")
    settings = _cloud()
    assert settings.BALANCE_FIXED_SETTINGS == "ASSISTANT_MODEL,SYNC_INTERVAL_HOURS"
    assert app_config.fixed_by_hosting_side(settings) == {"ASSISTANT_MODEL", "SYNC_INTERVAL_HOURS"}


def test_every_database_setting_can_be_fixed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BALANCE_FIXED_SETTINGS", ",".join(sorted(DB_MANAGED_KEYS)))
    assert app_config.fixed_by_hosting_side(_cloud()) == DB_MANAGED_KEYS


@pytest.mark.parametrize(
    "name", ["NOT_A_SETTING", "SECRET_KEY", "BALANCE_DEPLOYMENT", "Xk9TokenPastedByMistake4q"]
)
def test_a_name_that_is_no_database_setting_refuses_the_cloud_start_without_its_text(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Never quoted: a token pasted into the list reads as a name as well as a setting does."""
    monkeypatch.setenv("BALANCE_FIXED_SETTINGS", f"SYNC_INTERVAL_HOURS,{name}")
    with pytest.raises(ValidationError) as caught:
        _cloud()
    message = str(caught.value)
    assert "not a setting the dashboard saves in the database" in message
    assert "SYNC_INTERVAL_HOURS" in message
    assert name.upper() not in message.upper()


def test_an_entry_that_is_no_name_is_refused_without_its_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BALANCE_FIXED_SETTINGS", "SMTP_PASS=hunter2-secret")
    with pytest.raises(ValidationError) as caught:
        _cloud()
    assert "not a setting the dashboard saves in the database" in str(caught.value)
    assert "hunter2" not in str(caught.value).lower()


def test_only_the_process_environment_fixes_a_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """A line in `.env` (here: the same layer, an init value) does not reach the list."""
    monkeypatch.delenv("BALANCE_FIXED_SETTINGS", raising=False)
    assert app_config.fixed_by_hosting_side(_cloud(BALANCE_FIXED_SETTINGS="SYNC_INTERVAL_HOURS")) == frozenset()


def test_a_self_hosted_box_ignores_the_list(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BALANCE_FIXED_SETTINGS", "SYNC_INTERVAL_HOURS,NOT_A_SETTING")
    get_settings.cache_clear()
    try:
        settings = get_settings()
        assert settings.BALANCE_DEPLOYMENT == "selfhost"
        assert app_config.fixed_by_hosting_side(settings) == frozenset()
    finally:
        get_settings.cache_clear()


# ── The database layer at the start ──────────────────────────────────────────────────────


async def test_a_restored_row_for_a_fixed_key_is_ignored_at_the_cloud_start(
    started: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    _as_cloud(started)
    await _restore_rows(db_session)
    await load_settings_overrides(db_session)
    settings = get_settings()
    assert settings.BALANCE_DEPLOYMENT == "cloud"
    assert settings.SYNC_INTERVAL_HOURS == 4
    # A key the list does not name is the customer's, as before.
    assert settings.ASSISTANT_MODEL == "customer-model"


async def test_a_self_hosted_box_keeps_the_database_over_the_environment(
    started: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    started.delenv("BALANCE_DEPLOYMENT", raising=False)
    await _restore_rows(db_session)
    await load_settings_overrides(db_session)
    settings = get_settings()
    assert settings.BALANCE_DEPLOYMENT == "selfhost"
    assert settings.SYNC_INTERVAL_HOURS == 12
    assert settings.ASSISTANT_MODEL == "customer-model"


# ── The setter ───────────────────────────────────────────────────────────────────────────


async def test_the_setter_refuses_a_fixed_key_and_writes_nothing(
    started: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    _as_cloud(started)
    with pytest.raises(PermissionError, match="SYNC_INTERVAL_HOURS"):
        await set_setting_overrides(
            db_session, {"SYNC_INTERVAL_HOURS": "12", "ASSISTANT_MODEL": "customer-model"}
        )
    assert (await db_session.execute(select(AppSetting.key))).scalars().all() == []
    assert get_settings().ASSISTANT_MODEL != "customer-model"


async def test_the_setter_saves_a_key_the_list_does_not_name(
    started: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    _as_cloud(started)
    await set_setting_overrides(db_session, {"ASSISTANT_MODEL": "customer-model"})
    assert get_settings().ASSISTANT_MODEL == "customer-model"
    assert get_settings().SYNC_INTERVAL_HOURS == 4


async def test_the_setter_on_a_self_hosted_box_saves_the_listed_key(
    started: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    started.delenv("BALANCE_DEPLOYMENT", raising=False)
    await set_setting_overrides(db_session, {"SYNC_INTERVAL_HOURS": "12"})
    assert get_settings().SYNC_INTERVAL_HOURS == 12


# ── The settings screen's API ────────────────────────────────────────────────────────────


@pytest.fixture
def fixed_on_cloud(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    monkeypatch.setattr(get_settings(), "BALANCE_FIXED_SETTINGS", "SYNC_INTERVAL_HOURS")


async def test_a_save_of_a_fixed_key_is_refused_with_403_and_nothing_is_written(
    client: AsyncClient,
    fixed_on_cloud: None,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_writes: list[object] = []
    monkeypatch.setattr(system_endpoint, "_upsert_env", env_writes.append)
    body = {"sync_interval_hours": 12, "assistant_model": "customer-model", "enable_banking_app_id": "app-id-12345"}
    response = await client.put("/api/v1/system/config", json=body)
    assert response.status_code == 403, response.text[:200]
    assert "SYNC_INTERVAL_HOURS" in response.json()["detail"]
    assert response.json()["error"]["message"] == response.json()["detail"]
    assert env_writes == []
    assert (await db_session.execute(select(AppSetting.key))).scalars().all() == []


async def test_a_save_of_a_key_the_list_does_not_name_goes_through_on_cloud(
    client: AsyncClient, fixed_on_cloud: None, db_session: AsyncSession
) -> None:
    response = await client.put("/api/v1/system/config", json={"assistant_model": "customer-model"})
    assert response.status_code == 200, response.text[:200]
    rows = (await db_session.execute(select(AppSetting.key, AppSetting.value))).all()
    assert [tuple(row) for row in rows] == [("ASSISTANT_MODEL", "customer-model")]


async def test_the_cloud_config_names_the_fixed_keys(client: AsyncClient, fixed_on_cloud: None) -> None:
    body = (await client.get("/api/v1/system/config")).json()
    assert body["fixed_settings"] == ["sync_interval_hours"]


async def test_a_self_hosted_config_names_no_fixed_key(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_FIXED_SETTINGS", "SYNC_INTERVAL_HOURS")
    body = (await client.get("/api/v1/system/config")).json()
    assert body["fixed_settings"] == []
    response = await client.put("/api/v1/system/config", json={"sync_interval_hours": 12})
    assert response.status_code == 200, response.text[:200]
    assert get_settings().SYNC_INTERVAL_HOURS == 12


# ── The place: the setup writes the country and the zone together ────────────────────────


@pytest.fixture(autouse=True)
def _place_forgotten() -> Iterator[None]:
    """The settings overlay is cleared when the next test's database is; a test with no database
    after this one would still read the place written here."""
    yield
    app_config.apply_db_overrides({})


@pytest.mark.usefixtures("fresh_installation")
async def test_the_setup_write_keeps_a_fixed_zone_and_saves_the_country(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "BALANCE_FIXED_SETTINGS", "INSTALLATION_TIMEZONE")
    response = await client.put("/api/v1/region", json={"country": "us", "timezone": "America/New_York"})
    assert response.status_code == 200, response.text[:200]
    assert response.json()["country"] == "US"
    # The free country still brings its own base while the ledger is empty.
    assert response.json()["base_currency"] == "USD"
    assert response.json()["timezone"] == "Europe/Amsterdam"
    stored = dict((await db_session.execute(select(AppSetting.key, AppSetting.value))).all())
    assert stored["INSTALLATION_COUNTRY"] == "US"
    assert "INSTALLATION_TIMEZONE" not in stored


@pytest.mark.usefixtures("fresh_installation")
async def test_the_setup_write_keeps_a_fixed_country_and_its_base(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "BALANCE_FIXED_SETTINGS", "INSTALLATION_COUNTRY")
    response = await client.put("/api/v1/region", json={"country": "us", "timezone": "America/New_York"})
    assert response.status_code == 200, response.text[:200]
    assert response.json()["country"] == "NL"
    assert response.json()["base_currency"] == "EUR"
    assert response.json()["timezone"] == "America/New_York"
    stored = dict((await db_session.execute(select(AppSetting.key, AppSetting.value))).all())
    assert "INSTALLATION_COUNTRY" not in stored
    assert stored["INSTALLATION_TIMEZONE"] == "America/New_York"


@pytest.mark.usefixtures("fresh_installation")
async def test_a_self_hosted_place_write_saves_a_listed_key(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_FIXED_SETTINGS", "INSTALLATION_COUNTRY")
    response = await client.put("/api/v1/region", json={"country": "us"})
    assert response.status_code == 200, response.text[:200]
    assert response.json()["country"] == "US"


@pytest.mark.usefixtures("fresh_installation")
async def test_a_setup_write_of_two_fixed_places_answers_the_place_as_it_is(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    """Nothing left to write is no error: the first start's setup sends both places."""
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(
        get_settings(), "BALANCE_FIXED_SETTINGS", "INSTALLATION_COUNTRY,INSTALLATION_TIMEZONE"
    )
    response = await client.put("/api/v1/region", json={"country": "us", "timezone": "America/New_York"})
    assert response.status_code == 200, response.text[:200]
    assert response.json()["country"] == "NL"
    assert (await db_session.execute(select(AppSetting.key))).scalars().all() == []


async def test_an_empty_place_write_is_still_refused(client: AsyncClient) -> None:
    response = await client.put("/api/v1/region", json={})
    assert response.status_code == 400


# ── The copilot's action ─────────────────────────────────────────────────────────────────────


async def test_the_copilot_threshold_action_on_a_fixed_key_says_so_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    """The action answers as an action the user cannot take, not with a 403 out of the chat."""
    from app.services import assistant_agent

    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "BALANCE_FIXED_SETTINGS", "LOW_BALANCE_THRESHOLD")
    ok, message = await assistant_agent.execute_action(
        db_session, "set_low_balance_threshold", {"amount": 250}
    )
    assert ok is False
    assert "LOW_BALANCE_THRESHOLD is set by the hosting side" in message
    assert (await db_session.execute(select(AppSetting.key))).scalars().all() == []
