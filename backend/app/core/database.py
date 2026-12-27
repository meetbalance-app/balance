from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import ExceptionContext, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import AsyncAdaptedQueuePool, NullPool

from app.core import write_stamp
from app.core.config import get_settings
from app.core.sql_functions import register_unicode_lower

settings = get_settings()


#: The connections the pool keeps open between requests (#2087): the six a browser sends at once.
POOL_SIZE = 6


def _pool_arguments(url: str) -> dict[str, Any]:
    """A small pool for the database file (#2087); a connection per session for anything else.

    A new connection parses the whole schema on its first statement (12 ms on a full ledger), and
    NullPool opened two per authenticated read. `POOL_SIZE` stay open; a burst opens more and closes
    them on return, so no request waits for one. What replaces the file disposes the pool first
    (the restore). `:memory:` keeps NullPool, each connection its own empty database as the suite
    expects, and so does the demo, whose file another process reseeds every night."""
    if not url.startswith("sqlite"):
        return {}
    in_memory = make_url(url).database in (None, "", ":memory:")
    demo = settings.DEMO_INSTANCE and bool(os.environ.get("BALANCE_DEMO_SUBPROCESS"))
    if in_memory or demo:
        return {"poolclass": NullPool}
    return {"poolclass": AsyncAdaptedQueuePool, "pool_size": POOL_SIZE, "max_overflow": -1}


def build_engine(url: str) -> AsyncEngine:
    """The app's engine on `url` (`engine` below is the configured one), pool and pragmas included."""
    sqlite = url.startswith("sqlite")
    built = create_async_engine(
        url,
        echo=settings.DEBUG,
        # Bound values stay out of SQLAlchemy's error text and its echo log (#1616): a failed INSERT
        # printed the row's amount, shop and counterparty as "[parameters: (…)]".
        hide_parameters=True,
        # check_same_thread: required for SQLite + async (multiple coroutines per thread)
        # timeout: Python-level sqlite3 lock-wait (default 5 s → 30 s to survive sync jobs)
        connect_args={"check_same_thread": False, "timeout": 30} if sqlite else {},
        **_pool_arguments(url),
    )
    if sqlite:
        event.listen(built.sync_engine, "connect", _configure_sqlite_pragmas)
        event.listen(built.sync_engine, "checkout", _restore_busy_budget)
    if isinstance(built.sync_engine.pool, AsyncAdaptedQueuePool):
        event.listen(built.sync_engine, "handle_error", _note_failed_statement)
        event.listen(built.sync_engine, "checkin", _replace_after_failed_statement)
    if sqlite:
        # The memos of the ledger are filed under its writes, not a clock (#2827, F2).
        write_stamp.watch(built)
    return built


def _configure_sqlite_pragmas(dbapi_conn: Any, _connection_record: Any) -> None:
    """WAL mode, the performance pragmas and `unicode_lower` on every new SQLite connection, at the
    driver level (`sync_engine`). WAL is the one that matters: the frontend's reads go on while the
    scheduler's sync writes."""
    # Only apply for SQLite connections (no-op for PostgreSQL)
    if "sqlite" not in settings.DATABASE_URL:
        return

    cursor = dbapi_conn.cursor()
    pragmas = [
        "PRAGMA journal_mode    = WAL",        # Concurrent readers during writes
        "PRAGMA foreign_keys   = ON",           # Enforce referential integrity
        "PRAGMA synchronous    = NORMAL",        # Durable without per-write fsync
        "PRAGMA cache_size     = -65536",        # 64 MB page cache (negative = KiB)
        "PRAGMA temp_store     = MEMORY",        # Temp tables in RAM
        "PRAGMA mmap_size      = 268435456",     # 256 MB memory-mapped I/O
        "PRAGMA wal_autocheckpoint = 1000",      # Checkpoint every ~4MB WAL
        "PRAGMA busy_timeout   = 15000",         # Wait up to 15 s before "locked"
        "PRAGMA analysis_limit = 400",           # Bound ANALYZE/optimize scan (stays fast)
    ]
    for pragma in pragmas:
        cursor.execute(pragma)
    cursor.close()
    register_unicode_lower(dbapi_conn)


def _restore_busy_budget(dbapi_conn: Any, _connection_record: Any, _connection_proxy: Any) -> None:
    """Every checkout starts at the 15-second budget: a best-effort commit shortens it for one
    statement (`best_effort_commit`, the session touch), and a pooled connection would carry that
    into the next request's writes."""
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA busy_timeout = 15000")
    cursor.close()


_FAILED_STATEMENT = "balance_failed_statement"


def _note_failed_statement(context: ExceptionContext) -> None:
    """Any statement whose execute raised (a held lock, a duplicate, a parameter the driver cannot
    bind) stays on its sqlite3 cursor in the exception's reference cycle, and the garbage collector
    finalises it later on the event loop's thread. That takes the connection's mutex, which its
    worker thread holds while it waits for the write lock: the loop stood still for the rest of a
    15-second wait, and no writer could commit."""
    conn = context.connection
    # A listener that raises replaces the original error, and `info` raises on a closed connection.
    if conn is not None and not conn.closed and not conn.invalidated:
        conn.info[_FAILED_STATEMENT] = True


def _replace_after_failed_statement(_dbapi_conn: Any, connection_record: Any) -> None:
    """The pool closes such a connection when it comes back and opens a new one in its place, so
    the garbage statement belongs to a connection no worker thread uses."""
    if connection_record.info.pop(_FAILED_STATEMENT, False):
        connection_record.invalidate()


engine = build_engine(settings.DATABASE_URL)



AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,  # Avoid lazy-load issues after commit in async context
    autoflush=False,
    autocommit=False,
)



async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    Yield a database session for use in FastAPI route handlers.

    Usage:
        @router.get("/")
        async def my_route(db: AsyncSession = Depends(get_db)):
            ...
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
