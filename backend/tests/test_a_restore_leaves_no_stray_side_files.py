"""#2998: a connection opened on the database's path between the moment `_apply_restore` moves the
live WAL/SHM aside and the swap made side files of its own beside the path. Once the restored copy
was in place they sat beside a database they were not made for, and a log another process had
written into them was replayed onto the restored copy.

Each case opens the intruding connection right before the swap and then reads the database the way
the request's own activity row and the next request do: through a connection opened after it."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint


@pytest.fixture(autouse=True)
def _barriers() -> Iterator[None]:
    """`_apply_restore` keeps its barrier open until the restart; the test closes it."""

    def _close_all() -> None:
        while system_endpoint._replaced:
            with contextlib.suppress(sqlite3.ProgrammingError):
                system_endpoint._replaced.pop().close()
        while system_endpoint._fenced:
            os.close(system_endpoint._fenced.pop())

    _close_all()
    yield
    _close_all()


def _ledger(path: Path, marker: str, rows: int) -> Path:
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE t (x TEXT)")
        db.executemany("INSERT INTO t VALUES (?)", [(f"{marker}-{n}",) for n in range(rows)])
    return path


def _live_in_wal(tmp_path: Path) -> tuple[Path, sqlite3.Connection]:
    """The live database as the app holds it: WAL mode, a pooled connection open, writes in the log."""
    live = _ledger(tmp_path / "balance.db", "live", 50)
    pooled = sqlite3.connect(str(live), timeout=0.2)
    pooled.execute("PRAGMA journal_mode = wal")
    pooled.execute("PRAGMA wal_autocheckpoint = 0")
    pooled.execute("INSERT INTO t VALUES ('live-in-the-log')")
    pooled.commit()
    assert live.with_name("balance.db-wal").stat().st_size > 0
    return live, pooled


def _side_files(live: Path) -> set[int]:
    """The inodes of the WAL/SHM beside `live` now."""
    sides = (live.with_name(live.name + suffix) for suffix in ("-wal", "-shm"))
    return {side.stat().st_ino for side in sides if side.exists()}


def _intrude_before_the_swap(
    monkeypatch: pytest.MonkeyPatch, live: Path, candidate: Path, intrude: Callable[[], str]
) -> tuple[list[str], set[int]]:
    """Run `intrude` once, right after the WAL/SHM went aside (the last of them), and note the side
    files it left beside the live file."""
    swap, seen, strays = os.replace, list[str](), set[int]()

    def replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        swap(src, dst)
        if Path(src).name.endswith("-shm") and not seen:
            seen.append(intrude())
            strays.update(_side_files(live))

    monkeypatch.setattr(system_endpoint.os, "replace", replace)
    return seen, strays


_OTHER_PROCESS = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1], timeout=0.2)
try:
    db.execute("SELECT count(*) FROM t").fetchone()
    db.execute("INSERT INTO t VALUES ('written-in-between')")
    db.execute("DELETE FROM t WHERE x LIKE 'live-%'")
    db.commit()
    print("committed")
except sqlite3.Error as error:
    print(f"refused: {error}")
finally:
    db.close()
"""


def _other_process(live: Path) -> str:
    done = subprocess.run(  # noqa: S603 — this interpreter, a fixed script
        [sys.executable, "-c", _OTHER_PROCESS, str(live)], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def _after_the_restart(live: Path) -> tuple[list[str], str]:
    """What a connection opened after the swap reads: every row and the integrity check."""
    db = sqlite3.connect(str(live), timeout=1)
    try:
        rows = [row[0] for row in db.execute("SELECT x FROM t ORDER BY rowid")]
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        db.execute("INSERT INTO t VALUES ('after')")
        db.commit()
    finally:
        db.close()
    return rows, integrity


def _restored_rows() -> list[str]:
    return [f"restored-{n}" for n in range(3)]


def test_another_process_writing_in_between_does_not_reach_the_restored_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process (a CLI, a sqlite3 shell) does not share this process' locks: it sees a WAL and
    an SHM of its own at the path, no writer in them, and commits. Its log is the old database's."""
    live, pooled = _live_in_wal(tmp_path)
    candidate = _ledger(tmp_path / ".restore-upload.sqlite", "restored", 3)

    def other_process() -> str:
        return _other_process(live)

    seen, strays = _intrude_before_the_swap(monkeypatch, live, candidate, other_process)
    try:
        system_endpoint._apply_restore(candidate, live)
        monkeypatch.undo()
        rows, integrity = _after_the_restart(live)
    finally:
        pooled.close()

    assert seen == ["refused: database is locked"], seen
    assert not strays, "another process made side files of its own"
    assert integrity == "ok"
    assert rows == _restored_rows(), (seen, rows)


def test_a_connection_of_this_process_opened_in_between_leaves_the_restored_copy_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A new pooled connection of the app itself, opened in between and kept open over the swap,
    tries a write: the barrier holds it off, and the restored copy reads as it was uploaded."""
    live, pooled = _live_in_wal(tmp_path)
    candidate = _ledger(tmp_path / ".restore-upload.sqlite", "restored", 3)
    opened: list[sqlite3.Connection] = []

    def this_process() -> str:
        db = sqlite3.connect(str(live), timeout=0.2)
        opened.append(db)
        try:
            db.execute("SELECT count(*) FROM t").fetchone()
            db.execute("INSERT INTO t VALUES ('written-in-between')")
            db.commit()
        except sqlite3.Error as error:
            db.rollback()
            return f"refused: {error}"
        return "committed"

    seen, strays = _intrude_before_the_swap(monkeypatch, live, candidate, this_process)
    try:
        system_endpoint._apply_restore(candidate, live)
        monkeypatch.undo()
        left = _side_files(live)
        rows, integrity = _after_the_restart(live)
    finally:
        for db in opened:
            db.close()
        pooled.close()

    assert len(seen) == 1 and seen[0].startswith("refused"), seen
    assert not left & strays, "a side file of the live file stayed beside the restored copy"
    assert integrity == "ok"
    assert rows == _restored_rows(), (seen, rows)


def test_a_swap_that_fails_lets_other_processes_back_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A swap that fails lets go of the fence with the barrier: the live database takes another
    process' write again, and its own log is back."""
    live, pooled = _live_in_wal(tmp_path)
    candidate = _ledger(tmp_path / ".restore-upload.sqlite", "restored", 3)
    swap = os.replace

    def refused(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        if Path(src) == candidate:
            raise OSError("the swap failed")
        swap(src, dst)

    monkeypatch.setattr(system_endpoint.os, "replace", refused)
    try:
        with pytest.raises(OSError, match="the swap failed"):
            system_endpoint._apply_restore(candidate, live)
        monkeypatch.undo()
        outcome = _other_process(live)
    finally:
        pooled.close()

    assert outcome == "committed"
    with contextlib.closing(sqlite3.connect(str(live))) as db:
        rows = [row[0] for row in db.execute("SELECT x FROM t ORDER BY rowid")]
    assert rows == ["written-in-between"], rows
