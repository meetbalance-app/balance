"""A database `scripts.init_db` makes from nothing has no earlier reset to put back (#2138).

The first start of a database runs a one-shot put-back for what a categorisation reset of the code
before #1889 took (`main._restore_shipped_categorisation`), and it empties the places marker so the
start's loader walks every country of the fixture again. A database `init_db` has just made — migrated
from nothing, both merchant lists loaded — had no such reset: no shipped rule is missing, and the walk
loaded 0 of 213,071 names in 38 s, inside the first minute of the E2E suite (6 October 2026). So
`init_db` records the job as done on a database it made from nothing, and on no other.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.services.start_jobs import done_for_this_version
from scripts import init_db
from tests.schema_template import create_schema


def _run_init_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stamped: set[str]) -> bool:
    """`init_db.main()` on a schema of its own, its migrations and loaders stubbed, the database
    stamped at ``stamped`` before it ran; whether the put-back is recorded as done afterwards."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")

    async def schema() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        await engine.dispose()

    async def nothing() -> None:
        return None

    async def revisions() -> set[str]:
        return stamped

    async def done() -> bool:
        async with AsyncSession(engine) as db:
            answer = await done_for_this_version(db, "restore_shipped_categorisation")
        await engine.dispose()
        return answer

    asyncio.run(schema())
    monkeypatch.setattr(init_db, "engine", engine)
    monkeypatch.setattr(init_db, "_stamped_revisions", revisions)
    monkeypatch.setattr(init_db, "run_migrations", lambda: None)
    for loader in ("verify_database", "load_db_settings", "seed_merchants_from_fixture", "seed_curated_dictionary"):
        monkeypatch.setattr(init_db, loader, nothing)
    init_db.main()
    return asyncio.run(done())


def test_a_database_made_from_nothing_has_the_put_back_recorded_as_done(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _run_init_db(tmp_path, monkeypatch, stamped=set()), (
        "the first start would empty the places marker init_db just wrote and walk every country again"
    )


def test_a_database_that_was_there_before_keeps_its_put_back_for_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A database from an earlier release may carry a reset by the code before #1889: its put-back
    # is the start's to run ("in doubt, it comes back"), never skipped here.
    assert not _run_init_db(tmp_path, monkeypatch, stamped={"5a3c9e7b1d24"})
