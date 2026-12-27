"""In cloud mode the host-reaching /system routes answer 403 with a sentence (#2208).

The refusals are the owner-approved #2208 change to the guarded system endpoints. Backup and
restore stay the tenant's, and the config says where it runs, so the screen can hide the rest.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import activity as activity_endpoint
from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from tests.test_system_endpoints import _make_balance_db
from tests.test_system_operator_actions import OPERATOR_ONLY
from tests.waitlist_harness import landing_on_fixture  # noqa: F401 — a fixture, asked for by name

pytestmark = pytest.mark.asyncio


@pytest.fixture
def cloud_tenant(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)


@pytest.fixture
def selfhost_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "selfhost")


@pytest.mark.parametrize(("method", "path"), OPERATOR_ONLY, ids=[p for _, p in OPERATOR_ONLY])
async def test_an_operator_route_says_who_runs_it(
    client: AsyncClient, cloud_tenant: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    response = await client.request(method, path)
    assert response.status_code == 403, f"{method} {path}: {response.status_code} {response.text[:120]}"
    assert "Balance Cloud runs this instance" in response.json()["detail"]


@pytest.mark.parametrize(
    "field",
    [{"trusted_proxy_ips": "10.0.9.0/24"}],  # balance:allow-host — synthetic
)
async def test_the_infrastructure_settings_are_not_saved(
    client: AsyncClient, cloud_tenant: None, field: dict[str, object]
) -> None:
    response = await client.put("/api/v1/system/config", json=field)
    assert response.status_code == 403
    assert "Balance Cloud runs this instance" in response.json()["detail"]


async def test_the_config_says_cloud_and_the_proxy_list_is_not_editable(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "10.0.9.0/24")  # balance:allow-host — synthetic
    body = (await client.get("/api/v1/system/config")).json()
    assert body["deployment"] == "cloud"
    assert body["trusted_proxy_ips_editable"] is False
    assert body["trusted_proxy_ips"] == ""

    # Nor from the header the frontend proxy adds to every request it forwards.
    header = {system_endpoint.PROXY_TRUST_HEADER: "10.0.9.0/24"}  # balance:allow-host — synthetic
    proxied = (await client.get("/api/v1/system/config", headers=header)).json()
    assert proxied["trusted_proxy_ips"] == ""
    assert proxied["trusted_proxy_ips_proxy"] is None
    assert proxied["trusted_proxy_ips_in_sync"] is None
    assert "10.0.9" not in str(proxied)

    conn_body = (await client.get("/api/v1/system/connection")).json()
    assert conn_body["proxies"] == []
    # The list is hidden, not the fact: the tenant is still reached, and served HTTPS, by the proxy.
    assert conn_body["reach"] == "proxy"
    assert conn_body["https"] in ("proxy", "local")


async def test_the_tenant_keeps_both_backups(
    client: AsyncClient, cloud_tenant: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    assert (await client.post("/api/v1/system/backup")).status_code == 200
    assert (await client.post("/api/v1/system/backup/online")).status_code == 200


async def test_a_selfhosted_box_says_selfhost(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/system/config")).json()["deployment"] == "selfhost"


# ── The mail server is the hosting side's (#2328) ──────────────────────────────────────────

SMTP_FIELDS = [
    {"smtp_host": "mail.example.com"},
    {"smtp_port": 2525},
    {"smtp_user": "someone@example.com"},
    {"smtp_pass": "not-the-hosting-sides"},
    {"smtp_from": "someone@example.com"},
]


@pytest.mark.parametrize("field", SMTP_FIELDS, ids=[next(iter(f)) for f in SMTP_FIELDS])
async def test_the_mail_server_is_not_saved_on_a_cloud_tenant(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch, field: dict[str, object]
) -> None:
    writes: list[object] = []

    async def _db_write(_db: object, values: dict[str, str]) -> None:
        writes.append(values)

    monkeypatch.setattr(system_endpoint, "_upsert_env", writes.append)
    monkeypatch.setattr(system_endpoint, "set_setting_overrides", _db_write)
    # Beside a field the customer may save, so the refusal takes the whole request.
    response = await client.put("/api/v1/system/config", json={**field, "sync_interval_hours": 6})
    assert response.status_code == 403
    assert "Balance Cloud runs this instance" in response.json()["detail"]
    assert writes == []


async def test_a_selfhosted_box_still_saves_its_mail_server(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_writes: list[dict[str, object]] = []
    monkeypatch.setattr(system_endpoint, "_upsert_env", env_writes.append)
    response = await client.put("/api/v1/system/config", json={"smtp_pass": "own-password"})
    assert response.status_code == 200
    assert env_writes == [{"SMTP_PASS": "own-password"}]


async def test_the_config_shows_no_mail_server_on_a_cloud_tenant(
    client: AsyncClient, cloud_tenant: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "SMTP_HOST", "relay.hosting.example")
    monkeypatch.setattr(get_settings(), "SMTP_USER", "relay-user")
    monkeypatch.setattr(get_settings(), "SMTP_FROM", "noreply@hosting.example")
    monkeypatch.setattr(get_settings(), "SMTP_PORT", 2525)
    body = (await client.get("/api/v1/system/config")).json()
    assert (body["smtp_host"], body["smtp_port"], body["smtp_user"], body["smtp_from"]) == ("", 587, "", "")
    assert "relay" not in str(body)


async def test_the_waitlist_is_absent_on_a_cloud_tenant(
    client: AsyncClient, landing_on: None, cloud_tenant: None
) -> None:
    # The landing is on, so the 404 is the cloud's, not the landing gate's.
    response = await client.get("/api/v1/system/waitlist")
    assert response.status_code == 404
    assert response.json()["detail"] == "Not found."


# A self-hosted install keeps everything the cloud tenant loses.


async def test_the_waitlist_answers_on_a_selfhost_install(
    client: AsyncClient, landing_on: None, selfhost_install: None
) -> None:
    response = await client.get("/api/v1/system/waitlist")
    assert response.status_code == 200, response.text[:200]


async def test_the_journal_kind_answers_on_a_selfhost_install(
    client: AsyncClient, selfhost_install: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_journal(unit: str, **kw: object) -> list[dict[str, str]]:
        return []

    monkeypatch.setattr(activity_endpoint, "_read_journal_entries", no_journal)
    response = await client.get("/api/v1/activity", params={"kind": "journal"})
    assert response.status_code == 200, response.text[:200]


async def test_the_proxy_list_shows_on_a_selfhost_install(
    client: AsyncClient, selfhost_install: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "10.0.9.0/24")  # balance:allow-host — synthetic
    body = (await client.get("/api/v1/system/config")).json()
    assert body["deployment"] == "selfhost"
    assert body["trusted_proxy_ips"] == "10.0.9.0/24"  # balance:allow-host — synthetic

    conn_body = (await client.get("/api/v1/system/connection")).json()
    assert conn_body["proxies"] == ["10.0.9.0/24"]  # balance:allow-host — synthetic


async def test_the_journal_kind_is_refused_on_a_cloud_tenant(
    client: AsyncClient, cloud_tenant: None
) -> None:
    response = await client.get("/api/v1/activity?kind=journal")
    assert response.status_code == 403
    assert "Balance Cloud runs this instance" in response.json()["detail"]


async def test_the_demo_mode_refusal_says_demo_mode(
    client: AsyncClient, cloud_tenant: None
) -> None:
    response = await client.put("/api/v1/system/config", json={"demo_mode": True})
    assert response.status_code == 403
    assert response.json()["detail"] == "Demo mode is not available on a cloud tenant."
