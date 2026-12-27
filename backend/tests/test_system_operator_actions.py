"""The operator's own actions do not exist on an instance with OPERATOR_ACTIONS=false (#1120).

The restart, the in-app update, the vacuum and the journal readers reach the host: `systemctl`,
`systemd-run`, `journalctl`, the shared tree. In a Balance Cloud container none of those exist,
and until #1120 the routes failed silently — the restart handler answers 202 and swallows every
error after it. With the flag off they answer 404, like the demo block and for the same reason:
the route is not there, so do not confirm it. What a customer still needs — the config, the
certificate upload, a restore and both backup downloads — stays open whatever the flag says.
"""

from __future__ import annotations

import io
import sqlite3
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from tests.test_system_endpoints import VALID_PEM, _make_balance_db

pytestmark = pytest.mark.asyncio

OPERATOR_ONLY = [
    ("POST", "/api/v1/system/restart"),
    ("POST", "/api/v1/system/update/apply"),
    ("POST", "/api/v1/system/vacuum"),
    ("GET", "/api/v1/system/logs"),
    ("GET", "/api/v1/system/logpack"),
    ("GET", "/api/v1/system/update/check"),
    ("GET", "/api/v1/system/update/status"),
]


@pytest.fixture
def provisioned(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)


@pytest.mark.parametrize(("method", "path"), OPERATOR_ONLY, ids=[p for _, p in OPERATOR_ONLY])
async def test_an_operator_action_is_not_there_when_the_instance_is_provisioned(
    client: AsyncClient, provisioned: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    # A database file the vacuum could reach: without one that route is a 404 of its own making
    # (no file), which would read as the gate. The restart and the update are stubbed by conftest.
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    response = await client.request(method, path)
    assert response.status_code == 404, f"{method} {path}: {response.status_code} {response.text[:120]}"


async def test_the_customer_keeps_config_cert_restore_and_both_backups(
    client: AsyncClient, provisioned: None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert (await client.get("/api/v1/system/config")).status_code == 200

    cert_target = system_endpoint.CERTS_DIR / "balance.pem"
    monkeypatch.setattr(get_settings(), "ENABLE_BANKING_CERT_PATH", cert_target)
    cert = {"file": ("balance.pem", io.BytesIO(VALID_PEM.encode("utf-8")), "application/x-pem-file")}
    assert (await client.post("/api/v1/system/cert", files=cert)).status_code == 200

    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    assert (await client.post("/api/v1/system/backup")).status_code == 200
    assert (await client.post("/api/v1/system/backup/online")).status_code == 200

    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=3)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    restore = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    assert (await client.post("/api/v1/system/restore", files=restore)).status_code == 202
    conn = sqlite3.connect(str(live_db))
    try:
        assert conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 3
    finally:
        conn.close()


async def test_the_default_keeps_every_route_where_it_is(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A self-hosted box is the default and nothing on it moves: the two cheapest gated routes
    answer as they did (the restart, the logpack and the update status have their own tests)."""
    assert get_settings().OPERATOR_ACTIONS is True
    monkeypatch.setattr(system_endpoint, "_UPDATE_STATUS_FILE", tmp_path / "update_status.json")
    assert (await client.get("/api/v1/system/update/status")).status_code == 200
    assert (await client.get("/api/v1/system/logs")).status_code != 404
