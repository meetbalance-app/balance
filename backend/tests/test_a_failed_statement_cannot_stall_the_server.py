"""A statement that failed on a pooled connection must not freeze the event loop later (#2087).

The API fuzz of stop 16 answered 500 "database is locked" on four writes that had waited fifteen
seconds, and the backend's whole event loop stood still for those fifteen seconds. The cause: a
statement that fails leaves its sqlite3 cursor in a reference cycle (the exception's traceback), still
holding the statement, and only the garbage collector ends it, on whatever thread allocates at that
moment: the event loop's. Finalising the statement takes its connection's mutex. Under NullPool that
connection was closed and nobody held its mutex; a pooled one is back at work, and while its worker
thread waits on the write lock, it holds that mutex for up to the 15-second budget. The collector,
and with it the loop, waited that long; the coroutine that held the write lock could not commit, so
every waiting writer ran out its budget.

The engine `core/database.py` builds for a file replaces a connection on which a statement failed
when it comes back to the pool; the garbage statement then belongs to a closed connection.
"""
from __future__ import annotations

import asyncio
import gc
import sqlite3
import time
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core import database

pytestmark = pytest.mark.asyncio

#: How long the next session waits for the lock another writer holds.
WAIT_MS = 2000


async def _fail_once(engine: AsyncEngine, path: Path, failure: str) -> None:
    """One statement whose execute raises on the pool's one connection: a duplicate, as an import or a
    fuzzer sends; a parameter the driver cannot bind (an integer past 64 bits, which the API fuzz sends
    on every run, or a lone surrogate); or a write that ran out its lock budget, as the session touch
    does under a writer."""
    async with engine.connect() as conn:
        if failure == "duplicate":
            with pytest.raises(IntegrityError):
                await conn.execute(text("INSERT INTO names VALUES ('taken')"))
        elif failure == "overflow":
            with pytest.raises(OverflowError):
                await conn.execute(text("SELECT name FROM names WHERE rowid = :i"), {"i": 2**70})
        elif failure == "surrogate":
            with pytest.raises(UnicodeEncodeError):
                await conn.execute(text("SELECT name FROM names WHERE name = :n"), {"n": "\ud800"})
        else:
            other = sqlite3.connect(path, check_same_thread=False)
            other.execute("BEGIN IMMEDIATE")
            try:
                await conn.execute(text("PRAGMA busy_timeout = 100"))
                with pytest.raises(OperationalError, match="database is locked"):
                    await conn.execute(text("INSERT INTO names VALUES ('late')"))
            finally:
                other.rollback()
                other.close()
        await conn.rollback()


@pytest.mark.parametrize("failure", ["duplicate", "overflow", "surrogate", "locked"])
async def test_collecting_a_failed_statement_does_not_wait_for_the_lock(tmp_path: Path, failure: str) -> None:
    path = tmp_path / "balance.db"
    engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
    collector_was_on = gc.isenabled()
    gc.disable()  # the collection below is the one that matters, not one at a random allocation
    holder: sqlite3.Connection | None = None
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE names (name TEXT UNIQUE)"))
            await conn.execute(text("INSERT INTO names VALUES ('taken')"))
        # What a whole collection costs on this worker's heap, before there is anything to finalise:
        # a long-lived xdist worker or a slow runner takes longer, and only the excess is the stall.
        started = time.monotonic()
        gc.collect()
        baseline = time.monotonic() - started

        await _fail_once(engine, path, failure)

        # Another writer holds the lock, and the next session waits for it on a pooled connection.
        holder = sqlite3.connect(path, check_same_thread=False)
        holder.execute("BEGIN IMMEDIATE")

        async def wait_for_the_lock() -> None:
            async with engine.connect() as conn:
                await conn.execute(text(f"PRAGMA busy_timeout = {WAIT_MS}"))
                with pytest.raises(OperationalError, match="database is locked"):
                    await conn.execute(text("INSERT INTO names VALUES ('mine')"))

        waiter = asyncio.create_task(wait_for_the_lock())
        await asyncio.sleep(0.3)
        assert not waiter.done(), "the second session is waiting for the lock"

        # The collector runs on the event loop's thread, as it does between any two awaits.
        started = time.monotonic()
        gc.collect()
        stalled = time.monotonic() - started - baseline
        await waiter
    finally:
        if holder is not None:
            holder.rollback()
            holder.close()
        if collector_was_on:
            gc.enable()
        await engine.dispose()

    # The stall this guards against lasts the rest of the waiter's budget (WAIT_MS less the 0.3 s above, 1.7 s);
    # a busy runner adds a few tenths to one collection on its own (0.54 s seen on a loaded self-hosted slot).
    assert stalled < 1.0, (
        f"the garbage collector held the event loop for {stalled:.2f} s, the rest of the other "
        f"session's wait for the lock: it finalised the failed statement on a connection that was "
        f"busy waiting in its worker thread"
    )
