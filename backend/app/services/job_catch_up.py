"""Catch up the calendar jobs whose time passed while the instance was not running.

The scheduler keeps no job store, so a start plans each cron job forward and a missed due time was
skipped. Each `CATCH_UP` job records when it begins a run (`app_settings`, no setting); a start runs
a job that fell due after its record once, at its slot. Why each other cron job is not caught up:
`NOT_CAUGHT_UP`. The design: docs/rules/backend-architecture.md, "A calendar job whose time passed".
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.base import BaseScheduler
from apscheduler.triggers.base import BaseTrigger
from sqlalchemy import select

from app.core.database import AsyncSessionLocal
from app.models.app_setting import AppSetting
from app.services.background_work import DUE_WITHIN

logger = logging.getLogger(__name__)

KEY_PREFIX = "scheduler.last_run."

#: In the order they run, with their slot in seconds after the start, all within `DUE_WITHIN`: the
#: rates before the snapshot; the notices after the overdue bank sync (+60 s); the heavy ones last.
CATCH_UP: tuple[tuple[str, int], ...] = (
    ("daily_session_cleanup", 15),
    ("daily_activity_prune", 25),
    ("weekly_catdecision_prune", 35),
    ("weekly_nw_snapshot_prune", 45),
    ("weekly_acct_balance_snapshot_prune", 55),
    ("weekly_assistant_history_prune", 65),
    ("weekly_disk_retention_prune", 75),
    ("daily_fx_refresh", 90),
    # Writes TODAY's row; the missed day stays missing on purpose (`history_health`).
    ("daily_net_worth_snapshot", 105),
    ("daily_token_expiry_check", 120),
    ("daily_alert_email", 135),
    ("daily_report_subscriptions", 150),
    ("daily_large_debit_check", 165),
    ("daily_upcoming_bill_check", 180),
    ("daily_budget_check", 195),
    ("weekly_copilot_digest", 210),
    # Reports the month before today's: the one the 1st's run would have reported.
    ("monthly_report", 225),
    ("daily_waitlist_terms", 240),
    ("nightly_category_proposals", 250),
    ("weekly_ml_retrain", 260),
    ("monthly_db_vacuum", 275),
)

#: Every other cron job of the lifespan, and why a start does not catch it up.
NOT_CAUGHT_UP: dict[str, str] = {
    "daily_auto_backup": (
        "a start often follows an update or a restore; a copy taken then would rotate a good copy "
        "out of the seven kept, and the update keeps its own copy (a hosted instance keeps none)"
    ),
    "restore_drill": (
        "drills the newest copy on its own interval, and the copies are the backup job's, which a "
        "start does not catch up either; nothing it would find is lost by waiting for its next night"
    ),
    "monthly_envelope_close": "every start closes the past months already (`_scheduled_envelope_close`)",
    "daily_receipt_ocr_backfill": "every start runs it already (`startup_receipt_ocr_backfill_once`)",
    "nightly_demo_db_reset": "the demo seeds its databases at every start already",
    "simplefin_sync": (
        "a bank sync several times a day, not a calendar job; like the Enable Banking sync, its "
        "catch-up belongs to the sync itself"
    ),
}


#: The jobs that tell the reader something and keep no "already told" state of their own: a run of
#: one that begins less than `NOTICE_GAP` after the last is skipped (and recorded), so a catch-up at
#: 07:32 and the regular 08:00 do not both send the day's mail.
NOTICES = frozenset(
    {"daily_alert_email", "daily_upcoming_bill_check", "daily_budget_check", "weekly_copilot_digest", "monthly_report"}
)
NOTICE_GAP = timedelta(hours=12)


def _key(job_id: str) -> str:
    return KEY_PREFIX + job_id


def _parse(value: str) -> datetime | None:
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


async def read_last_runs() -> dict[str, datetime]:
    """Each job's recorded start of its last run; a row that does not parse counts as no record."""
    async with AsyncSessionLocal() as session:
        rows = (
            await session.execute(
                select(AppSetting.key, AppSetting.value).where(AppSetting.key.startswith(KEY_PREFIX))
            )
        ).all()
    runs = {key.removeprefix(KEY_PREFIX): _parse(value) for key, value in rows}
    return {job_id: at for job_id, at in runs.items() if at is not None}


async def note_run(job_id: str, at: datetime) -> None:
    """Record that `job_id` began a run at `at`; a record is never moved backwards."""
    async with AsyncSessionLocal() as session:
        row = await session.get(AppSetting, _key(job_id))
        if row is None:
            session.add(AppSetting(key=_key(job_id), value=at.astimezone(UTC).isoformat()))
        else:
            known = _parse(row.value)
            if known is not None and known >= at:
                return
            row.value = at.astimezone(UTC).isoformat()
        await session.commit()


def missed(trigger: BaseTrigger, last_run: datetime, now: datetime) -> bool:
    """Whether `trigger` fell due after `last_run` and at or before `now`."""
    due = trigger.get_next_fire_time(last_run, now)
    return due is not None and last_run < due <= now


def last_due(trigger: BaseTrigger, now: datetime) -> datetime | None:
    """The trigger's latest due time at or before `now`, within the 32 days a monthly job needs."""
    due, latest = trigger.get_next_fire_time(None, now - timedelta(days=32)), None
    while due is not None and due <= now:
        latest, due = due, trigger.get_next_fire_time(due, due)
    return latest


async def _last_run(job_id: str) -> datetime | None:
    async with AsyncSessionLocal() as session:
        row = await session.get(AppSetting, _key(job_id))
    return None if row is None else _parse(row.value)


def _recorded(job_id: str, func: Callable[[], Awaitable[None]]) -> Callable[[], Awaitable[None]]:
    async def run() -> None:
        now = datetime.now(tz=UTC)
        try:
            last = await _last_run(job_id) if job_id in NOTICES else None
            await note_run(job_id, now)
        except Exception:
            # It runs anyway, as before this record existed; the next start may run it once more.
            logger.warning("Could not record the start of %s; it runs anyway.", job_id, exc_info=True)
            last = None
        if last is not None and timedelta(0) <= now - last < NOTICE_GAP:
            logger.info("%s ran less than %s ago; this run is skipped.", job_id, NOTICE_GAP)
            return
        await func()

    run.__name__ = getattr(func, "__name__", job_id)
    return run


async def prepare(scheduler: BaseScheduler, now: datetime) -> None:
    """Before the start: wrap each job to record its runs, and write a first record where none is."""
    present: list[str] = []
    for job_id, _ in CATCH_UP:
        if (job := scheduler.get_job(job_id)) is not None:
            scheduler.modify_job(job_id, func=_recorded(job_id, job.func))
            present.append(job_id)
    try:
        last = await read_last_runs()
        for job_id in present:
            if job_id not in last:
                await note_run(job_id, now)
    except Exception:
        logger.warning("Could not read or write the jobs' first records.", exc_info=True)


async def plan(scheduler: BaseScheduler, now: datetime) -> list[str]:
    """After the arming, on the records as they are now: move each job that missed a due time to its
    slot, unless its regular run is due within `DUE_WITHIN`. A parked job stays parked, and its
    record moves to its last due time: what fell due while it waited for configuration is not owed.
    Returns the ids caught up; a failure catches that job up not at all."""
    try:
        last = await read_last_runs()
    except Exception:
        logger.warning("Could not read the jobs' last runs; this start catches nothing up.", exc_info=True)
        return []
    caught: list[str] = []
    for job_id, seconds in CATCH_UP:
        job = scheduler.get_job(job_id)
        last_run = last.get(job_id)
        if job is None or last_run is None:
            continue
        try:
            if job.next_run_time is None:
                if (due := last_due(job.trigger, now)) is not None:
                    await note_run(job_id, due)
                continue
            if not missed(job.trigger, last_run, now) or job.next_run_time <= now + DUE_WITHIN:
                continue
            scheduler.modify_job(job_id, next_run_time=now + timedelta(seconds=seconds))
        except Exception:
            logger.warning("Could not plan the catch-up of %s.", job_id, exc_info=True)
            continue
        caught.append(job_id)
    return caught
