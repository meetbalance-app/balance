"""BALANCE_DEPLOYMENT=cloud (#2208): the one setting a tenant is configured by, and its two routes.

The setting refuses the start where a tenant would serve wrong (not production, no status token, a
proxy list without loopback or without the proxy's network, an operator or demo switch left on) and
turns the operator's actions off by itself. `/api/cloud/background` answers the status token alone,
and that token opens nothing else; `/cloud/erase-request` exists only in cloud mode, behind the
step-up a backup asks, and leaves a file the hosting side reads. A woken tenant's overdue sync runs
a minute after the start, without the spread a fleet restart gets.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.services import background_work, erase_request

OPERATOR_TOKEN = "o" * 40
STATUS_TOKEN = "s" * 40
PROXY_NET = "127.0.0.1,::1,10.0.1.0/24"  # balance:allow-host — a synthetic proxy network
STATUS_PATH = "/api/cloud/background"


def _cloud(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "BALANCE_DEPLOYMENT": "cloud",
        "ENVIRONMENT": "production",
        "CORS_ORIGINS": [],
        "API_TOKEN": OPERATOR_TOKEN,
        "CLOUD_STATUS_TOKEN": STATUS_TOKEN,
        "TRUSTED_PROXY_IPS": PROXY_NET,
        "ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com/api/v1/sync/callback",
    }
    values.update(overrides)
    return Settings(**values)


# ── The mail server comes from the environment alone (#2328) ─────────────────────────────

SMTP_ENV = (
    "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASS", "SMTP_FROM", "SMTP_PASS_FILE", "SMTP_HOST_HOSTING_SIDE"
)


@pytest.fixture
def clean_mail_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in SMTP_ENV:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_cloud_takes_the_mail_server_from_the_environment(clean_mail_env: pytest.MonkeyPatch) -> None:
    for name, value in {
        "SMTP_HOST": "relay.example.com",
        "SMTP_PORT": "2525",
        "SMTP_USER": "relay-user",
        "SMTP_PASS": "relay-pass",
        "SMTP_FROM": "noreply@example.com",
    }.items():
        clean_mail_env.setenv(name, value)
    # Keyword arguments are how get_settings() lays the database's saved settings over the rest.
    settings = _cloud(
        SMTP_HOST="own.example.org", SMTP_PORT=25, SMTP_USER="own", SMTP_PASS="own", SMTP_FROM="own@example.org"
    )
    assert (settings.SMTP_HOST, settings.SMTP_PORT, settings.SMTP_USER, settings.SMTP_PASS, settings.SMTP_FROM) == (
        "relay.example.com", 2525, "relay-user", "relay-pass", "noreply@example.com"
    )


def test_cloud_ignores_a_saved_mail_server_the_environment_leaves_unset(clean_mail_env: pytest.MonkeyPatch) -> None:
    settings = _cloud(SMTP_HOST="own.example.org", SMTP_PORT=25, SMTP_USER="own", SMTP_PASS="own", SMTP_FROM="o@x.org")
    assert (settings.SMTP_HOST, settings.SMTP_PORT, settings.SMTP_USER, settings.SMTP_PASS, settings.SMTP_FROM) == (
        "", 587, "", "", ""
    )


def test_cloud_ignores_the_mail_server_in_the_env_file(clean_mail_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("SMTP_HOST=own.example.org\nSMTP_PASS=own\nSMTP_PASS_FILE=/etc/hostname\n")
    clean_mail_env.setenv("SMTP_HOST", "relay.example.com")
    settings = Settings(
        _env_file=env_file,  # type: ignore[call-arg]  # pydantic-settings' own init argument
        BALANCE_DEPLOYMENT="cloud", ENVIRONMENT="production", CORS_ORIGINS=[], API_TOKEN=OPERATOR_TOKEN,
        CLOUD_STATUS_TOKEN=STATUS_TOKEN, TRUSTED_PROXY_IPS=PROXY_NET,
        ENABLE_BANKING_REDIRECT_URL="https://tenant.example.com/api/v1/sync/callback",
    )
    assert (settings.SMTP_HOST, settings.SMTP_PASS) == ("relay.example.com", "")


def test_cloud_reads_the_mail_password_from_a_file(clean_mail_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    secret = tmp_path / "smtp_pass"
    secret.write_text("from-the-file\n")
    clean_mail_env.setenv("SMTP_PASS_FILE", str(secret))
    assert _cloud(SMTP_PASS="own").SMTP_PASS == "from-the-file"


def test_cloud_with_both_mail_passwords_refuses_the_start(clean_mail_env: pytest.MonkeyPatch, tmp_path: Path) -> None:
    secret = tmp_path / "smtp_pass"
    secret.write_text("from-the-file")
    clean_mail_env.setenv("SMTP_PASS_FILE", str(secret))
    clean_mail_env.setenv("SMTP_PASS", "in-the-environment")
    with pytest.raises(ValueError, match="SMTP_PASS or SMTP_PASS_FILE") as caught:
        _cloud()
    assert "from-the-file" not in str(caught.value) and "in-the-environment" not in str(caught.value)


def test_cloud_with_an_unreadable_mail_password_file_refuses_the_start(
    clean_mail_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    clean_mail_env.setenv("SMTP_PASS_FILE", str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="SMTP_PASS_FILE names a file that cannot be read"):
        _cloud()


def test_cloud_with_a_port_that_is_no_number_refuses_the_start(clean_mail_env: pytest.MonkeyPatch) -> None:
    clean_mail_env.setenv("SMTP_PORT", "smtp")
    with pytest.raises(ValueError, match="SMTP_PORT"):
        _cloud()


def test_cloud_takes_the_hosting_side_mail_server_setting_from_the_environment(
    clean_mail_env: pytest.MonkeyPatch,
) -> None:
    clean_mail_env.setenv("SMTP_HOST_HOSTING_SIDE", "true")
    assert _cloud().SMTP_HOST_HOSTING_SIDE is True


def test_cloud_ignores_a_hosting_side_mail_server_setting_the_environment_leaves_unset(
    clean_mail_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Neither a saved setting nor a `.env` line makes the customer's mail server the hosting side's."""
    assert _cloud(SMTP_HOST_HOSTING_SIDE=True).SMTP_HOST_HOSTING_SIDE is False
    env_file = tmp_path / ".env"
    env_file.write_text("SMTP_HOST_HOSTING_SIDE=true\n")
    settings = Settings(
        _env_file=env_file,  # type: ignore[call-arg]  # pydantic-settings' own init argument
        BALANCE_DEPLOYMENT="cloud", ENVIRONMENT="production", CORS_ORIGINS=[], API_TOKEN=OPERATOR_TOKEN,
        CLOUD_STATUS_TOKEN=STATUS_TOKEN, TRUSTED_PROXY_IPS=PROXY_NET,
        ENABLE_BANKING_REDIRECT_URL="https://tenant.example.com/api/v1/sync/callback",
    )
    assert settings.SMTP_HOST_HOSTING_SIDE is False


def test_cloud_with_a_hosting_side_mail_server_setting_that_is_no_boolean_refuses_the_start(
    clean_mail_env: pytest.MonkeyPatch,
) -> None:
    clean_mail_env.setenv("SMTP_HOST_HOSTING_SIDE", "yes")
    with pytest.raises(ValueError, match="SMTP_HOST_HOSTING_SIDE must be true or false"):
        _cloud()


def test_selfhost_keeps_its_saved_mail_server_and_ignores_the_password_file(
    clean_mail_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    secret = tmp_path / "smtp_pass"
    secret.write_text("from-the-file")
    clean_mail_env.setenv("SMTP_PASS_FILE", str(secret))
    clean_mail_env.setenv("SMTP_HOST", "relay.example.com")
    settings = Settings(SMTP_HOST="own.example.org", SMTP_PASS="own")
    assert (settings.SMTP_HOST, settings.SMTP_PASS) == ("own.example.org", "own")


# ── The setting ─────────────────────────────────────────────────────────────────────────────


def test_selfhost_is_the_default_and_keeps_the_operator() -> None:
    settings = Settings()
    assert settings.BALANCE_DEPLOYMENT == "selfhost"
    assert settings.OPERATOR_ACTIONS is True


def test_cloud_turns_the_operator_actions_off_by_itself() -> None:
    settings = _cloud(BALANCE_DEPLOYMENT=" Cloud ")
    assert settings.BALANCE_DEPLOYMENT == "cloud"
    assert settings.OPERATOR_ACTIONS is False


def test_selfhost_keeps_its_daily_backup_ring() -> None:
    assert Settings().AUTO_BACKUP_ENABLED is True


def test_cloud_turns_the_daily_backup_ring_off_by_itself() -> None:
    """The hosting side's nightly copy off the machine replaces the ring in the volume."""
    assert _cloud().AUTO_BACKUP_ENABLED is False
    assert _cloud(AUTO_BACKUP_ENABLED=False).AUTO_BACKUP_ENABLED is False


def test_cloud_with_the_daily_backup_ring_on_refuses_the_start() -> None:
    with pytest.raises(ValueError, match="AUTO_BACKUP_ENABLED=true contradicts"):
        _cloud(AUTO_BACKUP_ENABLED=True)


def test_cloud_refuses_the_daily_backup_ring_set_on_in_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUTO_BACKUP_ENABLED", "true")
    with pytest.raises(ValueError, match="AUTO_BACKUP_ENABLED=true contradicts"):
        _cloud()


@pytest.mark.asyncio
async def test_a_cloud_tenant_keeps_no_daily_copy_in_its_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the nightly copy nor the drill writes a file beside a cloud tenant's database;
    the copies before a restore or a reset are not these."""
    from app.main import _scheduled_auto_backup, _scheduled_restore_drill
    from app.services import backup_health

    database = tmp_path / "balance.db"
    conn = sqlite3.connect(str(database))
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()
    settings = _cloud(DATABASE_URL=f"sqlite+aiosqlite:///{database}")
    monkeypatch.setattr("app.core.config.get_settings", lambda: settings)
    monkeypatch.setattr(backup_health, "get_settings", lambda: settings)

    await _scheduled_auto_backup()
    await _scheduled_restore_drill()

    assert sorted(path.name for path in tmp_path.iterdir()) == ["balance.db"]


def test_an_unknown_deployment_refuses_the_start() -> None:
    with pytest.raises(ValueError, match="BALANCE_DEPLOYMENT must be"):
        Settings(BALANCE_DEPLOYMENT="saas")


def test_cloud_with_operator_actions_on_refuses_the_start() -> None:
    with pytest.raises(ValueError, match="OPERATOR_ACTIONS=true contradicts"):
        _cloud(OPERATOR_ACTIONS=True)


def test_cloud_outside_production_refuses_the_start() -> None:
    with pytest.raises(ValueError, match="needs ENVIRONMENT=production"):
        _cloud(ENVIRONMENT="development")


def test_cloud_with_the_demo_on_refuses_the_start() -> None:
    with pytest.raises(ValueError, match="no DEMO_INSTANCE"):
        _cloud(DEMO_INSTANCE=True)


@pytest.mark.parametrize("token", ["", "short-token"])
def test_cloud_without_a_status_token_refuses_the_start(token: str) -> None:
    with pytest.raises(ValueError, match="needs CLOUD_STATUS_TOKEN"):
        _cloud(CLOUD_STATUS_TOKEN=token)


@pytest.mark.parametrize(
    "proxies",
    ["10.0.1.0/24", "127.0.0.1,10.0.1.0/24", ""],  # balance:allow-host — synthetic
)
def test_cloud_without_loopback_in_the_proxy_list_refuses_the_start(proxies: str) -> None:
    """The backend's direct peer is the dashboard's proxy on loopback: without it, every visitor
    would read as 127.0.0.1 — one rate-limit bucket, and the cookie without Secure."""
    with pytest.raises(ValueError, match="keep 127.0.0.1 and ::1"):
        _cloud(TRUSTED_PROXY_IPS=proxies)


@pytest.mark.parametrize("proxies", ["127.0.0.1,::1", "127.0.0.1,::1,traefik", "127.0.0.1,::1,127.0.0.2"])
def test_cloud_without_the_proxy_network_refuses_the_start(proxies: str) -> None:
    with pytest.raises(ValueError, match="TRUSTED_PROXY_IPS to name the proxy"):
        _cloud(TRUSTED_PROXY_IPS=proxies)


def test_the_cloud_refusal_names_no_token() -> None:
    with pytest.raises(ValueError) as excinfo:
        _cloud(CLOUD_STATUS_TOKEN="LEAKCANARY")
    assert "LEAKCANARY" not in str(excinfo.value)


# ── The background status ───────────────────────────────────────────────────────────────────


@pytest.fixture
def operator_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "API_TOKEN", OPERATOR_TOKEN)


@pytest.fixture
def status_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "CLOUD_STATUS_TOKEN", STATUS_TOKEN)


async def test_the_background_status_answers_the_status_token(
    client: AsyncClient, status_token: None
) -> None:
    response = await client.get(STATUS_PATH, headers={"Authorization": f"Bearer {STATUS_TOKEN}"})
    assert response.status_code == 200, response.text
    body = response.json()
    # No scheduler runs under the test client: still starting, so not done.
    assert body["scheduler_running"] is False
    assert body["done"] is False
    assert body["due_within_seconds"] == int(background_work.DUE_WITHIN.total_seconds())
    assert body["erase_requested_at"] is None


async def test_the_background_status_refuses_everyone_else(
    client: AsyncClient, status_token: None, operator_token: None
) -> None:
    assert (await client.get(STATUS_PATH)).status_code == 403
    for token in ("x" * 40, OPERATOR_TOKEN):  # the machine token is not the status token
        response = await client.get(STATUS_PATH, headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 403


async def test_the_status_token_opens_nothing_else(
    client: AsyncClient, status_token: None, operator_token: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Production, as a tenant is: the test database has no account, and outside production the
    # API is open until there is one.
    monkeypatch.setattr(get_settings(), "ENVIRONMENT", "production")
    bearer = {"Authorization": f"Bearer {STATUS_TOKEN}"}
    assert (await client.get("/api/v1/system/config", headers=bearer)).status_code == 401
    assert (await client.get("/api/v1/accounts", headers=bearer)).status_code == 401


async def test_without_a_token_the_background_status_is_not_there(client: AsyncClient) -> None:
    assert get_settings().CLOUD_STATUS_TOKEN == ""
    assert (await client.get(STATUS_PATH)).status_code == 404


async def test_a_woken_tenant_syncs_a_minute_after_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main

    async def long_ago() -> datetime:
        return datetime.now(tz=UTC) - timedelta(days=3)

    monkeypatch.setattr(main, "_last_synced_from_ledger", long_ago)
    spread = 3 * 3600
    selfhost = await main._sync_first_run_from_ledger(4, spread)
    assert selfhost is not None and selfhost > datetime.now(tz=UTC) + timedelta(hours=2)
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    cloud = await main._sync_first_run_from_ledger(4, spread)
    assert cloud is not None and cloud <= datetime.now(tz=UTC) + timedelta(seconds=61)


async def test_a_scheduler_says_what_runs_and_what_falls_due() -> None:
    async def job() -> None:
        return None

    scheduler = AsyncIOScheduler(timezone=UTC)
    background_work.track(scheduler)
    now = datetime.now(tz=UTC)
    scheduler.add_job(job, "date", run_date=now + timedelta(hours=3), id="later")
    scheduler.add_job(job, "date", run_date=now + timedelta(minutes=1), id="soon")
    parked = scheduler.add_job(job, "interval", hours=1, id="parked")
    scheduler.start(paused=True)
    try:
        parked.pause()
        work = background_work.snapshot(scheduler, now)
        assert work.scheduler_running is True
        assert [job_id for job_id, _ in work.due] == ["soon"]
        assert work.done is False
        assert work.next_run_at is not None and work.next_run_at <= now + timedelta(minutes=1)

        scheduler.remove_job("soon")
        assert background_work.snapshot(scheduler, now).done is True

        # A job counts as running from its submission until each of its run times ended: executed,
        # failed, or missed past its grace (APScheduler then sends only the miss).
        from apscheduler.events import (
            EVENT_JOB_ERROR,
            EVENT_JOB_MISSED,
            EVENT_JOB_SUBMITTED,
            JobEvent,
            JobSubmissionEvent,
        )

        background_work._on_job_event(JobSubmissionEvent(EVENT_JOB_SUBMITTED, "later", None, [now, now]))
        assert background_work.snapshot(scheduler, now).running == ["later"]
        assert background_work.snapshot(scheduler, now).done is False
        background_work._on_job_event(JobEvent(EVENT_JOB_ERROR, "later", None))
        assert background_work.snapshot(scheduler, now).running == ["later"]
        background_work._on_job_event(JobEvent(EVENT_JOB_MISSED, "later", None))
        assert background_work.snapshot(scheduler, now).running == []
    finally:
        scheduler.shutdown(wait=False)


# ── The erase request ───────────────────────────────────────────────────────────────────────


@pytest.fixture
def cloud_tenant(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(erase_request, "data_dir", lambda: tmp_path)
    return tmp_path


async def test_the_erase_request_is_not_there_on_a_selfhosted_box(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/cloud/erase-request")).status_code == 404
    assert (await client.post("/api/v1/cloud/erase-request")).status_code == 404


async def test_an_erase_request_is_recorded_once_for_the_hosting_side(
    client: AsyncClient, cloud_tenant: Path, operator_token: None, status_token: None
) -> None:
    bearer = {"Authorization": f"Bearer {OPERATOR_TOKEN}"}
    assert (await client.get("/api/v1/cloud/erase-request", headers=bearer)).json() == {
        "requested_at": None
    }

    first = await client.post("/api/v1/cloud/erase-request", headers=bearer)
    assert first.status_code == 202, first.text
    recorded = json.loads((cloud_tenant / erase_request.FILE_NAME).read_text("utf-8"))
    assert set(recorded) == {"requested_at"}

    again = await client.post("/api/v1/cloud/erase-request", headers=bearer)
    assert again.json()["requested_at"] == first.json()["requested_at"]

    status = await client.get(STATUS_PATH, headers={"Authorization": f"Bearer {STATUS_TOKEN}"})
    assert status.json()["erase_requested_at"] == first.json()["requested_at"]


async def test_an_erase_request_asks_the_password_first(
    client: AsyncClient, cloud_tenant: Path, db_session: AsyncSession
) -> None:
    from app.services import auth_service

    await auth_service.create_user(db_session, "owner", "a-long-enough-passphrase-1")
    refused = await client.post("/api/v1/cloud/erase-request", data={"current_password": "wrong"})
    assert refused.status_code == 403
    assert not (cloud_tenant / erase_request.FILE_NAME).exists()
