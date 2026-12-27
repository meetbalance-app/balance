"""#3009: a process other than the backend that has the database open over a restore.

Its connection holds a file descriptor of the file the restore replaces, and SQLite finds a
database's log by name. One that has not read yet when the copy goes in, and reads after the
restart, reads the replaced file's pages through the restored copy's log and commits into that log:
the restored database then holds rows of the old one. A restore now waits a moment for such a
process to let go, and is refused while it does not.

One that had read before the swap keeps the old file's log; when it closes after the restart,
SQLite neither checkpoints nor deletes a log once its database has moved, so the restored copy's
log stays (the case #3009 feared). That is pinned below too."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import system as system_endpoint
from app.core import write_stamp
from tests.test_encrypted_restore_is_streamed import _accounts, _bkp, _left_beside, _restore
from tests.test_system_endpoints import _make_balance_db

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the lease and the fence are Linux's")

# Another process with a connection on the database: it answers each command on its own line.
_HOLDER = """
import sqlite3, sys
db = sqlite3.connect(sys.argv[1], timeout=0.2, isolation_level=None)
print("open", flush=True)
for line in sys.stdin:
    try:
        if line.startswith("read"):
            print(db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], flush=True)
        elif line.startswith("close"):
            db.close()
            print("closed", flush=True)
            break
    except sqlite3.Error as exc:
        print(type(exc).__name__, flush=True)
"""


class _Holder:
    def __init__(self, path: Path) -> None:
        self.proc = subprocess.Popen(  # noqa: S603 — this interpreter, a fixed script
            [sys.executable, "-c", _HOLDER, str(path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert self.say("") == "open"

    def say(self, command: str) -> str:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        if command:
            self.proc.stdin.write(command + "\n")
            self.proc.stdin.flush()
        return self.proc.stdout.readline().strip()

    def close(self) -> None:
        if self.proc.poll() is None:
            assert self.say("close") == "closed"
        self.proc.wait(timeout=10)


@pytest.fixture(autouse=True)
def _barriers() -> Iterator[None]:
    """`_apply_restore` keeps its barrier and its fence open until the restart; the test closes them."""

    def _close_all() -> None:
        while system_endpoint._replaced:
            with contextlib.suppress(sqlite3.ProgrammingError):
                system_endpoint._replaced.pop().close()
        while system_endpoint._fenced:
            os.close(system_endpoint._fenced.pop())

    _close_all()
    yield
    _close_all()


@pytest.fixture
def live_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    live = tmp_path / "live" / "balance.db"
    live.parent.mkdir()
    _make_balance_db(live, "014", account_rows=1)
    with contextlib.closing(sqlite3.connect(live)) as conn:
        conn.execute("PRAGMA journal_mode = wal")
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: live)
    monkeypatch.setattr(system_endpoint.shutil, "which", lambda _: None)
    monkeypatch.setattr(system_endpoint, "_OPEN_ELSEWHERE_WAIT_S", 0.5)
    return live


@pytest.fixture
def backup(tmp_path: Path) -> bytes:
    database = tmp_path / "backup.db"
    _make_balance_db(database, "014", account_rows=7)
    return _bkp(database)


@pytest.mark.asyncio
@pytest.mark.parametrize("has_read", [False, True], ids=["idle", "has-read"])
async def test_a_restore_is_refused_while_another_process_has_the_database_open(
    client: AsyncClient, live_db: Path, backup: bytes, has_read: bool
) -> None:
    holder = _Holder(live_db)
    try:
        if has_read:
            assert holder.say("read") == "1"
        resp = await _restore(client, backup)
        assert resp.status_code == 409, resp.text
        assert "open in another program" in resp.json()["detail"]
        # Nothing changed: the live database, and nothing left beside it but its own log.
        assert _accounts(live_db) == 1
        assert [n for n in _left_beside(live_db) if not n.startswith("balance.db-")] == []
        assert holder.say("read") == "1"
    finally:
        holder.close()


@pytest.mark.asyncio
async def test_a_restore_goes_on_once_the_other_process_lets_go(
    client: AsyncClient, live_db: Path, backup: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    holder = _Holder(live_db)
    looks = 0
    look = system_endpoint._open_elsewhere

    def open_elsewhere(path: Path) -> bool:
        nonlocal looks
        looks += 1
        if looks == 2:
            holder.close()
        return look(path)

    monkeypatch.setattr(system_endpoint, "_OPEN_ELSEWHERE_WAIT_S", 10.0)
    monkeypatch.setattr(system_endpoint, "_open_elsewhere", open_elsewhere)
    try:
        resp = await _restore(client, backup)
    finally:
        holder.close()

    assert resp.status_code == 202, resp.text
    assert looks == 2
    assert _accounts(live_db) == 7


def test_the_look_counts_only_other_openers_and_keeps_one_fd(live_db: Path) -> None:
    assert system_endpoint._open_elsewhere(live_db) is False
    assert system_endpoint._open_elsewhere(live_db) is False
    assert len(system_endpoint._fenced) == 1
    with contextlib.closing(sqlite3.connect(live_db)) as own:
        own.execute("SELECT 1 FROM accounts").fetchall()
        # this process' own connection counts as well: the caller disposes of its pool first
        assert system_endpoint._open_elsewhere(live_db) is True
    assert system_endpoint._open_elsewhere(live_db) is False
    assert len(system_endpoint._fenced) == 1


def test_the_write_stamp_watch_is_let_go_before_the_look(live_db: Path) -> None:
    """The backend's own watch on a database file stays open between writes; it is not another
    program, so it is closed before the look and reopened by the next stamp."""
    path = str(live_db)
    the_watch = write_stamp._watches.setdefault(path, write_stamp._Watch(path))
    try:
        assert the_watch.stamp() is not None
        assert system_endpoint._open_elsewhere(live_db) is True
        write_stamp.release(live_db)
        assert the_watch.conn is None
        assert system_endpoint._open_elsewhere(live_db) is False
        before = the_watch.foreign
        assert the_watch.stamp() is not None
        assert the_watch.foreign == before + 1  # the gap counts as a write of someone else
    finally:
        write_stamp.release(live_db)
        write_stamp._watches.pop(path, None)


def test_a_process_that_read_before_the_swap_leaves_the_restored_log_alone_when_it_closes(
    live_db: Path, tmp_path: Path
) -> None:
    """#3009 as filed: with the old file's log open across the swap and the restart, it closes
    while the restored database has frames in its log, and nobody else is left on the old file."""
    holder = _Holder(live_db)
    try:
        assert holder.say("read") == "1"
        candidate = live_db.with_name(".restore-upload.tmp")
        _make_balance_db(candidate, "014", account_rows=7)
        system_endpoint._apply_restore(candidate, live_db)
        # The restart: the barrier and the fence go with the old process.
        while system_endpoint._replaced:
            system_endpoint._replaced.pop().close()
        while system_endpoint._fenced:
            os.close(system_endpoint._fenced.pop())

        restarted = sqlite3.connect(str(live_db), isolation_level=None)
        try:
            restarted.execute("PRAGMA journal_mode = wal")
            restarted.execute("PRAGMA wal_autocheckpoint = 0")
            restarted.execute("DELETE FROM accounts WHERE rowid = (SELECT MIN(rowid) FROM accounts)")
            log = live_db.with_name("balance.db-wal")
            frames = log.stat()
            assert frames.st_size > 0

            holder.close()

            after = log.stat()
            assert (after.st_ino, after.st_size) == (frames.st_ino, frames.st_size)
            assert _accounts(live_db) == 6
        finally:
            restarted.close()
        assert _accounts(live_db) == 6
    finally:
        holder.close()
