"""The app's schema, built once per process and replayed into every database a test makes (#2309).

`Base.metadata.create_all` on an empty SQLite database took 0.4 s on the dev box: it asks SQLite
for every table before creating it, compiles every statement, and then the money twins' listener
(`models/money_minor_triggers.py`) reads `sqlite_master` back and adds the triggers. The property
tests paid that per Hypothesis example — 15.8 of the 22.5 s of the slowest one — and some fifty
tests pay it per test.

What `create_all` leaves behind is exactly the statements SQLite keeps in `sqlite_master`: every
table, index and trigger, in the order they were made. So `create_all` runs once per process and
per set of tables, here, and a test's database gets those statements replayed, in that order, on a
connection of its own — the same schema in a few milliseconds. A fresh database stays fresh: no
rows are copied, because `create_all` writes none (`test_schema_template.py` holds the replay to
`create_all`'s own result, statement for statement, so a listener that one day inserts a row, or a
statement the replay cannot run, turns that test red).
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache

import sqlalchemy as sa

import app.models  # noqa: F401 — importing registers every table on Base.metadata
from app.models.base import Base

_SCHEMA = (
    "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
)


@cache
def _statements(tables: tuple[str, ...] | None) -> tuple[str, ...]:
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as conn:
            chosen = None if tables is None else [Base.metadata.tables[name] for name in tables]
            Base.metadata.create_all(conn, tables=chosen)
            return tuple(conn.exec_driver_sql(_SCHEMA).scalars())
    finally:
        engine.dispose()


def schema_statements(tables: Iterable[sa.Table] | None = None) -> tuple[str, ...]:
    """What `Base.metadata.create_all(tables=tables)` leaves in an empty database, in its order."""
    return _statements(None if tables is None else tuple(sorted(t.name for t in tables)))


def create_schema(bind: sa.Engine | sa.Connection, tables: Iterable[sa.Table] | None = None) -> None:
    """`Base.metadata.create_all(bind, tables=tables)` on an EMPTY database, from the cached statements.

    Sync: `create_schema(engine)` or `create_schema(conn)`. Async: `await conn.run_sync(create_schema)`.
    """
    if isinstance(bind, sa.Engine):
        with bind.begin() as conn:
            create_schema(conn, tables)
        return
    for statement in schema_statements(tables):
        bind.exec_driver_sql(statement)
