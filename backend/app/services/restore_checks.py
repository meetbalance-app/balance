"""What a database must hold before it takes the live one's place, in both restores (#2102, #2155, #2163)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

EXPECTED_TABLES = frozenset({"accounts", "categories", "transactions", "alembic_version"})


def missing_tables(path: Path) -> set[str]:
    conn = sqlite3.connect(str(path))
    try:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    return set(EXPECTED_TABLES - tables)


def triggers_and_views(path: Path) -> set[tuple[str, str, str]]:
    """Type (SQLite ignores its case), name and whitespace-normalised text of triggers and views."""
    conn = sqlite3.connect(str(path))
    try:
        rows = conn.execute(
            "SELECT lower(type), name, sql FROM sqlite_master WHERE lower(type) IN ('trigger', 'view')"
        )
        return {(str(kind), str(name), " ".join(str(sql).split())) for kind, name, sql in rows}
    finally:
        conn.close()


def schema_difference(candidate: Path, live: Path) -> str | None:
    """How `candidate`'s triggers and views differ from `live`'s, as the rest of a sentence, or None."""
    held, shipped = triggers_and_views(candidate), triggers_and_views(live)
    for differ, what in (
        (held - shipped, "holds triggers or views this installation does not have"),
        (shipped - held, "lacks triggers or views this installation has"),
    ):
        if differ:
            return f"{what} ({', '.join(sorted(name[:64] for _, name, _ in differ)[:5])})"
    return None
