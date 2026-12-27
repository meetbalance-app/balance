from __future__ import annotations

import io
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core import version as version_module
from app.core.config import get_settings
from app.models.notification_channel import NotificationChannel
from app.models.push_subscription import PushSubscription
from app.services import llm_providers, model_proposals

pytestmark = pytest.mark.asyncio


# A real, parseable RSA key so the cert upload validation (item 1.5) succeeds.
VALID_PEM = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    .decode("utf-8")
)


@pytest.fixture(autouse=True)
def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    fake_env = tmp_path / ".env"
    fake_env.write_text("SECRET_KEY=existing\nENABLE_BANKING_APP_ID=test-app-id\n", encoding="utf-8")
    fake_certs = tmp_path / "certs"
    fake_certs.mkdir()
    monkeypatch.setattr(system_endpoint, "ENV_FILE", fake_env)
    monkeypatch.setattr(system_endpoint, "CERTS_DIR", fake_certs)
    monkeypatch.setattr(config_module, "BASE_DIR", tmp_path)
    yield


async def test_get_config_returns_status(client: AsyncClient) -> None:
    response = await client.get("/api/v1/system/config")
    assert response.status_code == 200
    data = response.json()
    # Masked (#1095): `****` and the last four of "test-app-id"; the whole value never leaves.
    assert data["enable_banking_app_id"] == "****p-id"
    assert "test-app-id" not in response.text
    assert data["enable_banking_app_id_set"] is True
    assert "sync_interval_hours" in data
    assert data["api_token_set"] is False


@pytest.mark.parametrize(
    ("provider", "anthropic_set", "openai_set"), [("openai", False, True), ("anthropic", True, False)]
)
async def test_the_legacy_key_counts_only_for_the_provider_it_was_set_up_with(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, provider: str, anthropic_set: bool, openai_set: bool
) -> None:
    """#1539: the old single key is the key of whichever provider the copilot was set up with. On an
    OpenAI install it is an OpenAI key, and Settings said an Anthropic key was there."""
    settings = get_settings()
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_ANTHROPIC", "")
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_OPENAI", "")
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY", "sk-legacy")
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", provider)
    data = (await client.get("/api/v1/system/config")).json()
    assert data["assistant_api_key_anthropic_set"] is anthropic_set
    assert data["assistant_api_key_openai_set"] is openai_set
    assert data["assistant_api_key_anthropic_set"] is bool(model_proposals.proposals_key(settings))


@pytest.mark.parametrize(("own", "legacy"), [("   ", ""), ("", " \t ")], ids=["own-key", "legacy-key"])
async def test_a_blank_openai_key_is_not_shown_as_saved(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, own: str, legacy: str
) -> None:
    """#2114, item 6: a key of spaces (a hand-edited .env) showed "key saved" while the copilot,
    which strips it, answered that no key was configured. The flag reads the copilot's own key."""
    settings = get_settings()
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY_OPENAI", own)
    monkeypatch.setattr(settings, "ASSISTANT_API_KEY", legacy)
    monkeypatch.setattr(settings, "ASSISTANT_PROVIDER", "openai")
    data = (await client.get("/api/v1/system/config")).json()
    assert data["assistant_api_key_openai_set"] is False
    assert llm_providers.provider_key(settings, "openai") == ""


async def test_update_config_db_managed_keys_go_to_db_not_env(client: AsyncClient) -> None:
    before_env = (
        system_endpoint.ENV_FILE.read_text(encoding="utf-8")
        if system_endpoint.ENV_FILE.exists()
        else ""
    )
    response = await client.put(
        "/api/v1/system/config",
        json={
            "sync_interval_hours": 11,
            "transaction_history_days": 365,
        },
    )
    assert response.status_code == 200
    # Reflected through GET via the DB overlay.
    got = (await client.get("/api/v1/system/config")).json()
    assert got["sync_interval_hours"] == 11
    assert got["transaction_history_days"] == 365
    # DB-managed keys never touch `.env`.
    after_env = (
        system_endpoint.ENV_FILE.read_text(encoding="utf-8")
        if system_endpoint.ENV_FILE.exists()
        else ""
    )
    assert before_env == after_env


async def test_update_config_rejects_bad_redirect(client: AsyncClient) -> None:
    response = await client.put(
        "/api/v1/system/config",
        json={"enable_banking_redirect_url": "not-a-url"},
    )
    assert response.status_code == 422


async def test_update_config_rejects_empty_app_id(client: AsyncClient) -> None:
    response = await client.put(
        "/api/v1/system/config",
        json={"enable_banking_app_id": "   "},
    )
    # Pydantic enforces min_length=8 before our trim runs.
    assert response.status_code == 422


async def test_update_config_refuses_a_value_that_is_not_utf8_and_leaves_env_whole(
    client: AsyncClient,
) -> None:
    """JSON may carry a lone surrogate (`\\udce9`) that no UTF-8 file can hold. The write truncated
    `.env` and then failed to encode it: an empty `.env` and a 500. Now a 422, the file untouched
    (#2102)."""
    before = system_endpoint.ENV_FILE.read_bytes()
    response = await client.put(
        "/api/v1/system/config",
        content=b'{"smtp_pass": "a\\udce9"}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert system_endpoint.ENV_FILE.read_bytes() == before


async def test_update_config_requires_changes(client: AsyncClient) -> None:
    response = await client.put("/api/v1/system/config", json={})
    assert response.status_code == 400


async def test_update_config_clears_settings_cache(client: AsyncClient) -> None:
    # Regression: a `.env` change must clear the lru_cache of get_settings, or
    # the config read-back and the per-request readers (salary cycle) keep
    # showing the old value until a backend restart.
    before = get_settings()
    assert get_settings() is before  # confirm that the cache is active

    response = await client.put(
        "/api/v1/system/config",
        json={"sync_interval_hours": 9},
    )
    assert response.status_code == 200

    after = get_settings()
    assert after is not before  # the write invalidated the cache


async def test_upload_cert_writes_pem(client: AsyncClient) -> None:
    target_path = system_endpoint.CERTS_DIR / "balance.pem"
    settings = get_settings()
    object.__setattr__(settings, "ENABLE_BANKING_CERT_PATH", target_path)

    files = {"file": ("balance.pem", io.BytesIO(VALID_PEM.encode("utf-8")), "application/x-pem-file")}
    response = await client.post("/api/v1/system/cert", files=files)
    assert response.status_code == 200, response.text
    assert target_path.exists()
    assert target_path.read_text(encoding="utf-8").startswith("-----BEGIN")
    assert (target_path.stat().st_mode & 0o777) == 0o600


async def test_upload_cert_rejects_non_pem(client: AsyncClient) -> None:
    files = {"file": ("rand.pem", io.BytesIO(b"not a pem"), "application/x-pem-file")}
    response = await client.post("/api/v1/system/cert", files=files)
    assert response.status_code == 422


async def test_upload_cert_rejects_unparseable_key(client: AsyncClient) -> None:
    # Item 1.5 — valid BEGIN/END markers but an unparseable body must answer 422.
    broken = (
        "-----BEGIN PRIVATE KEY-----\n"
        "this-is-not-valid-base64-key-material\n"
        "-----END PRIVATE KEY-----\n"
    )
    files = {"file": ("broken.pem", io.BytesIO(broken.encode("utf-8")), "application/x-pem-file")}
    response = await client.post("/api/v1/system/cert", files=files)
    assert response.status_code == 422


async def test_upload_cert_rejects_oversized(client: AsyncClient) -> None:
    files = {"file": ("big.pem", io.BytesIO(b"x" * (system_endpoint.MAX_CERT_BYTES + 1)), "application/x-pem-file")}
    response = await client.post("/api/v1/system/cert", files=files)
    assert response.status_code == 413


async def test_get_version(client: AsyncClient) -> None:
    response = await client.get("/api/v1/system/version")
    assert response.status_code == 200
    data = response.json()
    assert "app_version" in data
    assert "python_version" in data
    assert data["uptime_seconds"] >= 0


async def test_get_ocr_health(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        system_endpoint,
        "get_ocr_runtime_health",
        lambda: {
            "ready": False,
            "missing": ["tesseract"],
            "checks": {
                "tesseract": {
                    "available": False,
                    "path": None,
                    "version": None,
                    "error": "binary not found on PATH",
                },
                "pdftoppm": {
                    "available": True,
                    "path": "/usr/bin/pdftoppm",
                    "version": "pdftoppm version 24.11.0",
                    "error": None,
                },
            },
            "recommended_install_command": "make setup-system-deps",
        },
    )

    response = await client.get("/api/v1/system/ocr/health")
    assert response.status_code == 200
    data = response.json()
    assert data["ready"] is False
    assert data["missing"] == ["tesseract"]
    assert data["recommended_install_command"] == "make setup-system-deps"


async def test_restart_dispatches_background_task(client: AsyncClient) -> None:
    with patch.object(system_endpoint, "_do_restart") as mock_restart, patch.object(
        system_endpoint.shutil, "which", return_value="/bin/systemctl"
    ):
        response = await client.post("/api/v1/system/restart")
        assert response.status_code == 202
        # Background task is dispatched async; we don't await it here.
        assert response.json()["accepted"] is True
        _ = mock_restart  # silenced: assertion is on status code only


async def test_backup_returns_db_file(client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_db = tmp_path / "balance.db"
    conn = sqlite3.connect(str(fake_db))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO t (id) VALUES (1)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: fake_db)
    response = await client.post("/api/v1/system/backup")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "attachment" in response.headers.get("content-disposition", "")


async def test_online_backup_returns_db_file(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_db = tmp_path / "balance.db"
    conn = sqlite3.connect(str(fake_db))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.execute("INSERT INTO t (id) VALUES (1)")
    conn.commit()
    conn.close()

    monkeypatch.setattr(system_endpoint, "_db_path", lambda: fake_db)

    response = await client.post("/api/v1/system/backup/online")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "attachment" in response.headers.get("content-disposition", "")


def _make_balance_db(path: Path, version: str, *, account_rows: int = 1) -> None:
    """Write a minimal, valid Balance SQLite DB with the requested schema version."""
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE categories (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE transactions (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE alembic_version (version_num TEXT NOT NULL)")
        conn.execute("INSERT INTO alembic_version (version_num) VALUES (?)", (version,))
        for i in range(account_rows):
            conn.execute("INSERT INTO accounts (id) VALUES (?)", (i + 1,))
        conn.commit()
    finally:
        conn.close()


async def test_restore_round_trip_replaces_db(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014", account_rows=1)
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=7)

    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)

    files = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    response = await client.post("/api/v1/system/restore", files=files)
    assert response.status_code == 202
    data = response.json()
    assert data["accepted"] is True
    assert data["restored_version"] == "014"
    assert Path(data["pre_restore_backup"]).exists()

    # The live DB was replaced by the upload (7 accounts).
    conn = sqlite3.connect(str(live_db))
    try:
        count = conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    finally:
        conn.close()
    assert count == 7


async def test_restore_rejects_schema_mismatch(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "001")

    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    files = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    response = await client.post("/api/v1/system/restore", files=files)
    assert response.status_code == 422
    assert "schema" in response.json()["detail"].lower()


async def test_restore_rejects_non_sqlite_upload(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")

    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    files = {"file": ("backup.db", b"this is not a sqlite database", "application/octet-stream")}
    response = await client.post("/api/v1/system/restore", files=files)
    assert response.status_code == 422


async def test_restore_rejects_missing_tables(
    client: AsyncClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    live_db = tmp_path / "balance.db"
    _make_balance_db(live_db, "014")
    upload = tmp_path / "upload.db"
    conn = sqlite3.connect(str(upload))
    conn.execute("CREATE TABLE alembic_version (version_num TEXT)")
    conn.execute("INSERT INTO alembic_version VALUES ('014')")
    conn.commit()
    conn.close()

    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    files = {"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    response = await client.post("/api/v1/system/restore", files=files)
    assert response.status_code == 422
    assert "tables" in response.json()["detail"].lower()


async def test_system_router_accepts_session_cookie_when_api_token_set(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: with API_TOKEN set, the signed-in browser SPA (cookie) must still
    reach /system/* — not only machines with the bearer token."""
    import pyotp

    token = "x" * 40
    monkeypatch.setattr(get_settings(), "API_TOKEN", token)

    # Complete the setup → a cookie session on the client.
    resp = await client.post(
        "/api/v1/auth/setup", json={"username": "beheerder", "password": "supersecret-pass-123"}
    )
    assert resp.status_code == 200, resp.text
    secret = resp.json()["secret"]
    resp = await client.post(
        "/api/v1/auth/setup/confirm",
        json={
            "username": "beheerder",
            "password": "supersecret-pass-123",
            "code": pyotp.TOTP(secret).now(),
        },
    )
    assert resp.status_code == 200, resp.text

    # Cookie session → access.
    resp = await client.get("/api/v1/system/config")
    assert resp.status_code == 200

    # Without auth → 401.
    cookies = dict(client.cookies)
    client.cookies.clear()
    resp = await client.get("/api/v1/system/config")
    assert resp.status_code == 401

    # Machine token → access.
    resp = await client.get(
        "/api/v1/system/config", headers={"Authorization": f"Bearer {token}"}
    )
    assert resp.status_code == 200

    for name, value in cookies.items():
        client.cookies.set(name, value)




async def test_integrations_catalog_lists_external_services(client: AsyncClient) -> None:
    """The integrations catalog surfaces every external service with a per-install status."""
    resp = await client.get("/api/v1/system/integrations")
    assert resp.status_code == 200
    items = resp.json()["items"]
    keys = {i["key"] for i in items}
    # The catalog lists the services Balance calls on its OWN behalf (infrastructure) — and since
    # #919 the calls it or the browser makes unasked, and the servers the owner names.
    assert {"enable_banking", "ecb", "coingecko", "carto", "github", "enable_banking_logos", "smtp"} <= keys
    assert "ntfy" not in keys
    # SimpleFIN Bridge (#1795): listed, and off until the owner connects it.
    simplefin = next(i for i in items if i["key"] == "simplefin")
    assert simplefin["status"] == "off" and simplefin["sends_your_data"] is True
    # The map's tiles are asked for around a transaction's place, at street level: that is where
    # the owner paid, so the row gets the block that says what leaves (#1981).
    assert next(i for i in items if i["key"] == "carto")["sends_your_data"] is True
    assert {"api.github.com", "github.com", "enablebanking.com"} <= {h for i in items for h in i["hosts"]}
    # The city lookup does not leave the box any more (#1312), so no row may name its host.
    assert not any("nominatim" in host for i in items for host in i["hosts"])
    # Yahoo Finance is gone with automatic price syncing: the app no longer sends a ticker
    # anywhere, so a catalogue row claiming it would describe a call that cannot happen.
    assert "yahoo_finance" not in keys
    # Where the address is the owner's or the browser's to choose, one row stands for the kind and
    # not one per provider (the owner's decision on #919); jsDelivr is the API reference's fallback.
    assert {"assistant_ai", "notification_channels", "web_push", "offsite_backup", "jsdelivr"} <= keys
    assert keys.isdisjoint({"anthropic", "openai", "ollama", "apprise", "slack"})
    assert all(i["status"] in {"in_use", "failing", "available", "off"} for i in items)
    # The one row that sends ledger text to a model (#1310) is listed, and is off until opted in.
    proposals = next(i for i in items if i["key"] == "anthropic_proposals")
    assert proposals["status"] == "off" and proposals["sends_your_data"] is True
    # Keyless public services report "available"; optional + unconfigured ones report "off".
    ecb = next(i for i in items if i["key"] == "ecb")
    assert ecb["status"] == "available" and ecb["auth"] == "none"
    eb = next(i for i in items if i["key"] == "enable_banking")
    assert eb["optional"] is False
    # The logos follow a linked bank, and this database has none.
    logos = next(i for i in items if i["key"] == "enable_banking_logos")
    assert logos["status"] == "off" and logos["sends_your_data"] is True


async def test_integrations_catalog_states_the_sync_interval_it_runs_at(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Enable Banking trigger text is derived from the setting, not written beside it."""
    monkeypatch.setenv("SYNC_INTERVAL_HOURS", "9")
    get_settings.cache_clear()
    try:
        resp = await client.get("/api/v1/system/integrations")
    finally:
        get_settings.cache_clear()
    eb = next(i for i in resp.json()["items"] if i["key"] == "enable_banking")
    assert "every 9 h" in eb["trigger"]


async def test_integrations_catalog_marks_the_servers_the_owner_names(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Mail is Active when the owner has named a server, and Off when not (#919)."""
    monkeypatch.setattr(get_settings(), "SMTP_HOST", "")

    async def status() -> dict[str, str]:
        resp = await client.get("/api/v1/system/integrations")
        assert resp.status_code == 200
        return {i["key"]: i["status"] for i in resp.json()["items"]}

    before = await status()
    assert before["smtp"] == "off"

    monkeypatch.setattr(get_settings(), "SMTP_HOST", "mail.example.org")
    after = await status()
    assert after["smtp"] == "in_use"


async def test_the_update_check_is_off_where_the_operator_actions_are(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The GitHub row reads Active by default and Off with operator actions off (#919, #1120).

    The origin is pinned: the row follows it (#2237), and a clone of a local path or a tree
    with no .git would otherwise read Off here."""
    monkeypatch.setattr(version_module, "origin_slug", lambda: "meetbalance-app/balance")

    async def github() -> str:
        items = (await client.get("/api/v1/system/integrations")).json()["items"]
        return next(i["status"] for i in items if i["key"] == "github")

    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", True)
    assert await github() == "in_use"
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    assert await github() == "off"


async def test_the_rows_that_stand_for_a_kind_read_what_is_set_up(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The assistant's provider, web push and the channels are Active when one is set up and Off
    when not; a switched-off channel sends nothing and does not count (#919)."""
    monkeypatch.setattr(get_settings(), "ASSISTANT_PROVIDER", "")

    async def status() -> dict[str, str]:
        resp = await client.get("/api/v1/system/integrations")
        assert resp.status_code == 200
        return {i["key"]: i["status"] for i in resp.json()["items"]}

    before = await status()
    assert before["assistant_ai"] == before["web_push"] == before["notification_channels"] == "off"

    monkeypatch.setattr(get_settings(), "ASSISTANT_PROVIDER", "openai")
    monkeypatch.setattr(get_settings(), "ASSISTANT_API_KEY_OPENAI", "sk-test")
    db_session.add(
        PushSubscription(endpoint="https://fcm.googleapis.com/fcm/send/x", keys={"p256dh": "p", "auth": "a"})
    )
    db_session.add(
        NotificationChannel(name="Old", channel_type="slack", target_encrypted="x", is_active=False)
    )
    await db_session.commit()
    after = await status()
    assert after["assistant_ai"] == "in_use" and after["web_push"] == "in_use"
    assert after["notification_channels"] == "off", "a switched-off channel counted"

    db_session.add(NotificationChannel(name="Team", channel_type="slack", target_encrypted="x"))
    await db_session.commit()
    assert (await status())["notification_channels"] == "in_use"


async def test_the_off_site_copy_and_the_api_reference_script_read_the_box(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The off-site row is Active once a copy went through; jsDelivr is reached only where the
    installer's own copy of the API reference's script is missing (#919)."""
    from app.main import _SCALAR_BUNDLE
    from app.services import backup_health, integrations_catalog

    assert integrations_catalog._SCALAR_BUNDLE == _SCALAR_BUNDLE, "the catalogue looks where main serves from"

    async def status() -> dict[str, str]:
        items = (await client.get("/api/v1/system/integrations")).json()["items"]
        return {i["key"]: i["status"] for i in items}

    for outcome, expected in ((None, "off"), ("not_configured", "off"), ("refused", "off"), ("ok", "in_use")):
        monkeypatch.setattr(backup_health, "latest_offsite_run", lambda outcome=outcome: (None, outcome))
        assert (await status())["offsite_backup"] == expected, outcome

    script = tmp_path / "scalar.standalone.js"
    monkeypatch.setattr(integrations_catalog, "_SCALAR_BUNDLE", script)
    assert (await status())["jsdelivr"] == "available"
    script.write_text("// the installer's copy")
    assert (await status())["jsdelivr"] == "off"


# ── Whole-DB exfil routes require the extra API-token layer ─────────────────────


@pytest.mark.parametrize(
    ("method", "path"), [("POST", "/api/v1/system/backup"), ("GET", "/api/v1/system/export/data")]
)
async def test_exfil_routes_require_api_token_when_configured(
    client: AsyncClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    method: str,
    path: str,
) -> None:
    """With an API_TOKEN configured, the whole-DB download/export endpoints must be
    gated by require_api_token — neither reachable without a token nor a session."""
    monkeypatch.setenv("API_TOKEN", "machine-token-xyz")
    get_settings.cache_clear()
    fake_db = tmp_path / "balance.db"
    # A database the backup can copy: a header alone answered 500, which `!= 401` passed (#2013).
    conn = sqlite3.connect(fake_db)
    conn.execute("CREATE TABLE t (x INTEGER)")
    conn.close()
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: fake_db)
    try:
        # No session cookie, no bearer token → blocked by the extra layer.
        blocked = await client.request(method, path)
        assert blocked.status_code == 401

        # The machine bearer token passes the api-token gate, and the route answers.
        allowed = await client.request(
            method, path, headers={"Authorization": "Bearer machine-token-xyz"}
        )
        assert allowed.status_code == 200, allowed.text
    finally:
        get_settings.cache_clear()


async def test_destructive_and_diagnostic_routes_require_api_token(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The destructive /restore and the /logpack diagnostics bundle must be behind the
    same api-token layer as the read-only exfil routes (no token → 401, before the
    endpoint body runs)."""
    monkeypatch.setenv("API_TOKEN", "machine-token-xyz")
    get_settings.cache_clear()
    try:
        # POST /restore with a valid file body so only the auth dependency can reject.
        restore = await client.post(
            "/api/v1/system/restore",
            files={"file": ("x.db", b"SQLite format 3\x00", "application/octet-stream")},
        )
        assert restore.status_code == 401
        # GET /logpack rejects before shelling out to journald.
        logpack = await client.get("/api/v1/system/logpack")
        assert logpack.status_code == 401
    finally:
        get_settings.cache_clear()
