"""The two merchant-list jobs of a first start write one after the other (#1801).

A backend started on a fresh database without `init_db` schedules the curated seed 30 s in and the
places fixture 45 s in. The seed commits in batches of fifty and takes most of a minute, so the
places job started while it was still writing: it read the search strings already taken once, the
seed then committed some of the same names, and one of the two jobs failed on the UNIQUE constraint
of `merchant_aliases`, leaving the list short. Measured on the API-fuzz run of 29 September 2026.

The test runs both jobs at once on a database file with the backend's own settings (WAL, one
connection per session): a separate connection per job is what lets the two interleave, which the
suite's shared in-memory database cannot show. The fixture's rows are read only once the seed has
committed its first batch, which is where the places job stood at 45 s: the names it holds are read,
and the seed goes on committing names behind that read.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import logging
import pathlib
import sqlite3
import time
from collections.abc import AsyncGenerator, Iterator
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app import main
from app.models.category import Category
from app.models.merchant import MerchantAlias
from app.services import merchant_fixture as mf
from app.services import places_model
from app.services.merchant_seed import _curated_entries, curated_seed_gap
from tests.schema_template import create_schema

# The job beside a second writer: its pause between batches is what these measure (conftest.py).
pytestmark = [pytest.mark.asyncio, pytest.mark.real_give_way]

# Names the curated list seeds in its first batch of fifty, and one it does not have.
_SHARED = ["Albert Heijn", "AH to go", "Jumbo", "Lidl"]
_PLACES_ONLY = "Dierenwinkel Max"


@pytest_asyncio.fixture
async def fresh_engine(tmp_path: pathlib.Path) -> AsyncGenerator[AsyncEngine, None]:
    """A fresh database file, set up the way the backend opens its own."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'fresh.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        for pragma in ("PRAGMA journal_mode = WAL", "PRAGMA foreign_keys = ON", "PRAGMA busy_timeout = 15000"):
            cursor.execute(pragma)
        cursor.close()

    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
    sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    async with sessions() as db:
        for cat_id in {cat for _n, cat, _ns, _t in _curated_entries()} | {"cat_pets"}:
            db.add(Category(id=cat_id, name=cat_id.removeprefix("cat_").title(), monthly_budget=0.0, is_system=True))
        await db.commit()
    yield engine
    await engine.dispose()


def _places_fixture(tmp_path: pathlib.Path) -> pathlib.Path:
    records = [
        {"clean_name": name, "category_id": "cat_pets" if name == _PLACES_ONLY else "cat_groceries",
         "source": "places", "aliases": [], "country_code": "NL", "website": None, "wikidata_id": None}
        for name in [*_SHARED, _PLACES_ONLY]
    ]
    path = tmp_path / "merchant_fixture.jsonl.gz"
    path.write_bytes(gzip.compress(b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in records)))
    return path


def _after_the_seeds_first_batch(monkeypatch: pytest.MonkeyPatch, database: pathlib.Path) -> None:
    """The fixture is parsed (in a worker thread) once the seed's first fifty names are committed,
    and at the latest after 30 s, so a start where the jobs take turns is never held up by it."""
    real = mf.iter_fixture_entries

    def gated(*args: Any, **kwargs: Any) -> Iterator[dict]:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            with sqlite3.connect(database) as conn:
                if conn.execute("SELECT count(*) FROM merchant_aliases WHERE source = 'curated'").fetchone()[0] >= 50:
                    break
            time.sleep(0.01)
        yield from real(*args, **kwargs)

    monkeypatch.setattr(mf, "iter_fixture_entries", gated)


async def test_the_seed_and_the_places_fixture_both_finish_when_their_starts_overlap(
    fresh_engine: AsyncEngine, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    sessions = async_sessionmaker(bind=fresh_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(main, "AsyncSessionLocal", sessions)
    # A lock of this test's own: an asyncio lock is bound to the first loop it waits on.
    monkeypatch.setattr(main, "_merchant_list_writer", asyncio.Lock(), raising=False)
    monkeypatch.setattr(mf, "FIXTURE_JSONL", _places_fixture(tmp_path))
    _after_the_seeds_first_batch(monkeypatch, tmp_path / "fresh.db")

    async def _not_calibrated(_session: Any) -> dict[str, Any]:
        return {"calibrated": False, "threshold": None, "rows": 0}

    # The model's threshold goes beside the settings' database, which under the suite is none.
    monkeypatch.setattr(places_model, "calibrate", _not_calibrated)

    with caplog.at_level(logging.ERROR, logger="app.main"):
        await asyncio.gather(main._scheduled_first_run_seed(), main._scheduled_places_seed_adoption())

    failed = [r.getMessage() for r in caplog.records if r.name == "app.main" and r.levelno >= logging.ERROR]
    assert failed == [], failed
    async with sessions() as db:
        assert await curated_seed_gap(db) == 0, "every curated name is in"
        places_only = await db.scalar(
            select(func.count()).select_from(MerchantAlias).where(
                MerchantAlias.search_string == _PLACES_ONLY.lower(), MerchantAlias.source == mf.SOURCE
            )
        )
        assert places_only == 1, "the name only the fixture has is in"
