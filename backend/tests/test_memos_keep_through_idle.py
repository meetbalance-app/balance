"""The first screen's memos keep through any idle, and never outlive a write (#2827, F2).

The recurring detection and the questions strip were memoised for ten minutes of the wall clock, so
every first read after ten idle minutes worked them out again although nothing had changed (+1.8 s
on the first screen of an invented 5-year ledger). They are filed under the database's write stamp
(`core/write_stamp`) instead. Here, on a database file as the service runs it (the suite's own is in
memory, which the stamp does not watch): a memo aged past the ten minutes is still served when
nothing was written, and after every kind of write a memo can miss — the ORM, Core, raw SQL inside
and outside a session, another connection that is not the app's, one that commits in the instant
after the app's own, a file put in the database's place — the next read works it out again and
answers from the rows. A session holding a write it has not committed neither reads nor files one.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sqlite3
import threading
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import event, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.util.concurrency import await_only, in_greenlet

from app.core import database, write_stamp
from app.core.money import to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.base import Base
from app.models.transaction import Transaction
from app.services import questions, recurring_expenses

Maker = async_sessionmaker[AsyncSession]
FIRST, OTHER = 1299, 1599  # the subscription's last payment, before and after a write, in cents


@pytest_asyncio.fixture
async def ledger(tmp_path: Path) -> AsyncIterator[tuple[AsyncEngine, Maker, Path]]:
    """A database file with one account and a monthly subscription, through the app's own engine."""
    path = tmp_path / "balance.db"
    engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    maker = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    today = today_local()
    async with maker() as s:
        s.add(
            Account(
                id="acc",
                iban="NL01MEMO0000000001",
                name="Memo",
                balance=1000.0,
                currency="EUR",
                is_active=True,
            )
        )
        for i in range(6):
            s.add(
                Transaction(
                    id=f"nf{i}",
                    account_id="acc",
                    booking_date=today - timedelta(days=30 * (5 - i) + 2),
                    amount=-12.99,
                    currency="EUR",
                    counterparty_name="Netflix International B.V.",
                    counterparty_iban="NL11NFLX0000000001",
                    description="SEPA Incasso Netflix",
                )
            )
        await s.commit()
    recurring_expenses.invalidate_recurring_cache()
    try:
        yield engine, maker, path
    finally:
        recurring_expenses.invalidate_recurring_cache()
        await engine.dispose()


def _count_detections(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """How many times the detector worked its answer out (it forgets its dates once per run)."""
    runs = [0]
    real = recurring_expenses._forget_dates

    def counting() -> None:
        runs[0] += 1
        real()

    monkeypatch.setattr(recurring_expenses, "_forget_dates", counting)
    return runs


def _age_every_memo() -> None:
    """What more than ten idle minutes did to the memos before: every deadline in the past."""
    past = datetime.now(UTC) - timedelta(seconds=1)
    for entry in recurring_expenses._recurring_cache.values():
        entry.expires_at = past
    if questions._memo is not None:
        questions._memo = questions._memo._replace(until_seconds=0.0)


def _last_paid(groups: list[recurring_expenses.RecurringExpenseGroup]) -> list[int]:
    """Each group's last payment, in cents."""
    return sorted(to_minor(g.figures.last) for g in groups if g.figures is not None)


async def _monthly(maker: Maker) -> list[int]:
    async with maker() as s:
        return _last_paid(await recurring_expenses.detect_recurring_expenses(s))


@pytest.mark.asyncio
async def test_a_memo_outlives_ten_idle_minutes_when_nothing_was_written(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """RED BEFORE #2827 F2: the detection ran again after the ten minutes, and so did the strip."""
    _engine, maker, _path = ledger
    runs = _count_detections(monkeypatch)
    first = await _monthly(maker)
    assert first and runs[0] == 1

    monkeypatch.setattr(questions, "_MEMO_ENABLED", True)
    monkeypatch.setattr(questions, "_memo", None)
    built = [0]
    real_build = questions.build_questions

    async def counting_build(db: AsyncSession) -> Any:
        built[0] += 1
        return await real_build(db)

    monkeypatch.setattr(questions, "build_questions", counting_build)
    async with maker() as s:
        strip = await questions.strip(s)

    _age_every_memo()
    # The read that wakes the page signs in first, and the session touch writes: no memo reads it.
    async with maker() as s:
        await s.execute(text("UPDATE auth_sessions SET last_seen_at = last_seen_at"))
        await s.commit()

    assert await _monthly(maker) == first
    async with maker() as s:
        assert await questions.strip(s) == strip
    assert runs[0] == 1, "the detection was worked out again after an idle with nothing written"
    assert built[0] == 1, "the questions were worked out again after an idle with nothing written"


async def _write_orm(maker: Maker, _engine: AsyncEngine, _path: Path) -> None:
    async with maker() as s:
        row = await s.get(Transaction, "nf5")
        assert row is not None
        row.amount = -15.99
        await s.commit()


async def _write_core(maker: Maker, _engine: AsyncEngine, _path: Path) -> None:
    async with maker() as s:
        await s.execute(update(Transaction).where(Transaction.id.like("nf%")).values(amount=-15.99))
        await s.commit()


async def _write_raw_in_session(maker: Maker, _engine: AsyncEngine, _path: Path) -> None:
    async with maker() as s:
        await s.execute(text("update transactions set amount_minor = -1599, amount = -15.99"))
        await s.commit()


async def _write_raw_past_the_session(_maker: Maker, engine: AsyncEngine, _path: Path) -> None:
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            "/* a comment */ UPDATE transactions SET amount_minor = -1599, amount = -15.99"
        )


async def _write_from_another_connection(_maker: Maker, _engine: AsyncEngine, path: Path) -> None:
    """A maintenance script, a second process: a connection that is not the app's."""
    other = sqlite3.connect(path)
    try:
        other.execute("UPDATE transactions SET amount_minor = -1599, amount = -15.99")
        other.commit()
    finally:
        other.close()


WRITES: list[Callable[[Maker, AsyncEngine, Path], Any]] = [
    _write_orm,
    _write_core,
    _write_raw_in_session,
    _write_raw_past_the_session,
    _write_from_another_connection,
]


@pytest.mark.parametrize("write", WRITES, ids=lambda w: w.__name__.lstrip("_"))
@pytest.mark.asyncio
async def test_after_a_write_the_memo_is_worked_out_again_from_the_rows(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch, write: Any
) -> None:
    engine, maker, path = ledger
    assert await _monthly(maker) == [FIRST]
    runs = _count_detections(monkeypatch)
    await write(maker, engine, path)
    assert await _monthly(maker) == [OTHER]
    assert runs[0] == 1


@pytest.mark.asyncio
async def test_a_commit_in_the_instant_after_the_apps_own_is_not_taken_for_it(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bracket around the app's commit: another connection that commits right after it, before
    the watch is read again, must still count, or the memo would keep the old rows."""
    engine, maker, path = ledger
    assert await _monthly(maker) == [FIRST]
    dialect: Any = engine.sync_engine.dialect
    driver_commit = dialect._write_stamp_commit

    def commit_then_another(fairy: Any) -> None:
        driver_commit(fairy)
        other = sqlite3.connect(path)
        try:
            other.execute("UPDATE transactions SET amount_minor = -1599, amount = -15.99")
            other.commit()
        finally:
            other.close()

    monkeypatch.setattr(dialect, "_write_stamp_commit", commit_then_another)
    async with maker() as s:
        await s.execute(text("UPDATE accounts SET name = 'Memo 2'"))
        await s.commit()
    monkeypatch.setattr(dialect, "_write_stamp_commit", driver_commit)
    assert await _monthly(maker) == [OTHER]


@pytest.mark.asyncio
async def test_a_session_holding_a_write_neither_reads_nor_files_a_memo(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _engine, maker, _path = ledger
    assert await _monthly(maker) == [FIRST]
    runs = _count_detections(monkeypatch)
    async with maker() as s:
        await s.execute(text("UPDATE transactions SET amount_minor = -1599, amount = -15.99"))
        assert await write_stamp.memo_stamp(s) == write_stamp.PENDING
        groups = await recurring_expenses.detect_recurring_expenses(s)
        assert _last_paid(groups) == [OTHER]
        await s.rollback()
    assert runs[0] == 1
    # The rolled-back rows were never filed: the memo of the rows as they are is served again.
    assert await _monthly(maker) == [FIRST]
    assert runs[0] == 1


@pytest.mark.asyncio
async def test_no_table_a_memo_skips_carries_a_trigger(
    ledger: tuple[AsyncEngine, Maker, Path],
) -> None:
    """A write to a table on `NO_MEMO_READS` moves no stamp, so it must not write elsewhere."""
    engine, _maker, _path = ledger
    async with engine.connect() as conn:
        triggers = (
            await conn.exec_driver_sql("SELECT tbl_name FROM sqlite_master WHERE type = 'trigger'")
        ).all()
    assert triggers, "the schema has its triggers"
    assert not {name.lower() for (name,) in triggers} & write_stamp.NO_MEMO_READS


@pytest.mark.asyncio
async def test_a_database_in_memory_keeps_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = database.build_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with AsyncSession(engine) as s:
            assert await write_stamp.memo_stamp(s) is None
    finally:
        await engine.dispose()


@pytest.mark.parametrize(
    ("statement", "kind"),
    [
        ("SELECT * FROM transactions", None),
        ("  -- note\n select 1", None),
        ("WITH x AS (SELECT 1) SELECT * FROM x", None),
        ("PRAGMA data_version", None),
        ("PRAGMA busy_timeout = 15000", None),
        ("PRAGMA main.cache_size = -2000", None),
        ("PRAGMA table_info(transactions)", None),
        ("PRAGMA user_version = 7", "memo"),
        ("PRAGMA writable_schema(1)", "memo"),
        ("BEGIN IMMEDIATE", None),
        ("SAVEPOINT sa_1", None),
        ("UPDATE auth_sessions SET last_seen_at=? WHERE id=?", "other"),
        ('UPDATE "auth_sessions" SET x=1', "other"),
        ("UPDATE main.auth_sessions SET x=1", "memo"),
        ("INSERT INTO transactions (id) VALUES (?)", "memo"),
        ("INSERT OR REPLACE INTO categories (id) VALUES (?)", "memo"),
        ("REPLACE INTO accounts (id) VALUES (?)", "memo"),
        ("DELETE FROM auth_sessions WHERE id=?", "other"),
        ("/* x */ DELETE FROM transactions", "memo"),
        ("WITH x AS (SELECT 1) UPDATE transactions SET amount = 1", "memo"),
        ("CREATE TABLE t (x)", "memo"),
        ("VACUUM", "memo"),
        ("(SELECT 1)", "memo"),
    ],
)
def test_every_statement_is_read_for_what_it_writes(statement: str, kind: str | None) -> None:
    assert write_stamp._write_kind(statement) == kind


@pytest.mark.asyncio
async def test_a_file_put_in_the_databases_place_is_read_anew(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A restore moves another file over the database: the watch still holds the old one, which
    nobody writes again, so only the file's own identity can tell."""
    engine, maker, path = ledger
    copy = path.with_name("restored.db")
    await engine.dispose()
    flush = sqlite3.connect(path)
    flush.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    flush.close()
    shutil.copy(path, copy)
    other = sqlite3.connect(copy)
    other.execute("UPDATE transactions SET amount_minor = -1599, amount = -15.99")
    other.commit()
    other.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    other.close()
    # The memo of the file as it is now, filed after the checkpoint above moved the watch.
    assert await _monthly(maker) == [FIRST]
    runs = _count_detections(monkeypatch)
    assert await _monthly(maker) == [FIRST]
    assert runs[0] == 0
    await engine.dispose()
    for suffix in ("-wal", "-shm"):
        if os.path.exists(f"{path}{suffix}"):
            os.remove(f"{path}{suffix}")
    os.replace(copy, path)
    assert await _monthly(maker) == [OTHER]
    assert runs[0] == 1


def _restored_copy(path: Path) -> Path:
    """A copy of the database beside it whose subscription costs OTHER, the WAL emptied first."""
    flush = sqlite3.connect(path)
    flush.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    flush.close()
    copy = path.with_name("restored.db")
    shutil.copy(path, copy)
    other = sqlite3.connect(copy)
    other.execute("UPDATE transactions SET amount_minor = -1599, amount = -15.99")
    other.commit()
    other.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    other.close()
    return copy


def _swap(copy: Path, path: Path) -> None:
    """What the restore does: the WAL and SHM aside, the copy over the database."""
    for suffix in ("-wal", "-shm"):
        if os.path.exists(f"{path}{suffix}"):
            os.remove(f"{path}{suffix}")
    os.replace(copy, path)


@pytest.mark.asyncio
async def test_a_connection_still_on_the_replaced_file_files_no_memo(
    ledger: tuple[AsyncEngine, Maker, Path],
) -> None:
    """#2997: a restore swaps the file while a request holds a connection the pool's dispose cannot
    close. That connection still reads the old file; a memo it made was filed under the stamp the
    watch had just moved for the new one, and every later read was served the pre-restore figure."""
    engine, maker, path = ledger
    copy = _restored_copy(path)
    assert await _monthly(maker) == [FIRST]
    async with maker() as held:
        await held.execute(text("SELECT 1"))  # checked out: the dispose below leaves it open
        await engine.dispose()
        _swap(copy, path)
        assert _last_paid(await recurring_expenses.detect_recurring_expenses(held)) == [FIRST]
    assert await _monthly(maker) == [OTHER]


@pytest.mark.asyncio
async def test_a_connection_opened_while_the_file_is_swapped_files_no_memo(
    ledger: tuple[AsyncEngine, Maker, Path],
) -> None:
    """The swap in the instant between the connection's open and the look at the file it opened: the
    connection cannot tell which file it holds, so it neither reads a memo nor files one."""
    engine, maker, path = ledger
    copy = _restored_copy(path)
    assert await _monthly(maker) == [FIRST]
    await engine.dispose()

    swapped: list[bool] = []

    def swap_once(_dbapi_conn: Any, _record: Any) -> None:
        if not swapped:
            swapped.append(True)
            _swap(copy, path)

    # First of the connect listeners: after the open, before the watch looks at the file.
    event.listen(engine.sync_engine, "connect", swap_once, insert=True)
    async with maker() as opened:
        assert await write_stamp.memo_stamp(opened) == write_stamp.PENDING
        assert _last_paid(await recurring_expenses.detect_recurring_expenses(opened)) == [FIRST]
    await engine.dispose()
    assert await _monthly(maker) == [OTHER]


@pytest.mark.asyncio
async def test_a_commit_cancelled_while_it_waits_for_the_bracket_keeps_its_write_marked(
    ledger: tuple[AsyncEngine, Maker, Path],
) -> None:
    """#2997: the mark was taken off before the wait for the bracket, so a commit cancelled there left
    a session holding a write that read and filed memos as if it held none."""
    _engine, maker, path = ledger
    the_watch = write_stamp._watches[os.path.abspath(path)]
    async with maker() as s:
        await s.execute(update(Transaction).where(Transaction.id == "nf0").values(description="x"))
        assert await write_stamp.memo_stamp(s) == write_stamp.PENDING
        held = (await s.connection()).sync_connection
        assert held is not None
        info = held.connection.info
        lock = the_watch.loop_bracket()
        await lock.acquire()
        try:
            commit = asyncio.ensure_future(s.commit())
            for _ in range(20):
                await asyncio.sleep(0)
            assert not commit.done()
            commit.cancel()
            with pytest.raises(asyncio.CancelledError):
                await commit
        finally:
            lock.release()
        assert info.get(write_stamp._WROTE) == "memo"
        await s.rollback()


def _foreign_write(path: Path) -> None:
    other = sqlite3.connect(path)
    try:
        other.execute("UPDATE transactions SET amount_minor = -1599, amount = -15.99")
        other.commit()
    finally:
        other.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("when", ["before_the_second_own_read", "after_the_second_own_read"])
async def test_a_commit_in_every_gap_after_the_apps_own_counts(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    """After the app's commit the bracket reads the watch, then the connection's own version. Another
    connection's commit just before that last read moves it; one just after it lands past the watch's
    read. Either way it counts, on a commit that moves nothing of its own (the session touch)."""
    _engine, maker, path = ledger
    assert await _monthly(maker) == [FIRST]
    real = write_stamp._own_version
    calls = [0]

    def own_version_with_a_write(fairy: Any) -> int | None:
        calls[0] += 1
        if calls[0] == 2 and when == "before_the_second_own_read":
            _foreign_write(path)
        version = real(fairy)
        if calls[0] == 2 and when == "after_the_second_own_read":
            _foreign_write(path)
        return version

    monkeypatch.setattr(write_stamp, "_own_version", own_version_with_a_write)
    async with maker() as s:
        await s.execute(text("UPDATE auth_sessions SET last_seen_at = last_seen_at"))
        await s.commit()
    monkeypatch.setattr(write_stamp, "_own_version", real)
    assert calls[0] == 2
    assert await _monthly(maker) == [OTHER]


def test_a_watch_reopened_after_a_failed_read_counts_a_write_it_missed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reopened watch's data_version starts afresh and may equal the old one: a failed read forgets
    the baseline, so the write made while the watch was closed still moves the stamp."""
    path = tmp_path / "w.db"
    setup = sqlite3.connect(path)
    setup.execute("PRAGMA journal_mode = WAL")
    setup.execute("CREATE TABLE t (x)")
    setup.commit()
    the_watch = write_stamp._Watch(str(path))
    first = the_watch.stamp()
    assert first is not None
    real_stat = write_stamp.os.stat
    monkeypatch.setattr(
        write_stamp.os, "stat", lambda *_a, **_k: (_ for _ in ()).throw(OSError("fixture-canary"))
    )
    assert the_watch.before_commit() is None  # the read fails, and the watch is closed
    monkeypatch.setattr(write_stamp.os, "stat", real_stat)
    setup.execute("INSERT INTO t VALUES (1)")
    setup.commit()
    setup.close()
    assert the_watch.stamp() != first


def _own_commit_in_a_thread(path: Path, statement: str) -> threading.Thread:
    """A commit of this process on a second engine of the same file (a second pooled connection, as
    two parts of one bundle are), started in a thread of its own and left running."""

    async def write() -> None:
        engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
        try:
            async with engine.connect() as conn:
                await conn.execute(text(statement))
                await conn.commit()
        finally:
            await engine.dispose()

    thread = threading.Thread(target=asyncio.run, args=(write(),))
    thread.start()
    return thread


async def _two_own_commits_overlapping(
    engine: AsyncEngine,
    path: Path,
    monkeypatch: pytest.MonkeyPatch,
    statement: str,
    foreign: bool = False,
) -> None:
    """The app's commit, and a second one of this process that comes in right after it, while the
    first one's bracket is still reading the watch (#2973). `foreign`: another program commits in that
    bracket first."""
    dialect: Any = engine.sync_engine.dialect
    driver_commit = dialect._write_stamp_commit
    second: list[threading.Thread] = []

    def commit_then_ours(fairy: Any) -> None:
        driver_commit(fairy)
        if not second:
            if foreign:
                _foreign_write(path)
            second.append(_own_commit_in_a_thread(path, statement))
            # Long enough for the second commit to land inside this bracket, if the bracket lets it.
            second[0].join(timeout=0.5)

    monkeypatch.setattr(dialect, "_write_stamp_commit", commit_then_ours)
    async with async_sessionmaker(engine)() as s:
        await s.execute(text(statement))
        await s.commit()
    monkeypatch.setattr(dialect, "_write_stamp_commit", driver_commit)
    await asyncio.to_thread(second[0].join, 30)
    assert not second[0].is_alive()


def _a_session_row(path: Path) -> None:
    """One session row, so a touch of it is a commit that changes the file."""
    other = sqlite3.connect(path)
    try:
        other.execute(
            "INSERT INTO auth_sessions (user_id, token_hash, created_at, expires_at, idle_expires_at,"
            " last_seen_at, csrf_token) VALUES (1, 'fixture-canary', '2026-01-01', '2099-01-01',"
            " '2099-01-01', '2026-01-01', 'fixture-canary')"
        )
        other.commit()
    finally:
        other.close()


async def _stamp(maker: Maker) -> Any:
    async with maker() as s:
        return await write_stamp.memo_stamp(s)


def _side_by_side_on_one_loop(
    path: Path, statement: str, rounds: int, monkeypatch: pytest.MonkeyPatch, beside: str = "write"
) -> tuple[Any, Any]:
    """The app's shape (#2973): one event loop, one engine, two commits of its own at once, `rounds`
    times; on a thread of its own with a watchdog, because a commit that blocks the loop's thread
    would stop every timeout on that loop too. Each bracket's last read is one slow round trip, as on
    a busy box, so the other commit lands inside it unless the brackets wait for each other. The
    stamps before and after. `beside="read"`: the second is a memo's stamp read, not a commit."""
    out: list[Any] = []
    real = write_stamp._own_version
    calls = [0]

    def slow_after_the_commit(fairy: Any) -> int | None:
        calls[0] += 1
        if calls[0] % 2 == 0 and in_greenlet():
            await_only(asyncio.sleep(0.02))
        return real(fairy)

    monkeypatch.setattr(write_stamp, "_own_version", slow_after_the_commit)

    async def run() -> None:
        engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
        try:
            maker = async_sessionmaker(engine)

            async def write() -> None:
                async with maker() as s:
                    await s.execute(text(statement))
                    await s.commit()

            async def read() -> None:
                await asyncio.sleep(0.01)  # into the first one's bracket
                await _stamp(maker)

            out.append(await _stamp(maker))
            for _ in range(rounds):
                await asyncio.gather(write(), write() if beside == "write" else read())
            out.append(await _stamp(maker))
        finally:
            await engine.dispose()

    thread = threading.Thread(target=asyncio.run, args=(run(),), daemon=True)
    thread.start()
    thread.join(timeout=60)
    assert not thread.is_alive(), "two commits at once on one loop stopped the loop"
    assert calls[0] >= (4 if beside == "write" else 2) * rounds, calls
    return out[0], out[1]


def test_own_session_touches_side_by_side_on_one_loop_neither_stop_it_nor_count_as_foreign(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two session touches at once (two parts of one bundle) moved `foreign` and made every memo
    stale; holding a thread lock across the bracket's round trips stopped the loop instead."""
    _engine, _maker, path = ledger
    _a_session_row(path)
    before, after = _side_by_side_on_one_loop(
        path, "UPDATE auth_sessions SET last_seen_at = last_seen_at || 'x'", 20, monkeypatch
    )
    assert after == before


def test_own_memo_writes_side_by_side_on_one_loop_move_only_our_count(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    _engine, _maker, path = ledger
    before, after = _side_by_side_on_one_loop(
        path, "UPDATE accounts SET name = name || 'x'", 10, monkeypatch
    )
    assert after == write_stamp.Stamp(before.own + 20, before.foreign)


def test_a_memo_stamp_read_beside_an_own_commit_does_not_count_it_as_foreign(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stamp read between the app's commit and its bracket's last read took that commit for another
    program's, and the bracket then counted it again: two moves of `foreign` for a session touch."""
    _engine, _maker, path = ledger
    _a_session_row(path)
    before, after = _side_by_side_on_one_loop(
        path,
        "UPDATE auth_sessions SET last_seen_at = last_seen_at || 'x'",
        20,
        monkeypatch,
        beside="read",
    )
    assert after == before


@pytest.mark.asyncio
async def test_another_programs_commit_among_two_overlapping_own_ones_still_counts(
    ledger: tuple[AsyncEngine, Maker, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, maker, path = ledger
    _a_session_row(path)
    assert await _monthly(maker) == [FIRST]
    before = await _stamp(maker)
    await _two_own_commits_overlapping(
        engine,
        path,
        monkeypatch,
        "UPDATE auth_sessions SET last_seen_at = last_seen_at || 'x'",
        foreign=True,
    )
    assert (await _stamp(maker)).foreign > before.foreign
    assert await _monthly(maker) == [OTHER]
