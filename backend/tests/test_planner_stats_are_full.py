"""The planner's statistics are read whole, weekly and at start (#1524).

The weekly job ran ANALYZE under `analysis_limit = 400`. On production (25 September 2026, ~26,000
transactions) that wrote `ix_transactions_duplicate_of_id` as a few hundred rows per value while
the column was NULL on all but seven rows; SQLite reads `duplicate_of_id IS NULL` as an equality,
believed the sample, and walked every month query through that index instead of the date index.

These tests build that ledger's shape in a file database — the job skips an in-memory one — with
the three indexes under their real names, and read the plan of a month query and the stat SQLite
kept, before and after.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app import main as app_main
from app.core.config import get_settings

ROWS = 26_000
DUPLICATES = 7  # production: 7 of 25,973 rows point at another
MONTH_QUERY = (
    "EXPLAIN QUERY PLAN SELECT sum(amount) FROM transactions WHERE duplicate_of_id IS NULL "
    "AND booking_date >= '2025-09-01' AND booking_date <= '2025-09-30'"
)
DATE_INDEXES = ("ix_transactions_date_internal", "ix_transactions_booking_date")


def _ledger(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute(
        "CREATE TABLE transactions (id TEXT PRIMARY KEY, booking_date DATE, "
        "is_internal_transfer BOOLEAN, duplicate_of_id TEXT, amount FLOAT)"
    )
    step = ROWS // DUPLICATES
    con.executemany(
        "INSERT INTO transactions VALUES (?, ?, 0, ?, -10.0)",
        (
            (f"t{i}", f"20{18 + i * 8 // ROWS:02d}-{i % 12 + 1:02d}-{i % 28 + 1:02d}",
             f"t{i - 1}" if i and i % step == 0 else None)
            for i in range(ROWS)
        ),
    )
    con.execute("CREATE INDEX ix_transactions_booking_date ON transactions (booking_date)")
    con.execute(
        "CREATE INDEX ix_transactions_date_internal ON transactions (booking_date, is_internal_transfer)"
    )
    con.execute("CREATE INDEX ix_transactions_duplicate_of_id ON transactions (duplicate_of_id)")
    # What the weekly job left on every install until #1524: a sampled ANALYZE.
    con.execute("PRAGMA analysis_limit = 400")
    con.execute("ANALYZE")
    con.commit()
    con.close()


def _plan_and_stat(path: Path) -> tuple[str, int]:
    con = sqlite3.connect(path)
    try:
        plan = " ".join(str(row[3]) for row in con.execute(MONTH_QUERY))
        stat = con.execute(
            "SELECT stat FROM sqlite_stat1 WHERE idx = 'ix_transactions_duplicate_of_id'"
        ).fetchone()[0]
        return plan, int(stat.split()[1])
    finally:
        con.close()


@pytest.fixture
def ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "balance.db"
    _ledger(path)
    monkeypatch.setattr(get_settings(), "DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    return path


def test_a_sampled_stat_sends_the_month_query_through_the_duplicate_index(ledger: Path) -> None:
    """The defect, as the ledger stands before the job: the pin that the fixture reproduces it."""
    plan, per_value = _plan_and_stat(ledger)
    assert "ix_transactions_duplicate_of_id" in plan
    assert per_value < 1_000


@pytest.mark.asyncio
async def test_the_weekly_job_reads_every_row_and_the_month_query_takes_the_date_index(
    ledger: Path,
) -> None:
    await app_main._scheduled_db_vacuum()

    plan, per_value = _plan_and_stat(ledger)
    assert any(index in plan for index in DATE_INDEXES), plan
    assert "ix_transactions_duplicate_of_id" not in plan
    # Rows divided by the distinct values, NULL counting as one: 26,000 / 8.
    assert per_value == ROWS // (DUPLICATES + 1)


@pytest.mark.asyncio
async def test_the_start_replaces_a_sampled_stat_once(ledger: Path) -> None:
    await app_main._full_planner_stats_at_start()
    plan, per_value = _plan_and_stat(ledger)
    assert any(index in plan for index in DATE_INDEXES), plan
    assert per_value == ROWS // (DUPLICATES + 1)

    # A full stat is left alone: the check reads it as whole and runs nothing.
    con = sqlite3.connect(ledger)
    try:
        assert app_main._duplicate_index_stat_is_sampled(con) is False
    finally:
        con.close()


def test_a_database_never_analysed_counts_as_sampled(tmp_path: Path) -> None:
    con = sqlite3.connect(tmp_path / "fresh.db")
    try:
        con.execute("CREATE TABLE transactions (id TEXT, duplicate_of_id TEXT)")
        assert app_main._duplicate_index_stat_is_sampled(con) is True
    finally:
        con.close()


ALIAS_QUERY = (
    "EXPLAIN QUERY PLAN SELECT search_string, merchant_id FROM merchant_aliases "
    "WHERE search_string IN ('a1', 'a2', 'a3')"
)


def _grow_the_alias_table(path: Path) -> None:
    """A new install's shape: the first ANALYZE sees a handful of aliases, the places load follows."""
    con = sqlite3.connect(path)
    try:
        con.execute(
            "CREATE TABLE merchant_aliases (id INTEGER PRIMARY KEY, merchant_id INTEGER NOT NULL, "
            "search_string VARCHAR(200) NOT NULL, alias_type VARCHAR(10) NOT NULL, "
            "UNIQUE (search_string, alias_type))"
        )
        con.execute("CREATE INDEX ix_merchant_aliases_search ON merchant_aliases (search_string, alias_type)")
        con.executemany(
            "INSERT INTO merchant_aliases (merchant_id, search_string, alias_type) VALUES (?, ?, 'name')",
            ((i, f"seed{i}") for i in range(8)),
        )
        con.execute("PRAGMA analysis_limit = 0")
        con.execute("ANALYZE merchant_aliases")
        con.executemany(
            "INSERT INTO merchant_aliases (merchant_id, search_string, alias_type) VALUES (?, ?, 'name')",
            ((i, f"a{i}") for i in range(20_000)),
        )
        con.commit()
    finally:
        con.close()


def _alias_plan(path: Path) -> str:
    con = sqlite3.connect(path)
    try:
        return " ".join(str(row[3]) for row in con.execute(ALIAS_QUERY))
    finally:
        con.close()


@pytest.mark.asyncio
async def test_an_alias_table_grown_past_its_stat_is_analysed_again(ledger: Path) -> None:
    """The handful the first ANALYZE saw made the planner walk the whole alias table for a name
    lookup; the start (and the places job after its load) reads the stats again and the lookup takes
    the index."""
    await app_main._full_planner_stats_at_start()  # the transactions' stat is whole from here on
    _grow_the_alias_table(ledger)
    con = sqlite3.connect(ledger)
    try:
        assert app_main._duplicate_index_stat_is_sampled(con) is False
        assert app_main._alias_stat_lags_the_rows(con) is True
    finally:
        con.close()
    assert "SCAN merchant_aliases" in _alias_plan(ledger)

    await app_main._full_planner_stats_at_start()

    assert "ix_merchant_aliases_search" in _alias_plan(ledger)
    con = sqlite3.connect(ledger)
    try:
        assert app_main._alias_stat_lags_the_rows(con) is False
    finally:
        con.close()


def test_a_small_or_missing_alias_table_runs_nothing(tmp_path: Path) -> None:
    con = sqlite3.connect(tmp_path / "fresh.db")
    try:
        assert app_main._alias_stat_lags_the_rows(con) is False  # no table
        con.execute("CREATE TABLE merchant_aliases (id INTEGER PRIMARY KEY, search_string TEXT)")
        con.executemany("INSERT INTO merchant_aliases (search_string) VALUES (?)", ((f"s{i}",) for i in range(900)))
        assert app_main._alias_stat_lags_the_rows(con) is False  # never analysed, under the floor
        con.executemany("INSERT INTO merchant_aliases (search_string) VALUES (?)", ((f"t{i}",) for i in range(200)))
        assert app_main._alias_stat_lags_the_rows(con) is True  # never analysed, past the floor
    finally:
        con.close()


@pytest.mark.asyncio
async def test_the_places_job_reads_the_stats_again_after_its_load(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import merchant_fixture, merchant_seed, places_model

    calls: list[str] = []

    async def _nothing(*_args: object, **_kwargs: object) -> None:
        return None

    async def _loaded(_session: object) -> dict[str, int]:
        calls.append("load")
        return {"osm_aliases_removed": 0, "countries_loaded": 1, "places_inserted": 20_000}

    async def _not_needed(_session: object) -> bool:
        return False

    async def _calibrated(_session: object) -> dict[str, object]:
        return {"calibrated": False, "rows": 0}

    async def _stats() -> None:
        calls.append("stats")

    monkeypatch.setattr(merchant_seed, "retire_unlisted_curated", _nothing)
    monkeypatch.setattr(merchant_seed, "curated_seed_needed", _not_needed)
    monkeypatch.setattr(merchant_fixture, "adopt_places_seed", _loaded)
    monkeypatch.setattr(places_model, "calibrate", _calibrated)
    monkeypatch.setattr(app_main, "_full_planner_stats_at_start", _stats)

    await app_main._scheduled_places_seed_adoption()

    assert calls == ["load", "stats"]
