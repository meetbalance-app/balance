"""An encrypted backup is decrypted a chunk at a time, on disk (#1778).

The restore streamed the upload to a temporary file with a limit, then read that whole file back
into memory and decrypted it in one piece: the token, its decoded bytes and the plaintext side by
side, before a byte of the content was checked. It now decrypts the file a chunk at a time into a
second temporary file, checks the token's signature before that file is opened, and unpacks the
database from disk. The format is unchanged: a backup `/system/backup/online` writes is restored
as before.

The memory test measures Python's own allocations (`tracemalloc`) from the moment the upload is on
disk until the restore has answered, on an upload of tens of megabytes; a count of allocations does
not depend on how busy the machine is.
"""
from __future__ import annotations

import base64
import io
import os
import sqlite3
import tarfile
import tracemalloc
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet, InvalidToken
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import security
from app.core.config import get_settings
from app.core.security import BACKUP_HKDF_INFO, derive_fernet
from tests.test_system_endpoints import _make_balance_db

MIB = 1024 * 1024


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "live" / "balance.db"
    live.parent.mkdir()
    _make_balance_db(live, "014", account_rows=1)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    return live


def _accounts(path: Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
    finally:
        conn.close()


def _left_beside(live: Path) -> list[str]:
    return sorted(p.name for p in live.parent.iterdir() if p.name != live.name and p.is_file())


def _bkp(database: Path, key: str | None = None) -> bytes:
    """A `.bkp` as `/system/backup/online` packs one: the database in a gzip'd tar, Fernet-encrypted."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=1) as tar:
        tar.add(str(database), arcname=database.name)
    return derive_fernet(key or get_settings().SECRET_KEY, BACKUP_HKDF_INFO).encrypt(buf.getvalue())


async def _restore(client: AsyncClient, blob: bytes) -> Any:
    return await client.post(
        "/api/v1/system/restore",
        files={"file": ("balance-backup.bkp", blob, "application/octet-stream")},
    )


# ── Through the route ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_backup_the_app_wrote_is_restored(
    client: AsyncClient, live_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source" / "balance.db"
    source.parent.mkdir()
    _make_balance_db(source, "014", account_rows=7)
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: source)
    backup = await client.post("/api/v1/system/backup/online")
    assert backup.status_code == 200, backup.text

    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live_db)
    resp = await _restore(client, backup.content)

    assert resp.status_code == 202, resp.text
    assert _accounts(live_db) == 7
    assert _left_beside(live_db) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("damage", ["other_key", "flipped_byte", "truncated"])
async def test_a_backup_that_does_not_decrypt_is_refused_and_leaves_nothing(
    client: AsyncClient, live_db: Path, tmp_path: Path, damage: str
) -> None:
    database = tmp_path / "backup.db"
    _make_balance_db(database, "014", account_rows=7)
    if damage == "other_key":
        blob = _bkp(database, key="another-instance-key-" + "x" * 40)
    else:
        good = _bkp(database)
        raw = bytearray(base64.urlsafe_b64decode(good))
        if damage == "flipped_byte":
            raw[len(raw) // 2] ^= 0x01
        else:
            del raw[-40:]
        blob = base64.urlsafe_b64encode(bytes(raw))

    resp = await _restore(client, blob)

    assert resp.status_code == 422, resp.text
    assert _accounts(live_db) == 1
    assert _left_beside(live_db) == []


@pytest.mark.asyncio
async def test_decrypting_a_large_backup_does_not_grow_memory_with_its_size(
    client: AsyncClient, live_db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "backup.db"
    _make_balance_db(database, "014", account_rows=3)
    conn = sqlite3.connect(str(database))
    try:
        # Random bytes do not compress: the upload is as large as the database.
        conn.execute("CREATE TABLE ballast (data BLOB)")
        for _ in range(40):
            conn.execute("INSERT INTO ballast (data) VALUES (?)", (os.urandom(MIB),))
        conn.commit()
    finally:
        conn.close()
    blob = _bkp(database)
    ceiling = 16 * MIB
    assert len(blob) > 3 * ceiling

    real_stream = system_endpoint._stream_upload_to
    on_disk: list[int] = []

    async def stream_then_measure(file: Any, target: Path, max_bytes: int) -> int:
        written = await real_stream(file, target, max_bytes)
        tracemalloc.reset_peak()
        on_disk.append(tracemalloc.get_traced_memory()[0])
        return written

    monkeypatch.setattr(system_endpoint, "_stream_upload_to", stream_then_measure)
    tracemalloc.start()
    try:
        resp = await _restore(client, blob)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()

    assert resp.status_code == 202, resp.text
    assert _accounts(live_db) == 3
    assert on_disk, "the upload never reached the disk"
    grew = peak - on_disk[0]
    assert grew < ceiling, f"the restore held {grew / MIB:.1f} MiB for a {len(blob) / MIB:.1f} MiB upload"


# ── The decryption on its own ─────────────────────────────────────────────────


def _key() -> bytes:
    return security.derive_fernet_key(get_settings().SECRET_KEY, BACKUP_HKDF_INFO)


@pytest.mark.parametrize("size", [0, 1, 15, 16, 17, 47, 48, 1000, 4099])
@pytest.mark.parametrize("chunk_size", [4, 8, 44, 1024])
def test_the_file_decrypts_to_what_fernet_decrypts(
    tmp_path: Path, size: int, chunk_size: int
) -> None:
    plaintext = os.urandom(size)
    token = Fernet(base64.urlsafe_b64encode(_key())).encrypt(plaintext)
    source, target = tmp_path / "in.bkp", tmp_path / "out.tgz"
    source.write_bytes(token)

    security.decrypt_fernet_file(_key(), source, target, chunk_size=chunk_size)

    assert target.read_bytes() == plaintext == Fernet(base64.urlsafe_b64encode(_key())).decrypt(token)


def test_a_trailing_line_break_is_read_as_fernet_reads_it(tmp_path: Path) -> None:
    token = Fernet(base64.urlsafe_b64encode(_key())).encrypt(b"payload")
    source, target = tmp_path / "in.bkp", tmp_path / "out.tgz"
    source.write_bytes(token + b"\n")
    security.decrypt_fernet_file(_key(), source, target, chunk_size=8)
    assert target.read_bytes() == b"payload"


@pytest.mark.parametrize(
    "damage",
    ["empty", "not_base64", "header_only", "flipped_ciphertext", "flipped_signature", "short_block", "wrong_key"],
)
def test_what_fernet_refuses_is_refused_and_nothing_is_left(tmp_path: Path, damage: str) -> None:
    fernet = Fernet(base64.urlsafe_b64encode(_key()))
    raw = bytearray(base64.urlsafe_b64decode(fernet.encrypt(b"a database, gzip'd and tarred" * 5)))
    key = _key()
    if damage == "empty":
        raw = bytearray()
    elif damage == "header_only":
        del raw[25:]
    elif damage == "flipped_ciphertext":
        raw[30] ^= 0x01
    elif damage == "flipped_signature":
        raw[-1] ^= 0x01
    elif damage == "short_block":
        del raw[-33]
    elif damage == "wrong_key":
        key = security.derive_fernet_key("another-instance-key-" + "x" * 40, BACKUP_HKDF_INFO)
    token = b"not base64 at all!" if damage == "not_base64" else base64.urlsafe_b64encode(bytes(raw))
    with pytest.raises(InvalidToken):  # the library refuses it too: the two agree
        Fernet(base64.urlsafe_b64encode(key)).decrypt(token)

    source, target = tmp_path / "in.bkp", tmp_path / "out.tgz"
    source.write_bytes(token)
    with pytest.raises(InvalidToken):
        security.decrypt_fernet_file(key, source, target, chunk_size=8)
    assert not target.exists()
