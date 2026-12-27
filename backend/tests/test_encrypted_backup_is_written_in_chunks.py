"""The encrypted backup download is packed and encrypted on disk, a chunk at a time (#1778).

`GET /system/backup/online` packed the snapshot into a gzip'd tar in memory and encrypted that in
one piece, so the archive and its token were held side by side, about 2.3 times the database. It
now writes the archive to a temporary file, encrypts it a chunk at a time into a second one
(`security.encrypt_fernet_file`) and sends that from disk. The format is Fernet's as before:
`Fernet(key).decrypt` gives the archive back, and the restore reads it.

No temporary file outlives the request: the files go once the response holds the encrypted one
open, and at once on a failure.

The memory test measures Python's own allocations (`tracemalloc`) while the route builds its
answer and the answer is sent to a receiver that keeps none of it; a count of allocations does not
depend on how busy the machine is.
"""
from __future__ import annotations

import base64
import io
import os
import sqlite3
import tarfile
import tempfile
import tracemalloc
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from app.api.v1.endpoints import system as system_endpoint
from app.core import security
from app.core.config import get_settings
from app.core.security import BACKUP_HKDF_INFO
from tests.test_system_endpoints import _make_balance_db

MIB = 1024 * 1024


def _key() -> bytes:
    return security.derive_fernet_key(get_settings().SECRET_KEY, BACKUP_HKDF_INFO)


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_key()))


@pytest.fixture
def temp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The system's temporary directory, which the route no longer writes in, so it can be listed."""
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


def _accounts_in_archive(archive: bytes, tmp_path: Path) -> int:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        members = tar.getmembers()
        assert len(members) == 1 and members[0].name.endswith(".db")
        handle = tar.extractfile(members[0])
        assert handle is not None
        unpacked = tmp_path / "unpacked.db"
        unpacked.write_bytes(handle.read())
    conn = sqlite3.connect(str(unpacked))
    try:
        return int(conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0])
    finally:
        conn.close()


# ── Through the route ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_download_is_a_fernet_token_of_one_database_and_leaves_nothing(
    client: AsyncClient, live_db: Path, temp_root: Path, tmp_path: Path
) -> None:
    resp = await client.post("/api/v1/system/backup/online")

    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/octet-stream"
    assert 'filename="balance-backup-' in resp.headers["content-disposition"]
    assert resp.headers["content-disposition"].endswith('.bkp"')
    assert _accounts_in_archive(_fernet().decrypt(resp.content), tmp_path) == 7
    assert list(temp_root.iterdir()) == []
    assert list((live_db.parent / "backups").iterdir()) == []  # where the work is built


@pytest.mark.asyncio
async def test_a_failed_encryption_leaves_nothing(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = security.encrypt_fernet_file

    def fails_halfway(key: bytes, source: Path, target: Path, **kwargs: Any) -> None:
        real(key, source, target, **kwargs)
        raise OSError("disk full")

    monkeypatch.setattr(system_endpoint, "encrypt_fernet_file", fails_halfway)
    resp = await client.post("/api/v1/system/backup/online")

    assert resp.status_code == 500, resp.text
    assert list(temp_root.iterdir()) == []
    assert list((live_db.parent / "backups").iterdir()) == []  # where the work is built


@pytest.mark.asyncio
async def test_a_failed_snapshot_leaves_nothing(
    client: AsyncClient, live_db: Path, temp_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fails(_db: Path, target: Path) -> None:
        target.write_bytes(b"half a snapshot")
        raise OSError("disk full")

    monkeypatch.setattr(system_endpoint, "_online_backup_into", fails)
    resp = await client.post("/api/v1/system/backup/online")

    assert resp.status_code == 500, resp.text
    assert list(temp_root.iterdir()) == []
    assert list((live_db.parent / "backups").iterdir()) == []  # where the work is built


async def _download(db: AsyncSession) -> Any:
    """The route called on its own, before setup, so no step-up is asked (#1959)."""
    request = Request({"type": "http", "method": "POST", "path": "/api/v1/system/backup/online", "headers": []})
    return await system_endpoint.download_online_backup(request, None, None, db)


async def _send(response: Any, sink: Path) -> None:
    """Send `response` as the server would, to a receiver that writes each chunk to `sink`."""
    scope = {"type": "http", "method": "GET", "headers": [], "asgi": {"version": "3.0", "spec_version": "2.4"}}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    with sink.open("wb") as out:

        async def send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.body":
                out.write(message.get("body", b""))

        await response(scope, receive, send)


@pytest.mark.asyncio
async def test_a_response_never_sent_leaves_nothing(
    live_db: Path, temp_root: Path, tmp_path: Path, db_session: AsyncSession
) -> None:
    """A client that goes away before the answer is sent: the files are gone all the same."""
    response = await _download(db_session)
    assert list(temp_root.iterdir()) == []
    assert list((live_db.parent / "backups").iterdir()) == []  # where the work is built
    sink = tmp_path / "sent.bkp"
    await _send(response, sink)
    assert _accounts_in_archive(_fernet().decrypt(sink.read_bytes()), tmp_path) == 7


@pytest.mark.asyncio
async def test_building_and_sending_a_large_backup_does_not_grow_memory_with_its_size(
    live_db: Path, temp_root: Path, tmp_path: Path, db_session: AsyncSession
) -> None:
    conn = sqlite3.connect(str(live_db))
    try:
        # Random bytes do not compress: the archive is as large as the database.
        conn.execute("CREATE TABLE ballast (data BLOB)")
        for _ in range(40):
            conn.execute("INSERT INTO ballast (data) VALUES (?)", (os.urandom(MIB),))
        conn.commit()
    finally:
        conn.close()
    ceiling = 16 * MIB
    assert live_db.stat().st_size > 2 * ceiling
    sink = tmp_path / "sent.bkp"

    tracemalloc.start()
    try:
        await _send(await _download(db_session), sink)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert sink.stat().st_size > live_db.stat().st_size
    assert peak < ceiling, (
        f"the backup held {peak / MIB:.1f} MiB for a {live_db.stat().st_size / MIB:.1f} MiB database"
    )
    assert list(temp_root.iterdir()) == []
    assert list((live_db.parent / "backups").iterdir()) == []  # where the work is built


# ── The encryption on its own ─────────────────────────────────────────────────


@pytest.mark.parametrize("size", [0, 1, 15, 16, 17, 47, 48, 1000, 4099])
@pytest.mark.parametrize("chunk_size", [1, 3, 16, 1024])
def test_the_file_encrypts_to_what_fernet_encrypts(tmp_path: Path, size: int, chunk_size: int) -> None:
    """The IV and the timestamp differ per token, so the two are compared by what they decrypt to
    and by their length; the streamed restore reads the file as well."""
    plaintext = os.urandom(size)
    source, target, back = tmp_path / "in.tgz", tmp_path / "out.bkp", tmp_path / "back.tgz"
    source.write_bytes(plaintext)

    security.encrypt_fernet_file(_key(), source, target, chunk_size=chunk_size)

    token = target.read_bytes()
    assert _fernet().decrypt(token) == plaintext
    assert len(token) == len(_fernet().encrypt(plaintext))
    security.decrypt_fernet_file(_key(), target, back)
    assert back.read_bytes() == plaintext


def test_a_failed_encryption_removes_what_it_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second chunk fails, after the first was written: the file goes."""
    real = security.Cipher

    class SecondChunkFails:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            self._cipher = real(*args, **kwargs)

        def encryptor(self) -> Any:
            inner = self._cipher.encryptor()
            calls: list[int] = []

            class Encryptor:
                def update(self, data: bytes) -> bytes:
                    calls.append(len(data))
                    if len(calls) > 1:
                        raise OSError("disk full")
                    return inner.update(data)

                def finalize(self) -> bytes:
                    return inner.finalize()

            return Encryptor()

    monkeypatch.setattr(security, "Cipher", SecondChunkFails)
    source, target = tmp_path / "in.tgz", tmp_path / "out.bkp"
    source.write_bytes(os.urandom(100))
    with pytest.raises(OSError, match="disk full"):
        security.encrypt_fernet_file(_key(), source, target, chunk_size=32)
    assert not target.exists()
