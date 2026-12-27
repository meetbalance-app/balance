"""A backup download is built beside the database, never in /tmp, and only where the disk has room.

A Balance Cloud tenant keeps no daily copies of its own (the hosting side's nightly copy, off the
machine, replaces them), so the download is how the owner takes their data home. It is made on
demand and sent as it is read from disk; what it writes while it is made lies in a hidden `.part`
folder under `backups/` beside the database, which is gone once the answer is sent and which the
start's wipe removes when a stopped process left it. One download is built at a time. Not in the system's temporary directory: in a
tenant that is a tmpfs, counted against its memory, so the copy and its archive were held in
memory there. A disk without room for the work refuses before anything is written, so the copy
cannot fill the disk the live database writes on.
"""
from __future__ import annotations

import shutil
import tempfile
from collections import namedtuple
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.services import backup_health
from tests.test_system_endpoints import _make_balance_db


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The system's temporary directory, so what the route puts there can be listed."""
    root = tmp_path / "tmp"
    root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(root))
    return root


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "live" / "balance.db"
    live.parent.mkdir()
    _make_balance_db(live, "014", account_rows=7)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    return live


def _is_a_work_folder(folder: Path, live: Path) -> bool:
    return folder.parent == live.parent / "backups" and folder.name.startswith(".") and folder.name.endswith(".part")


@pytest.mark.asyncio
async def test_the_encrypted_download_is_built_beside_the_database(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = system_endpoint.encrypt_fernet_file
    seen: dict[str, Any] = {}

    def watched(key: bytes, source: Path, target: Path, **kwargs: Any) -> None:
        seen["folder"] = source.parent
        seen["in_tmp"] = sorted(temp_root.iterdir())
        real(key, source, target, **kwargs)

    monkeypatch.setattr(system_endpoint, "encrypt_fernet_file", watched)
    resp = await client.post("/api/v1/system/backup/online")

    assert resp.status_code == 200, resp.text
    assert _is_a_work_folder(seen["folder"], live_db), seen["folder"]
    assert seen["in_tmp"] == []
    assert list((live_db.parent / "backups").iterdir()) == []
    assert list(temp_root.iterdir()) == []


@pytest.mark.asyncio
async def test_the_plain_download_is_built_beside_the_database(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = system_endpoint._vacuum_into
    seen: dict[str, Path] = {}

    async def watched(db_path: Path, target: Path) -> None:
        seen["folder"] = target.parent
        await real(db_path, target)

    monkeypatch.setattr(system_endpoint, "_vacuum_into", watched)
    resp = await client.post("/api/v1/system/backup")

    assert resp.status_code == 200, resp.text
    assert _is_a_work_folder(seen["folder"], live_db), seen["folder"]
    assert list((live_db.parent / "backups").iterdir()) == []
    assert list(temp_root.iterdir()) == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("backup_folders_in_tmp")
async def test_a_work_folder_a_stopped_process_left_is_wiped_at_the_start(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.main import _wipe_unfinished_backups

    real = system_endpoint.encrypt_fernet_file
    seen: dict[str, Path] = {}

    def watched(key: bytes, source: Path, target: Path, **kwargs: Any) -> None:
        seen["folder"] = source.parent
        real(key, source, target, **kwargs)

    monkeypatch.setattr(system_endpoint, "encrypt_fernet_file", watched)
    assert (await client.post("/api/v1/system/backup/online")).status_code == 200
    # What a process stopped halfway through the copy leaves: the folder, and the copy in it.
    left = seen["folder"]
    left.mkdir()
    (left / "balance-20261012-020000.db").write_bytes(b"SQLite format 3\x00 half a copy")
    monkeypatch.setattr(backup_health, "database_path", lambda: live_db)

    _wipe_unfinished_backups()

    assert not left.exists()
    assert live_db.exists()


DiskUsage = namedtuple("DiskUsage", "total used free")


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["/api/v1/system/backup", "/api/v1/system/backup/online"])
async def test_a_disk_without_room_for_the_work_refuses_before_writing(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch, route: str
) -> None:
    size = live_db.stat().st_size
    before = sorted(path.name for path in live_db.parent.iterdir())
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: DiskUsage(10 * size, 9 * size, size))

    resp = await client.post(route)

    assert resp.status_code == 507, resp.text
    assert "Not enough free disk space" in resp.json()["detail"]
    assert sorted(path.name for path in live_db.parent.iterdir()) == before
    assert list(temp_root.iterdir()) == []


@pytest.mark.asyncio
async def test_a_disk_with_room_for_the_work_is_not_refused(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    size = live_db.stat().st_size
    free = 2 * size + system_endpoint._DOWNLOAD_FLOOR
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: DiskUsage(10 * free, 9 * free, free))

    resp = await client.post("/api/v1/system/backup/online")

    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_a_disk_that_fills_before_the_encryption_refuses_and_leaves_nothing(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Room is asked again before the token is written beside the tarball, a third larger than it."""
    size = live_db.stat().st_size
    roomy = DiskUsage(100 * size, 0, 2 * size + system_endpoint._DOWNLOAD_FLOOR)
    full = DiskUsage(100 * size, 100 * size, 0)
    answers = iter([roomy, full])
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: next(answers))

    resp = await client.post("/api/v1/system/backup/online")

    assert resp.status_code == 507, resp.text
    assert list((live_db.parent / "backups").iterdir()) == []
    assert list(temp_root.iterdir()) == []
