"""A backup downloaded from the app leaves a Backup row in the activity log (#2044).

The help promises a Backup row for a backup downloaded or restored. Download under Settings →
System and Download backup on the phone both call `POST /system/backup/online`, which wrote no row:
only the legacy `POST /system/backup`, which no screen calls, and the restore did. The online route
now writes the same `backup.downloaded` row as the legacy one, the file's name and size and nothing
of its content, once the encrypted file is ready, and none when the step-up refuses, the database
is missing or the snapshot fails. The nightly snapshot still writes none, and the help says so.
"""
from __future__ import annotations

import re
from pathlib import Path

import pyotp
import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import auth as auth_endpoints
from app.api.v1.endpoints import system as system_endpoint
from app.models.activity_event import ActivityEvent
from tests.test_auth_flow import PASSWORD, _complete_setup
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio

ONLINE = "/api/v1/system/backup/online"
LEGACY = "/api/v1/system/backup"


@pytest.fixture(autouse=True)
def _reset_login_state() -> None:
    auth_endpoints._login_history.clear()
    auth_endpoints._spent_challenges.clear()
    auth_endpoints._challenge_fail_counts.clear()


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "balance.db"
    _make_balance_db(live, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    return live


async def _backup_rows(db: AsyncSession) -> list[ActivityEvent]:
    stmt = select(ActivityEvent).where(ActivityEvent.kind == "backup")
    return list((await db.execute(stmt)).scalars().all())


def _attachment_name(resp: Response) -> str:
    match = re.search(r'attachment; filename="([^"]+)"', resp.headers["content-disposition"])
    assert match is not None, resp.headers["content-disposition"]
    return match.group(1)


@pytest.mark.parametrize(("path", "suffix"), [(ONLINE, ".bkp"), (LEGACY, ".db")])
async def test_a_download_leaves_one_backup_row_with_its_name_and_size(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, path: str, suffix: str
) -> None:
    resp = await client.post(path)

    assert resp.status_code == 200, resp.text
    rows = await _backup_rows(db_session)
    assert [(row.event, row.failed) for row in rows] == [("backup.downloaded", False)]
    detail = rows[0].detail_json
    assert set(detail) == {"filename", "kilobytes"}
    assert detail["filename"] == _attachment_name(resp)
    assert detail["filename"].endswith(suffix)
    assert type(detail["kilobytes"]) is int and detail["kilobytes"] >= 1


async def test_the_activity_log_shows_the_download(
    client: AsyncClient, live_db: Path
) -> None:
    assert (await client.post(ONLINE)).status_code == 200

    resp = await client.get("/api/v1/activity", params={"kind": "backup"})

    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert [(item["kind"], item["event"]) for item in items] == [("backup", "backup.downloaded")]
    assert items[0]["detail"]["filename"].endswith(".bkp")


async def test_a_refused_step_up_leaves_no_row(
    client: AsyncClient, db_session: AsyncSession, live_db: Path
) -> None:
    secret, _ = await _complete_setup(client)
    csrf = {"X-CSRF-Token": (await client.get("/api/v1/auth/me")).json()["csrf_token"]}
    wrong = {"current_password": "wrong-password-000", "totp_code": pyotp.TOTP(secret).now()}

    resp = await client.post(ONLINE, data=wrong, headers=csrf)

    assert resp.status_code == 403, resp.text
    assert await _backup_rows(db_session) == []

    right = {"current_password": PASSWORD, "totp_code": pyotp.TOTP(secret).now()}
    assert (await client.post(ONLINE, data=right, headers=csrf)).status_code == 200
    assert [row.event for row in await _backup_rows(db_session)] == ["backup.downloaded"]


async def test_a_failed_snapshot_leaves_no_row(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(db_path: Path, target: Path) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(system_endpoint, "_online_backup_into", fails)

    resp = await client.post(ONLINE)

    assert resp.status_code == 500, resp.text
    assert await _backup_rows(db_session) == []


async def test_a_missing_database_leaves_no_row(
    client: AsyncClient, db_session: AsyncSession, live_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: None)

    resp = await client.post(ONLINE)

    assert resp.status_code == 404, resp.text
    assert await _backup_rows(db_session) == []
