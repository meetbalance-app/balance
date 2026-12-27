"""The stamp a memo of the ledger is filed under: good through any idle, never past a write (#2827, F2).

The memos of the first screen (the recurring detection, the questions strip) expired ten minutes
after they were made, whatever happened meanwhile, so every first read after ten idle minutes
worked them out again, although nothing had been written: +1.8 s on the first screen of an
invented 5-year ledger. They are filed under this stamp instead, and one is good for exactly as
long as the stamp has not moved.

THE STAMP MOVES ON EVERY COMMIT THAT CAN CHANGE WHAT A MEMO READS:

- `own`: a commit of this process that wrote. Every statement the engine runs is read for its verb
  (`before_cursor_execute`, so the ORM, Core and raw SQL alike); an INSERT, UPDATE, DELETE or
  REPLACE, and any statement this does not know to be a read, marks the connection as holding a
  write, and the commit counts it. The one exception is a write whose target is a table on
  `NO_MEMO_READS` — the session touch every signed-in read makes — which no memo reads.
- `foreign`: a commit this process did not make (a maintenance script, a second process, a restore
  that writes into the file), or the file replaced under its path. One connection of its own per
  database file, which never writes, reads `PRAGMA data_version`, which SQLite changes whenever a
  connection other than the one reading it has committed. Each commit of this process that wrote
  is bracketed: the committing connection's own data_version (which moves only for another
  connection's commit), the watch, the commit, the watch, the connection's own data_version again.
  Before the commit the connection holds the write lock, so nobody else can commit; after it, another
  commit either moves the last read or lands past the watch's, where the next stamp sees it. What the bracket cannot
  account for — a change the watch sees outside one, another commit inside one, a read that
  fails — moves `foreign`. That may over-count, never under-count. The process's own brackets run one
  at a time (#2973, `_Watch.bracket`): two commits of its own at once, two parts of one bundle each
  touching the session, each saw the other's commit inside its bracket and moved `foreign` twice.

A SESSION HOLDING A WRITE IT HAS NOT COMMITTED reads rows the next request may never see: it
neither reads a memo nor fills one (`PENDING`). Nor does A CONNECTION ON ANOTHER FILE THAN THE WATCH'S
(#2997): a restore puts a new file in the path while a request still holds a connection the pool's
dispose cannot close, which goes on reading the old file; the watch moves `foreign` for the new one,
and a memo that connection filed under it served the pre-restore figure until the next write. Each
connection notes the file it opened (the path's identity before the open and after it, `_FILE`; None
when the two differ), and the stamp is given only where that is the file the watch reads, compared
under the watch's lock in the same step that reads the stamp. The identity is the connection's, not
the stamp's: the watch's own identity already moves the stamp, and that is what the old connection
filed under. A database this cannot watch (in memory, another
engine than SQLite, a file it cannot open) gives None, and the memo keeps its clock.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import sqlite3
import threading
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Final, Literal, NamedTuple

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.util.concurrency import await_only, in_greenlet

logger = logging.getLogger(__name__)

#: Tables no memo reads, written by reads that change nothing a memo is made of. A trigger on one of
#: them would write elsewhere: `test_memos_keep_through_idle.py` holds that none has one.
NO_MEMO_READS: Final = frozenset({"auth_sessions"})
PENDING: Final = "pending"

_WROTE: Final = "write_stamp.wrote"  # on the pooled connection's info: "memo" or "other"
_FILE: Final = "write_stamp.file"  # on the pooled connection's info: the file it opened, or None
_LEADING = re.compile(r"^(?:\s+|--[^\n]*(?:\n|$)|/\*.*?\*/)*", re.S)
_TARGET = re.compile(
    r"(?:insert|replace)\s+(?:or\s+\w+\s+)?into\s+[\"`\[]?(\w+)"
    r"|update\s+(?:or\s+\w+\s+)?[\"`\[]?(\w+)"
    r"|delete\s+from\s+[\"`\[]?(\w+)",
    re.I,
)
_DML = re.compile(r"\b(?:insert|update|delete|replace)\b", re.I)
_CONTROL: Final = frozenset({"begin", "commit", "end", "rollback", "savepoint", "release"})
_PRAGMA = re.compile(r"pragma\s+(?:\w+\.)?(\w+)\s*([=(])?", re.I)
#: Pragmas that change no row, set or not: the connection's own settings, the schema's reads, the
#: checks and a checkpoint (which moves the watch, so it costs a memo at most). Any other pragma
#: given a value counts as a write.
_PRAGMAS_THAT_CHANGE_NO_ROW: Final = frozenset(
    {
        "analysis_limit",
        "automatic_index",
        "busy_timeout",
        "cache_size",
        "cache_spill",
        "data_version",
        "database_list",
        "defer_foreign_keys",
        "foreign_key_check",
        "foreign_key_list",
        "foreign_keys",
        "index_info",
        "index_list",
        "index_xinfo",
        "integrity_check",
        "journal_mode",
        "mmap_size",
        "query_only",
        "quick_check",
        "recursive_triggers",
        "synchronous",
        "table_info",
        "table_xinfo",
        "temp_store",
        "wal_autocheckpoint",
        "wal_checkpoint",
    }
)


class Stamp(NamedTuple):
    own: int
    foreign: int


def _write_kind(statement: str) -> Literal["memo", "other"] | None:
    """None for a read; "other" for a write only to a table no memo reads; "memo" for any other write."""
    leading = _LEADING.match(statement)
    body = statement[leading.end() :] if leading is not None else statement
    verb = body[:12].split(None, 1)[0].lower() if body.strip() else ""
    if verb in ("select", "explain") or verb in _CONTROL:
        return None
    if verb == "pragma":
        pragma = _PRAGMA.match(body)
        if pragma is None:
            return "memo"
        name, given = pragma.group(1).lower(), pragma.group(2)
        return None if given is None or name in _PRAGMAS_THAT_CHANGE_NO_ROW else "memo"
    if verb == "with":
        return "memo" if _DML.search(body) else None
    target = _TARGET.match(body)
    if target is not None:
        table = next(name for name in target.groups() if name)
        return "other" if table.lower() in NO_MEMO_READS else "memo"
    return "memo"


_NO_FILE: Final = (-1, -1)  # nothing under the path yet: the open that follows creates the file


def _identity(path: str) -> tuple[int, int] | None:
    """The file under `path` (device, inode), `_NO_FILE` for none; None when it cannot be read."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return _NO_FILE
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


_ANY_FILE: Final = object()  # `_Watch.stamp` asked without a connection's file


class _Watch:
    """The watch on one database file, and its two counts."""

    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.Lock()
        # One bracket at a time (#2973), see `bracket()`.
        self._thread_bracket = threading.Lock()
        self._loop_brackets: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
            weakref.WeakKeyDictionary()
        )
        self.own = 0
        self.foreign = 0
        self.conn: sqlite3.Connection | None = None
        self.ident: tuple[int, int] | None = None
        self.baseline: int | None = None

    def _version(self) -> int | None:
        """The watch's data_version, reopening it when the file under the path is another one."""
        try:
            st = os.stat(self.path)
            ident: tuple[int, int] | None = (st.st_dev, st.st_ino)
            if self.conn is None or ident != self.ident:
                if self.conn is not None:
                    self.conn.close()
                    self.foreign += 1  # the file was replaced: whatever it holds is new
                # timeout=0: the watch is read on the event loop, so it never waits for a lock; a read
                # it cannot make at once moves `foreign` instead.
                self.conn = sqlite3.connect(
                    self.path, timeout=0, check_same_thread=False, isolation_level=None
                )
                self.conn.execute("PRAGMA query_only = 1")
                self.ident = ident
            version = self.conn.execute("PRAGMA data_version").fetchone()[0]
            return int(version)
        except (OSError, sqlite3.Error) as exc:
            logger.warning(
                "write stamp: the watch on the database could not be read: %s", type(exc).__name__
            )
            if self.conn is not None:
                self.conn.close()
            self.conn = None
            self.ident = None
            self.baseline = None
            return None

    def loop_bracket(self) -> asyncio.Lock:
        """The running loop's lock for this file's brackets (`bracket()`), which `memo_stamp` holds too."""
        loop = asyncio.get_running_loop()
        lock = self._loop_brackets.get(loop)
        if lock is None:
            lock = self._loop_brackets[loop] = asyncio.Lock()
        return lock

    @contextmanager
    def bracket(self) -> Iterator[None]:
        """Hold this file's bracket for one commit of this process. An async engine commits on the
        loop's thread and the bracket yields at each round trip, so a thread lock there would stop the
        loop: it takes the loop's lock (`await_only`); a synchronous engine takes a thread lock.
        Rules: docs/rules/backend-architecture.md, "memos keep until a write"."""
        if in_greenlet():
            lock = self.loop_bracket()
            await_only(lock.acquire())
            try:
                yield
            finally:
                lock.release()
        else:
            with self._thread_bracket:
                yield

    def stamp(self, opened: object = _ANY_FILE) -> Stamp | None | Literal["pending"]:
        """The stamp now; `PENDING` when `opened`, the file a connection opened, is not the watch's."""
        with self.lock:
            version = self._version()
            if version is None:
                self.foreign += 1
                self.baseline = None
                return None
            if version != self.baseline:
                self.foreign += 1
                self.baseline = version
            if opened is not _ANY_FILE and (opened is None or opened != self.ident):
                return PENDING
            return Stamp(self.own, self.foreign)

    def before_commit(self) -> int | None:
        with self.lock:
            return self._version()

    def after_commit(self) -> int | None:
        with self.lock:
            return self._version()

    def settle(self, before: int | None, after: int | None, clean: bool, memo_write: bool) -> None:
        """Close the bracket. `after` was read BEFORE the committing connection's own second read, so a
        commit of another connection after it either moved that read (`clean` is False) or lands
        past `after`, where the next stamp sees it."""
        with self.lock:
            if memo_write:
                self.own += 1
            if before is None or after is None or before != self.baseline or not clean:
                self.foreign += 1
            self.baseline = after


_watches: dict[str, _Watch] = {}


def release(path: str | os.PathLike[str]) -> None:
    """Close the watch's own connection on the file now at `path` (#3009): a restore asks whether
    anything else has that file open, and the watch would answer for it. The next stamp reopens it
    and counts the gap as foreign, so no memo outlives it."""
    try:
        here = os.stat(path)
    except OSError:
        return
    for the_watch in list(_watches.values()):
        with the_watch.lock:
            if the_watch.conn is None or the_watch.ident != (here.st_dev, here.st_ino):
                continue
            the_watch.conn.close()
            the_watch.conn = None
            the_watch.ident = None
            the_watch.baseline = None


def _info(fairy: Any) -> dict[Any, Any] | None:
    """The pooled connection's info; None for the bare connection the engine's first connect hands
    the dialect (nothing is written on it before the pool has it)."""
    try:
        info = fairy.info
    except (AttributeError, NotImplementedError):
        return None
    return info if isinstance(info, dict) else None


def _own_version(fairy: Any) -> int | None:
    try:
        cursor = fairy.cursor()
        try:
            cursor.execute("PRAGMA data_version")
            row = cursor.fetchone()
        finally:
            cursor.close()
        return int(row[0])
    except Exception:  # noqa: BLE001 - an unreadable version only makes the bracket unclean
        return None


def watch(engine: AsyncEngine) -> None:
    """Watch `engine`'s database file. A database in memory or another engine is not watched."""
    url = engine.url
    database = url.database
    if not url.drivername.startswith("sqlite") or database in (None, "", ":memory:"):
        return
    if url.query.get("mode") == "memory" or database is None:
        return
    path = os.path.abspath(database)
    sync_engine = engine.sync_engine
    if sync_engine.dialect.__dict__.get("_write_stamp_path"):
        return
    the_watch = _watches.setdefault(path, _Watch(path))
    dialect: Any = sync_engine.dialect
    # The dialect's own two, kept on it and looked up at each call (a test slips a write behind one).
    # Instance attributes: the engine's own dialect, which its pool's reset uses too; other engines keep theirs.
    dialect._write_stamp_commit = dialect.do_commit
    dialect._write_stamp_rollback = dialect.do_rollback

    def note_statement(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        kind = _write_kind(statement)
        if kind is None:
            return
        info = _conn.connection.info
        if info.get(_WROTE) != "memo":
            info[_WROTE] = kind

    def file_before(_dialect: Any, record: Any, _cargs: Any, _cparams: Any) -> None:
        if record is not None:
            record.info[_FILE] = _identity(path)

    def file_after(_dbapi_conn: Any, record: Any) -> None:
        # The open lies between the two looks: the same file at both is the file it opened, and no
        # file before it is the one the open created (a restore swaps a file that is there). A swap
        # between them leaves None, and the connection neither reads a memo nor files one.
        before = record.info.get(_FILE)
        after = _identity(path)
        known = before is not None and after not in (None, _NO_FILE) and before in (after, _NO_FILE)
        record.info[_FILE] = after if known else None

    def do_commit(fairy: Any) -> None:
        info = _info(fairy)
        if info is None or info.get(_WROTE) is None:
            dialect._write_stamp_commit(fairy)
            return
        # The order is the bracket: the connection's own version, the watch, the commit, the watch,
        # the connection's own version. Under the write lock nobody else commits before the commit;
        # after it, a commit of another connection either lands before the second own read (which it
        # moves) or after the watch's second read (which the next stamp sees). The mark comes off
        # inside the bracket (#2997): a commit cancelled while it waits for one still holds its write.
        with the_watch.bracket():
            wrote = info.pop(_WROTE)
            mine_before = _own_version(fairy)
            before = the_watch.before_commit()
            committed = False
            try:
                dialect._write_stamp_commit(fairy)
                committed = True
            finally:
                if committed:
                    after = the_watch.after_commit()
                    mine_after = _own_version(fairy)
                    clean = mine_before is not None and mine_before == mine_after
                    the_watch.settle(before, after, clean, wrote == "memo")
                else:
                    info[_WROTE] = wrote  # still open: a retry of the commit is counted

    def do_rollback(fairy: Any) -> None:
        info = _info(fairy)
        if info is not None:
            info.pop(_WROTE, None)
        dialect._write_stamp_rollback(fairy)

    dialect.do_commit = do_commit
    dialect.do_rollback = do_rollback
    dialect._write_stamp_path = path
    event.listen(sync_engine, "before_cursor_execute", note_statement)
    event.listen(sync_engine, "do_connect", file_before)
    event.listen(sync_engine, "connect", file_after)


def watches(engine: AsyncEngine) -> bool:
    """Whether `engine`'s database is watched, asked without a connection."""
    return engine.sync_engine.dialect.__dict__.get("_write_stamp_path") in _watches


async def memo_stamp(session: AsyncSession) -> Stamp | None | Literal["pending"]:
    """The stamp to file a memo under and to check one against, read BEFORE the memo's rows.

    `PENDING`: the session holds a write it has not committed, or its connection reads another file
    than the watch (#2997); neither read nor fill a memo.
    None: the database is not watched; the memo keeps its clock."""
    conn = await session.connection()
    sync_conn = conn.sync_connection
    if sync_conn is None:  # pragma: no cover - an AsyncConnection of a session is always started
        return None
    info = sync_conn.connection.info
    if info.get(_WROTE) == "memo":
        return PENDING
    path = getattr(sync_conn.engine.dialect, "_write_stamp_path", None)
    the_watch = _watches.get(path) if path else None
    if the_watch is None:
        return None
    # Never inside a bracket of this loop, which would count its commit twice (#2973).
    async with the_watch.loop_bracket():
        return the_watch.stamp(info.get(_FILE))
