"""Whether the background work that fell due is finished (#2208), for the hosting side's waker.

A Balance Cloud tenant that nobody uses is scaled to zero, and while it sleeps nothing in it runs.
The waker starts it on a schedule and must know when it may let
it sleep again: when nothing is running and nothing falls due in the next few minutes. The start
itself puts the overdue work on that window — the sync a minute after the start when the ledger
says it is overdue (`main.sync_first_run`), the month close two minutes after — so a waker that asks
right after the start hears "not done" until those ran.

What runs is counted from the scheduler's own events: a submission carries one or more run times,
and each ends in exactly one event — executed, failed, or missed (past its grace, which APScheduler
reports instead of running it). This module holds no scheduler; `main` hands it the running one.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_EXECUTED,
    EVENT_JOB_MISSED,
    EVENT_JOB_SUBMITTED,
    JobEvent,
    JobSubmissionEvent,
)
from apscheduler.schedulers.base import BaseScheduler

#: A job whose next run falls within this much of now is due: it is waited for, not slept over.
DUE_WITHIN = timedelta(minutes=5)

_running: Counter[str] = Counter()


def _on_job_event(event: JobEvent) -> None:
    if isinstance(event, JobSubmissionEvent):
        _running[event.job_id] += len(event.scheduled_run_times)
    elif _running[event.job_id] > 0:
        _running[event.job_id] -= 1
        if not _running[event.job_id]:
            del _running[event.job_id]


def track(scheduler: BaseScheduler) -> None:
    """Count the running jobs of `scheduler` from here on; call before it starts."""
    _running.clear()
    scheduler.add_listener(
        _on_job_event, EVENT_JOB_SUBMITTED | EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED
    )


@dataclass(frozen=True)
class BackgroundWork:
    scheduler_running: bool
    running: list[str]
    due: list[tuple[str, datetime]]
    next_run_at: datetime | None

    @property
    def done(self) -> bool:
        return self.scheduler_running and not self.running and not self.due


def snapshot(scheduler: BaseScheduler | None, now: datetime) -> BackgroundWork:
    """What runs and what falls due within `DUE_WITHIN` of `now` (aware). A parked job — one
    waiting on configuration, `next_run_time` None — is never due. No scheduler: not done."""
    if scheduler is None or not scheduler.running:
        return BackgroundWork(scheduler_running=False, running=[], due=[], next_run_at=None)
    planned = [
        (job.id, job.next_run_time) for job in scheduler.get_jobs() if job.next_run_time is not None
    ]
    due = sorted(((job_id, at) for job_id, at in planned if at <= now + DUE_WITHIN), key=lambda d: d[1])
    return BackgroundWork(
        scheduler_running=True,
        running=sorted(_running),
        due=due,
        next_run_at=min((at for _, at in planned), default=None),
    )
