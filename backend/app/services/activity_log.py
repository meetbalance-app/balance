"""The activity log — one row per thing that happened, written where it happens.

A real log, nothing silly in it, no access log (the designer's panel 39). Nine kinds, and the tenth
#2080 asked for:

    access    a login, or a refused one           (read from `login_audit`, never written here)
    sync      a bank sync that ran, or failed
    import    a statement file committed, or an import that failed (#1541: the file and why)
    rule      a rule made, changed or removed
    category  a category made, renamed or archived; a re-sort of the ledger
    receipt   a receipt uploaded, linked or deleted
    backup    a backup taken or restored
    update    an update applied
    setting   a setting changed — which one
    waitlist  the waitlist read, searched, exported or erased, the launch mail sent — how many rows

WHERE THE ROWS ARE WRITTEN: in the endpoint or scheduled job that does the thing, beside the
commit that makes it true, and with the session that did it. `record` only adds to the session; the
caller's own commit carries the row, so a rolled-back action leaves no row saying it happened.

THE REDACTION LINE, once more because it is the one that matters: counts, names of files, patterns,
ids, a bank's name, an error's sentence — never an amount, never a counterparty. The log is a table
like any other: pruned, exported, read on a screen. `login_audit` keeps the IP and the user agent
because it is the security record; here that is the whole of what "access" shows.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.activity_event import ActivityEvent

logger = logging.getLogger(__name__)

ActivityKind = Literal[
    "access", "sync", "import", "rule", "category", "receipt", "backup", "update", "setting", "waitlist"
]

KINDS: tuple[ActivityKind, ...] = (
    "access",
    "sync",
    "import",
    "rule",
    "category",
    "receipt",
    "backup",
    "update",
    "setting",
    "waitlist",
)

# The detail is small on purpose: a screen row has one detail sentence, and a JSON column that
# grows without a bound is the second database this log exists to not become.
_DETAIL_STRING_CAP = 200


def _bounded(detail: dict[str, Any] | None) -> dict[str, Any]:
    """Keep the detail flat and short: strings capped, nested values dropped."""
    out: dict[str, Any] = {}
    for key, value in (detail or {}).items():
        if isinstance(value, str):
            out[key] = value[:_DETAIL_STRING_CAP]
        elif isinstance(value, (int, float, bool)) or value is None:
            out[key] = value
        # Lists and dicts are not a detail sentence; a caller that has one names its parts.
    return out


def record(
    session: AsyncSession,
    *,
    kind: ActivityKind,
    event: str,
    detail: dict[str, Any] | None = None,
    failed: bool = False,
    occurred_at: datetime | None = None,
) -> ActivityEvent:
    """Add one event to the session. The caller's commit makes it real.

    `event` is `<kind>.<what>` and is a key the screen translates, never a sentence. `detail` holds
    the facts that sentence needs — counts, a file name, a pattern — and nothing about money.
    """
    if not event.startswith(f"{kind}."):
        raise ValueError(f"event {event!r} does not belong to kind {kind!r}")
    row = ActivityEvent(
        occurred_at=occurred_at or now_utc(),
        kind=kind,
        event=event,
        detail_json=_bounded(detail),
        failed=failed,
    )
    session.add(row)
    return row


async def record_and_commit(
    session: AsyncSession,
    *,
    kind: ActivityKind,
    event: str,
    detail: dict[str, Any] | None = None,
    failed: bool = False,
) -> None:
    """For a job that owns its session and has nothing else to commit — the scheduled sync's
    outcome, an update that was applied. Never raises: a log line that cannot be written must not
    take the thing it describes down with it."""
    try:
        record(session, kind=kind, event=event, detail=detail, failed=failed)
        await session.commit()
    except Exception:  # noqa: BLE001 — the log is the last thing that may fail an action
        logger.exception("activity log: could not record %s", event)
        await session.rollback()


async def prune(session: AsyncSession, *, retention_days: int) -> int:
    """Delete rows older than the retention window. Returns how many went.

    ONE ROW OUTLIVES THE WINDOW: the newest successful sync (#1296), which "Last" on the sync
    screen, `/health` and the freshness gauge read; the screen's window never shows it.
    """
    # Imported here: `sync_history` writes its rows through this module.
    from app.services.sync_history import SYNC_SUCCESS

    cutoff = now_utc() - timedelta(days=retention_days)
    keep = (
        await session.execute(
            select(ActivityEvent.id)
            .where(SYNC_SUCCESS)
            .order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    doomed = ActivityEvent.occurred_at < cutoff
    if keep is not None:
        doomed = and_(doomed, ActivityEvent.id != keep)
    # Counted before deleting: `Result.rowcount` is typed away on the async result, and a count
    # taken first is the number that is about to go rather than one read back afterwards.
    gone = int(
        (await session.execute(select(func.count(ActivityEvent.id)).where(doomed))).scalar_one()
    )
    await session.execute(delete(ActivityEvent).where(doomed))
    await session.commit()
    return gone


async def count(session: AsyncSession) -> int:
    return int((await session.execute(select(func.count(ActivityEvent.id)))).scalar_one())
