"""A second writer gets the write lock between the batches of a merchant-list job (#2189, point 3).

SQLite has one writer, and a writer that finds the lock taken sleeps in its busy handler, up to
100 ms between tries. The curated seed committed every fifty names and took the lock again at once,
and the places loader removed the side an installation left (a change of country to the United
States) in one statement: either way the lock was free for no moment a waiting writer saw, so a
single write request waited out the whole job, 10 to 12 s on one core. The jobs now give way.

Measured on one core (`taskset -c 2`, the shipped lists, a probe write every 0.1 s): the seed's
longest wait went from 2.1-3.3 s to 0.23-0.33 s, the reload from Dutch to American from 1.5-4.4 s to 0.33 s.

The tests run each job on a database file with the backend's own settings (WAL, one connection per
session) beside a probe that writes a row of its own every 100 ms on a thread and a connection of its
own, and that tries a taken lock again every 100 ms: the busy handler's longest sleep, the writer
`GIVE_WAY_SECONDS` is made for, which a bare commit's moment of a few milliseconds mostly escapes. A slow
core is stood in for by a trigger that makes every merchant-list row the job writes cost a fixed
fraction of a millisecond inside SQLite, so the job holds the lock as long on a fast box as on the
slow one, and the old code fails the bound every time rather than on a busy day.

The bound counts the job's work, not the clock (#2246): the row cost the job spent between two of
the probe's writes. A busy box stretches the seconds a writer waits, on both sides; it does not add
rows to a batch, since a batch ends after `HOLD_SECONDS` of the job's own time.

The curated seed's names each cost a lookup or two besides their rows, and on a busy box those
lookups are most of its time: one second of row cost was twelve seconds of the seed there, time
enough for a writer to slip into the moment after a bare commit, so neither a seed without the pause
nor one holding the writer 2.5 s failed the work bound (#2347). The seed's bound therefore reads the
work in the seed's own pace, measured in the same run: the share of its row cost one write sat out,
times how long the seed ran. A busy box slows the seed's pace and its row cost alike.

But not its clock alike: the row cost is a fixed sleep, and the lookups are work the box does. Under
the full gate's load (15 to 18 on 16 cores) the seed ran 33.6 s for 5 s of rows, and a write that sat
out 0.15 s of them read as 1.02 s at its pace (#2703). So the seed's time beside its row cost is read
at a quiet box's speed: divided by how much longer a fixed piece of work that shares no code with the
seed takes now than on a quiet box, the faster of a timing before and one after the seed; never
multiplied. On a quiet box that is the old bound. Under load it is weaker: a seed without its pause,
5.9 times slower, read 1.39 by the old figure and 0.64 by this one (#2703 review), so the quiet runs
are the ones that catch a seed that stops giving way.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import pathlib
import re
import sqlite3
import threading
import time
from collections.abc import AsyncGenerator, Awaitable
from typing import Any, NamedTuple

import pytest
import pytest_asyncio
from sqlalchemy import event, func, select, text, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app import main
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from app.services.merchant_seed import _curated_entries, curated_seed_gap
from tests.schema_template import create_schema

# The job beside a second writer: its pause between batches is what these measure (conftest.py).
pytestmark = [pytest.mark.asyncio, pytest.mark.real_give_way]

#: "Within about a second" (#2189): the most row cost, in seconds, the job may spend while one of the
#: probe's writes waits. A job that gives way spends about `HOLD_SECONDS` (0.25) per batch, a chunk of
#: the retirement up to 0.4, so this lets the probe miss a gap on a busy box; a job that holds the lock
#: spends all of its rows.
_BOUND_WORK = 1.0
#: The seed's bound, in seconds of the seed's own pace (its row cost one write sat out over the row cost
#: it spends a second on average, pauses included). A seed that gives way holds the writer
#: `HOLD_SECONDS` of every 0.4 s, so about 0.4 here; one that does not pause, or holds the writer
#: 2.5 s, let a write sit out 1.3 to 3.3 here (#2347).
_BOUND_PACE = 1.0
#: What `_reference()` takes on the clock on the 16-core dev box at a load of 10, in seconds: 0.11 to
#: 0.13 over thirty timings (8 November 2026).
_QUIET_REFERENCE_S = 0.11
_REFERENCE_TEXT = " ".join(f'word{i % 97} "$arg{i % 13}" --flag={i % 7};' for i in range(4000))
#: How many places names the tests load or remove when the country changes.
_PLACES = 8000
#: What each merchant-list row the job writes or removes costs inside SQLite, in seconds: each job's rows
#: cost at least twice the bound (the seed's names five times over, `_SEED_SCALE`), and a chunk of the
#: retirement stays well under it.
_ROW_COST = {("INSERT", "merchant_aliases"): 0.0005, ("INSERT", "merchants"): 0.0002,
             ("DELETE", "merchant_aliases"): 0.0002, ("DELETE", "merchants"): 0.0002}
#: The curated seed has fewer rows than the places: each of its rows costs this many times as much.
_SEED_SCALE = 5


def _reference() -> float:
    """A fixed piece of work that shares no code with the jobs, timed on the clock, in seconds (#2703)."""
    pattern = re.compile(r'"\$(\w+)"|--(\w+)=(\d+)|;')
    started = time.monotonic()
    for _ in range(30):
        seen: dict[str, list[int]] = {}
        for position, word in enumerate(_REFERENCE_TEXT.split()):
            seen.setdefault(word.strip('";'), []).append(position)
        assert seen and [match.group(0) for match in pattern.finditer(_REFERENCE_TEXT)]
    return time.monotonic() - started


class _WorkClock:
    """The row cost the job has spent so far, in seconds: the work clock the probe reads."""

    def __init__(self) -> None:
        self.spent = 0.0

    def row_cost(self, seconds: float) -> None:
        self.spent += seconds
        time.sleep(seconds)


@pytest.fixture
def work() -> _WorkClock:
    return _WorkClock()


def _engine(database: pathlib.Path, *, slow: _WorkClock | None = None) -> AsyncEngine:
    """An engine on the file, opened the way the backend opens its own; `slow` registers the row cost,
    which that clock adds up."""
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{database}", connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        for pragma in ("PRAGMA journal_mode = WAL", "PRAGMA foreign_keys = ON", "PRAGMA busy_timeout = 15000"):
            cursor.execute(pragma)
        cursor.close()
        if slow is not None:
            dbapi_conn.create_function("row_cost", 1, slow.row_cost)

    return engine


@pytest_asyncio.fixture
async def database(tmp_path: pathlib.Path) -> AsyncGenerator[pathlib.Path, None]:
    """A fresh database file with the tables, the categories the lists need and the probe's table."""
    path = tmp_path / "turns.db"
    engine = _engine(path)
    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
        await conn.execute(text("CREATE TABLE probe (n INTEGER)"))
    async with async_sessionmaker(bind=engine, expire_on_commit=False)() as db:
        for cat_id in {cat for _n, cat, _ns, _t in _curated_entries()} | {"cat_groceries"}:
            db.add(Category(id=cat_id, name=cat_id.removeprefix("cat_").title(), monthly_budget=0.0, is_system=True))
        await db.commit()
    await engine.dispose()
    yield path


async def _slow_rows(engine: AsyncEngine, scale: float = 1) -> None:
    """Every row of the two merchant tables a connection of `engine` inserts or deletes costs `_ROW_COST`
    (times `scale`).
    Only the job's engine knows the function, and the probe writes neither table."""
    async with engine.begin() as conn:
        for (change, table), seconds in _ROW_COST.items():
            await conn.execute(text(
                f"CREATE TRIGGER slow_{change.lower()}_{table} AFTER {change} ON {table} "
                f"BEGIN SELECT row_cost({seconds * scale}); END"))


class _Beside(NamedTuple):
    """What a probe saw beside a job."""

    #: The most row cost the job spent while one of the probe's writes waited, in seconds.
    most: float
    #: How many writes the probe made.
    writes: int
    #: The job's whole row cost, in seconds.
    total: float
    #: How long the job ran on the clock, in seconds.
    seconds: float

    @property
    def paced(self) -> float:
        """`most` in seconds of the job's own pace in this run: the share of its row cost one of the
        probe's writes sat out, times how long it ran."""
        return self.most / self.total * self.seconds


def _probe(database: pathlib.Path, work: _WorkClock, stop: threading.Event, sat_out: list[float]) -> None:
    """The writer beside the job, on a thread and a connection of its own: one row every 100 ms, and
    a write that finds the lock taken tries again every 100 ms, the busy handler's longest sleep."""
    conn = sqlite3.connect(database, timeout=0, isolation_level=None)
    try:
        while not stop.is_set():
            before = work.spent
            while True:
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    break
                except sqlite3.OperationalError:
                    if stop.wait(0.1):  # a stop ends the retries too, not only the next row (#2360)
                        return
            conn.execute("INSERT INTO probe VALUES (?)", (len(sat_out),))
            conn.execute("COMMIT")
            sat_out.append(work.spent - before)
            time.sleep(0.1)
    finally:
        conn.close()


async def _most_work_beside(job: Awaitable[Any], database: pathlib.Path, work: _WorkClock) -> _Beside:
    """Run `job` beside the probe and count the job's row cost on `work` while each of the probe's
    writes waits."""
    work.spent = 0.0
    began = time.monotonic()
    task = asyncio.ensure_future(job)
    ended: list[float] = []
    task.add_done_callback(lambda _task: ended.append(time.monotonic()))
    stop, sat_out = threading.Event(), list[float]()
    probe = threading.Thread(target=_probe, args=(database, work, stop, sat_out), daemon=True)
    try:
        await asyncio.sleep(0.2)
        assert not task.done(), "the job ended before the probe began: nothing was measured"
        probe.start()
        await task
    finally:
        if not task.done():
            task.cancel()
        stop.set()
        if probe.is_alive():
            await asyncio.to_thread(probe.join)
    assert ended, "the job's end was not recorded: the job never finished"
    return _Beside(max(sat_out, default=0.0), len(sat_out), work.spent, ended[0] - began)


def _the_job_runs_on(monkeypatch: pytest.MonkeyPatch, engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    monkeypatch.setattr(main, "AsyncSessionLocal", sessions)
    # A lock of this test's own: an asyncio lock is bound to the first loop it waits on.
    monkeypatch.setattr(main, "_merchant_list_writer", asyncio.Lock(), raising=False)
    return sessions


async def test_a_writer_gets_a_turn_during_the_curated_seed(
    database: pathlib.Path, monkeypatch: pytest.MonkeyPatch, work: _WorkClock,
) -> None:
    job_engine = _engine(database, slow=work)
    sessions = _the_job_runs_on(monkeypatch, job_engine)
    await _slow_rows(job_engine, _SEED_SCALE)
    before = _reference()
    try:
        beside = await _most_work_beside(main._scheduled_first_run_seed(), database, work)
        async with sessions() as db:
            assert await curated_seed_gap(db) == 0, "the seed still puts every curated name in"
    finally:
        await job_engine.dispose()

    total, seconds = beside.total, beside.seconds
    assert total > 2 * _BOUND_WORK, f"the seed's rows cost {total:.2f} s: too little to tell a turn from none"
    assert seconds > 2 * _BOUND_PACE, f"the seed ran {seconds:.1f} s: too short to tell a turn from none"
    slower = max(1.0, min(before, _reference()) / _QUIET_REFERENCE_S)
    quiet = beside.most / total * (total + max(seconds - total, 0.0) / slower)
    assert quiet <= _BOUND_PACE, (
        f"a writer waited out {beside.most:.2f} s of the seed's {total:.2f} s of rows over {seconds:.1f} s: "
        f"{beside.paced:.2f} s at the seed's pace, {quiet:.2f} s at a quiet box's ({slower:.1f} times slower now)")
    assert beside.writes >= 2, "the probe wrote while the seed ran"


#: The European countries of the places list the tests load; Dutch is the installation's own.
_COUNTRIES = ("AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI",
              "FR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT", "NL")


def _european_places(tmp_path: pathlib.Path) -> pathlib.Path:
    """`_PLACES` shop names over `_COUNTRIES`, grouped by country, one record per line as shipped."""
    letters, per_country = "abcdefghijklmnopqrstuvwxyz", _PLACES // len(_COUNTRIES)
    records = [{"clean_name": f"Winkel {cc} {letters[i // 26 % 26]}{letters[i % 26]}", "category_id": "cat_groceries",
                "source": "places", "aliases": [], "country_code": cc, "website": None, "wikidata_id": None}
               for cc in _COUNTRIES for i in range(per_country)]
    path = tmp_path / "merchant_fixture.jsonl.gz"
    path.write_bytes(gzip.compress(b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in records)))
    return path


async def _adopt(sessions: async_sessionmaker[AsyncSession], fixture: pathlib.Path, marker: pathlib.Path,
                 country: str) -> dict[str, int]:
    async with sessions() as db:
        result = await mf.adopt_places_seed(db, fixture=fixture, state=marker, country=country)
        await db.commit()
        return result


@pytest.mark.parametrize(
    ("before", "after"), [("NL", "US"), ("US", "NL")], ids=["the-european-places-go", "the-european-places-come"])
async def test_a_writer_gets_a_turn_while_the_places_follow_a_change_of_country(
    database: pathlib.Path, tmp_path: pathlib.Path, work: _WorkClock, before: str, after: str,
) -> None:
    fixture, marker = _european_places(tmp_path), tmp_path / "marker.json"
    europe = len(mf.fixture_entries(mf.iter_fixture_records(fixture)))
    job_engine = _engine(database, slow=work)
    sessions = async_sessionmaker(bind=job_engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    try:
        loaded = await _adopt(sessions, fixture, marker, before)
        assert loaded["places_inserted"] == (europe if before == "NL" else 0)
        await _slow_rows(job_engine)

        most, writes, total, _seconds = await _most_work_beside(
            _adopt(sessions, fixture, marker, after), database, work)
        async with sessions() as db:
            held = await db.scalar(select(func.count()).select_from(MerchantAlias).where(
                MerchantAlias.source == mf.SOURCE))
    finally:
        await job_engine.dispose()

    assert europe > _PLACES * 0.9
    assert held == (0 if after == "US" else europe), "the places followed the country"
    assert total > 2 * _BOUND_WORK, f"the reload's rows cost {total:.2f} s: too little to tell a turn from none"
    assert most <= _BOUND_WORK, f"a writer waited out {most:.2f} s of the reload's {total:.2f} s of rows"
    assert writes >= 2, "the probe wrote while the places followed the country"


async def test_a_correction_made_while_the_retirement_gives_way_keeps_its_name(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Giving way lets another writer in between two chunks, and that writer can be the reader's
    correction in the Shops screen: it marks the alias `user` and can point it at a merchant the
    retirement is about to remove. Both are judged again when their chunk goes."""
    await mf.seed_places_fixture(db_session, countries={"NL"}, records=[
        {"clean_name": name, "category_id": "cat_groceries", "source": "places", "aliases": [],
         "country_code": "NL", "website": None, "wikidata_id": None}
        for name in ("Bakkerij Jansen", "Slagerij Pietersen", "Visboer Klaas")])
    (first, _first_shop), (second, second_shop), (corrected, _shop) = (await db_session.execute(
        select(MerchantAlias.id, MerchantAlias.merchant_id).where(MerchantAlias.source == mf.SOURCE)
        .order_by(MerchantAlias.id))).all()
    real, turns = mf.give_way, 0

    async def a_correction_comes_in(db: AsyncSession, _since: float) -> float:
        nonlocal turns
        turns += 1
        if turns == 1:   # the first name is gone, the third not yet
            await db.execute(update(MerchantAlias).where(MerchantAlias.id == corrected).values(source="user"))
        if turns == 4:   # the first shop is gone, the second not yet
            await db.execute(update(MerchantAlias).where(MerchantAlias.id == corrected).values(merchant_id=second_shop))
        return await real(db, 0.0)

    monkeypatch.setattr(mf, "_CHUNK", 1)
    monkeypatch.setattr(mf, "give_way", a_correction_comes_in)
    await mf.retire_places_rows(db_session, keep=set())
    await db_session.commit()

    assert turns >= 5, "the retirement gave way between every name and every shop"
    left = (await db_session.execute(select(MerchantAlias.id, MerchantAlias.source, MerchantAlias.merchant_id))).all()
    assert [tuple(row) for row in left] == [(corrected, "user", second_shop)], "the corrected name stays"
    assert await db_session.get(Merchant, second_shop) is not None, "the shop it points at stays"
    assert {first, second}.isdisjoint(row[0] for row in left)
