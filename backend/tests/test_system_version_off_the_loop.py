"""`GET /system/version` keeps its slow work off the event loop (#2138).

Every page asks for the version, and the endpoint did two things on the event loop at every call:
it read the whole migration tree (125 files, 48 ms on the gate's box) for the head, and it opened a
raw SQLite connection to count some 200,000 merchants (24 ms, most of it the schema parse a new
connection makes). No other request moved meanwhile; in the E2E run of 6 October 2026 the endpoint
answered in 1.5-6.5 s and every read beside it waited. The head belongs to the code the process
runs, so it is read once; the count runs in a worker thread.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint


def test_the_migration_tree_is_read_once_per_process(monkeypatch: pytest.MonkeyPatch) -> None:
    from alembic.script import ScriptDirectory

    real = ScriptDirectory.from_config
    reads: list[object] = []

    def counting(cfg: object, *args: object, **kwargs: object) -> ScriptDirectory:
        reads.append(cfg)
        return real(cfg, *args, **kwargs)  # type: ignore[arg-type]  # the real signature, passed on

    monkeypatch.setattr(ScriptDirectory, "from_config", staticmethod(counting))
    clear = getattr(system_endpoint._alembic_head, "cache_clear", None)
    if clear:
        clear()
    first = system_endpoint._alembic_head()
    second = system_endpoint._alembic_head()
    if clear:
        clear()
    assert first is not None and first == second, "the head of this tree's migration graph"
    assert len(reads) == 1, f"the migration tree was read {len(reads)} times for two calls"


async def test_the_merchant_count_runs_off_the_event_loop(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    db = tmp_path / "version.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE merchants (id INTEGER PRIMARY KEY)")
        conn.executemany("INSERT INTO merchants (id) VALUES (?)", [(1,), (2,), (3,)])
    conn.close()
    monkeypatch.setattr(system_endpoint, "_db_path", lambda: db)
    real = sqlite3.connect
    threads: list[int] = []

    def spying(*args: object, **kwargs: object) -> sqlite3.Connection:
        threads.append(threading.get_ident())
        return real(*args, **kwargs)  # type: ignore[arg-type]  # sqlite3.connect's own arguments

    monkeypatch.setattr(sqlite3, "connect", spying)
    version = await system_endpoint.get_version()

    assert version.merchant_count == 3
    assert threads, "the count opened no connection"
    assert threading.get_ident() not in threads, "the merchant count ran on the event loop's thread"
