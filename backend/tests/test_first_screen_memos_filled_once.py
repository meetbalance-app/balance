"""The first screen's memos are worked out once, before the bundle's readers (#2973).

A cold process holds none of the three memos the first screen reads: the recurring detection's
default entry (alerts, insights, the health score), its entry with loan payments (Safe to spend) and
the questions strip's open questions. The bundle runs a few parts at once, so two parts that missed
the same entry worked it out side by side. Here, on a database file as the service runs it (the
suite's own is in memory, which the write stamp does not watch): each memo is worked out once, the
bundle's bytes are still the routes' own answers, and a fill that fails or a database the stamp
cannot watch changes nothing a reader gets.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import pytest_asyncio
import time_machine
from httpx import ASGITransport, AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_db, get_overlay_db
from app.api.v1.endpoints import first_screen
from app.core import database, write_stamp
from app.main import app
from app.models.base import Base
from app.models.transaction import Transaction
from app.services import first_screen_memos, questions, recurring_expenses
from tests.test_first_screen_bundle import BUNDLE, ZONE, _expected_bundle, _seed, first_screen_reads
from tests.test_memos_keep_through_idle import _count_detections

pytestmark = pytest.mark.asyncio
TODAY = date(2026, 11, 11)
Maker = async_sessionmaker[AsyncSession]


@pytest_asyncio.fixture
async def file_ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Maker]:
    """The Dutch household on a database file the write stamp watches, which every session reads:
    the routes', the bundle's fill and the code that opens its own."""
    engine = database.build_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "AsyncSessionLocal", None) is database.AsyncSessionLocal:
            monkeypatch.setattr(module, "AsyncSessionLocal", maker)
    monkeypatch.setattr(first_screen_memos, "AsyncSessionLocal", maker)

    async def per_request_db() -> AsyncGenerator[AsyncSession, None]:
        async with maker() as session:
            try:
                yield session
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_db] = per_request_db
    app.dependency_overrides[get_overlay_db] = per_request_db
    monkeypatch.setattr(questions, "_MEMO_ENABLED", True)
    monkeypatch.setattr(questions, "_memo", None)
    with time_machine.travel(datetime(TODAY.year, TODAY.month, TODAY.day, 9, 30, tzinfo=ZONE), tick=False):
        async with maker() as s:
            await _seed(s, "nl")
        _forget_memos()
        try:
            yield maker
        finally:
            app.dependency_overrides.clear()
            _forget_memos()
            await engine.dispose()


def _forget_memos() -> None:
    recurring_expenses.invalidate_recurring_cache()
    questions._memo = None
    first_screen_memos._filling = None
    first_screen_memos._filled = None


@pytest_asyncio.fixture
async def signed_in(file_ledger: Maker) -> AsyncIterator[AsyncClient]:
    from app.api.v1.endpoints import auth as auth_endpoints
    from tests.test_auth_flow import _complete_setup

    auth_endpoints._login_history.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        await _complete_setup(client)
        _forget_memos()
        yield client


def _count_question_builds(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    builds = [0]
    real = questions.build_questions

    async def counting(db: AsyncSession) -> Any:
        builds[0] += 1
        return await real(db)

    monkeypatch.setattr(questions, "build_questions", counting)
    return builds


def _slow_stamp(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every memo's stamp read takes a moment, so the parts that read one overlap as on a long ledger."""
    real = write_stamp.memo_stamp

    async def slow(session: AsyncSession) -> Any:
        await asyncio.sleep(0.05)
        return await real(session)

    monkeypatch.setattr(write_stamp, "memo_stamp", slow)


async def test_a_cold_bundle_works_each_memo_out_once_and_answers_what_the_routes_answer(
    signed_in: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    reads = first_screen_reads(TODAY)
    one_by_one = [((r := await signed_in.get(url)).status_code, r.content) for url in reads]
    assert all(code == 200 for code, _ in one_by_one), [c for c, _ in one_by_one]
    _forget_memos()
    detections = _count_detections(monkeypatch)
    builds = _count_question_builds(monkeypatch)
    _slow_stamp(monkeypatch)
    # Every part at once, so every reader of a memo misses it together unless it waits for the fill.
    monkeypatch.setattr(first_screen, "PART_CONCURRENCY", len(reads))

    bundled = await signed_in.get(BUNDLE, params=[("part", url) for url in reads])

    assert bundled.status_code == 200, bundled.text
    assert bundled.content == _expected_bundle(one_by_one)
    # The default entry and the one with loan payments, once each; the open questions once.
    assert detections == [2]
    assert builds == [1]


async def test_a_fill_the_start_made_before_the_page_asks_leaves_the_bundle_nothing_to_work_out(
    signed_in: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lifespan starts the fill as it ends (#2973): the bundle that follows reads its memos and
    answers what the routes answer, working none of them out again."""
    reads = first_screen_reads(TODAY)
    one_by_one = [((r := await signed_in.get(url)).status_code, r.content) for url in reads]
    assert all(code == 200 for code, _ in one_by_one), [c for c, _ in one_by_one]
    _forget_memos()
    detections = _count_detections(monkeypatch)
    builds = _count_question_builds(monkeypatch)

    await first_screen_memos.filling()
    assert detections == [2] and builds == [1]
    bundled = await signed_in.get(BUNDLE, params=[("part", url) for url in reads])

    assert bundled.status_code == 200, bundled.text
    assert bundled.content == _expected_bundle(one_by_one)
    assert detections == [2] and builds == [1], "the bundle worked out a memo the start had filed"


async def test_a_second_caller_waits_for_the_running_fill(file_ledger: Maker, monkeypatch: pytest.MonkeyPatch) -> None:
    detections = _count_detections(monkeypatch)
    _slow_stamp(monkeypatch)
    first = first_screen_memos.filling()
    assert first_screen_memos.filling() is first
    await first
    assert detections == [2]
    again = first_screen_memos.filling()
    assert again is not first
    await again
    assert detections == [2], "a memo already filed was worked out again"


async def test_after_a_write_the_next_fill_works_the_memos_out_again(
    file_ledger: Maker, monkeypatch: pytest.MonkeyPatch
) -> None:
    detections = _count_detections(monkeypatch)
    builds = _count_question_builds(monkeypatch)
    await first_screen_memos.filling()
    async with file_ledger() as s:
        await s.execute(update(Transaction).where(Transaction.amount < 0).values(description="fixture-canary"))
        await s.commit()
    await first_screen_memos.filling()
    assert detections == [4] and builds == [2]


async def test_a_shutdown_lets_a_running_fill_end(file_ledger: Maker, monkeypatch: pytest.MonkeyPatch) -> None:
    """A reader that stops waiting never cancels the fill under it, and the shutdown waits for that fill."""
    detections = _count_detections(monkeypatch)
    _slow_stamp(monkeypatch)
    reader = asyncio.create_task(asyncio.wait({first_screen_memos.filling()}))
    await asyncio.sleep(0)
    reader.cancel()
    await first_screen_memos.settled()
    fill = first_screen_memos._filling
    assert fill is not None and fill.done() and not fill.cancelled()
    assert detections == [2]


async def test_a_failed_fill_leaves_each_part_to_work_its_memo_out(
    signed_in: AsyncClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    reads = first_screen_reads(TODAY)
    one_by_one = [((r := await signed_in.get(url)).status_code, r.content) for url in reads]
    _forget_memos()

    async def failing(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("fixture-canary")

    monkeypatch.setattr(first_screen_memos, "recurring_expenses", SimpleNamespace(detect_recurring_expenses=failing))
    with caplog.at_level(logging.WARNING, logger=first_screen_memos.__name__):
        bundled = await signed_in.get(BUNDLE, params=[("part", url) for url in reads])

    assert bundled.content == _expected_bundle(one_by_one)
    failures = [r.getMessage() for r in caplog.records if r.name == first_screen_memos.__name__]
    assert failures == ["first-screen memo fill failed: RuntimeError"] * 2


async def test_a_database_the_stamp_cannot_watch_is_not_filled(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = database.build_engine("sqlite+aiosqlite:///:memory:")
    monkeypatch.setattr(first_screen_memos, "AsyncSessionLocal", async_sessionmaker(engine))
    monkeypatch.setattr(first_screen_memos, "_filling", None)
    detections = _count_detections(monkeypatch)
    try:
        await first_screen_memos.filling()
    finally:
        await engine.dispose()
    assert detections == [0]


async def test_the_readers_are_the_parts_that_read_a_memo(
    signed_in: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each read alone, the memos forgotten before it: the parts that look one up are the list's."""
    looked_up = [False]

    class Watched(dict[Any, Any]):
        def get(self, key: Any, default: Any = None) -> Any:
            looked_up[0] = True
            return super().get(key, default)

    real_open = questions._open_questions

    async def open_questions(db: AsyncSession) -> Any:
        looked_up[0] = True
        return await real_open(db)

    monkeypatch.setattr(questions, "_open_questions", open_questions)
    readers = set()
    for url in first_screen_reads(TODAY):
        _forget_memos()
        monkeypatch.setattr(recurring_expenses, "_recurring_cache", Watched())
        looked_up[0] = False
        assert (await signed_in.get(url)).status_code == 200, url
        if looked_up[0]:
            readers.add(url.partition("?")[0])
    assert readers == first_screen_memos.READERS


async def test_a_fill_that_fails_before_its_memos_is_logged_by_name_only(
    file_ledger: Maker, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def failing(_session: AsyncSession) -> None:
        raise RuntimeError("fixture-canary")

    monkeypatch.setattr(write_stamp, "memo_stamp", failing)
    with caplog.at_level(logging.WARNING):
        await first_screen_memos.filling()
    assert [r.getMessage() for r in caplog.records] == ["first-screen memo fill failed: RuntimeError"]
    assert not any(r.exc_info for r in caplog.records)
