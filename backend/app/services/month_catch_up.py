"""The catch-up close (#2186, the owner's decision of 6 October 2026): after every start, so after
every update, the past months still open close oldest first through the script's sweep, foreign
spend included, after an encrypted copy and never without one. What a run did is kept under
`OUTCOME_KEY`, where the Budgets line and the dashboard read why a month is still open."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from typing import Literal, cast, get_args

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_date_of, now_utc
from app.models.app_setting import AppSetting
from app.services import activity_log, budget_envelopes, database_backup

logger = logging.getLogger(__name__)

OUTCOME_KEY = "budgets.month_catch_up"
#: How long the dashboard says that a run closed months, in days from the run's own.
NOTICE_DAYS = 14

CatchUpReason = Literal["no_rate", "no_backup", "left_open", "not_recorded"]


@dataclass(frozen=True)
class CatchUpOutcome:
    """The last run's stop, and the notice of the last run that closed months, which a run closing
    none keeps, `at` included, so it stays its days under one id. Codes and counts only."""

    at: str
    closed: int = 0
    first: str | None = None
    last: str | None = None
    backup: str | None = None
    stopped_at: str | None = None
    reason: str | None = None
    codes: list[str] = field(default_factory=list)

    def why_open(self, month_key: str) -> tuple[CatchUpReason | None, list[str]]:
        if month_key != self.stopped_at or self.reason not in get_args(CatchUpReason):
            return None, []
        return cast(CatchUpReason, self.reason), list(self.codes)

    def told_on(self, today: date) -> bool:
        return self.closed > 0 and (today - local_date_of(datetime.fromisoformat(self.at))).days < NOTICE_DAYS


async def read_outcome(db: AsyncSession) -> CatchUpOutcome | None:
    value = (
        await db.execute(select(AppSetting.value).where(AppSetting.key == OUTCOME_KEY))
    ).scalar_one_or_none()
    if value is None:
        return None
    try:
        stored = json.loads(value)
        return CatchUpOutcome(
            at=datetime.fromisoformat(stored["at"]).isoformat(), closed=int(stored.get("closed") or 0),
            first=stored.get("first"), last=stored.get("last"), backup=stored.get("backup"),
            stopped_at=stored.get("stopped_at"), reason=stored.get("reason"),
            codes=[str(code) for code in stored.get("codes") or []],
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


async def kept_open_for_a_rate(db: AsyncSession) -> bool:
    """Whether the kept stop is a missing rate, which every refresh that stored rates (the daily,
    the manual and the crypto one) judges again through the catch-up (#2225, #2240)."""
    stop = await read_outcome(db)
    return stop is not None and stop.reason == "no_rate"


async def _keep(db: AsyncSession, outcome: CatchUpOutcome) -> CatchUpOutcome:
    value = json.dumps(asdict(outcome))
    row = await db.get(AppSetting, OUTCOME_KEY)
    if row is None:
        db.add(AppSetting(key=OUTCOME_KEY, value=value))
    else:
        row.value = value
    await db.commit()
    return outcome


async def keep_stop(db: AsyncSession, month_key: str, reason: str, codes: Sequence[str]) -> CatchUpOutcome:
    """Why ``month_key`` stays open, beside the last notice; the close of the 1st keeps its refusal here (#2225)."""
    kept = await read_outcome(db)
    told = kept if kept is not None and kept.closed > 0 else CatchUpOutcome(at=now_utc().isoformat())
    return await _keep(db, replace(told, stopped_at=month_key, reason=reason, codes=list(codes)))


async def _nothing_would_close(db: AsyncSession, oldest: str) -> tuple[str, list[str]] | None:
    """Why the oldest month would not close, or None. A code without a rate is the cheap first look;
    one spent outside the envelopes the close folds converts nowhere (#1626), so the close decides."""
    if oldest in await budget_envelopes.unrecorded_months(db):
        return "not_recorded", []
    if not (await budget_envelopes.month_spend_currencies(db, oldest)).without_rate:
        return None
    try:
        await budget_envelopes.close_month(
            db, month_key=oldest, carry_deficit=budget_envelopes.SWEEP_CARRY_DEFICIT
        )
    except budget_envelopes.MonthCloseRefused as why:
        return why.reason, list(why.currencies)
    finally:
        await db.rollback()
    return None


async def close_past_months(db: AsyncSession) -> CatchUpOutcome | None:
    """Close the past months still open after a copy, each committed on its own up to the first
    refusal; None, and no outcome kept, when none is open."""
    async with budget_envelopes.MONTH_CLOSE_LOCK:
        months = await budget_envelopes.past_open_months(db)
        if not months:
            return None
        at = now_utc().isoformat()
        kept = await read_outcome(db)
        told = kept if kept is not None and kept.closed > 0 else CatchUpOutcome(at=at)
        refusal = await _nothing_would_close(db, months[0])
        if refusal is not None:
            reason, codes = refusal
            logger.info("Month catch-up: %s stays open (%s %s); no copy, nothing closed.", months[0], reason, codes)
            return await _keep(db, replace(told, stopped_at=months[0], reason=reason, codes=codes))
        try:
            copy = await asyncio.to_thread(database_backup.copy_database_aside, "stuckmonths")
        except Exception as exc:  # noqa: BLE001 -- whatever stops the copy stops the close
            logger.warning("Month catch-up: the copy failed (%s); nothing closed.", type(exc).__name__)
            copy = None
        if copy is None:
            return await _keep(db, replace(told, stopped_at=months[0], reason="no_backup", codes=[]))

        outcomes = await budget_envelopes.close_months_oldest_first(db, months, commit=True)
        await db.rollback()  # what the previews behind a stop refolded; every close is committed
        closed = [outcome.month_key for outcome in outcomes if outcome.refusal is None]
        stop = next((outcome for outcome in outcomes if outcome.refusal is not None), None)
        notice = (
            CatchUpOutcome(at=at, closed=len(closed), first=closed[0], last=closed[-1], backup=copy.name)
            if closed
            else told
        )
        outcome = await _keep(
            db,
            replace(
                notice, stopped_at=stop.month_key if stop else None, reason=stop.reason if stop else None,
                codes=list(stop.currencies) if stop else [],
            ),
        )
        if closed:
            logger.info("Month catch-up: %d past month(s) closed, %s to %s.", len(closed), closed[0], closed[-1])
            await activity_log.record_and_commit(
                db,
                kind="update",
                event="update.months_closed",
                detail={"months": len(closed), "first": closed[0], "last": closed[-1], "backup": copy.name},
            )
        if stop is not None:
            logger.info("Month catch-up stopped at %s (%s %s).", stop.month_key, stop.reason, list(stop.currencies))
        return outcome
