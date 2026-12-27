"""The maintenance scripts read a database without leaving files beside it (#2111, item 3).

A WAL database opened with plain `mode=ro` creates its `-wal` and `-shm` beside it when they are not
there, and a pair made by root beside the live database is one the service cannot open. The rule
`money_parity.copy_database` already follows: `immutable` when no `-wal` lies beside the file, and
that `-wal` looked for beside the file a symlink points at, not beside the link.
"""

from __future__ import annotations

import sqlite3
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts import (
    benchmark_recategorize,
    measure_stand_spread,
    rehearse_money_migration,
    scan_split_integrity,
    verify_money_migration,
)


def _wal_database(path: Path) -> Path:
    """A WAL database holding the tables the scripts read, closed, so no `-wal` lies beside it."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(
        "CREATE TABLE accounts (id TEXT, is_manual INTEGER, manual_account_kind TEXT);"
        "CREATE TABLE account_balance_snapshots (account_id TEXT, snapshot_date TEXT, balance REAL);"
        "CREATE TABLE categories (id TEXT);"
        "CREATE TABLE transactions (id TEXT, amount REAL, splits TEXT);"
        "CREATE TABLE marker (n INTEGER);"
    )
    conn.commit()
    conn.close()
    assert not Path(f"{path}-wal").exists()
    return path


def _read_benchmark(db: Path, tmp_path: Path) -> None:
    work = tmp_path / "work"
    work.mkdir()
    benchmark_recategorize.fresh_copy(db, work)


def _read_stand_spread(db: Path, _tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(measure_stand_spread, "DB_PATH", db)
    assert measure_stand_spread.main() == 0


def _read_split_scan(db: Path, _tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["scan_split_integrity", str(db)])
    assert scan_split_integrity.main() == 0


@pytest.mark.parametrize("reader", ["benchmark", "stand_spread", "split_scan"])
def test_a_script_leaves_no_wal_or_shm_beside_the_database_it_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader: str
) -> None:
    db = _wal_database(tmp_path / "balance.db")

    if reader == "benchmark":
        _read_benchmark(db, tmp_path)
    elif reader == "stand_spread":
        _read_stand_spread(db, tmp_path, monkeypatch)
    else:
        _read_split_scan(db, tmp_path, monkeypatch)

    assert not Path(f"{db}-wal").exists()
    assert not Path(f"{db}-shm").exists()


@pytest.fixture
def linked_live_database(tmp_path: Path) -> Iterator[Path]:
    """A link to a running database whose last three rows are still only in its `-wal`."""
    real_dir = tmp_path / "real"
    real_dir.mkdir()
    real = _wal_database(real_dir / "balance.db")
    writer = sqlite3.connect(real)
    writer.execute("PRAGMA wal_autocheckpoint=0")
    writer.executemany("INSERT INTO marker (n) VALUES (?)", [(1,), (2,), (3,)])
    writer.commit()
    assert Path(f"{real}-wal").exists()
    link = tmp_path / "link.db"
    link.symlink_to(real)
    try:
        yield link
    finally:
        writer.close()


def _markers(db: Path) -> int:
    with sqlite3.connect(db) as conn:
        return int(conn.execute("SELECT COUNT(*) FROM marker").fetchone()[0])


def test_the_verifier_reads_the_log_of_a_linked_database(linked_live_database: Path) -> None:
    engine = verify_money_migration.read_only_engine(linked_live_database)
    try:
        with engine.connect() as conn:
            count = conn.exec_driver_sql("SELECT COUNT(*) FROM marker").scalar_one()
    finally:
        engine.dispose()
    assert count == 3


def test_the_rehearsal_copies_the_log_of_a_linked_database(
    linked_live_database: Path, tmp_path: Path
) -> None:
    dest = tmp_path / "copy.db"
    rehearse_money_migration.copy_database(linked_live_database, dest)
    assert _markers(dest) == 3


def test_the_benchmark_copies_the_log_of_a_linked_database(
    linked_live_database: Path, tmp_path: Path
) -> None:
    work = tmp_path / "work"
    work.mkdir()
    assert _markers(benchmark_recategorize.fresh_copy(linked_live_database, work)) == 3
