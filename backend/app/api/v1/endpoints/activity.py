"""The activity log, read — ten kinds, four filters, a hundred at a time.

One row per thing that happened, not the journal's lines (the designer's panel 39). The rows are
written where things happen (`services/activity_log.py`); this is the one place they are read.

ACCESS COMES FROM `login_audit`, not from the activity table: every login attempt is already
recorded there, with the IP and the user agent the security record keeps, and writing it twice
would be two truths. The two tables are read with the same filters and merged newest-first here.
The window is the activity log's retention, whatever `login_audit` keeps for its own reasons —
one screen, one horizon.

FOUR FILTERS, hers: a search box, the kind, a date range, and "only failures" as a checkbox.

THE TECHNICAL LOG IS A TENTH KIND, `journal` (one log, not two).
NOT part of "all kinds": the journal runs to thousands of lines a day, mostly noise. Picked by
name, it reads the service's journal for the date range (journalctl `--since`/`--until`, newest
first, the rotating file as the fallback), redacted like the system screen, and pages like the rest.

THE DEMO NAMES NO VISITOR (#1978): no visitor's address or browser, and not the host's journal.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _is_demo_subprocess, get_db
from app.api.v1.endpoints.system import (
    _CLOUD_REFUSAL,
    _LOG_FILE_PATH,
    _read_journal_entries,
    _read_log_file_entries,
    _sanitize_log_message,
)
from app.core.config import get_settings
from app.core.sql_functions import unicode_fold
from app.core.timezone import local_date_of, local_tz, now_utc
from app.models.activity_event import ActivityEvent
from app.models.auth import LoginAudit
from app.models.categorization_governance import ModelTrainingRun
from app.schemas.activity import (
    ActivityEventRead,
    ActivityOutcomeRead,
    ActivityPage,
    ActivityRecent,
    ActivityRunningRead,
)
from app.schemas.task import TaskRead
from app.services import categorization_ml, task_queue
from app.services.activity_log import KINDS
from app.services.sync_history import SYNC_SUCCESS
from app.services.sync_service import get_sync_status

router = APIRouter()

_PAGE = 100
_PAGE_MAX = 500
_JOURNAL_KIND = "journal"
# How many journal lines one question reads at most — newest first, inside the date range. Two
# thousand is eighty pages of twenty-five; past that the reader narrows the range or the search.
_JOURNAL_LINES = 2000
_JOURNAL_FAILED = {"ERROR", "CRITICAL", "EMERGENCY", "ALERT"}


def _range_bounds(date_from: date | None, date_to: date | None) -> tuple[datetime | None, datetime | None]:
    """Two local dates → [local midnight of the first, local midnight after the last) as naive UTC.

    The range is the reader's (her panel 39), so its edges are local midnights converted to the
    naive UTC the columns hold: a row written at 23:30 UTC on 2 September is the 3rd's here.
    """

    def _utc_naive(day: date) -> datetime:
        return datetime(day.year, day.month, day.day, tzinfo=local_tz()).astimezone(UTC).replace(tzinfo=None)

    lower = _utc_naive(date_from) if date_from else None
    upper = _utc_naive(date_to + timedelta(days=1)) if date_to else None
    if lower is not None and upper is not None and upper <= lower:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="date_to must not be before date_from",
        )
    return lower, upper


def _on_the_wire(stamp: datetime) -> datetime:
    """A naive UTC column value, marked as UTC so the browser reads it in the reader's own clock.

    Unmarked, `new Date("2026-09-19T08:12:03")` is LOCAL time in every browser, and the hour in the
    time column would be off by the reader's UTC offset — for the owner, an hour or two.
    """
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


# Each `login_audit` event is a line of its own, as it succeeded or was refused (#1961).
_ACCESS_EVENTS = {
    "login": "access.login",
    "login_passkey": "access.login",
    "login_recovery": "access.login",
    "setup_complete": "access.setup",
    "change_password": "access.password_changed",
    # A one-time reset link: the way the second factor was given, or the full reset, is the method.
    "password_reset": "access.password_reset",
    "password_reset_recovery": "access.password_reset",
    "password_reset_full": "access.password_reset_full",
    # Minted on the host by scripts/password_reset_token.py, which writes `password_reset_issued_<scope>`.
    "password_reset_issued_password": "access.reset_link_issued",
    "password_reset_issued_full": "access.reset_link_issued",
    "password_reset_revoked": "access.reset_links_revoked",
    "passkey_added": "access.passkey_added",
    "passkey_deleted": "access.passkey_deleted",
    "passkeys_deleted_all": "access.passkeys_deleted",
    "logout_all": "access.logout_all",
    "recovery_codes_regenerated": "access.recovery_codes",
    "recovery_key_made": "access.recovery_key",
    "totp_reenroll_begun": "access.totp_reenroll_begun",
    "totp_reenroll_recovery": "access.totp_reenroll_begun",
    "totp_reenrolled": "access.totp_reenrolled",
    "api_key_created": "access.api_key_created",
    "api_key_deleted": "access.api_key_deleted",
    "erase_requested": "access.erase_requested",
}
_REFUSED_EVENTS = {
    "login_password": "access.refused",
    "login_totp": "access.refused",
    "login_passkey": "access.refused",
    "setup_refused": "access.setup_refused",
    "change_password": "access.password_change_refused",
    "password_reset": "access.password_reset_refused",
    "passkey_add_refused": "access.passkey_add_refused",
    "passkey_delete_refused": "access.passkey_delete_refused",
    "passkeys_delete_all_refused": "access.passkeys_delete_refused",
    "passkey_unlock_refused": "access.passkey_unlock_refused",
    "logout_all_refused": "access.logout_all_refused",
    "recovery_codes_regenerate_refused": "access.recovery_codes_refused",
    "recovery_key_refused": "access.recovery_key_refused",
    "totp_reenroll_refused": "access.totp_reenroll_refused",
    "api_key_create_refused": "access.api_key_create_refused",
    "backup_refused": "access.backup_refused",
    "restore_refused": "access.restore_refused",
    "erase_request_refused": "access.erase_request_refused",
}


def _access_row(row: LoginAudit, *, demo: bool) -> ActivityEventRead:
    """A `login_audit` row in the log's shape. Negated id: the two tables share one list."""
    event = (_ACCESS_EVENTS if row.success else _REFUSED_EVENTS).get(row.event or "", "access.other")
    detail: dict[str, Any] = {"method": row.event or "login"}
    if row.ip_address and not demo:
        detail["ip"] = row.ip_address
    if row.user_agent and not demo:
        detail["agent"] = row.user_agent[:120]
    return ActivityEventRead(
        id=-int(row.id),
        occurred_at=_on_the_wire(row.created_at),
        kind="access",
        event=event,
        detail=detail,
        failed=not row.success,
    )


def _journal_row(entry: dict[str, str], index: int) -> ActivityEventRead | None:
    """A journal line in the log's shape. The id is the line's place in this read, negated past
    the range `login_audit` ids can reach, so the three sources never share an id in one list."""
    try:
        stamp = datetime.fromisoformat(entry.get("timestamp", ""))
    except ValueError:
        return None
    level = (entry.get("level") or "INFO").upper()
    failed = level in _JOURNAL_FAILED
    event = "journal.error" if failed else ("journal.warning" if level in {"WARNING", "NOTICE"} else "journal.info")
    return ActivityEventRead(
        id=-(1_000_000_000 + index),
        occurred_at=_on_the_wire(stamp),
        kind=_JOURNAL_KIND,
        event=event,
        detail={
            "level": level,
            "logger": entry.get("logger") or "",
            "message": _sanitize_log_message(entry.get("message", ""))[:400],
        },
        failed=failed,
    )


async def _journal_rows(
    *, since: datetime, lower: datetime | None, upper: datetime | None
) -> list[ActivityEventRead]:
    """The service's journal for the range, newest first; the rotating file when journald has
    nothing to give (a host that never captured the unit's output)."""
    unit = get_settings().SERVICE_UNIT_NAME
    entries: list[dict[str, str]] = []
    try:
        entries = await _read_journal_entries(
            unit,
            lines=_JOURNAL_LINES,
            since=lower or since,
            until=upper,
            newest_first=True,
            cap=_JOURNAL_LINES,
        )
    except HTTPException:
        entries = []
    if not entries:
        entries = list(reversed(_read_log_file_entries(_LOG_FILE_PATH, lines=_JOURNAL_LINES)))
    rows: list[ActivityEventRead] = []
    for index, entry in enumerate(entries):
        row = _journal_row(entry, index)
        if row is None:
            continue
        stamp = row.occurred_at.replace(tzinfo=None) if row.occurred_at.tzinfo is None else row.occurred_at.astimezone(UTC).replace(tzinfo=None)
        if stamp < (lower or since):
            continue
        if upper is not None and stamp >= upper:
            continue
        rows.append(row)
    return rows


def _event_row(row: ActivityEvent) -> ActivityEventRead:
    return ActivityEventRead(
        id=row.id,
        occurred_at=_on_the_wire(row.occurred_at),
        kind=row.kind,
        event=row.event,
        detail=dict(row.detail_json or {}),
        failed=row.failed,
    )


@router.get(
    "",
    response_model=ActivityPage,
    summary="Activity log",
    description=(
        "One row per thing that happened, newest first: logins, syncs, imports, rules, categories, "
        "receipts, backups, updates, settings. Filter by kind, by a date range (`date_from` / "
        "`date_to`, local calendar days, both inclusive), by failures only, and by a search over the "
        "event and its detail. Rows older than the retention window "
        "are pruned nightly and never returned."
    ),
)
async def list_activity(
    kind: str | None = Query(default=None, description="One of the ten kinds; omit for all ten. `journal` — the backend's own log lines — is read only when named here."),
    date_from: date | None = Query(default=None, description="First local day to include; omit for the window's start."),
    date_to: date | None = Query(default=None, description="Last local day to include; omit for today."),
    failed: bool = Query(default=False, description="True: only what went wrong."),
    q: str | None = Query(default=None, max_length=80, description="A word to look for in the event or its detail."),
    limit: int = Query(default=_PAGE, ge=1, le=_PAGE_MAX),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
) -> ActivityPage:
    """Read the log with the four filters, `login_audit` merged in as the kind `access`."""
    if kind is not None and kind not in KINDS and kind != _JOURNAL_KIND:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"kind must be one of {', '.join(KINDS)}, {_JOURNAL_KIND}",
        )
    retention = get_settings().ACTIVITY_LOG_RETENTION_DAYS
    since = now_utc() - timedelta(days=retention)
    lower, upper = _range_bounds(date_from, date_to)
    needle = unicode_fold((q or "").strip())
    demo = _is_demo_subprocess()

    rows: list[ActivityEventRead] = []

    if kind == _JOURNAL_KIND and not demo:
        if get_settings().BALANCE_DEPLOYMENT == "cloud":
            raise HTTPException(status.HTTP_403_FORBIDDEN, _CLOUD_REFUSAL)
        for row in await _journal_rows(since=since, lower=lower, upper=upper):
            if failed and not row.failed:
                continue
            if needle and needle not in unicode_fold(f"{row.detail.get('logger', '')} {row.detail.get('message', '')}"):
                continue
            rows.append(row)

    if kind is None or kind not in ("access", _JOURNAL_KIND):
        stmt = select(ActivityEvent).where(ActivityEvent.occurred_at >= since)
        if kind is not None:
            stmt = stmt.where(ActivityEvent.kind == kind)
        if lower is not None:
            stmt = stmt.where(ActivityEvent.occurred_at >= lower)
        if upper is not None:
            stmt = stmt.where(ActivityEvent.occurred_at < upper)
        if failed:
            stmt = stmt.where(ActivityEvent.failed.is_(True))
        if needle:
            # Folded by `unicode_lower`, and a detail's text values one by one: the JSON spells Ü as \u00dc (#2115).
            value = func.json_tree(ActivityEvent.detail_json).table_valued("value", "type")
            stmt = stmt.where(
                or_(
                    func.unicode_lower(ActivityEvent.event).contains(needle, autoescape=True),
                    func.unicode_lower(cast(ActivityEvent.detail_json, String)).contains(needle, autoescape=True),
                    select(value.c.value).where(
                        value.c.type == "text", func.unicode_lower(value.c.value).contains(needle, autoescape=True)
                    ).exists(),
                )
            )
        rows.extend(_event_row(r) for r in (await db.execute(stmt)).scalars().all())

    if kind is None or kind == "access":
        stmt_a = select(LoginAudit).where(LoginAudit.created_at >= since)
        if lower is not None:
            stmt_a = stmt_a.where(LoginAudit.created_at >= lower)
        if upper is not None:
            stmt_a = stmt_a.where(LoginAudit.created_at < upper)
        if failed:
            stmt_a = stmt_a.where(LoginAudit.success.is_(False))
        if needle:
            visitor = [] if demo else [LoginAudit.ip_address, LoginAudit.user_agent]
            stmt_a = stmt_a.where(
                or_(
                    func.unicode_lower(LoginAudit.event).contains(needle, autoescape=True),
                    *(func.unicode_lower(func.coalesce(column, "")).contains(needle, autoescape=True) for column in visitor),
                )
            )
        rows.extend(_access_row(r, demo=demo) for r in (await db.execute(stmt_a)).scalars().all())

    # Newest first across both tables; the id breaks a tie so a page boundary is stable.
    rows.sort(key=lambda r: (r.occurred_at, r.id), reverse=True)

    # THE SPAN THE LOG COVERS, over the whole window and not the filter — the owner, 19 September
    # 2026: the date range may reach no further than the oldest row, and the picker shows that.
    edges = (
        await db.execute(
            select(func.min(ActivityEvent.occurred_at), func.max(ActivityEvent.occurred_at)).where(
                ActivityEvent.occurred_at >= since
            )
        )
    ).one()
    edges_a = (
        await db.execute(
            select(func.min(LoginAudit.created_at), func.max(LoginAudit.created_at)).where(
                LoginAudit.created_at >= since
            )
        )
    ).one()
    oldest = min((d for d in (edges[0], edges_a[0]) if d is not None), default=None)
    newest = max((d for d in (edges[1], edges_a[1]) if d is not None), default=None)
    return ActivityPage(
        items=rows[offset : offset + limit],
        total=len(rows),
        retention_days=retention,
        span_from=local_date_of(oldest) if oldest else None,
        span_to=local_date_of(newest) if newest else None,
    )


# THE DESIGNER'S A4: the sync row in the account menu becomes the activity row, and a click on it
# opens what runs now and what finished or failed in the last 24 hours. The long jobs keep their
# state in five places — the sync in `sync_service`'s module state, the re-sort and the two resets
# in `task_queue`, a retrain in `model_training_runs` and in a count of its own, and what ended in
# this log — and this reads them into one shape without moving any of them. Nothing here starts,
# stops or decides anything.
#
# THE FINISHED HALF IS READ FROM WHAT THE JOBS WROTE DOWN, which is what brings the list back after
# a reload or a restart. One thing is not written down, and the answer says so rather than
# pretending: a re-sort or reset that FAILED leaves no log row, so it is listed from the task
# registry until the process restarts. An import is a task on the server (#1541): it runs in
# `running` with the file it is on, each file it imported is its `import.committed` row, and one
# that failed is its `import.failed` row — so the registry's copy of that failure is not listed
# twice.

_RECENT = timedelta(hours=24)

#: The log rows that end a long job, and whose job. `category.reset` names its level in the detail.
_OUTCOME_KIND = {
    "sync.ran": "sync",
    "sync.failed": "sync",
    "import.committed": "import",
    "import.failed": "import",
    "category.resorted": "recategorize",
}


@router.get(
    "/recent",
    response_model=ActivityRecent,
    summary="What runs now, and what ran in the last day",
    description=(
        "The long jobs in one shape, for the activity row in the account menu: the sync, an "
        "import, a re-sort, starting over and a retrain that are running now, with their phase and "
        "counter (an import also names its file), and what finished or failed in the last 24 "
        "hours, newest first — syncs, imported and failed files, re-sorts, resets and retrains. "
        "Finished jobs are read from the activity log and the retrain record, so they survive a "
        "reload and a restart; a re-sort or reset that failed is known only until the process "
        "restarts."
    ),
)
async def recent_activity(db: AsyncSession = Depends(get_db)) -> ActivityRecent:
    """Read the places the long jobs keep their state into one list of each."""
    running: list[ActivityRunningRead] = []
    sync = get_sync_status()
    if sync.is_syncing:
        running.append(
            ActivityRunningRead(
                kind="sync",
                phase=sync.phase,
                done=sync.current_account_index,
                total=sync.accounts_total or None,
            )
        )
    tasks = [TaskRead.model_validate(entry) for entry in task_queue.snapshot()]
    running.extend(
        ActivityRunningRead(
            kind=task.kind, phase=task.phase, done=task.done, total=task.total, file=task.file
        )
        for task in tasks
        if task.status == "running"
    )
    # A retrain inside a queued job is that job's phase, not a second job.
    if categorization_ml.retrain_running() and not any(task.status == "running" for task in tasks):
        running.append(ActivityRunningRead(kind="retrain", phase="retrain"))

    since = now_utc() - _RECENT
    finished: list[ActivityOutcomeRead] = []
    ended = select(ActivityEvent).where(
        ActivityEvent.occurred_at >= since,
        or_(
            SYNC_SUCCESS,
            and_(ActivityEvent.kind == "sync", ActivityEvent.failed.is_(True)),
            ActivityEvent.event.in_(
                ("import.committed", "import.failed", "category.resorted", "category.reset")
            ),
        ),
    )
    for row in (await db.execute(ended)).scalars().all():
        detail = dict(row.detail_json or {})
        kind = _OUTCOME_KIND.get(row.event) or (
            "reset_learning" if detail.get("level") == "learning" else "reset_all"
        )
        finished.append(
            ActivityOutcomeRead(
                id=f"event:{row.id}",
                kind=kind,
                finished_at=_on_the_wire(row.occurred_at),
                failed=row.failed,
                detail=detail,
            )
        )
    # A retrain with too few corrections to learn from finished without news; it is not listed.
    retrains = select(ModelTrainingRun).where(
        ModelTrainingRun.finished_at >= since,
        or_(
            ModelTrainingRun.status == "failed",
            and_(ModelTrainingRun.status == "completed", ModelTrainingRun.dataset_size > 0),
        ),
    )
    for run in (await db.execute(retrains)).scalars().all():
        if run.finished_at is None:
            continue
        failed = run.status == "failed"
        # A failed run says why (#1660): `retrain_model` keeps the error's sentence, redacted, and
        # the list shows `detail.error` for a failed row as it does for a failed sync.
        error = (run.metrics_json or {}).get("error") if failed else None
        finished.append(
            ActivityOutcomeRead(
                id=f"retrain:{run.id}",
                kind="retrain",
                finished_at=_on_the_wire(run.finished_at),
                failed=failed,
                detail=(
                    ({"error": error} if isinstance(error, str) and error else {})
                    if failed
                    else {"samples": run.dataset_size}
                ),
            )
        )
    for task in tasks:
        # A failed import wrote `import.failed` above; its registry copy would list it twice.
        if task.status != "error" or task.finished_at is None or task.kind == "import":
            continue
        stopped = datetime.fromisoformat(task.finished_at)
        if stopped.astimezone(UTC).replace(tzinfo=None) < since:
            continue
        finished.append(
            ActivityOutcomeRead(
                id=f"task:{task.kind}:{task.finished_at}",
                kind=task.kind,
                finished_at=stopped,
                failed=True,
            )
        )
    finished.sort(key=lambda outcome: outcome.finished_at, reverse=True)
    return ActivityRecent(running=running, finished=finished)
