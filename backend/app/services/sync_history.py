"""What the ledger itself remembers about syncing (#1296) — the durable half of the status line.

`sync_service.get_sync_status()` answers from process memory: the completion stamp and the last
error are module variables, so after a restart the screen either knew nothing or, seeded from
`MAX(accounts.last_synced)` at start, showed a date that could mean four different things — a
real success, the moment before a deploy, the last time it worked before every round started
failing, or a stamp a seed script wrote that never came from a bank. This reads the record that
survives a restart instead.

THE SOURCE IS THE ACTIVITY LOG, which both sync paths have written since 19 September 2026:
`sync.ran` with the accounts and transactions the round brought, `sync.failed` with the error. A
success is a `sync.ran` that fetched at least one account — a round with nothing linked is not a
sync that happened. Installs that synced before the log began keep `MAX(accounts.last_synced)`
as a floor, and only when a bank was ever linked: a seeded ledger carries stamps no bank wrote.

ONE FUNCTION ANSWERS "WHEN DID A SYNC LAST SUCCEED" — `last_success_at` — for `/sync/status`,
`/health`, the freshness gauge and the start-up seed of the in-process stamp (#1296, reopened).
They held four definitions that disagreed: the gauge read `MAX(last_synced)`
with no bank check and `/health` the process's own stamp, so one install could be fresh on one
and stale on another. It answers in aware UTC: the columns are naive UTC, and unmarked the
browser reads them as local time — two hours behind in the Dutch summer.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql_functions import json_integer
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.models.enable_banking_session import EnableBankingSession
from app.services.activity_log import record_and_commit

if TYPE_CHECKING:
    from app.schemas.dashboard import SyncStatus

logger = logging.getLogger(__name__)

# A SUCCESS, AS SQL: a `sync.ran` that did not fail and fetched at least one account. Written once
# because two places must agree on it — the reader below, and the prune that must never delete the
# row this reads (`activity_log.prune`).
SYNC_SUCCESS = and_(
    ActivityEvent.kind == "sync",
    ActivityEvent.event == "sync.ran",
    ActivityEvent.failed.is_(False),
    json_integer(ActivityEvent.detail_json, "accounts") > 0,
)


def _utc(stamp: datetime | None) -> datetime | None:
    """A naive UTC column value marked as UTC — what `activity.py:_on_the_wire` does for the log's
    own rows, for the same browser."""
    if stamp is None or stamp.tzinfo is not None:
        return stamp
    return stamp.replace(tzinfo=UTC)


async def bank_ever_linked(session: AsyncSession) -> bool:
    """Whether this install has ever held an Enable Banking session — the one fact that makes an
    account's `last_synced` a bank's stamp rather than a seed's."""
    n = (await session.execute(select(func.count()).select_from(EnableBankingSession))).scalar_one()
    return int(n) > 0


async def only_closed_accounts(session: AsyncSession) -> bool:
    """Whether a bank brought accounts and the reader closed every one: no round reads them (#1078)."""
    days = (
        await session.execute(
            select(Account.closed_on).where(Account.is_manual.is_(False), Account.is_active.is_(True))
        )
    ).scalars().all()
    return bool(days) and all(day is not None for day in days)


async def last_success_at(session: AsyncSession) -> datetime | None:
    """The newest sync that fetched an account, in aware UTC, or None — see the module.

    ONE MAX, NOT A SCAN: a walk over the newest sync rows misses a success behind enough failed
    rounds. The floor counts active accounts only, the rule the column's own model states: a
    switched-off account that happened to sync recently would report a freshness the live ones do
    not have.
    """
    newest: datetime | None = (
        await session.execute(select(func.max(ActivityEvent.occurred_at)).where(SYNC_SUCCESS))
    ).scalar_one()
    if newest is None and await bank_ever_linked(session):
        newest = (
            await session.execute(
                select(func.max(Account.last_synced)).where(Account.is_active.is_(True))
            )
        ).scalar_one()
    return _utc(newest)


async def durable_sync_history(session: AsyncSession) -> dict[str, Any]:
    """``last_success_at``, ``last_attempt_failed_at``, ``last_attempt_error`` — see the module."""
    last_success = await last_success_at(session)
    # THE NEWEST FAILURE AFTER IT, not the newest row: a round after the failure that fetched
    # nothing — the scheduled round that found a manual one running wrote exactly that — hid it,
    # and "Last" stood on its own as though all was well.
    failures = select(ActivityEvent.occurred_at, ActivityEvent.detail_json).where(
        ActivityEvent.kind == "sync", ActivityEvent.failed.is_(True)
    )
    if last_success is not None:
        failures = failures.where(ActivityEvent.occurred_at > last_success.replace(tzinfo=None))
    newest_failure = (
        await session.execute(failures.order_by(ActivityEvent.occurred_at.desc()).limit(1))
    ).first()
    failed_at: datetime | None = None
    error: str | None = None
    if newest_failure is not None:
        failed_at = _utc(newest_failure.occurred_at)
        detail = newest_failure.detail_json
        error = detail.get("error") if isinstance(detail, dict) else None
    return {"last_success_at": last_success, "last_attempt_failed_at": failed_at, "last_attempt_error": error}


async def record_sync_outcome(session: AsyncSession, outcome: SyncStatus, *, scheduled: bool) -> None:
    """Write a round that ran to its end as `sync.ran` or `sync.failed` — one definition for the
    button (`endpoints/sync.py:_run_sync`) and the job (`main.py:_scheduled_sync`).

    A ROUND THAT SYNCED NO ACCOUNT WHILE A BANK IS LINKED FAILED — the owner's rule on reopening
    #1296. A session whose accounts are all skipped leaves no account error at all, which is why
    the rule reads the session table and not the errors; a link whose accounts the reader closed,
    every one, has none to read, and that round ran (#2172). The count sentence is the one the push
    notification sends for the same round.
    """
    error = outcome.last_error
    if not error and outcome.accounts_synced == 0:
        try:
            linked = await bank_ever_linked(session) and not await only_closed_accounts(session)
        except Exception:  # noqa: BLE001 — the row below is still worth writing
            logger.warning("Could not read the bank sessions for the sync's log row.", exc_info=True)
            await session.rollback()
            linked = False
        if linked:
            failed = len(outcome.account_errors)
            error = (
                f"{failed} account(s) could not be synchronized"
                if failed
                else "No account could be synchronized"
            )
    await record_and_commit(
        session,
        kind="sync",
        event="sync.failed" if error else "sync.ran",
        detail={
            "scheduled": scheduled,
            "accounts": outcome.accounts_synced,
            "transactions": outcome.transactions_synced,
            # Said only when it happened (#1455): rows the run hid as a second copy of a booking an
            # import already wrote.
            **({"marked_duplicate": outcome.marked_duplicate} if outcome.marked_duplicate else {}),
            "error": (error or "")[:200] or None,
        },
        failed=bool(error),
    )


#: What each sync notice went out for, {notice: [events]} (#1973): a restart does not repeat it.
NOTICES_KEY = "sync.notices_sent"
#: The day each consent the bank ended was first seen ended (#1972), {session id: day}: its lapse.
ENDED_KEY = "sync.ended_on"


def failed_notice(provider: str) -> str:
    return f"sync_error:{provider}"


async def _stored(session: AsyncSession, key: str) -> tuple[AppSetting | None, dict]:
    row = await session.get(AppSetting, key)
    try:
        value = json.loads(row.value) if row is not None else {}
    except ValueError:
        value = {}
    return row, value if isinstance(value, dict) else {}


async def _store(session: AsyncSession, row: AppSetting | None, key: str, value: dict) -> None:
    text = json.dumps(value, sort_keys=True)
    if row is None and value:
        session.add(AppSetting(key=key, value=text))
    elif row is not None and row.value != text:
        row.value = text
    await session.flush()


async def is_news(session: AsyncSession, notice: str, events: set[str]) -> bool:
    """Whether `events` holds one `notice` has not gone out for."""
    _row, sent = await _stored(session, NOTICES_KEY)
    return bool(events - set(sent.get(notice) or []))


async def remember_notice(session: AsyncSession, notice: str, events: set[str], *, adding: bool = False) -> None:
    """Store `events` (with `adding`, beside the stored ones) as what `notice` stands for; commits."""
    row, sent = await _stored(session, NOTICES_KEY)
    events = events | set(sent.get(notice) or []) if adding else events
    if events:
        sent[notice] = sorted(events)
    else:
        sent.pop(notice, None)
    await _store(session, row, NOTICES_KEY, sent)
    await session.commit()


async def first_seen_ended(
    session: AsyncSession, ended: list[str], today: date, *, known: set[str]
) -> dict[str, date]:
    """The day each consent in `ended` was first seen ended (`today` if new); one not `known` leaves.
    Commits: a failing account's rollback later in the round would date the lapse anew (#1973)."""
    row, stored = await _stored(session, ENDED_KEY)
    kept = {key: day for key, day in stored.items() if key in known}
    days: dict[str, date] = {}
    for session_id in ended:
        try:
            days[session_id] = date.fromisoformat(str(kept[session_id]))
        except (KeyError, ValueError):
            days[session_id] = today
    await _store(session, row, ENDED_KEY, kept | {key: day.isoformat() for key, day in days.items()})
    await session.commit()
    return days


async def announce_failed_round(session: AsyncSession, provider: str) -> None:
    """"Sync failed" by push and to the channels for a round that raised (#2026), once until a
    round of that provider runs to its end (#1973); never raises."""
    try:
        from app.services.notification_channels import (
            TRIGGER_SYNC_ERROR,
            dispatch_apprise_notification,
        )
        from app.services.push_notifications import notify_sync_error

        if not await is_news(session, failed_notice(provider), {"round"}):
            return
        detail = f"{provider}: the sync stopped with an error"
        await notify_sync_error(session, detail)
        await dispatch_apprise_notification(
            session, trigger=TRIGGER_SYNC_ERROR, title="Sync failed", body=detail, url="/settings"
        )
        await remember_notice(session, failed_notice(provider), {"round"}, adding=True)
    except Exception as exc:  # noqa: BLE001 — a notice never changes how the round ended
        logger.warning("The failed sync round could not be announced: %s", type(exc).__name__)
