"""A cloud tenant after a restore, and the settings its hosting side keeps (#2231, #2328, #2329).

A restore ends the process once its answer is out, so the container's supervisor starts it again
on the restored database (#2231). Every field of the settings form is either the customer's or the
hosting side's, and a cloud tenant refuses every one of the hosting side's (#2328); the bank's
return address is one of them and a start without it is refused (#2329). Self-hosted, all of it
stays as it was.
"""

from __future__ import annotations

import asyncio
import signal
from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.schemas.system import SystemConfigUpdate
from app.services import llm_providers
from app.services.settings_store import DB_MANAGED_KEYS
from tests.test_cloud_deployment import _cloud
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio

REDIRECT = "https://tenant.example.com/api/v1/sync/callback"


@pytest.fixture
def cloud_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)


# ── #2231: a restore restarts the tenant ─────────────────────────────────────────────────


async def test_a_cloud_restore_ends_the_process_and_says_it_restarts(
    client: AsyncClient, cloud_tenant: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=3)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    exits: list[str] = []
    restarts: list[str] = []

    async def _exit() -> None:
        exits.append("exit")

    async def _restart() -> None:
        restarts.append("restart")

    monkeypatch.setattr(system_endpoint, "_delayed_exit", _exit)
    monkeypatch.setattr(system_endpoint, "_delayed_restart", _restart)
    # A systemctl on the image's path changes nothing: a tenant never asks it.
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: "/bin/systemctl")

    # No account yet: a cloud tenant's restore asks the setup token, as its setup does (#2625).
    token = "restore-before-setup-token-0123456789"
    monkeypatch.setattr(get_settings(), "SETUP_TOKEN", token)
    files = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    response = await client.post("/api/v1/system/restore", files=files, headers={"X-Setup-Token": token})
    await asyncio.sleep(0)
    assert response.status_code == 202
    assert response.json()["detail"].startswith("Database restored. Backend restarting in a few seconds.")
    assert exits == ["exit"]
    assert restarts == []


async def test_a_selfhosted_restore_keeps_its_manual_sentence(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014")
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    exits: list[str] = []

    async def _exit() -> None:
        exits.append("exit")

    monkeypatch.setattr(system_endpoint, "_delayed_exit", _exit)
    files = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    response = await client.post("/api/v1/system/restore", files=files)
    assert response.status_code == 202
    assert response.json()["detail"].startswith("Database restored. Restart the backend manually")
    assert exits == []


async def test_the_exit_waits_for_the_answer_then_terminates_itself_with_a_hard_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    order: list[object] = []
    timers: list[tuple[float, object, bool]] = []

    async def _sleep(seconds: float) -> None:
        order.append(("sleep", seconds))

    class _Timer:
        def __init__(self, interval: float, function: object) -> None:
            self.interval, self.function, self.daemon = interval, function, False

        def start(self) -> None:
            timers.append((self.interval, self.function, self.daemon))
            order.append("timer")

    monkeypatch.setattr(system_endpoint.asyncio, "sleep", _sleep)
    monkeypatch.setattr(system_endpoint.threading, "Timer", _Timer)
    monkeypatch.setattr(system_endpoint.os, "kill", lambda pid, sig: order.append(("kill", pid, sig)))
    await system_endpoint._delayed_exit()

    pid = system_endpoint.os.getpid()
    assert order == [("sleep", 0.5), "timer", ("kill", pid, signal.SIGTERM)]
    assert timers == [(system_endpoint._CLOUD_EXIT_GRACE_S, system_endpoint._hard_exit, True)]


# ── #2328: every settings field belongs to someone ───────────────────────────────────────

HOSTING_FIELDS: dict[str, object] = {
    "smtp_host": "mail.example.com",
    "smtp_port": 2525,
    "smtp_user": "someone@example.com",
    "smtp_pass": "not-the-hosting-sides",
    "smtp_from": "someone@example.com",
    "trusted_proxy_ips": "10.0.9.0/24",  # balance:allow-host — synthetic
    "demo_mode": True,
    "enable_banking_redirect_url": "https://elsewhere.example.com/api/v1/sync/callback",
    "assistant_ollama_url": "http://ollama.example.com:11434",
}

CUSTOMER_FIELDS = {
    "alert_email_enabled", "alert_email_to", "assistant_api_key_anthropic", "assistant_api_key_openai",
    "assistant_insights", "assistant_model", "assistant_provider", "assistant_share_transactions",
    "category_proposals_enabled", "enable_banking_app_id", "forecast_income_auto",
    "forecast_income_category_ids", "fx_auto_refresh", "low_balance_auto", "low_balance_threshold",
    "ml_auto_retrain", "salary_cycle_enabled", "salary_day", "salary_day_auto",
    "salary_detect_window_days", "sync_interval_hours", "transaction_history_days",
    "transaction_history_mode", "transaction_sync_overlap_days", "transfer_match_window_days",
}


async def test_every_settings_field_is_the_customers_or_the_hosting_sides() -> None:
    fields = set(SystemConfigUpdate.model_fields)
    assert not CUSTOMER_FIELDS & set(HOSTING_FIELDS)
    unclassified = fields - CUSTOMER_FIELDS - set(HOSTING_FIELDS)
    assert not unclassified, f"a new settings field needs a side on a cloud tenant (#2328): {sorted(unclassified)}"
    assert not (CUSTOMER_FIELDS | set(HOSTING_FIELDS)) - fields


# The form is not the only screen that saves a setting: the region page and the copilot's
# low-balance threshold write the same database layer (`settings_store.set_setting_overrides`),
# so every key that layer holds needs a side too (#2328), not only every field of the form.
DB_HOSTING_KEYS: dict[str, object] = {
    "SMTP_HOST": "mail.example.com",
    "SMTP_PORT": 2525,
    "SMTP_USER": "someone@example.com",
    "SMTP_FROM": "someone@example.com",
    "ASSISTANT_OLLAMA_URL": "http://ollama.example.com:11434",
}

DB_CUSTOMER_KEYS = {
    "ALERT_EMAIL_ENABLED", "ALERT_EMAIL_TO", "ASSISTANT_INSIGHTS", "ASSISTANT_MODEL", "ASSISTANT_PROVIDER",
    "ASSISTANT_SHARE_TRANSACTIONS", "CATEGORY_PROPOSALS_ENABLED", "FORECAST_INCOME_AUTO",
    "FORECAST_INCOME_CATEGORY_IDS", "FX_AUTO_REFRESH", "INSTALLATION_COUNTRY", "INSTALLATION_TIMEZONE",
    "LOW_BALANCE_AUTO", "LOW_BALANCE_THRESHOLD", "ML_AUTO_RETRAIN", "SALARY_CYCLE_ENABLED", "SALARY_DAY",
    "SALARY_DAY_AUTO", "SALARY_DETECT_WINDOW_DAYS", "SYNC_INTERVAL_HOURS", "TRANSACTION_HISTORY_DAYS",
    "TRANSACTION_HISTORY_MODE", "TRANSACTION_SYNC_OVERLAP_DAYS", "TRANSFER_MATCH_WINDOW_DAYS",
}


async def test_every_saved_setting_is_the_customers_or_the_hosting_sides() -> None:
    assert not DB_CUSTOMER_KEYS & set(DB_HOSTING_KEYS)
    unclassified = DB_MANAGED_KEYS - DB_CUSTOMER_KEYS - set(DB_HOSTING_KEYS)
    assert not unclassified, f"a new saved setting needs a side on a cloud tenant (#2328): {sorted(unclassified)}"
    assert not (DB_CUSTOMER_KEYS | set(DB_HOSTING_KEYS)) - DB_MANAGED_KEYS
    # A hosting-side key the database can hold is one the form refuses on a cloud tenant.
    assert {key.lower() for key in DB_HOSTING_KEYS} <= set(HOSTING_FIELDS)


@pytest.mark.parametrize("key", sorted(DB_HOSTING_KEYS))
async def test_a_saved_hosting_setting_is_not_shown_on_a_cloud_tenant(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    # As a saved or restored `app_settings` row lands on the settings at start.
    monkeypatch.setattr(get_settings(), key, DB_HOSTING_KEYS[key])
    body = (await client.get("/api/v1/system/config")).json()
    assert body[key.lower()] != DB_HOSTING_KEYS[key]


@pytest.mark.parametrize("key", sorted(DB_HOSTING_KEYS))
async def test_a_selfhosted_box_still_shows_its_saved_hosting_setting(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setattr(get_settings(), key, DB_HOSTING_KEYS[key])
    body = (await client.get("/api/v1/system/config")).json()
    assert body[key.lower()] == DB_HOSTING_KEYS[key]


@pytest.mark.parametrize("name", sorted(HOSTING_FIELDS))
async def test_a_hosting_field_is_refused_on_a_cloud_tenant_and_nothing_is_written(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    writes: list[object] = []

    async def _db_write(_db: object, values: dict[str, str]) -> None:
        writes.append(values)

    monkeypatch.setattr(system_endpoint, "_upsert_env", writes.append)
    monkeypatch.setattr(system_endpoint, "set_setting_overrides", _db_write)
    body = {name: HOSTING_FIELDS[name], "sync_interval_hours": 6}
    response = await client.put("/api/v1/system/config", json=body)
    assert response.status_code == 403, response.text[:200]
    assert writes == []


async def test_the_ollama_engine_is_refused_on_a_cloud_tenant(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    writes: list[object] = []

    async def _db_write(_db: object, values: dict[str, str]) -> None:
        writes.append(values)

    monkeypatch.setattr(system_endpoint, "set_setting_overrides", _db_write)
    response = await client.put("/api/v1/system/config", json={"assistant_provider": "ollama"})
    assert response.status_code == 403
    assert "not Ollama" in response.json()["detail"]
    assert writes == []


async def test_the_cloud_config_shows_the_address_fixed_and_no_ollama_url(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_REDIRECT_URL", REDIRECT)
    monkeypatch.setattr(get_settings(), "ASSISTANT_OLLAMA_URL", "http://ollama.example.com:11434")
    body = (await client.get("/api/v1/system/config")).json()
    assert body["enable_banking_redirect_url"] == REDIRECT
    assert body["enable_banking_redirect_url_editable"] is False
    assert body["enable_banking_redirect_url_is_default"] is False
    assert body["enable_banking_installation_origin"] == ""
    assert body["assistant_ollama_url"] == ""


async def test_a_selfhosted_box_still_edits_its_address_and_its_ollama(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = (await client.get("/api/v1/system/config")).json()
    assert body["enable_banking_redirect_url_editable"] is True
    env_writes: list[dict[str, object]] = []
    monkeypatch.setattr(system_endpoint, "_upsert_env", env_writes.append)
    response = await client.put(
        "/api/v1/system/config", json={"enable_banking_redirect_url": "https://balance.example.com/api/v1/sync/callback"}
    )
    assert response.status_code == 200, response.text[:200]
    assert env_writes == [{"ENABLE_BANKING_REDIRECT_URL": "https://balance.example.com/api/v1/sync/callback"}]
    assert llm_providers._ollama_base("http://localhost:11434/") == "http://localhost:11434"


async def test_no_ollama_address_is_used_on_a_cloud_tenant(cloud_tenant: None) -> None:
    with pytest.raises(ValueError, match="not offered on Balance Cloud"):
        llm_providers._ollama_base("http://localhost:11434")


# ── #2328, #2329: what a cloud start refuses ─────────────────────────────────────────────


@pytest.mark.parametrize(
    ("override", "names"),
    [
        ({"LANDING_PAGE": True}, "LANDING_PAGE"),
        ({"SELF_UPDATE_UNIT_NAME": "balance-update.service"}, "SELF_UPDATE_UNIT_NAME"),
        ({"ENABLE_BANKING_REDIRECT_URL": ""}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "http://localhost:3000/api/v1/sync/callback"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "http://tenant.example.com/api/v1/sync/callback"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com/api/v1/sync/callback/"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com/"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com/api/v1/sync/callback?x=1"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://LOCALHOST/api/v1/sync/callback"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://127.0.0.1:3000/api/v1/sync/callback"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://[::1]/api/v1/sync/callback"}, "ENABLE_BANKING_REDIRECT_URL"),
        ({"ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com:x/api/v1/sync/callback"}, "ENABLE_BANKING_REDIRECT_URL"),
    ],
    ids=[
        "landing page",
        "self-update unit",
        "no address",
        "the default address",
        "plain http",
        "a trailing slash",
        "another path",
        "a query",
        "localhost in capitals",
        "loopback v4",
        "loopback v6",
        "a port that is no number",
    ],
)
async def test_a_cloud_start_refuses_what_the_hosting_side_runs(override: dict[str, object], names: str) -> None:
    with pytest.raises(ValidationError, match=names):
        _cloud(**override)


async def test_a_cloud_start_takes_the_hosting_sides_address() -> None:
    assert _cloud().ENABLE_BANKING_REDIRECT_URL == REDIRECT


async def test_an_ollama_provider_restored_from_a_selfhosted_backup_stays_off_on_cloud(
    cloud_tenant: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A restored database can carry ASSISTANT_PROVIDER=ollama in app_settings; at start it lands on
    # the settings like any saved override, and the cloud tenant must not use it.
    monkeypatch.setattr(get_settings(), "ASSISTANT_PROVIDER", "ollama")
    monkeypatch.setattr(get_settings(), "ASSISTANT_MODEL", "llama3.1")
    monkeypatch.setattr(get_settings(), "ASSISTANT_OLLAMA_URL", "http://ollama.example.com:11434")
    assert llm_providers.active_config() is None


async def test_the_model_list_of_ollama_is_refused_on_a_cloud_tenant(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[object] = []

    async def _list_models(provider: str, api_key: str) -> list[str]:
        asked.append((provider, api_key))
        return ["llama3.1"]

    monkeypatch.setattr(llm_providers, "list_models", _list_models)
    monkeypatch.setattr(llm_providers.outbound_destination, "check_destination", lambda _url: None)
    response = await client.post(
        "/api/v1/assistant/models", json={"provider": "ollama", "api_key": "http://ollama.example.com:11434"}
    )
    assert response.status_code == 422, response.text[:200]
    assert "not offered on Balance Cloud" in response.json()["detail"]
    assert asked == []
