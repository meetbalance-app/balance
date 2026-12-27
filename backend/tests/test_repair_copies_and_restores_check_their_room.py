"""The three writers of a database-sized file that skipped the room check now ask first (#2326).

WHAT WAS WRONG. #2324 made the app's copies aside check for room: twice the database, its log
included, and a floor beside it. Three writers still wrote first: a repair's copy
(`take_repair_backup`, which the repair scripts and two routes use, and which under
`BALANCE_DEPLOYMENT=cloud` never pruned its own kind), the recovery-key restore's copy of the
database before it, and the restore route's upload, streamed and opened beside the live database
before any check.

WHAT THESE PIN. Each refuses on a disk without the room and leaves nothing behind; a repair's copy
in the cloud keeps only the newest of its tag; the restore route counts the upload before it writes
a byte, and a `.bkp`'s unpacked database once its header names its size.
"""

from __future__ import annotations

import io
import secrets
import sqlite3
import tarfile
from pathlib import Path
from typing import NamedTuple

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.core.security import BACKUP_HKDF_INFO, derive_fernet
from app.services import backup_cipher, database_backup
from app.services.database_backup import NoRoomForCopy
from scripts import _repair_backup
from scripts import restore_with_recovery_key as restore_cli
from tests.test_restore_on_a_new_machine import _instance, _run_command, _state
from tests.test_system_endpoints import _make_balance_db

MIB = 1_048_576


class _Usage(NamedTuple):
    total: int
    used: int
    free: int


def _free(monkeypatch: pytest.MonkeyPatch, free: int) -> None:
    monkeypatch.setattr(database_backup.shutil, "disk_usage", lambda _where: _Usage(10 * free, 9 * free, free))


def _ledger(path: Path) -> Path:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (x TEXT)")
        db.execute("INSERT INTO t VALUES ('live')")
    return path


# ── take_repair_backup ────────────────────────────────────────────────────────────────────────


def test_a_repair_copy_without_room_is_refused_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = _ledger(tmp_path / "balance.db")
    _free(monkeypatch, 64 * MIB)  # the floor alone: no room for the copy beside it

    with pytest.raises(NoRoomForCopy, match="MiB"):
        _repair_backup.take_repair_backup(f"sqlite:///{ledger}", "stamphash")

    assert sorted(p.name for p in tmp_path.rglob("*")) == ["balance.db"]


def test_a_repair_copy_in_the_cloud_keeps_only_the_newest_of_its_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    ledger = _ledger(tmp_path / "balance.db")
    manual = tmp_path / "backups" / "manual"
    manual.mkdir(parents=True)
    older = manual / "balance.db.stamphash.20260101_000000.bak"
    other = manual / "balance.db.resetcat.20260101_000000.bak"
    for path in (older, other):
        path.write_bytes(b"an older copy")

    copy = _repair_backup.take_repair_backup(f"sqlite:///{ledger}", "stamphash")

    assert copy is not None and copy.exists()
    assert not older.exists(), "the older copy of the same tag goes"
    assert other.exists(), "a copy of another kind stays"


# ── scripts/restore_with_recovery_key.py ──────────────────────────────────────────────────────


def test_the_recovery_key_restore_without_room_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    key = secrets.token_hex(32)
    database = _instance(tmp_path / "b", key)
    recovery_key, public = backup_cipher.new_recovery_key()
    copy = tmp_path / "balance_20261006.db"
    backup_cipher.encrypt_file(database, copy, secret_key=key, recovery_public=public)
    monkeypatch.setenv("SECRET_KEY", key)
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{database}")
    monkeypatch.setattr(restore_cli, "_backend_running", lambda: False)
    before = _state(tmp_path / "b")
    _free(monkeypatch, 64 * MIB)

    assert _run_command(copy, recovery_key + "\n", monkeypatch) == 3

    err = capsys.readouterr().err
    assert "Refused, nothing changed" in err and "Not enough free disk space" in err
    assert _state(tmp_path / "b") == before


# ── POST /system/restore ──────────────────────────────────────────────────────────────────────


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "live" / "balance.db"
    live.parent.mkdir()
    _make_balance_db(live, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    return live


def _left_beside(live: Path) -> list[str]:
    return sorted(p.name for p in live.parent.iterdir() if p.name != live.name)


@pytest.mark.asyncio
async def test_the_restore_counts_the_upload_before_it_writes_a_byte(
    client: AsyncClient, live_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = tmp_path / "upload.db"
    _make_balance_db(upload, "014", account_rows=7)
    streamed: list[Path] = []
    real_stream = system_endpoint._stream_upload_to

    async def _spy(file, target: Path, max_bytes: int) -> int:  # noqa: ANN001 -- the route's UploadFile
        streamed.append(target)
        return await real_stream(file, target, max_bytes)

    monkeypatch.setattr(system_endpoint, "_stream_upload_to", _spy)
    # Room for the floor and one upload, not for the upload and the file opened from it.
    _free(monkeypatch, 64 * MIB + upload.stat().st_size)

    response = await client.post(
        "/api/v1/system/restore", files={"file": ("backup.db", upload.read_bytes(), "application/octet-stream")}
    )

    assert response.status_code == 507, response.text
    assert "Not enough free disk space to restore the backup" in response.json()["detail"]
    assert streamed == [], "refused before the upload is written beside the database"
    assert _left_beside(live_db) == []


@pytest.mark.asyncio
async def test_a_bkp_is_refused_before_its_database_is_unpacked_onto_a_full_disk(
    client: AsyncClient, live_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unpacked = 8 * MIB  # zeros: a few KiB in the archive, eight MiB once unpacked
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo(name="balance.db")
        info.size = unpacked
        tar.addfile(info, io.BytesIO(bytes(unpacked)))
    blob = derive_fernet(get_settings().SECRET_KEY, BACKUP_HKDF_INFO).encrypt(buf.getvalue())
    assert 2 * len(blob) < MIB
    _free(monkeypatch, 64 * MIB + MIB)  # the upload and its archive fit; the unpacked file does not

    response = await client.post(
        "/api/v1/system/restore", files={"file": ("balance-backup.bkp", blob, "application/octet-stream")}
    )

    assert response.status_code == 507, response.text
    assert "Not enough free disk space to unpack the backup" in response.json()["detail"]
    assert _left_beside(live_db) == []
    with sqlite3.connect(live_db) as db:
        assert db.execute("SELECT COUNT(*) FROM accounts").fetchone() == (1,)
