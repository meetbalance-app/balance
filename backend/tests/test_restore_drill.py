from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import pytest

from app.services import backup_cipher
from scripts.restore_drill import run_restore_drill


def test_restore_drill_accepts_current_categories_schema(tmp_path) -> None:
    db_path = tmp_path / "balance.db"
    report_path = tmp_path / "restore_report.json"

    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE categories (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            color TEXT,
            monthly_budget REAL NOT NULL DEFAULT 0,
            icon TEXT,
            is_system INTEGER NOT NULL DEFAULT 0,
            rollover_enabled INTEGER NOT NULL DEFAULT 0,
            is_excluded_from_cashflow INTEGER NOT NULL DEFAULT 0,
            is_archived INTEGER NOT NULL DEFAULT 0,
            parent_id TEXT
        );

        CREATE TABLE accounts (id TEXT PRIMARY KEY);
        CREATE TABLE transactions (id TEXT PRIMARY KEY);
        CREATE TABLE rules (id TEXT PRIMARY KEY);
        CREATE TABLE net_worth_snapshots (id INTEGER PRIMARY KEY);

        INSERT INTO categories (
            id,
            name,
            color,
            monthly_budget,
            icon,
            is_system,
            rollover_enabled,
            is_excluded_from_cashflow,
            is_archived,
            parent_id
        ) VALUES (
            'cat_test',
            'Test',
            '#000000',
            0.0,
            'dot',
            0,
            0,
            0,
            0,
            NULL
        );
        """
    )
    conn.commit()
    conn.close()

    report = run_restore_drill(db_path, report_path)

    assert report.status == "ok"
    assert report.source_counts["categories"] == 1
    assert report.restored_counts["categories"] == 1


# ── An encrypted copy (#2081, acceptance 4) ───────────────────────────────────────────────────
# The copies the drill reads are encrypted. It opens one with the server's key as its first copy,
# beside it rather than in /tmp, and leaves no unencrypted file behind; one that does not open is a
# drill that failed, which the dashboard shows as a backup that does not restore.

KEY = os.environ["SECRET_KEY"]  # the suite's own (conftest)


def _core_ledger(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        for table in ("accounts", "categories", "transactions", "rules", "net_worth_snapshots"):
            conn.execute(f"CREATE TABLE {table} (id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO accounts VALUES (1)")
    return path


def _plaintext_left(root: Path, *besides: Path) -> list[str]:
    return [
        str(p) for p in root.rglob("*")
        if p.is_file() and p not in besides and p.read_bytes().startswith(b"SQLite format 3")
    ]


def test_an_encrypted_copy_is_drilled_and_leaves_no_plaintext(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", KEY)
    live = _core_ledger(tmp_path / "data" / "balance.db")
    copy = tmp_path / "data" / "backups" / "auto" / "balance_20261006.db"
    copy.parent.mkdir(parents=True)
    backup_cipher.snapshot(live, copy, secret_key=KEY)

    report = run_restore_drill(copy, tmp_path / "logs" / "restore_report.json")  # the installation's key

    assert (report.status, report.integrity_check) == ("ok", "ok")
    assert report.restored_counts["accounts"] == 1
    assert report.source_db == str(copy)
    assert _plaintext_left(tmp_path, live) == []
    assert sorted(p.name for p in copy.parent.iterdir()) == [copy.name]


def test_a_copy_this_key_does_not_open_is_a_failed_drill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", KEY)
    live = _core_ledger(tmp_path / "data" / "balance.db")
    copy = tmp_path / "data" / "backups" / "auto" / "balance_20261006.db"
    copy.parent.mkdir(parents=True)
    backup_cipher.snapshot(live, copy, secret_key="another server's key " * 3)

    report = run_restore_drill(copy, tmp_path / "logs" / "restore_report.json", tmp_path / "work")

    assert report.status == "failed"
    assert report.integrity_check.startswith("does not open")
    assert _plaintext_left(tmp_path, live) == []


# ── A plain source drills beside itself too (#2171, item 1) ────────────────────────────────────
# A CLI drill of the live database (no --db-path, no work directory) copied the plaintext ledger
# twice into the system's temporary directory; only an encrypted copy was opened beside itself.


def test_a_plain_source_is_drilled_beside_itself_never_in_the_temporary_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scripts.restore_drill as drill

    live = _core_ledger(tmp_path / "data" / "balance.db")
    made: list[Path] = []
    real = drill.TemporaryDirectory

    def recorded(**kwargs: Any) -> TemporaryDirectory[str]:
        held = real(**kwargs)
        made.append(Path(held.name))
        return held

    monkeypatch.setattr(drill, "TemporaryDirectory", recorded)
    system_tmp = tmp_path / "system-tmp"
    system_tmp.mkdir()
    monkeypatch.setattr("tempfile.tempdir", str(system_tmp))

    report = run_restore_drill(live, tmp_path / "logs" / "restore_report.json")

    assert (report.status, report.restored_counts["accounts"]) == ("ok", 1)
    assert [path.parent for path in made] == [live.parent]
    assert list(system_tmp.iterdir()) == []
    assert sorted(p.name for p in live.parent.iterdir()) == [live.name]
