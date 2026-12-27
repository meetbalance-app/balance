"""The copy a deleting step takes first (#1289, #1706): beside the database, whole, named by its tag."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.services import backup_cipher
from app.services.database_backup import copy_database_aside


def test_a_file_database_is_copied_whole_beside_itself(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.db"
    with sqlite3.connect(ledger) as db:
        db.execute("CREATE TABLE t (x INTEGER)")
        db.execute("INSERT INTO t VALUES (42)")

    copy = copy_database_aside("pre-account-reset", f"sqlite+aiosqlite:///{ledger}")

    assert copy is not None
    assert copy.parent == tmp_path / "backups" / "manual"
    assert copy.name.startswith("ledger.db.pre-account-reset.") and copy.name.endswith(".bak")
    # Encrypted since #2081: the server's key gives the copy back.
    with backup_cipher.opened(copy, secret_key=get_settings().SECRET_KEY) as plain, sqlite3.connect(plain) as db:
        assert db.execute("SELECT x FROM t").fetchall() == [(42,)]


def test_a_database_that_is_not_a_file_gives_no_copy(tmp_path: Path) -> None:
    assert copy_database_aside("pre-account-reset", "sqlite+aiosqlite:///:memory:") is None
    assert copy_database_aside("pre-account-reset", f"sqlite+aiosqlite:///{tmp_path}/absent.db") is None


# ── The folder is pruned, as the daily snapshots are (#1998) ─────────────────────────────────────
# `backups/manual` grew by a whole copy of the ledger at every reset and every repair, and nothing
# removed one. It keeps the newest `AUTO_BACKUP_RETAIN_DAYS` copies of its database now, as
# `backups/auto` does, and always the newest of each tag: a repair's copy, taken by
# `scripts/_repair_backup.py`, is the way back from that repair however many resets came after.


def _ledger(tmp_path: Path) -> Path:
    ledger = tmp_path / "ledger.db"
    with sqlite3.connect(ledger) as db:
        db.execute("CREATE TABLE t (x INTEGER)")
    return ledger


def test_the_manual_copies_are_pruned_and_the_newest_of_each_tag_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "AUTO_BACKUP_RETAIN_DAYS", 2)
    ledger = _ledger(tmp_path)
    folder = tmp_path / "backups" / "manual"
    folder.mkdir(parents=True)
    older = [
        "ledger.db.stamphash.20250101_090000.bak",
        "ledger.db.stamphash.20250102_090000.bak",
        "ledger.db.pre-reset-all.20250103_090000.bak",
        "ledger.db.pre-account-reset.20260101_090000.bak",
        "ledger.db.pre-account-reset.20260102_090000.bak",
        "ledger.db.pre-account-reset.20260103_090000.bak",
    ]
    for name in older:
        (folder / name).write_bytes(b"copy")
    # Another database's copies and a file of the operator's own are not this database's to prune.
    (folder / "review.db.pre-account-reset.20200101_090000.bak").write_bytes(b"copy")
    (folder / "notes.txt").write_text("mine")

    copy = copy_database_aside("pre-account-reset", f"sqlite+aiosqlite:///{ledger}")

    assert copy is not None and copy.exists()
    assert sorted(path.name for path in folder.iterdir()) == sorted(
        [
            copy.name,
            "ledger.db.pre-account-reset.20260103_090000.bak",
            "ledger.db.pre-reset-all.20250103_090000.bak",
            "ledger.db.stamphash.20250102_090000.bak",
            "review.db.pre-account-reset.20200101_090000.bak",
            "notes.txt",
        ]
    )


def test_a_folder_within_the_bound_loses_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "AUTO_BACKUP_RETAIN_DAYS", 7)
    ledger = _ledger(tmp_path)
    folder = tmp_path / "backups" / "manual"
    folder.mkdir(parents=True)
    kept = [f"ledger.db.pre-account-reset.2026010{day}_090000.bak" for day in range(1, 6)]
    for name in kept:
        (folder / name).write_bytes(b"copy")

    copy = copy_database_aside("pre-account-reset", f"sqlite+aiosqlite:///{ledger}")

    assert copy is not None
    assert sorted(path.name for path in folder.iterdir()) == sorted([*kept, copy.name])


def test_a_repairs_copy_prunes_the_folder_too(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts._repair_backup import take_repair_backup

    monkeypatch.setattr(get_settings(), "AUTO_BACKUP_RETAIN_DAYS", 1)
    ledger = _ledger(tmp_path)
    folder = tmp_path / "backups" / "manual"
    folder.mkdir(parents=True)
    (folder / "ledger.db.pre-account-reset.20260101_090000.bak").write_bytes(b"copy")
    (folder / "ledger.db.stamphash.20250101_090000.bak").write_bytes(b"copy")

    copy = take_repair_backup(f"sqlite+aiosqlite:///{ledger}", "stamphash")

    assert copy is not None
    assert sorted(path.name for path in folder.iterdir()) == sorted(
        [copy.name, "ledger.db.pre-account-reset.20260101_090000.bak"]
    )
