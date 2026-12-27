"""One writer at a time in a backups folder (#2171, item 6).

Two sealers (the installer's, as root, and the service's) each checked that a copy was still plain
SQLite and then encrypted it as a separate step: the second could encrypt the first one's result
again, a copy no key opens into a database. And a daily copy read the recovery key before it was
encrypted: one finishing after a new key's seal walk stayed sealed to the old key, and that copy is
the one sent off-site. A lock on the folder now holds across the snapshot's last step, the plain
copies' seal and a new key's seal.

The races are staged, not waited for: each test holds the first writer at the point the old code
let the second one in, for a second at most, and then lets it go on.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from app.services import backup_cipher, backup_recovery_key

pytestmark = pytest.mark.usefixtures("backup_folders_in_tmp")

KEY = "the server's key in these tests, made up"
WINDOW = 1.0  # how long the first writer waits for a second one the lock keeps out


def _name_key(database: Path, public: bytes) -> None:
    with sqlite3.connect(database) as con:
        con.execute("CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        value = json.dumps({"public": backup_cipher._b64(public), "since": "2026-10-06T08:00:00+00:00"})
        con.execute("INSERT OR REPLACE INTO app_settings VALUES (?, ?)", (backup_cipher.RECOVERY_KEY_SETTING, value))


def _opened(copy: Path, out: Path, **key: str) -> bytes:
    backup_cipher.decrypt_file(copy, out, **key)
    try:
        return out.read_bytes()
    finally:
        out.unlink()


def _in(name: str) -> bool:
    return threading.current_thread().name == name


def _run(*jobs: tuple[str, Callable[[], Any]]) -> None:
    threads = [threading.Thread(target=job, name=name) for name, job in jobs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    assert not any(thread.is_alive() for thread in threads)


def test_two_sealers_on_one_plain_copy_encrypt_it_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "data" / "backups"
    copy = folder / "auto" / "balance_20261006.db"
    copy.parent.mkdir(parents=True)
    with sqlite3.connect(copy) as con:
        con.execute("CREATE TABLE accounts (id INTEGER PRIMARY KEY)")
        con.execute("INSERT INTO accounts VALUES (1)")
    plain = copy.read_bytes()

    first_inside, second_checked, first_done = threading.Event(), threading.Event(), threading.Event()
    real_starts, real_encrypt = backup_cipher._starts_with, backup_cipher.encrypt_file

    def starts_with(path: Path, magic: bytes) -> bool:
        found = real_starts(path, magic)
        if _in("second") and magic == backup_cipher.SQLITE_MAGIC:
            second_checked.set()
        return found

    def encrypt_file(source: Path, target: Path, **kwargs: Any) -> None:
        if _in("first"):
            first_inside.set()
            second_checked.wait(WINDOW)  # the old code let the second sealer check the copy here
        else:
            first_done.wait(5)
        real_encrypt(source, target, **kwargs)
        if _in("first"):
            first_done.set()

    monkeypatch.setattr(backup_cipher, "_starts_with", starts_with)
    monkeypatch.setattr(backup_cipher, "encrypt_file", encrypt_file)

    def seal() -> None:
        backup_cipher.seal_plain_copies(folder, secret_key=KEY, recovery_public=None)

    first = threading.Thread(target=seal, name="first")
    first.start()
    assert first_inside.wait(5)
    _run(("second", seal))
    first.join(10)

    assert _opened(copy, tmp_path / "check.db", secret_key=KEY) == plain


def test_a_daily_copy_finished_during_a_new_key_s_seal_is_sealed_to_the_new_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = tmp_path / "data" / "balance.db"
    database.parent.mkdir(parents=True)
    old_key, old_public = backup_cipher.new_recovery_key()
    new_key, new_public = backup_cipher.new_recovery_key()
    _name_key(database, old_public)
    daily = database.parent / "backups" / "auto" / "balance_20261006.db"
    daily.parent.mkdir(parents=True)

    snapshot_inside, seal_done = threading.Event(), threading.Event()
    real_encrypt = backup_cipher.encrypt_file

    def encrypt_file(source: Path, target: Path, **kwargs: Any) -> None:
        if _in("snapshot"):
            snapshot_inside.set()
            seal_done.wait(WINDOW)  # the old code let a new key's seal walk past here, before the copy was there
        real_encrypt(source, target, **kwargs)

    monkeypatch.setattr(backup_cipher, "encrypt_file", encrypt_file)

    def seal() -> None:
        backup_recovery_key.seal_copies(database.parent, KEY, new_public, database=database)
        seal_done.set()

    snapshot = threading.Thread(
        target=backup_cipher.snapshot, args=(database, daily), kwargs={"secret_key": KEY}, name="snapshot"
    )
    snapshot.start()
    assert snapshot_inside.wait(5)
    _name_key(database, new_public)  # the new key is committed, then its seal starts
    _run(("seal", seal))
    snapshot.join(10)

    assert _opened(daily, tmp_path / "new.db", recovery_key=new_key)
    with pytest.raises(backup_cipher.CopyRefused):
        _opened(daily, tmp_path / "old.db", recovery_key=old_key)


def test_a_folder_not_made_yet_is_no_reason_to_wait(tmp_path: Path) -> None:
    """The lock is the folder's: a seal of a backups folder that does not exist yet walks nothing."""
    assert backup_cipher.seal_plain_copies(tmp_path / "not-there", secret_key=KEY, recovery_public=None) == []
