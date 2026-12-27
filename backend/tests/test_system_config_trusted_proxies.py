"""TRUSTED_PROXY_IPS from the dashboard — `/system/config` reads it, saves it normalised, and says
what the proxy in front of the request trusts (#1116 follow-up).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core.config import env_file_path, get_settings

HEADER = "x-balance-trusted-proxies"


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\nENABLE_BANKING_APP_ID=test-app-id\n", encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / ".env-backups")
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)


def _env_line(name: str) -> str | None:
    for line in system_endpoint.ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith(name + "="):
            return line[len(name) + 1 :]
    return None


# ── the resolver every reader and writer of .env shares ───────────────────────────────────────


def test_env_file_path_is_backend_env_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BALANCE_ENV_FILE", raising=False)
    assert env_file_path() == config_module.BASE_DIR / ".env"


def test_env_file_path_follows_balance_env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("BALANCE_ENV_FILE", str(tmp_path / "other.env"))
    assert env_file_path() == tmp_path / "other.env"


def test_an_empty_balance_env_file_means_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BALANCE_ENV_FILE", "")
    assert env_file_path() == config_module.BASE_DIR / ".env"


def test_the_backup_ring_is_defined_beside_the_env_file() -> None:
    # The two constants are computed together at import, before any fixture moves ENV_FILE, so
    # the definition is what is asserted: the ring hangs off the resolved file, not off BASE_DIR.
    import inspect

    source = inspect.getsource(system_endpoint)
    assert "ENV_FILE = env_file_path()" in source
    # Outside `data/` since #1115: a copy of the data must not be a copy of the keys.
    assert 'ENV_BACKUP_DIR = ENV_FILE.parent / ".env-backups"' in source


# ── reading ───────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_get_config_carries_the_list_and_whether_it_is_editable(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "127.0.0.1,::1,198.51.100.7")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    got = (await client.get("/api/v1/system/config")).json()
    assert got["trusted_proxy_ips"] == "127.0.0.1,::1,198.51.100.7"
    assert got["trusted_proxy_ips_editable"] is False


@pytest.mark.asyncio
async def test_get_config_reports_what_the_proxy_in_front_trusts(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "TRUSTED_PROXY_IPS", "127.0.0.1,::1,198.51.100.7")

    same = (await client.get("/api/v1/system/config", headers={HEADER: "::1, 127.0.0.1,198.51.100.7"})).json()
    assert same["trusted_proxy_ips_proxy"] == "::1, 127.0.0.1,198.51.100.7"
    assert same["trusted_proxy_ips_in_sync"] is True  # order and spacing do not count

    stale = (await client.get("/api/v1/system/config", headers={HEADER: "127.0.0.1,::1"})).json()
    assert stale["trusted_proxy_ips_in_sync"] is False

    direct = (await client.get("/api/v1/system/config")).json()
    assert direct["trusted_proxy_ips_proxy"] is None
    assert direct["trusted_proxy_ips_in_sync"] is None


# ── saving ────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_save_lands_in_env_normalised(client: AsyncClient) -> None:
    res = await client.put("/api/v1/system/config", json={"trusted_proxy_ips": "198.51.100.7"})
    assert res.status_code == 200, res.text
    assert _env_line("TRUSTED_PROXY_IPS") == "127.0.0.1,::1,198.51.100.7"


@pytest.mark.asyncio
async def test_a_save_that_omits_loopback_comes_back_with_it(client: AsyncClient) -> None:
    res = await client.put("/api/v1/system/config", json={"trusted_proxy_ips": "::1, 198.51.100.0/24"})
    assert res.status_code == 200, res.text
    assert _env_line("TRUSTED_PROXY_IPS") == "127.0.0.1,::1,198.51.100.0/24"


@pytest.mark.asyncio
async def test_every_address_is_refused(client: AsyncClient) -> None:
    res = await client.put("/api/v1/system/config", json={"trusted_proxy_ips": "0.0.0.0/0"})
    assert res.status_code == 422, res.text
    assert "every address" in res.json()["detail"]
    assert _env_line("TRUSTED_PROXY_IPS") is None


@pytest.mark.asyncio
async def test_a_range_containing_the_saver_is_refused(client: AsyncClient) -> None:
    # The test peer is 127.0.0.1, a trusted proxy, so X-Forwarded-For names the saver.
    res = await client.put(
        "/api/v1/system/config",
        json={"trusted_proxy_ips": "203.0.113.0/24"},
        headers={"X-Forwarded-For": "203.0.113.9"},
    )
    assert res.status_code == 422, res.text
    assert "your own address" in res.json()["detail"]
    assert _env_line("TRUSTED_PROXY_IPS") is None


@pytest.mark.asyncio
async def test_a_provisioned_instance_refuses_the_write_but_still_reads(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    res = await client.put("/api/v1/system/config", json={"trusted_proxy_ips": "198.51.100.7"})
    assert res.status_code == 403, res.text
    assert "operator" in res.json()["detail"]
    assert (await client.get("/api/v1/system/config")).status_code == 200
