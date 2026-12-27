"""The calendar jobs a start catches up (`app/services/job_catch_up.py`).

Before this, a daily, weekly or monthly job whose time passed while the instance was not running
was skipped: the scheduler keeps no job store and plans every cron job forward from the start.
"""

from __future__ import annotations

import ast
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from apscheduler.job import Job
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import delete, select

from app.models.app_setting import AppSetting
from app.services import background_work, job_catch_up
from app.services.settings_store import DB_MANAGED_KEYS

MAIN = Path(__file__).resolve().parents[1] / "app" / "main.py"
SLOTS = dict(job_catch_up.CATCH_UP)


def _lifespan() -> ast.AsyncFunctionDef:
    tree = ast.parse(MAIN.read_text(encoding="utf-8"))
    return next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "lifespan")


def _cron_job_ids() -> set[str]:
    """Every job the lifespan registers on a calendar trigger, read from the source."""
    ids: set[str] = set()
    for call in ast.walk(_lifespan()):
        if not (isinstance(call, ast.Call) and ast.unparse(call.func) == "scheduler.add_job"):
            continue
        kw = {k.arg: k.value for k in call.keywords}
        trigger = ast.unparse(kw["trigger"])
        if trigger.startswith(("_cron(", "cron_at(", "CronTrigger(", "_simplefin_trigger(")):
            ids.add(ast.literal_eval(kw["id"]))
    return ids


def test_every_calendar_job_of_the_start_is_caught_up_or_named_why_not() -> None:
    caught = set(SLOTS)
    assert len(caught) == len(job_catch_up.CATCH_UP)
    assert not caught & set(job_catch_up.NOT_CAUGHT_UP)
    assert caught | set(job_catch_up.NOT_CAUGHT_UP) == _cron_job_ids()


def test_the_slots_run_in_order_within_the_wakers_window() -> None:
    seconds = [s for _, s in job_catch_up.CATCH_UP]
    assert seconds == sorted(set(seconds))
    assert seconds[0] > 0 and timedelta(seconds=seconds[-1]) < background_work.DUE_WITHIN


def test_the_start_records_before_it_starts_and_catches_up_after_the_arming() -> None:
    """`prepare` before `scheduler.start()` (no run can begin unrecorded), `plan` after the arming
    (a job parked for want of configuration stays parked)."""
    order = [
        ast.unparse(call.func)
        for call in ast.walk(_lifespan())
        if isinstance(call, ast.Call)
        and ast.unparse(call.func)
        in {"job_catch_up.prepare", "scheduler.start", "arm_conditional_jobs", "job_catch_up.plan"}
    ]
    lines = {
        ast.unparse(call.func): call.lineno
        for call in ast.walk(_lifespan())
        if isinstance(call, ast.Call) and ast.unparse(call.func) in set(order)
    }
    assert sorted(lines, key=lines.__getitem__) == [
        "job_catch_up.prepare", "scheduler.start", "arm_conditional_jobs", "job_catch_up.plan",
    ]


def test_the_records_are_no_settings() -> None:
    assert not any(key.startswith(job_catch_up.KEY_PREFIX) for key in DB_MANAGED_KEYS)


@pytest.mark.parametrize(
    ("last_run", "now", "expected"),
    [
        # The run at 08:00 served 08:00; nothing fell due until tomorrow's.
        (datetime(2026, 11, 16, 8, 0, tzinfo=UTC), datetime(2026, 11, 17, 7, 59, tzinfo=UTC), False),
        (datetime(2026, 11, 16, 8, 0, tzinfo=UTC), datetime(2026, 11, 17, 8, 0, tzinfo=UTC), True),
        (datetime(2026, 11, 16, 8, 0, 5, tzinfo=UTC), datetime(2026, 11, 17, 9, 0, tzinfo=UTC), True),
        # Several days down: one due time is enough, and the catch-up is still one run.
        (datetime(2026, 11, 10, 9, 0, tzinfo=UTC), datetime(2026, 11, 17, 9, 0, tzinfo=UTC), True),
        # A record ahead of the clock (the clock went back) catches nothing up.
        (datetime(2026, 11, 18, 9, 0, tzinfo=UTC), datetime(2026, 11, 17, 9, 0, tzinfo=UTC), False),
    ],
)
def test_missed_is_a_due_time_after_the_last_run(last_run: datetime, now: datetime, expected: bool) -> None:
    assert job_catch_up.missed(CronTrigger(hour=8, minute=0, timezone=UTC), last_run, now) is expected


def test_a_weekly_job_misses_only_across_its_day() -> None:
    monday = CronTrigger(day_of_week="mon", hour=8, minute=30, timezone=UTC)
    last = datetime(2026, 11, 9, 8, 30, tzinfo=UTC)  # a Monday's run
    assert not job_catch_up.missed(monday, last, datetime(2026, 11, 15, 23, 0, tzinfo=UTC))
    assert job_catch_up.missed(monday, last, datetime(2026, 11, 17, 10, 0, tzinfo=UTC))


# --- against a real scheduler and the test database ---------------------------------------------

JOB = "daily_alert_email"


@pytest.fixture
async def records(own_session: None) -> None:
    """The test database lives for the session: each test starts without a record."""
    async with job_catch_up.AsyncSessionLocal() as session:
        await session.execute(delete(AppSetting).where(AppSetting.key.startswith(job_catch_up.KEY_PREFIX)))
        await session.commit()


def _scheduler(job: Callable[[], Awaitable[None]], *, at: datetime) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(job, trigger=CronTrigger(hour=at.hour, minute=at.minute, timezone=UTC), id=JOB)
    return scheduler


def _job(scheduler: AsyncIOScheduler) -> Job:
    job = scheduler.get_job(JOB)
    assert job is not None
    return job


async def _start(
    job: Callable[[], Awaitable[None]], *, regular: datetime, now: datetime
) -> tuple[AsyncIOScheduler, list[str]]:
    """One start: record, start without running anything, catch up."""
    scheduler = _scheduler(job, at=regular)
    await job_catch_up.prepare(scheduler, now)
    scheduler.start(paused=True)
    return scheduler, await job_catch_up.plan(scheduler, now)


async def _nothing() -> None:
    return None


async def test_a_job_that_fell_due_while_not_running_runs_once_in_its_slot(records: None) -> None:
    now = datetime.now(tz=UTC)
    await job_catch_up.note_run(JOB, now - timedelta(days=2))
    seen: list[datetime | None] = []

    async def job() -> None:
        seen.append((await job_catch_up.read_last_runs()).get(JOB))

    scheduler, caught = await _start(job, regular=now + timedelta(hours=12), now=now)
    try:
        assert caught == [JOB]
        assert _job(scheduler).next_run_time == now + timedelta(seconds=SLOTS[JOB])
        # The catch-up run: its start is on record before its work begins.
        await _job(scheduler).func()
    finally:
        scheduler.shutdown(wait=False)
    assert len(seen) == 1 and seen[0] is not None and seen[0] >= now

    # The next start, the same day: that due time was served, so nothing runs again.
    scheduler, caught = await _start(job, regular=now + timedelta(hours=12), now=now + timedelta(minutes=40))
    scheduler.shutdown(wait=False)
    assert caught == []
    assert len(seen) == 1


@pytest.mark.parametrize(("before_due", "caught_up"), [(timedelta(0), False), (timedelta(minutes=1), True)])
async def test_a_run_at_the_due_time_serves_it(records: None, before_due: timedelta, caught_up: bool) -> None:
    now = datetime.now(tz=UTC).replace(second=0, microsecond=0)
    due = now - timedelta(hours=1)
    await job_catch_up.note_run(JOB, due - before_due)
    scheduler, caught = await _start(_nothing, regular=due, now=now)
    scheduler.shutdown(wait=False)
    assert caught == ([JOB] if caught_up else [])


async def test_without_a_record_the_start_writes_one_and_catches_nothing_up(records: None) -> None:
    now = datetime.now(tz=UTC)
    scheduler, caught = await _start(_nothing, regular=now + timedelta(hours=12), now=now)
    scheduler.shutdown(wait=False)
    assert caught == []
    assert (await job_catch_up.read_last_runs())[JOB] == now


async def test_a_parked_job_stays_parked(records: None) -> None:
    now = datetime.now(tz=UTC)
    await job_catch_up.note_run(JOB, now - timedelta(days=2))
    regular = now + timedelta(hours=12)
    scheduler = _scheduler(_nothing, at=regular)
    await job_catch_up.prepare(scheduler, now)
    scheduler.start(paused=True)
    scheduler.pause_job(JOB)
    try:
        assert await job_catch_up.plan(scheduler, now) == []
        assert _job(scheduler).next_run_time is None
    finally:
        scheduler.shutdown(wait=False)
    # What fell due while it waited for configuration is not owed: the record is its last due time.
    assert (await job_catch_up.read_last_runs())[JOB] == (regular - timedelta(days=1)).replace(second=0, microsecond=0)


async def test_a_regular_run_due_within_the_window_is_left_to_serve_it(records: None) -> None:
    now = datetime.now(tz=UTC).replace(second=0, microsecond=0)
    await job_catch_up.note_run(JOB, now - timedelta(days=2))
    scheduler, caught = await _start(_nothing, regular=now + timedelta(minutes=3), now=now)
    regular = _job(scheduler).next_run_time
    scheduler.shutdown(wait=False)
    assert caught == []
    assert regular == now + timedelta(minutes=3)


async def test_a_record_never_moves_backwards(records: None) -> None:
    now = datetime.now(tz=UTC)
    await job_catch_up.note_run(JOB, now)
    await job_catch_up.note_run(JOB, now - timedelta(days=1))
    assert (await job_catch_up.read_last_runs())[JOB] == now


async def test_an_unreadable_record_counts_as_none_and_is_overwritten(records: None) -> None:
    async with job_catch_up.AsyncSessionLocal() as session:
        session.add(AppSetting(key=job_catch_up.KEY_PREFIX + JOB, value="yesterday"))
        await session.commit()
    assert JOB not in await job_catch_up.read_last_runs()
    await job_catch_up.note_run(JOB, datetime(2026, 11, 17, 9, 0, tzinfo=UTC))
    async with job_catch_up.AsyncSessionLocal() as session:
        stored = (
            await session.execute(select(AppSetting.value).where(AppSetting.key == job_catch_up.KEY_PREFIX + JOB))
        ).scalar_one()
    assert stored == "2026-11-17T09:00:00+00:00"


async def test_a_record_that_cannot_be_written_does_not_stop_the_job(
    records: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[bool] = []

    async def job() -> None:
        ran.append(True)

    async def broken(_job_id: str, _at: datetime) -> None:
        raise RuntimeError("database is locked")

    scheduler = _scheduler(job, at=datetime.now(tz=UTC) + timedelta(hours=12))
    await job_catch_up.prepare(scheduler, datetime.now(tz=UTC))
    monkeypatch.setattr(job_catch_up, "note_run", broken)
    await _job(scheduler).func()
    assert ran == [True]


async def test_a_catch_up_before_the_regular_time_sends_the_days_notice_once(records: None) -> None:
    """Started at 07:30 after a day the instance was not running: the catch-up sends the alert mail,
    and the regular 08:00 run of the same morning is skipped, not sent again."""
    now = datetime.now(tz=UTC)
    await job_catch_up.note_run(JOB, now - timedelta(days=1, hours=1))
    sent: list[bool] = []

    async def mail() -> None:
        sent.append(True)

    scheduler, caught = await _start(mail, regular=now + timedelta(minutes=30), now=now)
    try:
        assert caught == [JOB]
        await _job(scheduler).func()  # the catch-up
        await _job(scheduler).func()  # the regular run, minutes later
    finally:
        scheduler.shutdown(wait=False)
    assert sent == [True]


async def test_a_job_that_is_no_notice_is_never_skipped(records: None) -> None:
    ran: list[bool] = []

    async def snapshot() -> None:
        ran.append(True)

    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(snapshot, trigger=CronTrigger(hour=23, minute=55, timezone=UTC), id="daily_net_worth_snapshot")
    await job_catch_up.prepare(scheduler, datetime.now(tz=UTC))
    job = scheduler.get_job("daily_net_worth_snapshot")
    assert job is not None
    await job.func()
    await job.func()
    assert ran == [True, True]


async def test_a_record_the_clock_cannot_reach_catches_nothing_up_and_stops_no_start(records: None) -> None:
    await job_catch_up.note_run(JOB, datetime.max.replace(tzinfo=UTC))
    now = datetime.now(tz=UTC)
    scheduler, caught = await _start(_nothing, regular=now + timedelta(hours=12), now=now)
    scheduler.shutdown(wait=False)
    assert caught == []


def test_missed_and_last_due_on_the_installations_clock_across_the_autumn_change() -> None:
    zone = ZoneInfo("Europe/Amsterdam")
    trigger = CronTrigger(hour=8, minute=0, timezone=zone)
    saturday = datetime(2026, 10, 24, 8, 0, tzinfo=zone)  # the clocks go back on Sunday 25 October
    monday = datetime(2026, 10, 26, 7, 0, tzinfo=zone)
    assert job_catch_up.missed(trigger, saturday, monday)  # Sunday's 08:00 (CET) passed
    assert job_catch_up.last_due(trigger, monday) == datetime(2026, 10, 25, 8, 0, tzinfo=zone)
    assert not job_catch_up.missed(trigger, datetime(2026, 10, 25, 8, 0, tzinfo=zone), monday)
