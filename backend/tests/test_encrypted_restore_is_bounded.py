"""Restoring an encrypted backup unpacks one database file, no larger than an upload may be (#1769).

A `.bkp` is what `/system/backup/online` writes: one database file in a gzip'd tar, encrypted with
a key derived from the instance's `SECRET_KEY`. The restore reads the member's size from its header
before it unpacks a byte, refuses an archive whose file is larger than `MAX_RESTORE_BYTES` or that
holds more than one member (400), and never takes more than the limit out of the archive.

The archives here are encrypted with the test `SECRET_KEY`, so they pass decryption and the limits
are what refuses them. The limit is lowered to 64 KiB so the oversized file is cheap to build.
"""
from __future__ import annotations

import io
import sqlite3
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core.config import get_settings
from app.core.security import BACKUP_HKDF_INFO, derive_fernet
from app.services import backup_cipher
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.asyncio

LIMIT = 64 * 1024


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "live" / "balance.db"
    live.parent.mkdir()
    _make_balance_db(live, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    monkeypatch.setattr(system_endpoint, "MAX_RESTORE_BYTES", LIMIT)
    return live


@pytest.fixture
def taken_out(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """Every byte read out of an archive member, whoever reads it."""
    counts: list[int] = []
    real = tarfile.TarFile.extractfile

    def counting(self: tarfile.TarFile, member: Any) -> Any:
        handle = real(self, member)
        if handle is None:
            return None
        read = handle.read

        def counted(size: int = -1) -> bytes:
            data = read(size)
            counts.append(len(data))
            return data

        handle.read = counted  # type: ignore[method-assign]  # a spy on this one handle
        return handle

    monkeypatch.setattr(tarfile.TarFile, "extractfile", counting)
    yield counts


def _bkp(members: list[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in members:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return derive_fernet(get_settings().SECRET_KEY, BACKUP_HKDF_INFO).encrypt(buf.getvalue())


def _database_bytes(tmp_path: Path, accounts: int) -> bytes:
    path = tmp_path / f"backup-{accounts}.db"
    _make_balance_db(path, "014", account_rows=accounts)
    return path.read_bytes()


def _left_beside(live: Path) -> list[str]:
    return sorted(p.name for p in live.parent.iterdir() if p.name != live.name and p.is_file())


async def _restore(client: AsyncClient, blob: bytes) -> Any:
    return await client.post(
        "/api/v1/system/restore",
        files={"file": ("balance-backup.bkp", blob, "application/octet-stream")},
    )


async def test_a_backup_as_the_app_writes_it_is_restored(
    client: AsyncClient, live_db: Path, tmp_path: Path
) -> None:
    resp = await _restore(client, _bkp([("balance-20260928.db", _database_bytes(tmp_path, 7))]))
    assert resp.status_code == 202, resp.text
    assert _left_beside(live_db) == []


async def test_a_database_larger_than_the_limit_is_refused_before_it_is_unpacked(
    client: AsyncClient, live_db: Path, taken_out: list[int]
) -> None:
    # Eight times the limit of zeros: a few hundred bytes once compressed and encrypted.
    blob = _bkp([("balance-20260928.db", b"\0" * (8 * LIMIT))])
    assert len(blob) < LIMIT

    resp = await _restore(client, blob)

    assert resp.status_code == 400, resp.text
    assert sum(taken_out) <= LIMIT
    assert _left_beside(live_db) == []


async def test_an_archive_with_more_than_one_member_is_refused(
    client: AsyncClient, live_db: Path, tmp_path: Path
) -> None:
    database = _database_bytes(tmp_path, 7)
    resp = await _restore(client, _bkp([("balance-20260928.db", database), ("notes.txt", b"hello")]))
    assert resp.status_code == 400, resp.text
    resp = await _restore(client, _bkp([("balance-20260928.db", database), ("second.db", database)]))
    assert resp.status_code == 400, resp.text
    assert _left_beside(live_db) == []


# ── A copy the server keeps (#2081) ───────────────────────────────────────────────────────────
# The copies in backups/ are encrypted, and the restore opens one with the server's own key first,
# into a file beside the database that is gone once the restore is done or refused.


def _accounts(path: Path) -> int:
    with sqlite3.connect(path) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])


async def _restore_copy(client: AsyncClient, copy: Path) -> Any:
    return await client.post(
        "/api/v1/system/restore",
        files={"file": (copy.name, copy.read_bytes(), "application/octet-stream")},
    )


async def test_a_daily_copy_is_restored_through_the_server_key(
    client: AsyncClient, live_db: Path, tmp_path: Path
) -> None:
    source = tmp_path / "source.db"
    _make_balance_db(source, "014", account_rows=7)
    copy = tmp_path / "balance_20261006.db"
    backup_cipher.snapshot(source, copy, secret_key=get_settings().SECRET_KEY)

    resp = await _restore_copy(client, copy)

    assert resp.status_code == 202, resp.text
    assert _accounts(live_db) == 7
    assert _left_beside(live_db) == []


async def test_a_copy_another_key_made_is_refused_and_nothing_changes(
    client: AsyncClient, live_db: Path, tmp_path: Path
) -> None:
    source = tmp_path / "source.db"
    _make_balance_db(source, "014", account_rows=7)
    copy = tmp_path / "balance_20261006.db"
    backup_cipher.snapshot(source, copy, secret_key="another server's key " * 3)

    resp = await _restore_copy(client, copy)

    assert resp.status_code == 422, resp.text
    assert "does not open" in resp.text
    assert _accounts(live_db) == 1
    assert _left_beside(live_db) == []
