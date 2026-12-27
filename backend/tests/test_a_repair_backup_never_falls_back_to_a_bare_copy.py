"""A repair's backup of a database it cannot copy whole is refused, never a bare copy (#1984).

WHAT WAS WRONG. `take_repair_backup` copies the ledger with SQLite's online backup, which reads a
consistent snapshot under WAL. On any `DatabaseError` it fell back to `shutil.copyfile`: a database
that was busy ("database is locked" is one) or that the backup could not read was copied as a bare
main file, without the pages still in its write-ahead log, and the repair went on as if it held a
backup. Only a file that is no database at all (a test's placeholder) may be copied as it is.

WHAT THESE PIN. A file with SQLite's header that the backup cannot read raises, and so does a WAL
database whose backup is refused; neither leaves a copy behind to be mistaken for one.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.services import backup_cipher
from scripts import _repair_backup

_HEADER = b"SQLite format 3\x00"


def _copies(tmp_path: Path) -> list[Path]:
    folder = tmp_path / "backups" / "manual"
    return sorted(folder.iterdir()) if folder.exists() else []


def test_a_database_the_backup_cannot_read_is_refused(tmp_path: Path) -> None:
    """SQLite's header and nothing it can read: the backup raises "file is not a database", and the
    raw bytes are no backup of a ledger."""
    database = tmp_path / "balance.db"
    database.write_bytes(_HEADER + b"\xff" * 200)

    with pytest.raises(sqlite3.DatabaseError):
        _repair_backup.take_repair_backup(f"sqlite:///{database}", "test")

    assert _copies(tmp_path) == []


def test_a_wal_database_whose_backup_is_refused_is_not_copied_bare(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A live ledger under WAL, a row still in its log, and a backup refused as a busy database is:
    the bare main file would miss that row, so nothing is copied and the refusal stands."""
    database = tmp_path / "balance.db"
    writer = sqlite3.connect(database)
    writer.execute("PRAGMA journal_mode=WAL")
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.execute("CREATE TABLE ledger (amount REAL)")
    writer.execute("INSERT INTO ledger VALUES (12.5)")
    writer.commit()
    assert Path(f"{database}-wal").stat().st_size > 0

    class _Busy:
        def execute(self, *_args: object) -> None:
            raise sqlite3.OperationalError("database is locked")

        def close(self) -> None:
            return None

    # The copy is made through SQLite in `backup_cipher` since #2081; that is where the database is busy.
    monkeypatch.setattr(
        backup_cipher,
        "sqlite3",
        SimpleNamespace(connect=lambda *_args, **_kw: _Busy(), Error=sqlite3.Error),
    )
    try:
        with pytest.raises(sqlite3.OperationalError):
            _repair_backup.take_repair_backup(f"sqlite:///{database}", "test")
    finally:
        writer.close()

    assert _copies(tmp_path) == []


def test_a_file_that_is_no_database_is_still_copied_as_it_is(tmp_path: Path) -> None:
    """The control: a placeholder carries no header and no log, and its copy is whole: its bytes,
    encrypted as every copy is since #2081."""
    database = tmp_path / "balance.db"
    database.write_bytes(b"placeholder")

    copy = _repair_backup.take_repair_backup(f"sqlite:///{database}", "test")

    assert copy is not None and copy.read_bytes() != b"placeholder"
    backup_cipher.decrypt_file(copy, tmp_path / "opened", secret_key=get_settings().SECRET_KEY)
    assert (tmp_path / "opened").read_bytes() == b"placeholder"
