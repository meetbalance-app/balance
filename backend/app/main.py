from __future__ import annotations

import gc

# THE IMPORT IS ONE LONG BURST OF ALLOCATION THAT IS NEARLY ALL KEPT (#2827, F4), which the
# collector's oldest generation walked again and again to free a few dozen objects. Its threshold
# is lifted until the end of this module, which then moves what the import built into the
# permanent generation (`gc.freeze`); the young generations still collect while it runs.
_GC_THRESHOLD = gc.get_threshold()
gc.set_threshold(_GC_THRESHOLD[0], _GC_THRESHOLD[1], 1_000_000)

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from asyncio import Future
from collections.abc import AsyncGenerator, Iterator, Mapping
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import Depends, FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.routing import iter_route_contexts
from prometheus_client import REGISTRY
from prometheus_client.core import GaugeMetricFamily
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_fastapi_instrumentator import routing as _instrumentator_routing
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Import all models to register them against Base.metadata.
# This must happen before any engine.begin() / create_all() calls.
import app.models  # noqa: F401
from app.api import later_routers
from app.api.body_gate import BodyAuthGate
from app.api.deps import _is_demo_subprocess, _machine_token_ok, enforce_auth, get_db
from app.api.v1.endpoints import cloud_status
from app.api.v1.router import api_router
from app.core import jsonsafe, key_check
from app.core.client_ip import resolve_client_ip
from app.core.config import Settings, data_dir, eb_app_id_configured, get_settings
from app.core.constants import SNAPSHOT_FULL_RESOLUTION_DAYS
from app.core.database import AsyncSessionLocal, engine
from app.core.logging import configure_logging, default_log_file
from app.core.redaction import redact_sensitive_text
from app.core.schedule_offset import (
    cron_at,
    instance_offset_minutes,
    interval_phase_seconds,
    jitter_seconds,
)
from app.core.timezone import local_tz, today_local
from app.core.version import build_identity, current_version
from app.services import (
    background_work,
    disk_space,
    job_catch_up,
    merchant_fixture,
    outbound_destination,
)
from app.services.settings_store import FixedSettingRefused

settings = get_settings()
# Behind an egress proxy (cloud #849) every HTTP client this process makes goes through it.
outbound_destination.export_egress_proxy()
# Production logs as JSON unless LOG_FORMAT was changed from its default "text".
_effective_log_format = (
    "json"
    if settings.ENVIRONMENT == "production" and settings.LOG_FORMAT == "text"
    else settings.LOG_FORMAT
)
# A rotating JSON copy on disk keeps the logpack whole when journald misses uvicorn's output;
# never under pytest, so the suite never writes the real service log.
_LOG_FILE = None if "pytest" in sys.modules else str(default_log_file())
configure_logging(_effective_log_format, settings.DEBUG, log_file=_LOG_FILE)
logger = logging.getLogger(__name__)


def sync_first_run(
    last_synced: datetime | None, interval_hours: float, spread_seconds: int, now: datetime
) -> datetime | None:
    """When the sync job first runs after a start — from the ledger, not from the clock (#1112).

    An `IntervalTrigger` counts from process start: the first run is one interval after boot and
    every restart puts the clock back, so a box that restarts more often than it syncs never
    syncs. The first run is derived from the newest `last_synced` instead: overdue → a minute
    from now plus this instance's spread; otherwise at `last_synced + interval`. None when nothing
    has ever synced — the trigger's own clock is right then, because there is nothing to catch up
    on.

    THE SPREAD IS IN SECONDS AND SPANS THE WHOLE INTERVAL: this is the one branch where a fleet
    lands together, as a rolling restart fires every overdue instance at `now + 1 min + spread`
    (`interval_phase_seconds`). The other branch is keyed on each instance's own `last_synced`.
    """
    if last_synced is None:
        return None
    if last_synced.tzinfo is None:
        last_synced = last_synced.replace(tzinfo=UTC)  # the column is naive UTC (models/account.py)
    due = last_synced + timedelta(hours=interval_hours)
    if due <= now:
        return now + timedelta(seconds=60 + spread_seconds)
    return due


async def _last_synced_from_ledger() -> datetime | None:
    """MAX(last_synced) over the accounts, or None when there is none or the read fails."""
    from sqlalchemy import func, select

    from app.models.account import Account

    try:
        async with AsyncSessionLocal() as session:
            return (await session.execute(select(func.max(Account.last_synced)))).scalar_one()
    except Exception:
        logger.warning("Could not read last_synced from the ledger (non-fatal).")
        return None


async def _sync_first_run_from_ledger(interval_hours: float, spread_seconds: int) -> datetime | None:
    """`sync_first_run` fed with MAX(last_synced) over the accounts; None on any failure, so a
    read that cannot be made leaves the job on the trigger's clock rather than stopping the start.

    NO SPREAD ON A CLOUD TENANT (#2208): the hosting side's waker spreads the wakes itself and then
    asks `GET /api/cloud/background` whether the due work is done; a spread of up to the whole
    interval would put the overdue sync hours past that answer, and the tenant would sleep again
    without it."""
    if get_settings().BALANCE_DEPLOYMENT == "cloud":
        spread_seconds = 0
    last = await _last_synced_from_ledger()
    return sync_first_run(last, interval_hours, spread_seconds, datetime.now(tz=UTC))


async def restore_last_sync_at_from_ledger() -> datetime | None:
    """Seed the sync status's `last_sync_at` from the ledger at start (#765 §6).

    `get_sync_status()` reads a module variable only a completed run writes, so after a restart
    "never synced" and "restarted since" would look the same. The sync history knows: read once at
    start, never moved backwards; a failed read leaves the variable as it was. Returns what was
    restored.
    """
    from app.services import sync_service
    from app.services.sync_history import last_success_at

    # THE SAME ANSWER `/sync/status`, `/health` AND THE GAUGE GIVE (#1296): the newest logged round
    # that fetched an account, with the accounts' stamps as a floor only where a bank was ever
    # linked. The scheduler's catch-up (`_sync_first_run_from_ledger`) reads MAX(last_synced),
    # because it asks when an account was last fetched, not whether a round succeeded.
    try:
        async with AsyncSessionLocal() as session:
            last = await last_success_at(session)
    except Exception:
        logger.warning("Could not read the last successful sync from the ledger (non-fatal).")
        return None
    if last is None:
        return None
    if sync_service._last_sync_at is None or last > sync_service._last_sync_at:
        sync_service._last_sync_at = last
    return sync_service._last_sync_at


async def restore_listing_gap_notes() -> None:
    """Note each account's stored listing gap at start (#1988): a restart cleared the note, not the gap."""
    from app.services import sync_service

    try:
        async with AsyncSessionLocal() as session:
            await sync_service.note_listing_gaps(session)
    except Exception:
        logger.warning("Could not read the stored listing gaps (non-fatal).")


async def _scheduled_sync() -> None:
    """APScheduler job: run a full sync via a fresh DB session."""
    from app.services import sync_service  # local import avoids circular import
    from app.services.activity_log import record_and_commit
    from app.services.reconciliation import run_orphan_monitor
    from app.services.sync_history import announce_failed_round, record_sync_outcome

    async with AsyncSessionLocal() as session:
        try:
            outcome = await sync_service.sync_all_accounts(session)
        except Exception as exc:
            logger.exception("Scheduled sync failed.")
            await record_and_commit(
                session,
                kind="sync",
                event="sync.failed",
                detail={"scheduled": True, "error": redact_sensitive_text(str(exc), max_length=200)},
                failed=True,
            )
            await announce_failed_round(session, "Enable Banking")
        else:
            # A ROUND THAT DID NOT RUN WRITES NO ROW (#1296): with a manual sync holding the slot,
            # that round writes its own row when it ends. The orphan monitor below still runs.
            if not outcome.is_syncing:
                await record_sync_outcome(session, outcome, scheduled=True)
            # Read-only and never raises, so it cannot affect the sync it observes.
            await run_orphan_monitor(session)


async def _scheduled_simplefin_sync() -> None:
    """APScheduler job: a SimpleFIN Bridge round (#1795), logged like the Enable Banking one."""
    from app.services import simplefin_sync

    await simplefin_sync.run_and_record(reserved=False, scheduled=True)


def _simplefin_trigger(hour: int, minute: int) -> CronTrigger:
    """Every six hours from `hour`, at `minute`: the slot chosen once when SimpleFIN was connected
    (SimpleFIN's advice: a random minute, well under its 24 requests a day)."""
    from app.services.simplefin_sync import SYNC_EVERY_HOURS

    return CronTrigger(hour=f"{hour}-23/{SYNC_EVERY_HOURS}", minute=minute, timezone=local_tz())


async def _simplefin_slot_from_state() -> tuple[int, int]:
    """The stored slot, or (0, 0) when nothing is connected or the read fails."""
    from app.services import simplefin_sync

    try:
        async with AsyncSessionLocal() as session:
            return simplefin_sync.schedule_slot(await simplefin_sync.load_state(session))
    except Exception:
        logger.warning("Could not read the SimpleFIN schedule (non-fatal).")
        return 0, 0


def next_simplefin_run_at() -> datetime | None:
    """When the SimpleFIN job is next due, or None when it is parked or nothing runs."""
    if _active_scheduler is None or not _active_scheduler.running:
        return None
    try:
        job = _active_scheduler.get_job("simplefin_sync")
    except Exception:  # scheduler shutting down mid-request
        return None
    return getattr(job, "next_run_time", None) if job is not None else None


async def rearm_simplefin_job(slot: tuple[int, int] | None = None) -> bool:
    """Put the SimpleFIN job on the slot a connect chose, then arm or park it on whether an access
    is stored: at once, not at the next hourly pass. False when no scheduler runs (tests)."""
    if _active_scheduler is None or not _active_scheduler.running:
        return False
    try:
        if slot is not None and _active_scheduler.get_job("simplefin_sync") is not None:
            _active_scheduler.reschedule_job("simplefin_sync", trigger=_simplefin_trigger(*slot))
        await arm_conditional_jobs(_active_scheduler)
        return True
    except Exception:
        logger.exception("Failed to re-arm the SimpleFIN sync job.")
        return False


async def _scheduled_net_worth_snapshot() -> None:
    """APScheduler job: write a daily net-worth snapshot, independent of sync.

    Ensures the net-worth curve fills gaps even on days without a sync.
    """
    from app.services import sync_service  # local import avoids circular import

    async with AsyncSessionLocal() as session:
        try:
            await sync_service.record_net_worth_snapshot(session)
            await session.commit()
            logger.info("Daily net-worth snapshot saved.")
        except Exception:
            await session.rollback()
            logger.exception("Daily net-worth snapshot failed.")


# Exposed so a config change (e.g. SYNC_INTERVAL_HOURS) reschedules jobs without a restart.
_active_scheduler: AsyncIOScheduler | None = None


# A job without its prerequisite does not fail; what parking it removes is the outbound call and
# the log line around the wake-up (CoinGecko with no wallet, a sync traceback with no bank).
# Paired by PREREQUISITE, so one read answers for several jobs and the reason is a readable word.
_JOB_PREREQUISITE: dict[str, str] = {
    "sync_all_accounts": "bank_linked",
    "daily_token_expiry_check": "bank_linked",
    # A stored SimpleFIN access that SimpleFIN has not refused (#1795).
    "simplefin_sync": "simplefin_connected",
    "crypto_fx_refresh": "crypto_wallet",
    "crypto_wallet_sync": "crypto_wallet",
    "daily_fx_refresh": "foreign_currency",
    # The three daily checks push to a phone as well (#1628), so a subscription alone arms them.
    "daily_large_debit_check": "channel_or_push",
    "daily_upcoming_bill_check": "channel_or_push",
    "daily_budget_check": "channel_or_push",
    "weekly_copilot_digest": "notification_channel",
    "monthly_report": "notification_channel",
    "daily_alert_email": "alert_delivery",
    "daily_report_subscriptions": "report_subscription",
    "daily_receipt_ocr_backfill": "receipts",
}


async def job_prerequisites() -> dict[str, bool]:
    """Read, once, whether each prerequisite is satisfied on this install.

    Cheap by construction: `SELECT 1 … LIMIT 1` per table, never a count, and one session for all
    of them. Any failure answers True for everything — a prerequisite that cannot be read must
    never be the reason a job stops running.
    """
    from sqlalchemy import Select, select
    from sqlalchemy.exc import SQLAlchemyError

    from app.core.config import eb_app_id_configured, get_settings
    from app.models.crypto_wallet import CryptoWallet
    from app.models.enable_banking_session import EnableBankingSession
    from app.models.notification_channel import NotificationChannel
    from app.models.push_subscription import PushSubscription
    from app.models.report_template import ReportSubscription
    from app.models.transaction_attachment import TransactionAttachment
    from app.services import fx_health, simplefin_sync

    cfg = get_settings()
    try:
        async with AsyncSessionLocal() as session:

            async def has_any(stmt: Select[Any]) -> bool:
                return (await session.execute(stmt.limit(1))).first() is not None

            has_channel = await has_any(
                select(NotificationChannel.id).where(NotificationChannel.is_active.is_(True))
            )
            has_push = await has_any(
                select(PushSubscription.id).where(PushSubscription.is_active.is_(True))
            )
            return {
                # `session_id` IS the key of this table — it has no `id` (#1206).
                "bank_linked": eb_app_id_configured(cfg.ENABLE_BANKING_APP_ID)
                and await has_any(select(EnableBankingSession.session_id)),
                "simplefin_connected": await simplefin_sync.is_active(session),
                "crypto_wallet": await has_any(
                    select(CryptoWallet.id).where(CryptoWallet.is_active.is_(True))
                ),
                "foreign_currency": cfg.FX_AUTO_REFRESH
                or await fx_health.has_foreign_currency(session),
                "notification_channel": has_channel,
                "channel_or_push": has_channel or has_push,
                "alert_delivery": bool(cfg.SMTP_HOST.strip()) or has_channel or has_push,
                "report_subscription": await has_any(select(ReportSubscription.id)),
                "receipts": await has_any(select(TransactionAttachment.id)),
            }
    except SQLAlchemyError:
        # The database could not answer: a lock, a file, a migration in flight. Arming everything
        # is right — a read that cannot be made must never be the reason the sync stops.
        logger.warning(
            "Could not read the scheduler's prerequisites — every job stays armed (non-fatal).",
            exc_info=True,
        )
        return dict.fromkeys(set(_JOB_PREREQUISITE.values()), True)
    except Exception:
        # Anything else here is a fault in the query itself, and the fallback hides it perfectly:
        # every job armed. ERROR, not WARNING, because that is the level the weekly journal count
        # reports.
        logger.error(
            "The scheduler's prerequisite check is broken — every job stays armed. "
            "This is a defect in the check, not a configuration problem.",
            exc_info=True,
        )
        return dict.fromkeys(set(_JOB_PREREQUISITE.values()), True)


async def arm_conditional_jobs(scheduler: AsyncIOScheduler) -> tuple[list[str], list[str]]:
    """Pause the jobs whose prerequisite is missing, resume the ones whose prerequisite arrived.

    PAUSED, NOT UNREGISTERED: a paused job never wakes, and the registration stays the one
    definition of its trigger, so the start path and this re-check cannot drift apart. Resuming
    recomputes the next fire time from now, so a long-parked job does not come back owing runs.

    Returns (armed, parked) job ids, sorted, for the caller to log.
    """
    prereqs = await job_prerequisites()
    armed: list[str] = []
    parked: list[str] = []
    for job_id, key in _JOB_PREREQUISITE.items():
        job = scheduler.get_job(job_id)
        if job is None:
            continue  # not registered here at all (the bank jobs in the demo subprocess)
        if prereqs.get(key, True):
            if job.next_run_time is None:
                scheduler.resume_job(job_id)
            armed.append(job_id)
        else:
            if job.next_run_time is not None:
                scheduler.pause_job(job_id)
            parked.append(job_id)
    return sorted(armed), sorted(parked)


def next_sync_run_at() -> datetime | None:
    """When the sync job is next due, or None when nothing is scheduled.

    READ-ONLY. A parked job (no linked bank) has `next_run_time is None`, and the settings panel
    then says nothing instead of inventing a time.
    """
    if _active_scheduler is None or not _active_scheduler.running:
        return None
    try:
        job = _active_scheduler.get_job("sync_all_accounts")
    except Exception:  # scheduler shutting down mid-request
        return None
    return getattr(job, "next_run_time", None) if job is not None else None


def reschedule_to_installation_zone() -> int:
    """Move every cron job of the running scheduler onto the installation's timezone (#1799).

    A cron trigger holds its zone from when it was built (`cron_at`), so each is rebuilt with the
    same fields on the new zone.
    A PARKED job (`next_run_time is None`, `arm_conditional_jobs`) gets its new trigger through
    `modify_job`, which leaves it parked; `reschedule_job` would compute a fire time and un-park
    it. Interval and one-shot jobs count from a moment, not an hour, and are left alone.

    Returns how many jobs moved; 0 when no scheduler runs (e.g. under tests).
    """
    if _active_scheduler is None or not _active_scheduler.running:
        return 0
    zone = local_tz()
    moved = 0
    for job in _active_scheduler.get_jobs():
        trigger = job.trigger
        if not isinstance(trigger, CronTrigger) or trigger.timezone == zone:
            continue
        rebuilt = CronTrigger(
            timezone=zone,
            jitter=trigger.jitter,
            **{field.name: str(field) for field in trigger.fields if not field.is_default},
        )
        if job.next_run_time is None:
            _active_scheduler.modify_job(job.id, trigger=rebuilt)
        else:
            _active_scheduler.reschedule_job(job.id, trigger=rebuilt)
        moved += 1
    logger.info("Scheduled jobs moved to %s: %d (no restart).", zone.key, moved)
    return moved


def reschedule_sync_job() -> bool:
    """Re-apply SYNC_INTERVAL_HOURS to the running sync job without a restart.

    Returns False when no scheduler is running (e.g. under tests) so callers can
    fall back to "applies on next restart" messaging.
    """
    if _active_scheduler is None or not _active_scheduler.running:
        return False
    from app.core.config import get_settings

    try:
        cfg = get_settings()
        hours = cfg.SYNC_INTERVAL_HOURS
        # `reschedule_job` computes a next fire time, which un-parks a job parked for having no
        # linked bank: remember the state and put it back.
        job = _active_scheduler.get_job("sync_all_accounts")
        was_parked = job is not None and job.next_run_time is None
        _active_scheduler.reschedule_job(
            "sync_all_accounts",
            trigger=IntervalTrigger(
                hours=hours,
                jitter=jitter_seconds(instance_offset_minutes(cfg.INSTANCE_ID, cfg.SCHEDULE_OFFSET_MINUTES)),
            ),
        )
        if was_parked:
            _active_scheduler.pause_job("sync_all_accounts")
        logger.info("Sync job rescheduled to every %d hours (no restart).", hours)
        return True
    except Exception:
        logger.exception("Failed to reschedule the sync job.")
        return False


async def _scheduled_fx_refresh() -> None:
    """APScheduler job: refresh exchange rates daily.

    Runs when an account or investment in a foreign currency exists, or when FX_AUTO_REFRESH is
    on; otherwise it stays idle. The gate is read per run, so it takes effect without a restart."""
    from app.core.config import get_settings
    from app.services import fx, fx_health, month_catch_up

    async with AsyncSessionLocal() as session:
        # fx_health, not fx: one definition of "this install has foreign currency". Running is not
        # lifting (#1626): a code the ECB never publishes gets no rate from it.
        if not get_settings().FX_AUTO_REFRESH and not await fx_health.has_foreign_currency(session):
            return
        try:
            updated = await fx.refresh_rates(session)
            logger.info("Scheduled FX refresh: %d currencies updated.", updated)
            again = updated > 0 and await month_catch_up.kept_open_for_a_rate(session)
        except Exception:
            logger.exception("Scheduled FX refresh failed.")
            return
    if again:
        await _scheduled_close_past_months()


async def _scheduled_crypto_fx_refresh() -> None:
    """APScheduler job: refresh BTC/ETH exchange rates every 4h via CoinGecko.

    Independent of the daily ECB refresh: crypto is highly volatile and needs
    more frequent updates than traditional currencies.
    """
    from app.services import month_catch_up
    from app.services.crypto_service import refresh_crypto_rates

    async with AsyncSessionLocal() as session:
        try:
            rates = await refresh_crypto_rates(session)
            if rates:
                # The coins, not the rates (#1777): a figure beside a currency is redacted, and the
                # rates themselves are stored and shown by the app.
                logger.info(
                    "Crypto FX-refresh: %d rate(s) updated (%s)", len(rates), ", ".join(sorted(rates))
                )
            else:
                logger.debug("Crypto FX refresh: no rates updated.")
            again = bool(rates) and await month_catch_up.kept_open_for_a_rate(session)
        except Exception:
            logger.exception("Crypto FX refresh failed.")
            return
    if again:
        await _scheduled_close_past_months()


# THE TWO MERCHANT-LIST JOBS TAKE TURNS (#1801): the curated seed and the places fixture would race
# on the UNIQUE constraint of `merchant_aliases`; both run on this loop, so one lock (`LIST_WRITER`)
# puts them one after the other. A reset that puts the shipped names back takes it too (#1889).
_merchant_list_writer = merchant_fixture.LIST_WRITER


async def _scheduled_first_run_seed() -> None:
    """The curated seed, whenever the list has names this database lacks (#1295): a fresh
    install started without init_db, a seed that died mid-way, a list that grew with an
    update. Offline. The places fixture is loaded by `_scheduled_places_seed_adoption`.

    BATCHED (#426): one transaction starved every other write for most of a minute. A crash mid-seed
    leaves a gap `merchant_seed.curated_seed_gap` reports and a re-run closes (it is an upsert)."""
    from app.services.merchant_seed import seed_curated_merchants

    try:
        async with _merchant_list_writer, AsyncSessionLocal() as s:
            added = await seed_curated_merchants(s, commit_every=50)
            await s.commit()
        logger.info("First-run curated merchant seed complete (%d aliases).", added)
    except Exception:
        logger.exception("First-run curated merchant seed failed.")


async def _scheduled_curated_seed_if_needed() -> None:
    """The curated seed 30 s after start when the list has names this database lacks (#1295), so
    it does not block the install script. The question is asked here, not in the lifespan: it reads
    the whole list, 0.1-0.2 s the start's first answer waited for (#2827, F4)."""
    from app.services.merchant_seed import curated_seed_needed

    try:
        async with AsyncSessionLocal() as s:
            needed = await curated_seed_needed(s)
    except Exception:
        logger.warning("Could not check merchant count for first-run seed (non-fatal).")
        return
    if needed:
        logger.info("Curated merchant list incomplete — seeding it now.")
        await _scheduled_first_run_seed()


def schedule_curated_seed(delay_seconds: int = 5) -> bool:
    """Run the curated seed once, shortly, on the running scheduler (#1798): a country chosen in
    Settings or at the first start brings its own list (`merchant_seed`), which would otherwise
    wait for the next start. False when no scheduler runs (e.g. under tests)."""
    if _active_scheduler is None or not _active_scheduler.running:
        return False
    _active_scheduler.add_job(
        _scheduled_first_run_seed,
        trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=delay_seconds)),
        id="regional_merchant_seed",
        name="Curated merchant seeding for the installation's country (offline)",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    return True


def schedule_places_adoption(delay_seconds: int = 5) -> bool:
    """Run the places loader once, shortly, on the running scheduler (#1871): the places follow the
    installation's country, and a country chosen in Settings or at the first start would otherwise
    keep the other side's places until the next start. False when no scheduler runs (e.g. under
    tests)."""
    if _active_scheduler is None or not _active_scheduler.running:
        return False
    _active_scheduler.add_job(
        _scheduled_places_seed_adoption,
        trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=delay_seconds)),
        id="places_follow_country",
        name="Places fixture: follow the installation's country",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    return True


async def _scheduled_places_seed_adoption() -> None:
    """The places fixture, at every start: retire old OSM rows, then load every country the fixture
    carries that is not loaded yet (all 31). Cheap when nothing changed: the fixture's fingerprint
    is compared with the marker beside the database, and two counts check that marker against this
    ledger (#1383). Parsed in a worker thread (#1378) and committed per batch (#426). Never touches
    a curated or user alias but the curated names the lists no longer carry, which go first so the
    places take them, and puts the list's category back on a name a load gave the fixture's again (a
    change of country loads every row, #2152). Non-fatal: a boot must not fail over a merchant
    list."""
    from app.services import merchant_fixture, places_model
    from app.services.merchant_seed import (
        curated_seed_needed,
        retire_unlisted_curated,
        seed_curated_merchants,
    )

    try:
        async with _merchant_list_writer, AsyncSessionLocal() as s:
            await retire_unlisted_curated(s)
            result = await merchant_fixture.adopt_places_seed(s)
            await s.commit()
            if result["countries_loaded"] and await curated_seed_needed(s):
                await seed_curated_merchants(s, commit_every=50)
                await s.commit()
        if result["osm_aliases_removed"] or result["countries_loaded"]:
            logger.info(
                "Places fixture: retired %d OSM aliases, loaded %d aliases for %d country(ies).",
                result["osm_aliases_removed"], result["places_inserted"], result["countries_loaded"],
            )
    except Exception:
        logger.exception("Places fixture adoption failed.")
    await _full_planner_stats_at_start()  # the load may have grown the aliases past their stat
    # THE SHIPPED PLACES MODEL'S THRESHOLD FOR THIS INSTALL, measured on the rows the dictionary
    # decided here; cheap when the state already matches the model file.
    try:
        async with AsyncSessionLocal() as s:
            cal = await places_model.calibrate(s)
        if cal["calibrated"] and cal["rows"]:
            logger.info("Places model: threshold %s over %d dictionary-decided rows.",
                        "never" if (cal["threshold"] or 2.0) >= 2.0 else f"{cal['threshold']:.2f}", cal["rows"])
    except Exception:
        logger.exception("Places model calibration failed.")


async def _scheduled_token_expiry_check() -> None:
    """Item 3.2 — daily check on Enable Banking session expiry."""
    from app.services import sync_service

    status = sync_service.get_sync_status()
    days = status.days_until_expiry
    if days is None:
        return
    if days <= 0:
        logger.error(
            "Enable Banking session has EXPIRED (expiry_date=%s). "
            "Reconnect the bank via the dashboard.",
            status.expiry_date,
        )
    elif days <= 7:
        logger.warning(
            "Enable Banking session expires in %d day(s) (expiry=%s) — schedule a reconnect of the bank.",
            days,
            status.expiry_date,
        )


async def _scheduled_crypto_sync() -> None:
    """APScheduler job: synchronize all active crypto wallets (K1)."""
    from app.services.crypto_service import sync_all_wallets

    async with AsyncSessionLocal() as session:
        try:
            errors = await sync_all_wallets(session)
            if errors:
                logger.warning(
                    "Crypto sync finished with %d error(s): %s",
                    len(errors), list(errors.values())[:3],
                )
            else:
                logger.info("Crypto sync complete — all wallets updated.")
        except Exception:
            logger.exception("Crypto sync failed.")


async def _category_kinds_follow_the_tree() -> None:
    """`Category.kind` from the tree again, at every start, before anything here reads it (#1380).

    The listener in `app/models/category.py` keeps the column only for code that has it. An update
    migrates first and restarts minutes later, and a rollback puts older code back on the migrated
    column; in both windows that code writes past the listener. A category it creates under income
    takes the server default `expense`, one it moves out of income keeps `income`, and nothing put
    either right when the newer code returned, while the sign guard and the envelope board's income
    average read the column.

    The walk the migration's backfill made (`7c4e2a9f1b36`), in both directions. Idempotent: a tree
    that agrees changes no row. Non-fatal, like the other repairs at start.
    """
    from app.models.category import INCOME_ROOT_ID, KIND_EXPENSE, KIND_INCOME

    async with AsyncSessionLocal() as session:
        try:
            result = await session.execute(
                text(
                    """
                    WITH RECURSIVE income(id) AS (
                        SELECT id FROM categories WHERE id = :root
                        UNION
                        SELECT c.id FROM categories c JOIN income i ON c.parent_id = i.id
                    )
                    UPDATE categories
                    SET kind = CASE WHEN id IN (SELECT id FROM income) THEN :income ELSE :expense END
                    WHERE kind != CASE WHEN id IN (SELECT id FROM income) THEN :income ELSE :expense END
                    """
                ),
                {"root": INCOME_ROOT_ID, "income": KIND_INCOME, "expense": KIND_EXPENSE},
            )
            await session.commit()
            if result.rowcount:
                # No count in the line, as for the filing re-sort: code scanning reads a figure
                # from the database in a log line as data leaving in the log.
                logger.info("Category kinds that older code left behind follow the tree again.")
        except Exception:
            await session.rollback()
            logger.exception("Re-deriving category kinds at start failed (non-fatal).")


async def _scheduled_envelope_close() -> None:
    """Record the plans of the months that ended since the last recording, then close them, oldest
    first, through the month that just ended, so surplus rolls forward in every category (#1774).

    RUN FROM TWO PLACES on purpose: the 1st-of-the-month cron, and once at startup. The scheduler
    keeps no jobstore, so a box off across the 1st would leave that month open for good; its
    `misfire_grace_time` never covered downtime, only the startup call does.

    THE PLAN IS RECORDED FIRST, AND ON ITS OWN (#1643). No read writes an envelope row, so
    `record_the_month_that_ended` is what writes the plan of a month nobody changed -- once, and on
    a database it has never run on not at all, so a reader's first budgets never land in the month
    before them. It commits before the close starts, so a close that refuses keeps no month's plan
    out of the months after it.

    THE RECORDING CATCHES UP (#1655): every month since it last ran, up to a year back, so a
    failed 1st or a box off for a month leaves no month unwritten. A month recorded late gets
    today's plan, which is the one the walk has counted for it all along.

    THE CLOSE TAKES THE MONTHS THE RECORDING CAUGHT UP (#1658), oldest first, each committed on its
    own. The first month that refuses -- a spend it cannot convert -- stops the sweep there, kept
    where Budgets reads why, as the catch-up keeps its stop (#2225); the months after it stay open.

    AN OLDER MONTH STILL OPEN IS THE CATCH-UP'S (#2186): every month here would refuse behind it, so
    this logs one line and hands them all to `_scheduled_close_past_months`, which closes them
    oldest first after a copy -- at once on the 1st, and at a start through the job the start
    registers.

    Idempotent — already-closed envelopes are skipped, and a second run catches nothing up; a no-op
    for users without budgets."""
    from app.core.timezone import today_local
    from app.services import budget_envelopes, month_catch_up

    async with AsyncSessionLocal() as session:
        caught_up: list[str] = []
        month: str | None = None
        try:
            recorded = await budget_envelopes.record_the_month_that_ended(session)
            await session.commit()
            caught_up = recorded
            if recorded:
                logger.info("Envelope plans recorded through %s.", recorded[-1])
        except Exception:
            await session.rollback()
            logger.exception("Recording the envelope plan failed.")
        try:
            this_month = budget_envelopes.month_key_for_date(today_local())
            prev_month = budget_envelopes.shift_month_key(this_month, -1)
            # THE MONTHS THE RECORDING JUST CAUGHT UP, oldest first, then the month that just ended
            # (#1658) -- on an ordinary 1st that month alone. A refusal raises out of the loop: the
            # months after it would refuse behind it.
            months = [key for key in caught_up if key < prev_month] + [prev_month]
            oldest = await budget_envelopes.oldest_open_month(session)
            if oldest is not None and oldest < months[0]:
                logger.info("Envelope auto-close: %s is still open before %s; the catch-up closes them.", oldest, months[0])
                _schedule_close_past_months(datetime.now())
                return
            # CARRY THE DEFICIT (the designer's §10), the same answer whoever closes the month.
            # The reader sees neither answer: `derive_available_series_in_base` floors the carry at zero, so
            # this only decides what the close writes into `rollover_out`, which nothing reads. It
            # stays until B3 removes the close, consistent with the screen.
            async with budget_envelopes.MONTH_CLOSE_LOCK:
                for month in months:
                    result = await budget_envelopes.close_month(
                        session, month_key=month, carry_deficit=True
                    )
                    await session.commit()
                    if result.closed_count:
                        # The count only (#1616): the rolled-over total is the owner's money.
                        logger.info("Envelope auto-close %s: closed=%d", month, result.closed_count)
        except Exception as exc:
            await session.rollback()
            logger.exception("Envelope auto-close failed.")
            if isinstance(exc, budget_envelopes.MonthCloseRefused) and month is not None:
                try:
                    await month_catch_up.keep_stop(session, month, exc.reason, exc.currencies)
                except Exception:
                    await session.rollback()
                    logger.exception("Keeping the close's refusal failed.")


def _schedule_close_past_months(run_date: datetime) -> None:
    """Put the catch-up close on the running scheduler; before the start there is none to put it on."""
    if _active_scheduler is not None and _active_scheduler.running:
        _active_scheduler.add_job(
            _scheduled_close_past_months,
            trigger=DateTrigger(run_date=run_date),
            id="close_past_months",
            name="Close the past months still open, after a copy (#2186)",
            replace_existing=True,
            misfire_grace_time=3600,
        )


async def _scheduled_close_past_months() -> None:
    """Close the recorded past months still open, oldest first, after a copy (#2186).

    Two minutes after every start, so every update route reaches it, and at once on a 1st whose
    close found an older month open. Never in the demo, and not while an update may still roll
    this code back: it asks again in five minutes. `month_catch_up.close_past_months` does the rest.
    """
    from app.services import month_catch_up

    if _is_demo_subprocess():
        return
    if _update_in_flight():
        _schedule_close_past_months(datetime.now() + timedelta(minutes=5))
        return
    async with AsyncSessionLocal() as session:
        try:
            await month_catch_up.close_past_months(session)
        except Exception:
            await session.rollback()
            logger.exception("Month catch-up failed.")


async def _scheduled_session_cleanup() -> None:
    """P7/S1/S2 — Remove expired auth sessions and rotate the login-audit log.

    - Deletes auth_sessions whose expires_at lies in the past.
    - Deletes login_audit rows older than LOGIN_AUDIT_RETENTION_DAYS (default 90).
    """
    from datetime import datetime

    from sqlalchemy import delete as _delete

    from app.core.config import get_settings as _get_settings
    from app.models.auth import AuthSession, LoginAudit

    cfg = _get_settings()
    now = datetime.now(tz=UTC).replace(tzinfo=None)
    cutoff = now - __import__("datetime").timedelta(days=cfg.LOGIN_AUDIT_RETENTION_DAYS)

    async with AsyncSessionLocal() as session:
        try:
            res_sess = await session.execute(
                _delete(AuthSession).where(AuthSession.expires_at <= now)
            )
            res_audit = await session.execute(
                _delete(LoginAudit).where(LoginAudit.created_at <= cutoff)
            )
            await session.commit()
            logger.info(
                "Session cleanup: %d expired sessions, %d audit rows removed.",
                res_sess.rowcount,
                res_audit.rowcount,
            )
        except Exception:
            await session.rollback()
            logger.exception("Session cleanup failed.")


async def _scheduled_auto_backup() -> None:
    """Daily automatic backup, encrypted (#2081). Keeps the last AUTO_BACKUP_RETAIN_DAYS. Not in the
    demo: its database is seeded again every night, under a key new at every start."""
    import asyncio
    from pathlib import Path as _Path

    from app.core.config import get_settings as _get_settings
    from app.services import backup_cipher

    settings = _get_settings()
    if not settings.AUTO_BACKUP_ENABLED or _is_demo_subprocess():
        return
    db_url = settings.DATABASE_URL
    if ":memory:" in db_url:
        return
    db_path = _Path(db_url.replace("sqlite+aiosqlite:///", ""))
    if not db_path.exists():
        return

    from app.services.backup_health import snapshot_glob, snapshot_name

    backup_dir = db_path.parent / "backups" / "auto"
    backup_dir.mkdir(parents=True, exist_ok=True)

    # Named after the database (#1113), on the installation's day, not the host's (#1799).
    stamp = today_local().strftime("%Y%m%d")
    dest = backup_dir / snapshot_name(db_path, stamp)

    try:
        await asyncio.to_thread(backup_cipher.snapshot, db_path, dest, secret_key=settings.SECRET_KEY)
        logger.info("Auto-backup created: %s", dest)

        retain = settings.AUTO_BACKUP_RETAIN_DAYS
        backups = sorted(backup_dir.glob(snapshot_glob(db_path)))
        for old in backups[:-retain]:
            old.unlink(missing_ok=True)
            logger.info("Auto-backup pruned: %s", old)
    except Exception:
        logger.exception("Auto-backup failed.")


def _wipe_unfinished_backups() -> None:
    """Remove what an interrupted copy, restore or drill left under backups/ and the drill's work (#2081)."""
    from app.services import backup_cipher, backup_health

    db_path = backup_health.database_path()
    if db_path is None:
        return
    for folder in [*backup_cipher.backup_folders(db_path.parent), backup_health.drill_report_dir() / "work"]:
        try:
            gone = backup_cipher.wipe_unfinished(folder)
        except OSError:
            logger.warning("Could not clear what an interrupted backup left in %s.", folder, exc_info=True)
            continue
        for path in gone:
            logger.warning("Removed what an interrupted backup left: %s", path)


def _update_in_flight() -> bool:
    """`update_status.json` says in-progress and moved lately, by the update status's rule (#2224): in three
    minutes for a run that beats, the hour since the later of its start and its last move for one that does not
    (#2263: `evaluate_update_status`, the status's own helper). The updater may still roll this code back."""
    from app.api.v1.endpoints.system import evaluate_update_status, update_moved_at

    status = data_dir() / "update_status.json"
    try:
        moved = update_moved_at(status)
        raw = json.loads(status.read_text(encoding="utf-8"))
        status_value, _ = evaluate_update_status(raw, moved)
        return status_value == "in-progress"
    except (OSError, ValueError, AttributeError):
        return False


async def _scheduled_seal_plain_backups() -> None:
    """Encrypt the copies still in plain SQLite (#2081), after the start so many do not hold it up,
    and only once no update is checking this code: the restore helper its rollback puts back would
    copy an encrypted copy onto the database as it is. Until then, asked again every five minutes."""
    import asyncio

    from app.core.config import get_settings as _get_settings
    from app.services import backup_cipher, backup_health

    db_path = backup_health.database_path()
    if db_path is None or _is_demo_subprocess():
        return
    if _update_in_flight():
        if _active_scheduler is not None and _active_scheduler.running:
            _active_scheduler.add_job(
                _scheduled_seal_plain_backups,
                trigger=DateTrigger(run_date=datetime.now() + timedelta(minutes=5)),
                id="seal_plain_backups",
                replace_existing=True,
                misfire_grace_time=3600,
            )
        return
    secret_key = _get_settings().SECRET_KEY
    sealed = await asyncio.to_thread(
        lambda: [
            path
            for folder in backup_cipher.backup_folders(db_path.parent)
            for path in backup_cipher.seal_plain_copies(
                folder, secret_key=secret_key, recovery_public=backup_cipher.recovery_public_key(db_path)
            )
        ]
    )
    if sealed:
        logger.info("Encrypted %d backup copies that were plain SQLite.", len(sealed))


async def _scheduled_curated_categorisation_refresh() -> None:
    """Convert a pre-curated install to the curated engine, once, losing nothing.

    An older install keeps its Wikidata/built-in dumps, and `resetcat` would also delete every rule,
    override and lock. Runs 90 s after startup, not inline: it re-categorises every transaction.
    Its precondition is its own ledger (unaudited aliases exist, and finishing removes them), so
    it is a no-op on every later boot, with no marker to keep in sync.
    """
    from app.core.database import AsyncSessionLocal
    from app.services.curated_categorisation_refresh import (
        refresh_curated_categorisation,
        unaudited_alias_count,
    )

    try:
        async with AsyncSessionLocal() as session:
            if await unaudited_alias_count(session) == 0:
                return
            logger.info(
                "Unaudited merchant dictionaries found — converting to the curated engine. "
                "Rules, manual overrides and locks are preserved."
            )
            await refresh_curated_categorisation(session, log=logger.info)
            await session.commit()
    except Exception:
        # Non-fatal and safely retryable: the precondition still holds next boot, and the
        # session rolls back, so a half-finished run leaves nothing behind.
        logger.warning("Curated categorisation refresh failed (non-fatal).", exc_info=True)


async def _scheduled_prune_derived_memory() -> None:
    """Drop the counterparty memories the engine taught itself, once, losing nothing of the reader's.

    A memory the engine taught itself answers before any rule is reached, so it can override the
    reader's own rules. `CategoryMemory` has no column saying who taught a row, so this asks "is
    there a transaction the reader filed BY HAND that says this".

    SUBTRACTIVE, so nothing of theirs can be lost: it never adds a row. Runs 120 s after startup,
    behind the curated refresh, which re-categorises everything and would otherwise read a memory
    this is still clearing. ONCE PER VERSION (#1528); a new revision of the job, a database
    without the marker or a pass that failed brings it back (`services/start_jobs.py`).
    """
    from app.core.database import AsyncSessionLocal
    from app.services.category_memory import prune_derived_memory
    from app.services.start_jobs import done_for_this_version, mark_done_for_this_version

    try:
        async with AsyncSessionLocal() as session:
            if await done_for_this_version(session, "prune_derived_memory"):
                return
            removed = await prune_derived_memory(session)
            if removed:
                logger.info(
                    "Removed %d counterparty memory row(s) no hand-filed transaction supports. "
                    "Your own choices are untouched.",
                    removed,
                )
                await session.commit()
            await mark_done_for_this_version(session, "prune_derived_memory")
    except Exception:
        # Non-fatal and safely retryable: the precondition still holds next boot, and the session
        # rolls back, so a half-finished pass leaves nothing behind.
        logger.warning("Derived category-memory prune failed (non-fatal).", exc_info=True)


async def _restore_shipped_categorisation() -> None:
    """Put back the shipped rules and names a categorisation reset took before #1889, once.

    A shipped rule missing without a decision of the reader's comes back, with a line in the
    activity log, and the shipped names come back through the start's own loaders. Inline, and
    before those loaders are scheduled, because the places loader reads the marker this empties.
    First, once per revision of the set, a shipped rule an earlier release shipped gets this one's
    pattern (#1925). Once per database (`services/start_jobs.py`); a failed run writes no marker.
    Non-fatal: a boot must not fail over a rule.
    """
    from app.core.database import AsyncSessionLocal
    from app.services import shipped_rules
    from app.services.categorization_reset import restore_after_earlier_resets
    from app.services.start_jobs import done_for_this_version, mark_done_for_this_version

    try:
        async with AsyncSessionLocal() as session:
            if not await done_for_this_version(session, "upgrade_shipped_rules"):
                await shipped_rules.bring_up_to_date(session)
                await session.commit()
                await mark_done_for_this_version(session, "upgrade_shipped_rules")
            if await done_for_this_version(session, "restore_shipped_categorisation"):
                return
            restored = await restore_after_earlier_resets(session)
            await mark_done_for_this_version(session, "restore_shipped_categorisation")
        if restored:
            logger.info("Put back %d shipped categorisation rule(s); the activity log names each.", restored)
    except Exception:
        logger.warning("Putting back the shipped categorisation rules failed (non-fatal).", exc_info=True)


# Below SQLite's default limit on bound variables (32766), with room for the query's own.
_RESORT_CHUNK = 5000


async def _scheduled_resort_filings_outside_the_cut() -> None:
    """Send the engine's filings from before the 98 % cut back through it, once, so they ask.

    A sync re-sorts only the rows it touched, so a guess filed before the cut (#1310) stood until
    somebody pressed Re-sort (#1354, the owner's decision: old filings come back as a question).

    Runs 180 s after startup, behind the memory prune, so the re-sort reads a memory that holds
    only what the reader filed by hand. It first drops the reader's aliases no
    hand-filed row carries any more (`merchant_lookup.prune_unsupported_user_aliases`), and the rows
    filed through them join the re-sort: the selector would read such a filing as the reader's own.
    ONCE PER VERSION (#1528); a new revision, a database without the marker or a failed run brings
    it back (`services/start_jobs.py`). The ids go in chunks, under SQLite's bound-variable limit.
    """
    from app.core.database import AsyncSessionLocal
    from app.services.automatic_filing import filings_outside_the_cut
    from app.services.categorization import recategorize_all
    from app.services.merchant_lookup import prune_unsupported_user_aliases
    from app.services.start_jobs import done_for_this_version, mark_done_for_this_version

    try:
        async with AsyncSessionLocal() as session:
            if await done_for_this_version(session, "resort_filings_outside_the_cut"):
                return
            ids = await prune_unsupported_user_aliases(session)
            await session.commit()
            ids |= await filings_outside_the_cut(session)
            if not ids:
                await mark_done_for_this_version(session, "resort_filings_outside_the_cut")
                return
            ordered = sorted(ids)
            for start in range(0, len(ordered), _RESORT_CHUNK):
                await recategorize_all(
                    session, transaction_ids=set(ordered[start : start + _RESORT_CHUNK])
                )
            # No counts in the line: code scanning reads a figure derived from the ledger here as
            # data leaving in the log.
            logger.info(
                "Sorted the transactions filed outside the 98 % cut again; what the cut holds back "
                "becomes a question."
            )
            await mark_done_for_this_version(session, "resort_filings_outside_the_cut")
    except Exception:
        # Non-fatal and safely retryable: the precondition still holds next boot, and every batch
        # the re-sort committed is already a correct answer.
        logger.warning("Re-sort of the filings outside the cut failed (non-fatal).", exc_info=True)


async def _scheduled_file_what_the_new_cut_files() -> None:
    """File, once, what waited only because the old cut held its bank code (#1914).

    A sync re-sorts only the rows it touches and the re-sort above picks filed rows, so a row the
    allowlist held kept waiting. `automatic_filing.held_rows_the_cut_now_files` names those the cut
    now files; the engine sorts just them. 210 s in, ONCE PER REVISION (`services/start_jobs.py`), not
    done before a tester's labels measured the cut at the line (#1926). It logs no figure of the ledger.
    """
    from app.core.database import AsyncSessionLocal
    from app.services.automatic_filing import cut_at_the_line, held_rows_the_cut_now_files
    from app.services.categorization import recategorize_all
    from app.services.start_jobs import done_for_this_version, mark_done_for_this_version

    try:
        async with AsyncSessionLocal() as session:
            if await done_for_this_version(session, "file_what_the_new_cut_files"):
                return
            ids = sorted(await held_rows_the_cut_now_files(session))
            for start in range(0, len(ids), _RESORT_CHUNK):
                await recategorize_all(session, transaction_ids=set(ids[start : start + _RESORT_CHUNK]))
            if not cut_at_the_line():
                return
            logger.info("Sorted again the transactions that waited only for the old cut's bank codes (#1914).")
            await mark_done_for_this_version(session, "file_what_the_new_cut_files")
    except Exception:
        # Non-fatal and safely retryable: the rows still wait, and every batch the re-sort committed
        # is already the engine's answer.
        logger.warning("Filing what the new cut files failed (non-fatal).", exc_info=True)


async def _scheduled_relocate_local_files() -> None:
    """Bring the certificate and the receipts inside the only directory the service may write.

    `backend/certs/` and `backend/storage/attachments/` sit outside the sandbox — measured in the
    service's own mount namespace, only `backend/.env` and `backend/data` are writable — so
    uploading a certificate or a receipt failed with `[Errno 30] Read-only file system` on every
    hardened install. Both roots move under `data/`, and this carries what is already on disk
    across rather than leaving it stranded behind a path nothing writes to any more.

    The operator runs no command for this, which is the point: a repair that needs a shell is a
    repair most installs never get. It copies rather than moves, because the service may not delete
    outside `data/`; `apply_update.sh` removes the legacy tree on a later update, once no row still
    points into it.

    Like the prune above it needs no marker — after one pass every row that could move has moved,
    so a later boot finds nothing to do. Behind that prune at T+150 s so two one-shots never share
    a session, and non-fatal throughout: a boot must not fail over a receipt.
    """
    from app.core.database import AsyncSessionLocal
    from app.services.local_files import (
        relocate_attachments,
        relocate_certificate,
        relocate_report_archives,
    )

    try:
        relocate_certificate(Path(get_settings().ENABLE_BANKING_CERT_PATH))
    except Exception:
        logger.warning("Certificate relocation failed (non-fatal).", exc_info=True)

    try:
        async with AsyncSessionLocal() as session:
            moved = await relocate_attachments(session)
            moved += await relocate_report_archives(session)
            if moved:
                await session.commit()
    except Exception:
        logger.warning("Receipt relocation failed (non-fatal).", exc_info=True)


async def _scheduled_double_import_count() -> None:
    """Measure once, at start, how many rows a re-imported statement left behind (#847).

    The scan is a self-join over the whole ledger, so it runs in the background here and after
    every import, merge, unmerge and repair; the screens read the figure it stores. Non-fatal.
    """
    from app.services import duplicate_import

    await duplicate_import.warm_count(delay=0)


async def _scheduled_restore_drill() -> None:
    """Prove the newest SNAPSHOT restores (the live file proves nothing about what you would restore
    from), in-process in a worker thread, every BACKUP_DRILL_INTERVAL_DAYS (`drill_is_due`); the
    verify timer writes to the same reports. Stands down with the daily backup: AUTO_BACKUP_ENABLED
    off, the demo."""
    import asyncio
    import json

    from app.core.config import get_settings as _get_settings
    from app.services import backup_health

    if not _get_settings().AUTO_BACKUP_ENABLED or _is_demo_subprocess():
        return
    if not backup_health.drill_is_due():
        return

    latest = backup_health.latest_auto_backup()
    report_dir = backup_health.drill_report_dir()

    def _record(status: str, detail: str, source: str = "") -> None:
        """Always leave a trace: no report means "due", so a failing drill would repeat its two full
        database copies every night."""
        try:
            report_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(tz=UTC)
            (report_dir / f"restore_drill_{stamp.strftime('%Y%m%d_%H%M%S')}.json").write_text(
                json.dumps(
                    {
                        "started_at": stamp.isoformat(),
                        "status": status,
                        "integrity_check": detail,
                        "source_db": source,
                    },
                    indent=2,
                )
            )
        except OSError:
            logger.warning("Restore drill: could not write its report to %s.", report_dir)

    if latest is not None and not backup_health.snapshot_is_settled(latest):
        # Almost certainly the daily VACUUM INTO still running. Not a failure — try tomorrow
        # rather than reporting a healthy backup as corrupt.
        logger.info("Restore drill: %s is still being written; deferring.", latest.name)
        return

    if latest is not None and not backup_health.enough_space_for_drill(latest):
        _record("error", "insufficient free space for two working copies", str(latest))
        logger.error(
            "Restore drill: not enough free space to verify %s (it needs room for two "
            "copies of the database).",
            latest.name,
        )
        return

    if latest is None:
        # The canary for "the backup has silently never worked", recorded so the dashboard says so.
        _record(
            "no_backup",
            "not run — no snapshot found",
            str(backup_health.auto_backup_dir() or ""),
        )
        logger.warning(
            "Restore drill: no automatic backup exists to verify. Check whether the daily "
            "backup is running (AUTO_BACKUP_ENABLED) and that its directory is writable."
        )
        return

    from scripts.restore_drill import run_restore_drill

    output = report_dir / f"restore_drill_{datetime.now(tz=UTC).strftime('%Y%m%d_%H%M%S')}.json"
    try:
        loop = asyncio.get_event_loop()
        # work_dir keeps the drill's two full database copies on the data volume. The default
        # would be the service's PrivateTmp tmpfs — RAM, at twice the database size.
        report = await loop.run_in_executor(
            None, run_restore_drill, latest, output, report_dir / "work", _get_settings().SECRET_KEY
        )
    except Exception as exc:
        # restore_drill only returns ok/failed; anything else (a missing table, a lock, a full
        # disk) surfaces here, and is recorded rather than only logged.
        _record("error", f"the drill raised {type(exc).__name__}", str(latest))
        logger.exception("Restore drill failed to run.")
        return

    if report.status == "ok":
        logger.info("Restore drill passed: %s is restorable.", latest.name)
    else:
        # Loud: a backup that does not restore is what this exists to surface.
        logger.error(
            "Restore drill FAILED for %s — integrity_check=%s. The newest backup may not be "
            "restorable; see %s.",
            latest.name,
            report.integrity_check,
            output,
        )


async def _scheduled_alert_email() -> None:
    """Send email summary of critical/warning alerts (L5). No-op if SMTP is not configured."""
    from app.core.database import AsyncSessionLocal
    from app.services.email_alerts import collect_active_alerts, send_alert_email
    from app.services.notification_channels import dispatch_daily_alert_digest
    from app.services.push_notifications import notify_daily_alert_digest

    async with AsyncSessionLocal() as db:
        alerts = await collect_active_alerts(db)
        # A failed send fails the job (#1973), once the channels and the phone have been tried too.
        try:
            await send_alert_email(db, alerts=alerts)
        finally:
            try:
                sent = await dispatch_daily_alert_digest(db, alerts)
                if sent:
                    logger.info("Daily alert digest sent via %d notification channel(s).", sent)
            finally:
                await notify_daily_alert_digest(db, alerts)


async def _scheduled_category_proposals() -> None:
    """Nightly: ask the external model about counterparties it has not seen — only when the reader
    opted in (#1310). The body checks the switch on every run, so it takes effect without a restart."""
    from app.services import model_proposals

    await model_proposals.run_if_enabled()


async def _scheduled_copilot_digest() -> None:
    """Weekly proactive copilot digest dispatch via notification channels."""
    from app.services import copilot_digest

    async with AsyncSessionLocal() as db:
        sent = await copilot_digest.dispatch_digest(db, period="week")
        if sent:
            logger.info("Copilot weekly digest sent via %d notification channel(s).", sent)


async def _scheduled_monthly_report() -> None:
    """Monthly copilot-digest content, dispatched under its own TRIGGER_MONTHLY_REPORT
    so a user can toggle it independently of the weekly TRIGGER_COPILOT_DIGEST."""
    from app.services import copilot_digest
    from app.services import notification_channels as nc

    async with AsyncSessionLocal() as db:
        sent = await copilot_digest.dispatch_digest(db, period="month", trigger=nc.TRIGGER_MONTHLY_REPORT)
        if sent:
            logger.info("Monthly report sent via %d notification channel(s).", sent)


async def _scheduled_large_debit_check() -> None:
    """Daily: each large debit of the last week once (#1973), naming the counterparty or no one,
    never the bank's description, which carries IBANs, names and addresses."""
    from app.core.money import from_minor
    from app.services import alerts, push_notifications
    from app.services import notification_channels as nc

    async with AsyncSessionLocal() as db:
        today = today_local()
        for txn in await alerts.large_debits_to_tell(db, today):
            title = "Large debit"
            debit = push_notifications.amount_text(from_minor(abs(txn.amount_minor), txn.currency))
            body = f"{debit} on {txn.booking_date}"
            if txn.counterparty_name:
                body = f"{txn.counterparty_name}: {body}"
            sent = await nc.dispatch_apprise_notification(
                db, trigger=nc.TRIGGER_LARGE_DEBIT, title=title, body=body, url="/"
            )
            if sent:
                logger.info("Large-debit notification sent via %d channel(s).", sent)
            await push_notifications.send_push(
                db, push_notifications.TRIGGER_LARGE_DEBIT, title=title, body=body, url="/"
            )
            await alerts.note_large_debit_told(db, today, txn)
        await db.commit()


async def _scheduled_upcoming_bill_check() -> None:
    """Daily check for recurring expenses due within the notice window."""
    from app.services import alerts, push_notifications
    from app.services import notification_channels as nc

    async with AsyncSessionLocal() as db:
        bills = await alerts.upcoming_bill_alerts(db, today_local())
        for bill in bills:
            title = "Upcoming bill"
            body = push_notifications.upcoming_bill_body(bill)
            sent = await nc.dispatch_apprise_notification(
                db, trigger=nc.TRIGGER_UPCOMING_BILL, title=title, body=body, url="/"
            )
            if sent:
                logger.info("Upcoming-bill notification sent via %d channel(s).", sent)
            await push_notifications.send_push(
                db, push_notifications.TRIGGER_UPCOMING_BILL, title=title, body=body, url="/"
            )


async def _scheduled_budget_check() -> None:
    """Daily check for categories at or over their monthly budget; like the bill check above, it
    repeats daily while a category stays over, with no "notified once" state."""
    from app.services import alerts, push_notifications
    from app.services import notification_channels as nc

    async with AsyncSessionLocal() as db:
        overruns = await alerts.budget_overrun_alerts(db, today_local())
        for overrun in overruns:
            title = "Budget" if overrun.severity == "warning" else "Budget exceeded"
            pct = f"{overrun.pct:.0f}%" if overrun.pct is not None else "?"
            body = f"{overrun.label}: {pct} of budget spent"
            sent = await nc.dispatch_apprise_notification(
                db, trigger=nc.TRIGGER_BUDGET, title=title, body=body, url="/"
            )
            if sent:
                logger.info("Budget notification sent via %d channel(s).", sent)
            await push_notifications.send_push(
                db, push_notifications.TRIGGER_BUDGET, title=title, body=body, url="/"
            )


async def _scheduled_report_subscriptions() -> None:
    """Daily report-subscription dispatch (monthly cadence per subscription)."""
    from app.services import report_subscriptions

    async with AsyncSessionLocal() as db:
        try:
            stats = await report_subscriptions.dispatch_due_report_subscriptions(db)
            if stats["due"] > 0 or stats["failed"] > 0:
                logger.info(
                    "Report subscriptions: due=%d sent=%d failed=%d skipped=%d",
                    stats["due"],
                    stats["sent"],
                    stats["failed"],
                    stats["skipped"],
                )
        except Exception:
            logger.exception("Scheduled report subscriptions dispatch failed.")


async def _scheduled_receipt_ocr_backfill() -> None:
    """Backfill OCR diagnostics for unmatched receipts (one-shot + daily maintenance)."""
    from app.services import sync_service
    from app.services.receipt_ocr import backfill_unmatched_receipts_without_candidates

    try:
        sync_status = sync_service.get_sync_status()
        if sync_status.is_syncing:
            logger.info("Receipt OCR backfill skipped: sync is currently running.")
            return

        result = await backfill_unmatched_receipts_without_candidates(limit=50)
        if result["queued"] == 0:
            logger.info("Receipt OCR backfill job: no receipts require diagnostics refresh.")
            return

        logger.info(
            "Receipt OCR backfill job: queued=%d processed=%d failed=%d",
            result["queued"],
            result["processed"],
            result["failed"],
        )
    except Exception:
        logger.exception("Scheduled receipt OCR backfill failed.")


async def _scheduled_prune_activity_events() -> None:
    """Nightly prune of the activity log past `ACTIVITY_LOG_RETENTION_DAYS` (thirty days: a log that
    never prunes is a second database)."""
    from app.services.activity_log import prune

    try:
        async with AsyncSessionLocal() as session:
            gone = await prune(session, retention_days=get_settings().ACTIVITY_LOG_RETENTION_DAYS)
            logger.info("Activity log pruned: %d row(s) removed.", gone)
    except Exception:  # noqa: BLE001
        logger.exception("Activity log prune failed.")


async def _scheduled_waitlist_terms() -> None:
    """The waitlist's terms; once WAITLIST_MAIL_OLD_SIGNUPS is on, the first mails of rows from before #2080."""
    from app.services import waitlist

    settings = get_settings()
    if not settings.LANDING_PAGE:
        return
    try:
        async with AsyncSessionLocal() as session:
            gone = await waitlist.apply_terms(session)
            mailed = await waitlist.mail_the_unconfirmed(session) if settings.WAITLIST_MAIL_OLD_SIGNUPS else 0
            logger.info(
                "Waitlist: %d row(s) and %d fingerprint(s) past their term removed; %d first confirmation(s) sent.",
                gone["rows"], gone["fingerprints"], mailed,
            )
    except Exception:  # noqa: BLE001 — a failed round is logged and tried again tomorrow
        logger.exception("Waitlist daily round failed.")


async def _scheduled_prune_categorization_decisions() -> None:
    """Weekly backstop prune of categorization_decisions (the primary bound is now at the source —
    `recategorize_all` dedupes after every run). Keeps the latest decision per transaction + the
    last 90 days; deletes the rest."""
    from app.api.deps import get_db as _get_db
    from app.services.categorization import prune_categorization_decisions

    try:
        async for db in _get_db():
            deleted = await prune_categorization_decisions(db)
            logger.info("Categorization decisions pruned: %d rows removed.", deleted)
            break
    except Exception:  # noqa: BLE001
        logger.exception("Categorization decisions prune failed.")


async def _scheduled_prune_net_worth_snapshots() -> None:
    """P5: Weekly pruning of old net-worth snapshots.

    Keeps all records within the last 2 years intact.
    For records older than 2 years: retains only the latest snapshot per calendar month.
    """
    from datetime import date as _date
    from datetime import timedelta as _td

    from sqlalchemy import delete as _del
    from sqlalchemy import select as _sel

    from app.core.database import AsyncSessionLocal as _ASL
    from app.models.net_worth_snapshot import NetWorthSnapshot as _NWS

    cutoff = today_local() - _td(days=SNAPSHOT_FULL_RESOLUTION_DAYS)

    async with _ASL() as db:
        try:
            rows = (await db.execute(
                _sel(_NWS).where(_NWS.snapshot_date < cutoff).order_by(_NWS.snapshot_date)
            )).scalars().all()

            # For each year-month bucket keep the row with the latest date
            latest_id_by_month: dict[tuple[int, int], int] = {}
            latest_date_by_month: dict[tuple[int, int], _date] = {}
            for row in rows:
                key = (row.snapshot_date.year, row.snapshot_date.month)
                if key not in latest_date_by_month or row.snapshot_date > latest_date_by_month[key]:
                    latest_date_by_month[key] = row.snapshot_date
                    latest_id_by_month[key] = row.id

            keep_ids = set(latest_id_by_month.values())
            delete_ids = [r.id for r in rows if r.id not in keep_ids]

            if delete_ids:
                await db.execute(_del(_NWS).where(_NWS.id.in_(delete_ids)))
                await db.commit()
                logger.info("P5 prune: %d old net-worth snapshots removed.", len(delete_ids))
        except Exception:
            await db.rollback()
            logger.exception("P5 net-worth snapshot pruning failed.")


async def _scheduled_prune_disk_retention() -> None:
    """Weekly: archived reports and orphaned attachments older than their retention leave the
    disk (#1110). Row first, file with it — see `services/retention.py`. Non-fatal per half."""
    from app.core.config import get_settings as _get_settings
    from app.core.database import AsyncSessionLocal as _ASL
    from app.services import retention

    settings_ = _get_settings()
    async with _ASL() as db:
        try:
            archives = await retention.prune_report_archives(
                db, retention_days=settings_.REPORT_ARCHIVE_RETENTION_DAYS
            )
            attachments = await retention.prune_orphan_attachments(
                db, retention_days=settings_.ATTACHMENT_ORPHAN_RETENTION_DAYS
            )
            if archives or attachments:
                logger.info(
                    "Disk retention: %d archived report(s) and %d orphaned attachment(s) pruned.",
                    archives,
                    attachments,
                )
        except Exception:
            logger.warning("Disk retention prune failed (non-fatal).", exc_info=True)


async def _scheduled_prune_assistant_history() -> None:
    """Weekly pruning of old copilot conversations.

    Deletes assistant_conversations whose last activity (updated_at) is older than
    ASSISTANT_HISTORY_RETENTION_DAYS (default 180). assistant_messages cascade via
    the conversation_id ondelete=CASCADE FK (PRAGMA foreign_keys is ON). These are
    the only truly unbounded tables. A retention of 0 disables the prune.
    """
    from datetime import timedelta

    from sqlalchemy import delete as _delete

    from app.core.config import get_settings as _get_settings
    from app.core.timezone import now_utc
    from app.models.assistant import AssistantConversation

    retention_days = _get_settings().ASSISTANT_HISTORY_RETENTION_DAYS
    if retention_days <= 0:
        return  # 0 = off (keep history forever)

    # updated_at is naive UTC (`assistant_store._now`), the clock of every stamp column.
    cutoff = now_utc() - timedelta(days=retention_days)

    async with AsyncSessionLocal() as session:
        try:
            res = await session.execute(
                _delete(AssistantConversation).where(
                    AssistantConversation.updated_at < cutoff
                )
            )
            await session.commit()
            if res.rowcount:
                logger.info(
                    "Assistant history prune: %d conversation(s) older than %d days removed.",
                    res.rowcount,
                    retention_days,
                )
        except Exception:
            await session.rollback()
            logger.exception("Assistant history pruning failed.")


async def _scheduled_prune_account_balance_snapshots() -> None:
    """Weekly down-sample pruning of old per-account balance snapshots.

    Mirrors _scheduled_prune_net_worth_snapshots, but the series is per account.
    Keeps all records within the last 2 years intact (the balance-trend read path
    caps ?days= at 730). For records older than 2 years: retains only the latest
    snapshot per (account, calendar month).
    """
    from datetime import date as _date
    from datetime import timedelta as _td

    from sqlalchemy import delete as _del
    from sqlalchemy import select as _sel

    from app.core.database import AsyncSessionLocal as _ASL
    from app.models.account_balance_snapshot import AccountBalanceSnapshot as _ABS

    cutoff = today_local() - _td(days=SNAPSHOT_FULL_RESOLUTION_DAYS)

    async with _ASL() as db:
        try:
            rows = (await db.execute(
                _sel(_ABS).where(_ABS.snapshot_date < cutoff).order_by(_ABS.snapshot_date)
            )).scalars().all()

            # For each (account, year-month) bucket keep the row with the latest date
            latest_id_by_bucket: dict[tuple[str, int, int], int] = {}
            latest_date_by_bucket: dict[tuple[str, int, int], _date] = {}
            for row in rows:
                key = (row.account_id, row.snapshot_date.year, row.snapshot_date.month)
                if (
                    key not in latest_date_by_bucket
                    or row.snapshot_date > latest_date_by_bucket[key]
                ):
                    latest_date_by_bucket[key] = row.snapshot_date
                    latest_id_by_bucket[key] = row.id

            keep_ids = set(latest_id_by_bucket.values())
            delete_ids = [r.id for r in rows if r.id not in keep_ids]

            if delete_ids:
                await db.execute(_del(_ABS).where(_ABS.id.in_(delete_ids)))
                await db.commit()
                logger.info(
                    "Account balance snapshot prune: %d old snapshots removed.",
                    len(delete_ids),
                )
        except Exception:
            await db.rollback()
            logger.exception("Account balance snapshot pruning failed.")


# THE PLANNER'S STATISTICS ARE READ WHOLE (#1524). Every connection sets `analysis_limit = 400`
# (core/database.py); a sampled ANALYZE misreads the nearly-all-NULL `duplicate_of_id` index, and
# since almost every query filters `duplicate_of_id IS NULL`, the planner then walks the whole table.
_DUPLICATE_INDEX = "ix_transactions_duplicate_of_id"


def _duplicate_index_stat_is_sampled(con: sqlite3.Connection) -> bool:
    """Whether the planner's figure for the duplicate index is missing, or far below what a full
    ANALYZE writes. No marker says a stat was sampled, so it is measured: a full ANALYZE records
    the table's rows divided by the index's distinct values (NULL counting as one), and a sample
    that met few NULLs records a fraction of that."""
    try:
        row = con.execute(
            "SELECT stat FROM sqlite_stat1 WHERE tbl = 'transactions' AND idx = ?", (_DUPLICATE_INDEX,)
        ).fetchone()
    except sqlite3.OperationalError:
        return True  # no sqlite_stat1 at all: never analysed
    if row is None:
        return True
    total, distinct, has_null = con.execute(
        "SELECT count(*), count(DISTINCT duplicate_of_id), max(duplicate_of_id IS NULL) FROM transactions"
    ).fetchone()
    if not total:
        return False
    groups = distinct + (1 if has_null else 0)
    recorded = int(str(row[0]).split()[1])
    return recorded < (total / groups) / 2


# THE MERCHANT LIST GROWS AFTER THE FIRST ANALYZE: a stat taken on a handful of aliases made every
# name lookup walk the whole table once the places fixture loaded (docs/rules/backend-architecture.md).
_GROWN_FLOOR = 1_000


def _alias_stat_lags_the_rows(con: sqlite3.Connection) -> bool:
    """Whether the alias table holds more than twice the rows its planner stat was taken on (and at
    least `_GROWN_FLOOR` more): the stat's first figure is the table's row count when it was taken."""
    try:
        total = con.execute("SELECT count(*) FROM merchant_aliases").fetchone()[0]
    except sqlite3.OperationalError:
        return False  # no such table: nothing to plan
    try:
        row = con.execute(
            "SELECT stat FROM sqlite_stat1 WHERE tbl = 'merchant_aliases' AND idx IS NOT NULL LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError:
        row = None  # no sqlite_stat1 at all: never analysed
    recorded = int(str(row[0]).split()[0]) if row else 0
    return total > 2 * recorded and total - recorded >= _GROWN_FLOOR


def _full_analyze(con: sqlite3.Connection) -> None:
    con.execute("PRAGMA analysis_limit = 0")
    con.execute("ANALYZE")
    con.commit()


async def _full_planner_stats_at_start() -> None:
    """One full ANALYZE at start when the stats a sampled run left behind are still there (#1524):
    the weekly job wrote them until it read whole, and an install keeps them until its next Sunday.
    Also when the merchant list has grown past its stat, and so again after the places fixture's
    load. Non-fatal, off the event loop."""
    import asyncio
    from pathlib import Path as _Path

    from app.core.config import get_settings as _get_settings

    db_url = _get_settings().DATABASE_URL
    if ":memory:" in db_url or not db_url.startswith("sqlite"):
        return
    db_path = _Path(db_url.replace("sqlite+aiosqlite:///", ""))
    if not db_path.exists():
        return

    def _check_and_analyze() -> bool:
        con = sqlite3.connect(str(db_path))
        try:
            if not (_duplicate_index_stat_is_sampled(con) or _alias_stat_lags_the_rows(con)):
                return False
            _full_analyze(con)
            return True
        finally:
            con.close()

    try:
        if await asyncio.get_event_loop().run_in_executor(None, _check_and_analyze):
            logger.info("Planner statistics were sampled or behind the rows; a full ANALYZE replaced them.")
    except Exception:
        logger.exception("Full ANALYZE at start failed (non-fatal).")


async def _scheduled_db_vacuum() -> None:
    """Weekly VACUUM (reclaim freelist after bulk-deletes) + ANALYZE (refresh query-planner stats
    in sqlite_stat1 so the planner keeps choosing the right index as the data grows). The ANALYZE
    reads every row (#1524): a sampled one misled the planner about `duplicate_of_id`."""
    import asyncio
    from pathlib import Path as _Path

    from app.core.config import get_settings as _get_settings

    db_url = _get_settings().DATABASE_URL
    if ":memory:" in db_url:
        return  # skip in tests
    db_path = _Path(db_url.replace("sqlite+aiosqlite:///", ""))
    size_before = db_path.stat().st_size if db_path.exists() else 0

    def _vacuum_analyze() -> None:
        con = sqlite3.connect(str(db_path))
        try:
            con.execute("VACUUM")
            _full_analyze(con)  # every row, never a sample (#1524); 0.35-0.65 s on 140 MB
            con.execute("PRAGMA optimize")  # incremental, idempotent planner-stats refresh
            con.commit()
        finally:
            con.close()

    loop = asyncio.get_event_loop()
    try:
        await loop.run_in_executor(None, _vacuum_analyze)
        size_after = db_path.stat().st_size if db_path.exists() else 0
        saved_mb = (size_before - size_after) / 1_048_576
        logger.info(
            "Weekly VACUUM + ANALYZE complete — DB %.1f MB → %.1f MB (Δ %.2f MB).",
            size_before / 1_048_576,
            size_after / 1_048_576,
            saved_mb,
        )
    except Exception:
        logger.exception("Weekly VACUUM/ANALYZE failed.")


async def _scheduled_job_arming() -> None:
    """Hourly: re-read the prerequisites and arm or park the jobs that depend on them.

    THIS IS WHAT MAKES THE PARKING SAFE: a prerequisite is a bank linked or a wallet added, not a
    setting one restarts for. Logs only when the set changes. One read of seven cheap queries.
    """
    if _active_scheduler is None or not _active_scheduler.running:
        return
    before = {
        job_id
        for job_id in _JOB_PREREQUISITE
        if (job := _active_scheduler.get_job(job_id)) is not None and job.next_run_time is not None
    }
    armed, parked = await arm_conditional_jobs(_active_scheduler)
    arrived = sorted(set(armed) - before)
    left = sorted(set(parked) & before)
    if arrived:
        logger.info("Armed %d job(s) whose prerequisite is now configured: %s.", len(arrived), ", ".join(arrived))
    if left:
        logger.info("Parked %d job(s) whose prerequisite is gone: %s.", len(left), ", ".join(left))


async def _scheduled_ml_retrain() -> None:
    """APScheduler job: weekly ML model retrain when enough new feedback rows are available.

    The gate lives in `categorization_ml.retrain_if_new_feedback`, shared with the sync's
    post-phase (#1188).
    """
    from app.services.categorization_ml import retrain_if_new_feedback

    async with AsyncSessionLocal() as session:
        try:
            await retrain_if_new_feedback(session)
        except Exception:
            logger.exception("Weekly ML retrain failed.")


# A public sandbox must not hold the operator's SECRET_KEY or any other key. Of the operator's
# environment it keeps what a process needs to start and to find git, tesseract and `ss`;
# everything that configures Balance is set in `demo_subprocess_env`.
_DEMO_INHERITED_ENV = (
    "PATH",
    "HOME",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
    "PYTHONUNBUFFERED",
    "OPENBLAS_NUM_THREADS",
    "MALLOC_ARENA_MAX",
)

# The jobs that send or fetch something, taken off the demo's scheduler before it starts. The bank
# jobs are never registered there at all (#1117).
_DEMO_SILENT_JOBS = (
    "daily_large_debit_check",
    "daily_upcoming_bill_check",
    "daily_budget_check",
    "weekly_copilot_digest",
    "monthly_report",
    "daily_alert_email",
    "daily_report_subscriptions",
    "crypto_fx_refresh",
    "crypto_wallet_sync",
    "daily_fx_refresh",
    "nightly_category_proposals",
)


def demo_api_token(operator_token: str) -> str:
    """The demo's machine token: an HMAC of the operator's, never the operator's itself (#1636).

    The demo's report export posts to its own frontend with API_TOKEN, and the render page there
    reads its payload back with it, so both ends need one value. The demo frontend is started by
    `frontend/server.mjs` from the operator's environment and derives the same HMAC-SHA256 over the
    same label. It opens nothing on the real instance, and the operator's token cannot be recovered
    from it. No token (a development box) stays no token.
    """
    token = operator_token.strip()
    if not token:
        return ""
    return hmac.new(token.encode("utf-8"), b"balance-demo-api-token", hashlib.sha256).hexdigest()


#: THE DEMO'S TWO BACKENDS (#1822), one per household (`demo_data.DEMO_HOUSEHOLDS`): `(household,
#: port, data directory)`. Each is seeded into a database of its own (`demo_data._demo_db_url`) and
#: started the same way, from `demo_subprocess_env`; the demo frontend (:3001) sends a visitor's
#: `/api/*` to one of them by the household cookie (`frontend/lib/demo-household.mjs`).
DEMO_BACKENDS: tuple[tuple[str, int, str], ...] = (
    ("nl", 8100, "demo"),
    ("us", 8101, "demo-us"),
)


def demo_subprocess_env(
    cfg: Settings,
    *,
    demo_db_url: str,
    demo_dir: Path,
    environ: Mapping[str, str],
    household: str = "nl",
) -> dict[str, str]:
    """The whole environment the demo subprocess starts with, and the directory it gets (#1636).

    Creates `demo_dir` (0700) and an EMPTY env file in it (0600), emptied again at every start, for
    `BALANCE_ENV_FILE` to name: an environment without the keys is not enough on its own, because
    `Settings` would still read `backend/.env`. `BALANCE_DATA_DIR` gives the demo its own logs,
    report archives, mail outbox, attachments and certificate root. Its SECRET_KEY is new at every
    start of this backend, so nothing the demo signs (a login challenge, a pending authenticator, an
    unsubscribe link) verifies here, and nothing it encrypts opens here.

    From `cfg`, the operator's settings, it takes what a production start requires (ENVIRONMENT and
    the CORS origins) and the proxies it trusts about a visitor's address. The Enable Banking app-id
    is a placeholder the validator accepts and `eb_app_id_configured` reads as not set. Push is off,
    which also keeps the VAPID generator from writing keys into the empty file.

    `household` (#1822) is the one setting the two demo backends differ in beyond their database,
    directory and key: the American backend's renders name it (`?household=us`), so the one demo
    frontend fetches the render payload from the backend that parked it.
    """
    demo_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    env_file = demo_dir / "demo.env"
    os.close(os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    return {
        **{name: environ[name] for name in _DEMO_INHERITED_ENV if name in environ},
        "BALANCE_DEMO_SUBPROCESS": "true",
        # Every demo gate reads this flag beside the marker (`deps._is_demo_subprocess`); without
        # it each of those gates would fall open.
        "DEMO_INSTANCE": "true",
        "BALANCE_ENV_FILE": str(env_file),
        "BALANCE_DATA_DIR": str(demo_dir),
        "DATABASE_URL": demo_db_url,
        "SECRET_KEY": secrets.token_hex(32),
        "API_TOKEN": demo_api_token(cfg.API_TOKEN),
        "ENABLE_BANKING_APP_ID": "demo-placeholder",
        "ENVIRONMENT": cfg.ENVIRONMENT,
        "CORS_ORIGINS": json.dumps(cfg.CORS_ORIGINS),
        # WHO THE VISITOR IS. The demo frontend believes the reverse proxy about a visitor's
        # address (it reads this list from the operator's file); without the same list here every
        # visitor behind that proxy is one address to the demo, and one bucket for the copilot's
        # per-address rate limit and the login limiter.
        "TRUSTED_PROXY_IPS": cfg.TRUSTED_PROXY_IPS,
        "PUSH_NOTIFICATIONS_ENABLED": "false",
        "SESSION_COOKIE_SECURE": "false",
        # ITS OWN RENDERER (#1360): a template export parks its payload in THIS process, so the
        # render page must ask the demo frontend (:3001), not the operator's. It serves both
        # households (#1822), so the American backend's renders say which one holds the session.
        "REPORT_PDF_RENDER_URL": "http://127.0.0.1:3001/render/report-pdf"
        + ("" if household == "nl" else f"?household={household}"),
    }


def start_landing(cfg: Settings, *, pid_file: Path) -> subprocess.Popen[bytes]:
    """Start this instance's landing server, after stopping only its own leftover (#1596).

    Address and port are this instance's settings (`LANDING_HOST`, `LANDING_PORT`), so a second
    instance on the same host leaves the first one's landing alone. The one process a start stops
    is the pid it wrote to `pid_file` last time, and only while that pid is still a landing server
    on this port: a recorded pid may belong to any process by now.

    It writes no access log (#487, the owner's answer of 2 October 2026): uvicorn's default puts
    each request's address and page into the backend's journal, past the redaction filter.
    """
    port = str(cfg.LANDING_PORT)
    with suppress(OSError, ValueError):
        leftover = int(pid_file.read_text(encoding="utf-8"))
        cmdline = Path(f"/proc/{leftover}/cmdline").read_bytes()
        if b"app.landing_static:app\0" in cmdline and f"--port\0{port}\0".encode() in cmdline:
            # Left by an unclean stop and still holding the port, where the new server would die
            # on "address in use".
            os.kill(leftover, signal.SIGKILL)
    proc = subprocess.Popen(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
        [sys.executable, "-m", "uvicorn", "app.landing_static:app",
         "--host", cfg.LANDING_HOST, "--port", port, "--workers", "1", "--no-access-log"],
        cwd=str(Path(__file__).parent.parent),
        start_new_session=True,
    )
    with suppress(OSError):
        pid_file.write_text(str(proc.pid), encoding="utf-8")
    return proc


async def _migrate_at_start() -> None:
    """Pending migrations apply at start, so a pull and a restart land on the latest schema.

    A database already at the head, as every start through `scripts.init_db` finds it, is told so
    without loading Alembic, which a run that changes nothing left behind for the life of the
    process (#2291); any other database, or one that could not be read for certain, is migrated.
    """
    try:
        import asyncio as _asyncio
        from pathlib import Path as _MigPath

        from app.core.migration_head import at_head

        _backend_dir = _MigPath(__file__).resolve().parents[1]
        _at_head = await at_head(engine, _backend_dir)
        if _at_head is not None:
            logger.info("Database schema at the head, no migration to apply: revision=%s", _at_head)
            return

        from alembic.config import Config as _AlembicConfig

        from alembic import command as _alembic_command

        _alembic_cfg = _AlembicConfig(str(_backend_dir / "alembic.ini"))
        _alembic_cfg.set_main_option(
            "script_location", str(_backend_dir / "alembic")
        )
        from alembic.runtime.migration import MigrationContext as _MigCtx
        from alembic.script import ScriptDirectory as _ScriptDir

        await _asyncio.to_thread(_alembic_command.upgrade, _alembic_cfg, "head")
        _head_rev = _ScriptDir.from_config(_alembic_cfg).get_current_head()

        def _read_db_rev() -> str | None:
            from sqlalchemy import create_engine as _ce

            sync_url = settings.DATABASE_URL.replace("+aiosqlite", "")
            with _ce(sync_url).connect() as _c:
                return _MigCtx.configure(_c).get_current_revision()

        _db_rev = await _asyncio.to_thread(_read_db_rev)
        logger.info(
            "Database schema up to date (migrations applied): db_revision=%s head=%s",
            _db_rev, _head_rev,
        )
    except Exception:
        logger.exception("Automatic database migration on startup failed.")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """
    Application lifespan handler.

    Startup:
      - Verify database connectivity
      - Assert WAL mode is active (catches misconfiguration immediately)
      - Start APScheduler (sync every SYNC_INTERVAL_HOURS hours)

    Shutdown:
      - Stop scheduler
      - Dispose the connection pool cleanly
    """
    scheduler: AsyncIOScheduler | None = None
    _landing_proc = None
    _demo_procs: list[subprocess.Popen[bytes]] = []
    try:
        # One line with the instance's identity and configuration in every logpack. No secrets.
        logger.info(
            "Balance starting: version=%s environment=%s db=%s eb_configured=%s "
            "assistant_provider=%s log_format=%s debug=%s slow_request_ms=%s",
            app.version,
            settings.ENVIRONMENT,
            settings.DATABASE_URL,
            eb_app_id_configured(settings.ENABLE_BANKING_APP_ID),
            settings.ASSISTANT_PROVIDER or "(none)",
            _effective_log_format,
            settings.DEBUG,
            settings.SLOW_REQUEST_MS,
        )
        await _migrate_at_start()

        async with engine.begin() as conn:
            # Verify WAL mode is active — fail fast if PRAGMA listener did not fire
            result = await conn.execute(text("PRAGMA journal_mode"))
            journal_mode: str = result.scalar()
            logger.info("SQLite journal_mode=%s.", journal_mode)
            if journal_mode != "wal":
                raise RuntimeError(
                    f"SQLite WAL mode not active — got '{journal_mode}'. "
                    "Check the PRAGMA event listener in app/core/database.py."
                )

            # Idempotent planner-stats optimize, bounded by analysis_limit. Non-fatal.
            try:
                await conn.execute(text("PRAGMA optimize"))
            except Exception:
                logger.exception("Startup PRAGMA optimize failed (non-fatal).")

        # THE KEY-CHECK FILE beside the database (MA-015): what a restore drill proves the key by,
        # without reading a row. Written when missing or of an older format, and only when the key
        # opens the Fernet values the database holds (#2708); never over a mismatch. A demo backend
        # runs under a fresh random key each start, so it writes none. Non-fatal.
        key_check_file = key_check.path_for(settings.DATABASE_URL)
        if key_check_file is not None and not os.environ.get("BALANCE_DEMO_SUBPROCESS"):

            async def _key_opens_data() -> bool | None:
                async with AsyncSessionLocal() as probe:
                    return await key_check.stored_values_open(probe, settings.SECRET_KEY)

            try:
                await key_check.ensure_at_start(key_check_file, settings.SECRET_KEY, _key_opens_data)
            except Exception as exc:  # no traceback: it could carry the path
                logger.warning("Key-check at start failed (non-fatal): %s", type(exc).__name__)

        await _full_planner_stats_at_start()

        # THE INCOME TREE, before anything below reads `Category.kind` (the month close is the
        # first, #1380): older code may have written categories past the listener that keeps it.
        await _category_kinds_follow_the_tree()

        # DB-backed settings overlay; non-fatal (falls back to `.env`). The module's `settings` was
        # built before this layer, so below here a DB-managed key is read from `get_settings()`.
        try:
            from app.services.settings_store import load_settings_overrides

            async with AsyncSessionLocal() as _settings_session:
                await load_settings_overrides(_settings_session)
        except Exception:
            logger.exception("Loading DB settings overrides on startup failed.")

        # Once at start, so GET routes (/sync/list-sessions) stay read-only.
        from app.services.session_store import bootstrap_sessions_from_file

        async with AsyncSessionLocal() as session:
            try:
                imported = await bootstrap_sessions_from_file(
                    session, settings.ENABLE_BANKING_SESSION_FILE
                )
                if imported:
                    await session.commit()
            except Exception:
                await session.rollback()
                logger.exception("Legacy session bootstrap at startup failed.")

        # A MISSING NET-WORTH DAY IS LEFT MISSING: `record_net_worth_snapshot` can only write TODAY
        # at today's rates, and `NetWorthSnapshot` has no provenance column, so a backfilled day
        # would pass for an observation forever. READING a past day is ADR-0038's (#1559).

        # Per-account balance history for the sparklines. Idempotent and non-fatal.
        try:
            from sqlalchemy import func as _bf_func
            from sqlalchemy import select as _bf_select

            from app.models.account import Account as _BFAccount
            from app.models.account_balance_snapshot import (
                AccountBalanceSnapshot as _BFSnapshot,
            )
            from app.services.sync_service import backfill_account_balance_snapshots

            async with AsyncSessionLocal() as session:
                counts: dict[str, int] = dict(
                    (
                        await session.execute(
                            _bf_select(_BFSnapshot.account_id, _bf_func.count()).group_by(
                                _BFSnapshot.account_id
                            )
                        )
                    ).all()
                )
                active_ids = [
                    row[0]
                    for row in (
                        await session.execute(
                            _bf_select(_BFAccount.id).where(_BFAccount.is_active.is_(True))
                        )
                    ).all()
                ]
                need = [aid for aid in active_ids if counts.get(aid, 0) < 2]
                if need:
                    created = await backfill_account_balance_snapshots(
                        session, account_ids=need
                    )
                    await session.commit()
                    logger.info(
                        "Startup backfill: %d per-account balance snapshot(s) created.",
                        created,
                    )
        except Exception:
            logger.warning(
                "Startup account-snapshot backfill failed (non-fatal).", exc_info=True
            )

        # THE MONTH THAT JUST ENDED, in case the box was off across the 1st: the scheduler keeps no
        # jobstore, so a missed cron is not remembered. Idempotent, so safe on every boot.
        await _scheduled_envelope_close()

        # So the scheduled auto-backup never fails with FileNotFoundError on a fresh install.
        try:
            from pathlib import Path as _bp
            _db_path = _bp(settings.DATABASE_URL.replace("sqlite+aiosqlite:///", ""))
            if settings.AUTO_BACKUP_ENABLED:  # off in a cloud tenant, which keeps no daily copies
                (_db_path.parent / "backups" / "auto").mkdir(parents=True, exist_ok=True)
        except Exception:  # noqa: S110 — intentional best-effort; failure must not break the flow
            pass  # non-fatal; the scheduled backup also calls mkdir
        # Before anything can start a new copy (#2081); the plain copies are the job's, below.
        if not _is_demo_subprocess():
            _wipe_unfinished_backups()

        # Before the seed and the places loader below read what is missing (#1889).
        await _restore_shipped_categorisation()


        # Push enabled without VAPID keys: generate them and persist to .env.
        try:
            _s = get_settings()
            if _s.PUSH_NOTIFICATIONS_ENABLED and not _s.VAPID_PRIVATE_PEM_B64:
                from app.services.push_notifications import auto_generate_vapid_keys
                auto_generate_vapid_keys()
                get_settings.cache_clear()
                logger.info("VAPID keys auto-generated and written to .env.")
            if _s.PUSH_NOTIFICATIONS_ENABLED and _s.VAPID_SUBJECT == "mailto:admin@balance.local":
                logger.warning(
                    "VAPID_SUBJECT is still the default placeholder 'mailto:admin@balance.local'. "
                    "Set VAPID_SUBJECT in .env to a real email address for production push notifications."
                )
        except Exception:
            logger.warning("VAPID auto-generation failed (non-fatal); push notifications may be unavailable.")

        # APScheduler — asyncio variant, runs in the same event loop as FastAPI
        scheduler = AsyncIOScheduler()
        # ONE OFFSET PER INSTANCE (#1123), so N containers on one clock do not start N Chromiums at
        # 08:10. Zero on a self-hosted box (app/core/schedule_offset.py).
        offset = instance_offset_minutes(settings.INSTANCE_ID, settings.SCHEDULE_OFFSET_MINUTES)

        def _cron(hour: int, minute: int, **fields: object) -> CronTrigger:
            return cron_at(hour, minute, offset=offset, **fields)

        if offset:
            logger.info("Scheduler clock offset for this instance: +%d min (INSTANCE_ID set).", offset)
        # The two bank jobs stay out of the demo subprocess (#1117): it has no sessions, and a sync
        # there could only spend the operator's key on a sandbox (`_block_in_demo` in sync.py).
        _bank_jobs = not _is_demo_subprocess()
        # `next_run_time=None` would PAUSE the job, so the key is only passed when there is a time.
        _sync_first: dict[str, datetime] = {}
        # THE INTERVAL CHOSEN IN SETTINGS (#1630): DB-managed, so not the module's `settings`.
        _sync_hours = get_settings().SYNC_INTERVAL_HOURS
        # Spread over its OWN interval: the one job a fleet restart puts on the same second.
        _sync_phase = interval_phase_seconds(settings.INSTANCE_ID, _sync_hours)
        # Before the first request can ask, in every instance (#765 §6).
        await restore_last_sync_at_from_ledger()
        await restore_listing_gap_notes()
        _first_run = (
            await _sync_first_run_from_ledger(_sync_hours, _sync_phase) if _bank_jobs else None
        )
        if _first_run is not None:
            _sync_first["next_run_time"] = _first_run
            logger.info("First Enable Banking sync from the ledger: %s.", _first_run.isoformat(timespec="seconds"))
        if _bank_jobs:
            scheduler.add_job(
                _scheduled_sync,
                trigger=IntervalTrigger(hours=_sync_hours, jitter=jitter_seconds(offset)),
                id="sync_all_accounts",
                name="Enable Banking sync",
                replace_existing=True,
                max_instances=1,  # prevent overlapping runs if sync takes longer than the interval
                coalesce=True,
                misfire_grace_time=300,  # 5-minute grace on overload
                **_sync_first,
            )
        if _bank_jobs:
            # SIMPLEFIN BRIDGE (#1795), on the slot chosen when it was connected; parked until then
            # by its prerequisite, like the Enable Banking sync. Never in the demo (#1117).
            scheduler.add_job(
                _scheduled_simplefin_sync,
                trigger=_simplefin_trigger(*await _simplefin_slot_from_state()),
                id="simplefin_sync",
                name="SimpleFIN Bridge sync",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=300,
            )
        scheduler.add_job(
            _scheduled_net_worth_snapshot,
            # BACKWARD: the snapshot carries the day as its key and may not stamp tomorrow. Like
            # every `cron_at` trigger it runs on the clock whose day `today_local()` stamps (#1631).
            trigger=cron_at(23, 55, offset=offset, backward=True),
            id="daily_net_worth_snapshot",
            name="Daily net-worth snapshot",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,  # 1-hour grace during midnight downtime
        )
        if _bank_jobs:
            scheduler.add_job(
                _scheduled_token_expiry_check,
                trigger=_cron(8, 0),
                id="daily_token_expiry_check",
                name="Daily Enable Banking token expiry check",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=3600,
            )
        scheduler.add_job(
            _scheduled_category_proposals,
            trigger=_cron(3, 40),
            id="nightly_category_proposals",
            name="Nightly category proposals (opt-in)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_copilot_digest,
            trigger=_cron(8, 30, day_of_week="mon"),
            id="weekly_copilot_digest",
            name="Weekly proactive copilot digest",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_monthly_report,
            trigger=_cron(8, 30, day=1),
            id="monthly_report",
            name="Monthly report digest (TRIGGER_MONTHLY_REPORT)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_large_debit_check,
            trigger=_cron(8, 15),
            id="daily_large_debit_check",
            name="Daily large-debit notification check",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_upcoming_bill_check,
            trigger=_cron(8, 20),
            id="daily_upcoming_bill_check",
            name="Daily upcoming-bill notification check",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_budget_check,
            trigger=_cron(8, 25),
            id="daily_budget_check",
            name="Daily budget-overrun notification check",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_fx_refresh,
            trigger=_cron(6, 0),
            id="daily_fx_refresh",
            name="Daily exchange-rate refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_crypto_fx_refresh,
            trigger=IntervalTrigger(hours=4, jitter=jitter_seconds(offset)),
            id="crypto_fx_refresh",
            name="4-hourly crypto exchange-rate refresh (BTC/ETH)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=900,
        )
        # No Wikidata merchant job: its dump false-matches NL merchants to obscure look-alikes.
        # Every start, 30 s in: the curated seed when the list has names this database lacks.
        scheduler.add_job(
            _scheduled_curated_seed_if_needed,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=30)),
            id="first_run_merchant_seed",
            name="First-run curated merchant seeding (offline)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        # Every start, 45 s in: after the curated seed (+30 s), which it waits for (#1801), and clear
        # of the install script's window.
        scheduler.add_job(
            _scheduled_places_seed_adoption,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=45)),
            id="places_seed_adoption",
            name="Places fixture: retire OSM rows, load the install's countries",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_crypto_sync,
            trigger=IntervalTrigger(hours=settings.CRYPTO_SYNC_INTERVAL_HOURS, jitter=jitter_seconds(offset)),
            id="crypto_wallet_sync",
            name="Crypto-wallet sync",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=600,
        )
        scheduler.add_job(
            _scheduled_envelope_close,
            # ON THE INSTALLATION'S 1ST (#1648): the close takes the month before `today_local()`'s.
            trigger=_cron(0, 30, day=1),
            id="monthly_envelope_close",
            name="Monthly budget envelope auto-close (carry-over)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=43200,  # 12h grace if the host was down at midnight
        )
        scheduler.add_job(
            _scheduled_session_cleanup,
            trigger=_cron(2, 0),
            id="daily_session_cleanup",
            name="Daily cleanup of expired sessions + audit log",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_prune_activity_events,
            trigger=_cron(3, 20),
            id="daily_activity_prune",
            name="Daily activity-log pruning (ACTIVITY_LOG_RETENTION_DAYS)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_waitlist_terms,
            trigger=_cron(9, 10),
            id="daily_waitlist_terms",
            name="Daily waitlist terms and first confirmations (#2080)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_prune_categorization_decisions,
            trigger=_cron(3, 0, day_of_week="sun"),
            id="weekly_catdecision_prune",
            name="Weekly categorization_decisions pruning (keep latest per txn + 90d)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_prune_net_worth_snapshots,
            trigger=_cron(3, 45, day_of_week="sun"),
            id="weekly_nw_snapshot_prune",
            name="Weekly net-worth snapshot pruning (>2 years → one per month)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_prune_account_balance_snapshots,
            trigger=_cron(3, 50, day_of_week="sun"),
            id="weekly_acct_balance_snapshot_prune",
            name="Weekly account balance snapshot pruning (>2 years → one per month)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_prune_disk_retention,
            trigger=_cron(4, 5, day_of_week="sun"),
            id="weekly_disk_retention_prune",
            name="Weekly disk retention (report archives, orphaned attachments)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_prune_assistant_history,
            trigger=_cron(3, 55, day_of_week="sun"),
            id="weekly_assistant_history_prune",
            name="Weekly assistant conversation history pruning (retention days)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_db_vacuum,
            trigger=_cron(3, 30, day_of_week="sun"),
            id="monthly_db_vacuum",
            name="Weekly DB VACUUM (freelist reclaim)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_auto_backup,
            trigger=_cron(2, 30),
            id="daily_auto_backup",
            name="Daily automatic DB backup (keep 7)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_seal_plain_backups,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=60)),
            id="seal_plain_backups",
            name="Encrypt the database copies still in plain SQLite (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_curated_categorisation_refresh,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=90)),
            id="curated_categorisation_refresh",
            name="Convert a pre-curated install to the curated merchant engine (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_prune_derived_memory,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=120)),
            id="prune_derived_memory",
            name="Drop counterparty memories the engine taught itself (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_resort_filings_outside_the_cut,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=180)),
            id="resort_filings_outside_the_cut",
            name="Send filings from before the 98 % cut back as questions (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_file_what_the_new_cut_files,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=210)),
            id="file_what_the_new_cut_files",
            name="File what waited only for the old cut's bank codes (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_relocate_local_files,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=150)),
            id="relocate_local_files",
            name="Move the certificate and receipts inside the writable directory (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_double_import_count,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=45)),
            id="double_import_count",
            name="Count the rows a re-imported statement left behind (one-shot)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_restore_drill,
            trigger=_cron(4, 30),
            id="restore_drill",
            name="Restore-drill the newest backup (gated on BACKUP_DRILL_INTERVAL_DAYS)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_alert_email,
            trigger=_cron(8, 0),
            id="daily_alert_email",
            name="Daily alert email (L5, no-op when SMTP not configured)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_report_subscriptions,
            trigger=_cron(8, 10),
            id="daily_report_subscriptions",
            name="Daily due report subscriptions",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_receipt_ocr_backfill,
            trigger=_cron(1, 15),
            id="daily_receipt_ocr_backfill",
            name="Daily receipt OCR diagnostics backfill",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        scheduler.add_job(
            _scheduled_receipt_ocr_backfill,
            trigger=DateTrigger(run_date=datetime.now() + timedelta(seconds=45)),
            id="startup_receipt_ocr_backfill_once",
            name="Startup receipt OCR diagnostics backfill",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,  # 1-hour grace; DateTrigger fires once so a long grace is harmless
        )
        scheduler.add_job(
            _scheduled_ml_retrain,
            trigger=_cron(5, 0, day_of_week="sun"),
            id="weekly_ml_retrain",
            name="Weekly ML categorization retrain (if >50 new feedback rows)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=7200,
        )
        scheduler.add_job(
            _scheduled_job_arming,
            trigger=IntervalTrigger(hours=1, jitter=jitter_seconds(offset)),
            id="hourly_job_arming",
            name="Re-check which jobs have what they need (arms and parks them)",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
        # THE DEMO SENDS AND FETCHES NOTHING (#1636): registered above, so each trigger keeps one
        # definition, and taken off here.
        if _is_demo_subprocess():
            for _job_id in _DEMO_SILENT_JOBS:
                scheduler.remove_job(_job_id)
        # The calendar jobs whose time passed while not running: recorded before the start.
        await job_catch_up.prepare(scheduler, datetime.now(tz=UTC))
        # What runs, counted from its submission, for the waker's background status (#2208).
        background_work.track(scheduler)
        scheduler.start()
        global _active_scheduler
        _active_scheduler = scheduler
        _schedule_close_past_months(datetime.now() + timedelta(seconds=120))
        # AFTER start(): before it there is nothing to pause. Non-fatal by construction, since
        # `job_prerequisites` answers True for everything it cannot read.
        _armed, _parked = await arm_conditional_jobs(scheduler)
        _caught_up = await job_catch_up.plan(scheduler, datetime.now(tz=UTC))
        if _caught_up:
            logger.info(
                "Catching up %d job(s) whose time passed while not running: %s",
                len(_caught_up),
                ", ".join(_caught_up),
            )
        logger.info(
            "APScheduler started — sync every %d hours, NW snapshot daily 23:55 %s, bank-session expiry check 08:00.",
            _sync_hours,
            local_tz().key,
        )
        # SPOKEN EVERY TIME, including when nothing is parked: silence looks like a configured install.
        logger.info(
            "Scheduled jobs: %d armed, %d parked until what they need is configured%s",
            len(_armed),
            len(_parked),
            (
                ": " + ", ".join(f"{j} ({_JOB_PREREQUISITE[j]})" for j in _parked)
                + ". Re-checked hourly, so configuring one arms it without a restart."
                if _parked
                else ". Nothing is waiting on configuration here."
            ),
        )

        if settings.LANDING_PAGE:
            _landing_dist = settings.LANDING_DIST_PATH
            if Path(_landing_dist).is_dir():
                _landing_proc = start_landing(settings, pid_file=data_dir() / "landing.pid")
                logger.info(
                    "Landing page started on %s:%d (pid %d).",
                    settings.LANDING_HOST,
                    settings.LANDING_PORT,
                    _landing_proc.pid,
                )
            else:
                logger.warning(
                    "LANDING_PAGE=true but %s is missing — run install.sh to build the landing.",
                    _landing_dist,
                )

        if settings.DEMO_INSTANCE and not __import__("os").environ.get("BALANCE_DEMO_SUBPROCESS"):
            import asyncio as _asyncio_demo
            import os as _os
            import subprocess as _sp_demo
            import sys as _sys_demo

            from app.services.demo_data import _demo_db_url

            # ONE BACKEND PER HOUSEHOLD (#1822): `DEMO_BACKENDS`, each on its own port, database,
            # directory and key, and each seeded and started the same way.
            _demo_seeds = []
            for _household, _port, _dir_name in DEMO_BACKENDS:
                # Kill any stale process on the household's port
                _sp_demo.run(  # noqa: S603 — the port is DEMO_BACKENDS', a constant of this module
                    ["bash", "-c",  # noqa: S607 — subprocess: list-form, no shell, controlled PATH
                     "pid=$(ss -tlnp 'sport = :" + str(_port) + "' 2>/dev/null"
                     " | awk -F'pid=' '/pid=/{split($2,a,\",\"); print a[1]}'); "
                     "[ -n \"$pid\" ] && kill -9 \"$pid\" 2>/dev/null || true"],
                    capture_output=True,
                )

                _demo_db_url_str = _demo_db_url(settings.DATABASE_URL, _household)
                _demo_env = demo_subprocess_env(
                    settings,
                    demo_db_url=_demo_db_url_str,
                    demo_dir=data_dir() / _dir_name,
                    environ=_os.environ,
                    household=_household,
                )

                # SEEDED IN THE DEMO'S OWN ENVIRONMENT (#1636), as a process of its own. The seed
                # encrypts the demo's two notification channels under the key that reads them back,
                # and writes the archive's PDFs where the demo serves them from, never this backend's.
                def _seed_demo(env: dict[str, str] = _demo_env, household: str = _household) -> None:
                    _sp_demo.run(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
                        [_sys_demo.executable, "-m", "scripts.seed_demo_db", "--household", household],
                        cwd=str(Path(__file__).parent.parent),
                        env=env,
                        check=True,
                    )

                logger.info(
                    "DEMO_INSTANCE=true — seeding the %s demo database (%s) \u2026",
                    _household,
                    _demo_db_url_str,
                )
                await _asyncio_demo.to_thread(_seed_demo)
                _demo_seeds.append(_seed_demo)

                # Loopback like the real backend: the reachable surface is the demo frontend (:3001),
                # which proxies /api/* to :8100 or :8101.
                _demo_proc = _sp_demo.Popen(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
                    # Run the venv's uvicorn directly (like the main service), NOT `uv run` — the
                    # latter needs a writable ~/.cache/uv the home-less 'balance' user cannot create.
                    [_sys_demo.executable, "-m", "uvicorn", "app.main:app",
                     "--host", "127.0.0.1", "--port", str(_port),
                     "--workers", "1"],
                    cwd=str(__import__("pathlib").Path(__file__).parent.parent),
                    env=_demo_env,
                    start_new_session=True,
                )
                _demo_procs.append(_demo_proc)
                logger.info(
                    "Demo instance (%s) started on port %d (pid %d).", _household, _port, _demo_proc.pid
                )

            # Nightly demo DB reset at 03:00, every household's
            async def _reset_demo_db() -> None:
                logger.info("Nightly demo database reset started.")
                for _seed in _demo_seeds:
                    await _asyncio_demo.to_thread(_seed)
                logger.info("Nightly demo database reset complete.")

            scheduler.add_job(
                _reset_demo_db,
                trigger=_cron(3, 0),
                id="nightly_demo_db_reset",
                name="Nightly demo database reset",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=3600,
            )
            logger.info("Demo instance mode active — nightly DB reset scheduled at 03:00.")
    except Exception:
        # Stop any already-started scheduler and dispose the pool, then re-raise.
        logger.exception("Startup failed — cleaning up and aborting.")
        if scheduler is not None and scheduler.running:
            scheduler.shutdown(wait=False)
        await engine.dispose()
        raise

    import asyncio

    from app.services import first_screen_memos

    # The first screen's memos, in the idle time a start has before a page asks for them (#2973);
    # then the routes the start's first answers leave unbuilt, between answers (#2827, F4).
    _route_warmer = asyncio.create_task(_warm_route_names(after=first_screen_memos.filling()))
    try:
        yield
    finally:
        _route_warmer.cancel()
        if scheduler is not None and scheduler.running:
            scheduler.shutdown(wait=False)
        if settings.LANDING_PAGE and _landing_proc is not None:
            with suppress(Exception):
                _landing_proc.terminate()
        for _demo_proc in _demo_procs:
            with suppress(Exception):
                import os as _os_shutdown
                _os_shutdown.killpg(_os_shutdown.getpgid(_demo_proc.pid), 15)
        await first_screen_memos.settled()
        await engine.dispose()



class FiniteJSONResponse(JSONResponse):
    """The last boundary: a non-finite float leaves as ``null``, never as bare ``NaN``.

    WHY A NET UNDER A DELIBERATE REFUSAL. `fx.to_eur` yields NaN for a currency with no rate, and
    that NaN travels through every sum it lands in — which is the whole point, because the figure
    becomes unanswerable exactly where its amounts are added. The figures that MATTER catch it
    themselves and say so: they return ``None`` with a trace naming the currency, so the reader
    gets a dash with a reason beside it. This is for the ones that do not.

    It is not cosmetic. ``NaN`` is not valid JSON — Python's encoder emits the bare token and the
    browser's parser throws on it, so a path that forgot the boundary does not show a wrong number,
    it takes the whole page down. About fifty `to_eur` call sites live outside the figures repaired
    so far (the assistant, the report builder, insights, parts of trends and reports); each is a
    deliberate refusal still to be written, and until then this keeps a missing rate from breaking
    a page.

    A NET, NOT A SUBSTITUTE. A null arriving here carries no trace and no named currency, so the
    card shows an em-dash with nothing beside it — readable, but less than the reader deserves.
    Every figure that reaches this instead of refusing on its own is a small piece of work left.
    """

    def render(self, content: Any) -> bytes:
        return json.dumps(
            jsonsafe.finite(content),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")


_JSON_SCHEMA_BOUNDS = {"ge": "minimum", "le": "maximum", "gt": "exclusiveMinimum", "lt": "exclusiveMaximum"}
_LITERAL_KEYWORDS = frozenset({"default", "example", "examples", "enum", "const"})


def _name_bounds_as_json_schema_does(node: object) -> None:
    if isinstance(node, list):
        for item in node:
            _name_bounds_as_json_schema_does(item)
    elif isinstance(node, dict):
        for raw, name in _JSON_SCHEMA_BOUNDS.items():
            if isinstance(node.get(raw), int | float) and not isinstance(node[raw], bool):
                node[name] = node.pop(raw)
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                _name_bounds_as_json_schema_does(list(value.values()))
            elif key not in _LITERAL_KEYWORDS:
                _name_bounds_as_json_schema_does(value)


#: Where `api_router` is included (below), and so where its waiting routers' paths start.
_API_V1 = "/api/v1"


def _under_a_waiting_router(scope: Scope) -> bool:
    """Whether the request's path lies under a router still waiting to be included (`later_routers`):
    only there can one of its routes match. Read with and without the root path, so a request a
    route could answer is never left to the routers already there."""
    waiting = later_routers.waiting_under()
    if not waiting or scope["type"] not in ("http", "websocket"):
        return False
    path: str = scope.get("path", "")
    root_path: str = scope.get("root_path", "")
    paths = (path, path[len(root_path) :]) if root_path and path.startswith(root_path) else (path,)
    return any(
        candidate.startswith(_API_V1) and candidate[len(_API_V1) :].startswith(waiting)
        for candidate in paths
    )


class _BalanceAPI(FastAPI):
    """Its OpenAPI names a bound `minimum`, never pydantic's `"ge"`, which no client reads (#1918).

    A request under a router still waiting includes the waiting ones first, before any middleware
    reads the routes (#2973, `later_routers`); so does the OpenAPI document."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if _under_a_waiting_router(scope):
            later_routers.include_the_rest()
        await super().__call__(scope, receive, send)

    def openapi(self) -> dict[str, Any]:
        # First, always: FastAPI's cache of the document cannot see a placeholder filled after it
        # (`later_routers._Placeholder`).
        later_routers.include_the_rest()
        schema = super().openapi()
        _name_bounds_as_json_schema_does(schema)
        return schema


app = _BalanceAPI(
    default_response_class=FiniteJSONResponse,
    title=settings.APP_NAME,
    version=current_version(),
    description=(
        "Self-hosted household financial dashboard API. "
        "Aggregates PSD2 bank data via Enable Banking (AIS), neutralizes internal transfers, "
        "categorizes transactions via a rule engine, and serves consolidated analytics.\n\n"
        "**Authentication**: session cookie (`__Host-balance_session` over https, `balance_session` over plain http) or `X-API-Key` header. "
        "Machine token via `Authorization: Bearer <API_TOKEN>` is accepted on all endpoints. "
        "CSRF token required on mutating requests (header `X-CSRF-Token`).\n\n"
        "**API docs**: Scalar at `/api/scalar`, Swagger UI at `/api/docs`, OpenAPI JSON at `/api/openapi.json`."
    ),
    # The docs reveal the full API surface: in production only a logged-in session gets them
    # (Scalar and an auth-gated /api/openapi.json, below).
    docs_url="/api/docs" if settings.ENVIRONMENT != "production" else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.ENVIRONMENT != "production" else None,
    openapi_tags=[
        {"name": "auth", "description": "Authentication, user setup, session management and 2FA."},
        {"name": "accounts", "description": "Bank accounts and manual accounts (savings, checking, card, broker). Includes balance history and reconciliation."},
        {"name": "transactions", "description": "Transactions: list, filter, patch, bulk actions, CAMT import, CSV export."},
        {"name": "attachments", "description": "File attachments on transactions (upload / download / delete). PNG, JPEG, HEIC, PDF up to 10 MB."},
        {"name": "categories", "description": "Expense/income categories with budgets, ML suggestions and category memory."},
        {"name": "categorization", "description": "Categorization governance policy, decision traces, metrics and ML retraining."},
        {"name": "rules", "description": "Regex-based auto-categorisation rules with live test endpoint."},
        {"name": "investments", "description": "Investment positions (stock, ETF, fund, crypto, real estate). Counted in net worth."},
        {"name": "milestones", "description": "Net-worth milestone annotations shown as reference lines on the trend chart."},
        {"name": "dashboard", "description": "Aggregated KPIs, cashflow, budget overview, forecast, alerts, salary periods, savings goals, annual reports and FX exposure."},
        {"name": "sync", "description": "Enable Banking (PSD2 AIS) connection management, sync trigger, session status and force-resync per account."},
        {"name": "system", "description": "App config (read/write .env), version, backup/restore, restart, FX rates, merchant enrichment and activity logs."},
        {"name": "api-keys", "description": "Named API keys with scopes for machine/automation access."},
        {"name": "notifications", "description": "Web Push subscription management."},
        {"name": "crypto", "description": "Crypto wallet addresses tracked for balance lookup."},
    ],
    lifespan=lifespan,
)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)


# Vendored at install time (out of git) so the docs page makes no CDN call; the CDN only when missing.
# The installer's pin is the script's integrity and its cache key: no other bytes run (#2097).
_SCALAR_VERSION = "1.61.0"
_SCALAR_SHA256 = "bf737ff1d28d2472e92c157997e4b327d583ca6e60575911df3d8102c700e51c"
_SCALAR_BUNDLE = Path(__file__).resolve().parent / "static" / "scalar.standalone.js"
_SCALAR_CDN_URL = f"https://cdn.jsdelivr.net/npm/@scalar/api-reference@{_SCALAR_VERSION}/dist/browser/standalone.js"
_SCALAR_INTEGRITY = "sha256-" + base64.b64encode(bytes.fromhex(_SCALAR_SHA256)).decode()


@app.get("/api/scalar", include_in_schema=False, dependencies=[Depends(enforce_auth)])
async def scalar_docs() -> HTMLResponse:
    """Scalar API reference UI (dark theme).

    The docs reveal the full API surface, so in production they are gated behind a valid
    session (``enforce_auth``) rather than served publicly: the logged-in owner can open them,
    the public internet gets 401. In dev/test ``enforce_auth`` is open.
    """
    html = f"""<!doctype html>
<html>
  <head>
    <title>Balance API Reference</title>
    <meta charset="utf-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1" />
  </head>
  <body>
    <script
      id="api-reference"
      data-url="/api/openapi.json"
      data-configuration='{{"theme":"moon","darkMode":true,"withDefaultFonts":false,"persistAuth":true,"defaultOpenAllTags":false,"expandAllResponses":true,"layout":"modern","defaultHttpClient":{{"targetKey":"python","clientKey":"requests"}}}}'
    ></script>
    <script src="/api/scalar.js?v={_SCALAR_SHA256[:16]}" integrity="{_SCALAR_INTEGRITY}" crossorigin="anonymous"></script>
  </body>
</html>"""
    return HTMLResponse(content=html)


@app.get(
    "/api/scalar.js",
    include_in_schema=False,
    response_model=None,
    dependencies=[Depends(enforce_auth)],
)
async def scalar_bundle() -> FileResponse | RedirectResponse:
    """Serve the vendored Scalar UI script (no CDN), or redirect to jsDelivr if it isn't present."""
    if _SCALAR_BUNDLE.is_file():
        return FileResponse(
            _SCALAR_BUNDLE,
            media_type="application/javascript",
            headers={"Cache-Control": "public, max-age=86400"},
        )
    return RedirectResponse(_SCALAR_CDN_URL)


if settings.ENVIRONMENT == "production":
    # The public route is off in production (openapi_url=None); this serves it behind the session gate.
    @app.get(
        "/api/openapi.json",
        include_in_schema=False,
        dependencies=[Depends(enforce_auth)],
    )
    async def authed_openapi() -> JSONResponse:
        return JSONResponse(app.openapi())


_REQUEST_ID_RE = re.compile(r"[A-Za-z0-9_\-]+")


def _extract_error_message(detail: object, *, fallback: str) -> str:
    if isinstance(detail, str) and detail:
        return detail
    if isinstance(detail, dict):
        code_message = detail.get("message")
        if isinstance(code_message, str) and code_message:
            return code_message
        nested_detail = detail.get("detail")
        if isinstance(nested_detail, str) and nested_detail:
            return nested_detail
        nested_error = detail.get("error")
        if isinstance(nested_error, dict):
            nested_message = nested_error.get("message")
            if isinstance(nested_message, str) and nested_message:
                return nested_message
    return fallback


def _extract_error_code(detail: object, status_code: int) -> str:
    if isinstance(detail, dict):
        direct_code = detail.get("code")
        if isinstance(direct_code, str) and direct_code:
            return direct_code
        nested_error = detail.get("error")
        if isinstance(nested_error, dict):
            nested_code = nested_error.get("code")
            if isinstance(nested_code, str) and nested_code:
                return nested_code
    return f"http_{status_code}"


def _error_envelope(
    request: Request,
    *,
    detail: object,
    status_code: int,
    fallback_message: str,
) -> dict[str, object]:
    request_id = getattr(request.state, "request_id", None)
    payload: dict[str, object] = {
        "detail": detail,
        "error": {
            "code": _extract_error_code(detail, status_code),
            "message": _extract_error_message(detail, fallback=fallback_message),
        },
    }
    if isinstance(request_id, str) and request_id:
        payload["request_id"] = request_id
    return payload


# Middleware registered later is OUTERMOST: request-id wraps auth, so a 401 carries X-Request-ID.
# An /api/v1 request that declares a body is authenticated before the body is read (#1758).
app.add_middleware(BodyAuthGate)


@app.middleware("http")
async def _require_bearer_token(request: Request, call_next):
    if not settings.API_TOKEN:
        return await call_next(request)

    path = request.url.path
    if request.method == "OPTIONS":
        return await call_next(request)
    # Only /metrics: /api/v1/* falls under enforce_auth, and a Bearer check here would block
    # cookie-based browser sessions.
    if path != "/metrics":
        return await call_next(request)

    header = request.headers.get("authorization", "")
    expected = f"Bearer {settings.API_TOKEN}"
    # Constant time (#1379), as bytes: compare_digest refuses a non-ASCII str, which would turn a
    # wrong latin-1 token into a 500 instead of a 401.
    if not hmac.compare_digest(header.encode("latin-1", "replace"), expected.encode()):
        return JSONResponse(
            _error_envelope(
                request,
                detail="Missing or invalid bearer token.",
                status_code=status.HTTP_401_UNAUTHORIZED,
                fallback_message="Missing or invalid bearer token.",
            ),
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return await call_next(request)


# The three middlewares below are plain ASGI, not `@app.middleware("http")` (#2696): Starlette's
# BaseHTTPMiddleware gives each request a task group and two memory streams per layer, about 0.3 ms
# of the event loop per layer and request, and the first screen's bundle sends every part through
# them. Same order (each `add_middleware` wraps the ones before it), same headers, same log lines.


def _request_id_for(incoming: str) -> str:
    """The incoming X-Request-ID if it is one (max 64 chars, alphanumeric/dash), otherwise `req` and a
    uuid4's hex, one run the log filter keeps whole (#2021): no word boundary inside for a card, no
    IBAN's two letters and two digits at its start."""
    if incoming and len(incoming) <= 64 and _REQUEST_ID_RE.fullmatch(incoming):
        return incoming
    return f"req{uuid.uuid4().hex}"


class _RequestIdMiddleware:
    """Item 8.7 — propagates X-Request-ID for log correlation (`_request_id_for`). Sets
    `request.state.request_id` and the response header."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _request_id_for(Headers(scope=scope).get("x-request-id", ""))
        scope.setdefault("state", {})["request_id"] = request_id

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Request-ID"] = request_id
            await send(message)

        await self.app(scope, receive, send_with_id)


app.add_middleware(_RequestIdMiddleware)


# The docs pages load external Swagger/Scalar assets, which a strict CSP would stop: by their exact
# path (#2113) they get `frame-ancestors 'none'` alone (#2031). All other responses get a tight CSP.
_CSP_EXEMPT = frozenset({"/api/docs", "/api/scalar", "/api/openapi.json"})


def _set_security_headers(path: str, headers: MutableHeaders) -> None:
    """Item 6.4 — defensive response headers against clickjacking/sniffing/leakage. `path` is the
    request's `url.path`, read once the answer has started, as the middleware always read it."""
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault(
        "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
    )
    if settings.ENVIRONMENT == "production":
        headers.setdefault(
            "Strict-Transport-Security", "max-age=63072000; includeSubDomains"
        )
    if path not in _CSP_EXEMPT:
        headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )
    else:
        headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'")
    # Dynamic API data must never be cached by the browser disk cache or a reverse proxy, or a
    # stale value keeps showing after the data changed. Binary assets (attachment downloads) are
    # allowed to cache, so they're excluded.
    if path.startswith("/api/") and not path.endswith("/download"):
        headers["Cache-Control"] = "no-store"


class _SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                _set_security_headers(Request(scope).url.path, MutableHeaders(scope=message))
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(_SecurityHeadersMiddleware)


# Access log: a failing (>=400) or slow request gets ONE WARNING line naming the route's template,
# never the path, which can carry a counterparty's name (#2021), and the client and subject (#2113);
# fast successes and health/metrics probes stay silent. Defined LAST: OUTERMOST, it times it all.
_access_logger = logging.getLogger("app.access")
_ACCESS_LOG_SKIP = ("/health", "/metrics")


def _log_subject(request: Request) -> str:
    if (key_id := getattr(request.state, "api_key_id", None)) is not None:
        return f"key:{key_id}"
    if _machine_token_ok(request):
        return "machine"
    if (user_id := getattr(request.state, "user_id", None)) is not None:
        return f"user:{user_id}"
    return "-"


def _route_template(request: Request) -> str:
    partial: str | None = None
    for route in iter_route_contexts(request.app.routes):
        found = route.matches(request.scope)[0]
        if found == Match.FULL and route.path_format:
            return route.path_format  # `{name}`: the log filter reads `{name:path}` as a name
        if found == Match.PARTIAL:
            partial = partial or route.path_format
    return partial or "(no route)"


class _AccessLogMiddleware:
    """The line of a failing or slow request, written when its answer starts, as before (#2696): the
    request leaves `_requests_in_flight` and is timed at that moment, not when its body is sent."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        global _requests_in_flight
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.perf_counter()
        request = Request(scope)
        path = request.url.path
        started = False

        async def send_logging_the_answer(message: Message) -> None:
            global _requests_in_flight
            nonlocal started
            if message["type"] == "http.response.start" and not started:
                started = True
                _requests_in_flight -= 1
                self._log_answer(request, path, message["status"], (time.perf_counter() - start) * 1000.0)
            await send(message)

        _requests_in_flight += 1
        try:
            await self.app(scope, receive, send_logging_the_answer)
        except Exception as exc:
            # The exception handler answers 500, or 409 for a wrapped integrity error, as decided
            # here. An answer already started was logged as one.
            if not started and not any(path.startswith(p) for p in _ACCESS_LOG_SKIP):
                _access_logger.warning(
                    "request %s %s -> %d in %.0fms (failed, client=%r, subject=%s, request_id=%s)",
                    request.method, _route_template(request), 409 if _has_integrity_error(exc) else 500,
                    (time.perf_counter() - start) * 1000.0,
                    resolve_client_ip(request), _log_subject(request),
                    getattr(request.state, "request_id", "-"),
                )
            raise
        finally:
            if not started:
                _requests_in_flight -= 1

    @staticmethod
    def _log_answer(request: Request, path: str, status_code: int, duration_ms: float) -> None:
        slow_ms = settings.SLOW_REQUEST_MS
        is_slow = slow_ms > 0 and duration_ms >= slow_ms
        if (status_code >= 400 or is_slow) and not any(path.startswith(p) for p in _ACCESS_LOG_SKIP):
            tag = "slow" if is_slow and status_code < 400 else "failed"
            _access_logger.warning(
                "request %s %s -> %d in %.0fms (%s, client=%r, subject=%s, request_id=%s)",
                request.method, _route_template(request), status_code, duration_ms, tag,
                resolve_client_ip(request), _log_subject(request),
                getattr(request.state, "request_id", "-"),
            )


app.add_middleware(_AccessLogMiddleware)


@app.exception_handler(StarletteHTTPException)
async def _http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=_error_envelope(
            request,
            detail=exc.detail,
            status_code=exc.status_code,
            fallback_message="Request failed.",
        ),
        headers=exc.headers,
    )


def _json_safe(value: object) -> object:
    """Replace non-finite floats and text that is not UTF-8 anywhere in a payload: a validation error
    echoes the input, and a NaN/inf or a lone surrogate (#2102) in it made the 422 itself a 500."""
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return repr(value)
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, dict):
        return {_json_safe(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    return value


@app.exception_handler(RequestValidationError)
async def _validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    detail = _json_safe(jsonable_encoder(exc.errors()))
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=_error_envelope(
            request,
            detail=detail,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            fallback_message="Validation failed.",
        ),
    )


def _has_integrity_error(exc: BaseException, depth: int = 0) -> bool:
    """True when an integrity violation is anywhere in this exception's chain.

    A failed commit is not always raised as a bare IntegrityError: the session teardown that
    follows raises its own error, and the two arrive as an ExceptionGroup that no typed
    handler matches.
    """
    if depth > 5:
        return False
    if isinstance(exc, IntegrityError):
        return True
    if isinstance(exc, BaseExceptionGroup):
        return any(_has_integrity_error(inner, depth + 1) for inner in exc.exceptions)
    for nested in (exc.__cause__, exc.__context__):
        if nested is not None and _has_integrity_error(nested, depth + 1):
            return True
    return False


def _integrity_response(request: Request) -> JSONResponse:
    """The message stays generic: the driver's text quotes the offending row values, which
    are the user's financial data."""
    logger.warning(
        "database rejected %s %s (integrity constraint)", request.method, _route_template(request)
    )
    return JSONResponse(
        status_code=status.HTTP_409_CONFLICT,
        content=_error_envelope(
            request,
            detail="The change conflicts with existing data or references something that does not exist.",
            status_code=status.HTTP_409_CONFLICT,
            fallback_message="Conflicting change.",
        ),
    )


@app.exception_handler(IntegrityError)
async def _integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    """A request the schema accepts but the database rejects is a client error, not a crash.

    An unknown foreign key, a duplicate unique value or a NULL into a NOT NULL column all
    reached the driver and came back as an unhandled IntegrityError — a 500 for what is
    ordinary bad input.
    """
    return _integrity_response(request)


@app.exception_handler(OverflowError)
async def _overflow_error_handler(request: Request, exc: OverflowError) -> JSONResponse:
    """An integer past the driver's range is out-of-range input, not a server fault."""
    logger.warning(
        "numeric value out of range for %s %s", request.method, _route_template(request)
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content=_error_envelope(
            request,
            detail="A numeric value is out of the supported range.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            fallback_message="Value out of range.",
        ),
    )


@app.exception_handler(FixedSettingRefused)
async def _fixed_setting_handler(request: Request, exc: FixedSettingRefused) -> JSONResponse:
    """A save of a setting a cloud tenant's hosting side fixes (#2331): refused before any write,
    whichever route tried it, as the other things the hosting side does are refused (403)."""
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content=_error_envelope(
            request,
            detail=str(exc),
            status_code=status.HTTP_403_FORBIDDEN,
            fallback_message="Request failed.",
        ),
    )


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    if _has_integrity_error(exc):
        # Arrived wrapped (see _has_integrity_error): still bad input, not a server fault.
        response = _integrity_response(request)
    else:
        logger.exception(
            "Unhandled exception during %s %s",
            request.method,
            _route_template(request),
            exc_info=exc,
        )
        response = JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_envelope(
                request,
                detail="Internal server error.",
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                fallback_message="Internal server error.",
            ),
        )
    # Answered outside the middlewares: their headers are set here, the id as the body's (#2122).
    request_id = getattr(request.state, "request_id", None)
    if isinstance(request_id, str) and request_id:
        response.headers["X-Request-ID"] = request_id
    _set_security_headers(request.url.path, response.headers)
    return response


# BEFORE THE ROUTERS (#2973): a request is named and matched in route order, and FastAPI builds each
# included router it passes, so a `/health` behind them built all 300-odd routes before its first answer.
@app.get("/health", tags=["system"], summary="Health check")
async def health_check(db: AsyncSession = Depends(get_db)) -> dict[str, object]:
    """Returns application status, DB connectivity, and last-sync timestamp.

    Always returns 200 with structured body; downstream monitors must check
    `status=="ok"` themselves so we have diagnostics even in a degraded state.
    `places.fixture` is `"pending"` until the first load of the shipped shop list since the start
    (about 45 s in), then `"ok"`, `"missing"` or `"unreadable"`.
    """
    from app.services import merchant_fixture, sync_service
    from app.services.sync_history import last_success_at

    db_ok = False
    db_error: str | None = None
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text("SELECT 1"))
            db_ok = result.scalar() == 1
    except Exception as exc:  # noqa: BLE001
        # THE TYPE, NOT THE MESSAGE: this endpoint takes no credentials, and a database message
        # carries paths and statements. The sentence goes to the redacted log (CodeQL
        # py/stack-trace-exposure). It holds although the endpoint is loopback-only: that is a
        # deployment fact, and this is a property of the response.
        db_error = type(exc).__name__
        logger.warning("Health check: database probe failed", exc_info=exc)

    sync_status = sync_service.get_sync_status()
    # "LAST" IS THE LAST SUCCESS FROM THE LEDGER (#1296). Unknown when it cannot be read: this
    # endpoint answers 200 whatever state the database is in.
    last_success: datetime | None = None
    try:
        last_success = await last_success_at(db)
    except Exception:  # noqa: BLE001 — /health answers 200 whatever the ledger says
        logger.warning("Health check: could not read the last successful sync", exc_info=True)
    last_sync = last_success.isoformat() if last_success else None
    days_until_expiry = sync_status.days_until_expiry

    # THE DISK, FOR THE MONITOR THAT NEVER LOGS IN (#1111). `None` when unreadable: unknown, not fine.
    space = disk_space.measure()
    disk: dict[str, object] | None = (
        None
        if space is None
        else {
            "free_bytes": space.free_bytes,
            "total_bytes": space.total_bytes,
            "free_ratio": round(space.free_ratio, 4),
            "warning": space.warning,
            "critical": space.critical,
        }
    )

    overall = "ok" if db_ok else "degraded"

    return {
        "status": overall,
        "version": current_version(),
        "environment": settings.ENVIRONMENT,
        "database": {
            "ok": db_ok,
            "error": db_error,
        },
        "disk": disk,
        # THE PLACES LIST (#1383): a fixture that is missing or unreadable keeps the list already
        # loaded; `None` until the first adoption since this start.
        "places": {"fixture": merchant_fixture.fixture_state},
        "sync": {
            "last_sync_at": last_sync,
            "is_syncing": sync_status.is_syncing,
            "token_status": sync_status.status,
            "days_until_expiry": days_until_expiry,
        },
    }


# WHICH BUILD IS RUNNING (#3037), for an operator who cannot read the files or the image: open, like
# `/health`, but under `/api` so the frontend's proxy reaches it, and outside `/api/v1` and its gate.
# It answers the commit and the build date the build set, or "unknown", and nothing else.
@app.get("/api/version", tags=["system"], summary="Build identity")
async def build_version() -> dict[str, str]:
    """The commit and build date this build was made from (``"unknown"`` when it did not say)."""
    return build_identity()


app.include_router(api_router, prefix=_API_V1, dependencies=[Depends(enforce_auth)])
# The waker's background status (#2208): outside /api/v1 and its gate, behind its own token, so
# that token opens this one read and nothing else (endpoints/cloud_status.py).
app.include_router(cloud_status.router, prefix="/api/cloud", tags=["cloud"])


# GET /metrics, behind the bearer token when API_TOKEN is set (`_require_bearer_token`).
#
# A sync that stops RUNNING raises no alarm inside the process, whose globals reset on restart.
# This gauge is the outside observer: it reads the sync history in the ledger (#1296).
#
# A COLLECTOR, NOT A PLAIN `Gauge`: a never-synced install would export 0 (1970, infinitely stale),
# and an alert that fires forever gets muted. The collector yields nothing then.
_bank_sync_last_success: float | None = None


class _BankSyncFreshness:
    """Exports the newest successful account sync, or nothing at all."""

    def collect(self) -> Iterator[GaugeMetricFamily]:
        if _bank_sync_last_success is None:
            return
        family = GaugeMetricFamily(
            "balance_bank_sync_last_success_timestamp",
            "Unix timestamp of the newest successful bank-account sync, read from the database.",
        )
        family.add_metric([], _bank_sync_last_success)
        yield family


REGISTRY.register(_BankSyncFreshness())


class _DiskSpace:
    """Exports the free space on the partition the app writes on, or nothing when unreadable (#1111)."""

    def collect(self) -> Iterator[GaugeMetricFamily]:
        space = disk_space.measure()
        if space is None:
            return
        free_bytes = GaugeMetricFamily(
            "balance_disk_free_bytes",
            "Bytes free on the partition holding the install and its data directory.",
        )
        free_bytes.add_metric([], float(space.free_bytes))
        yield free_bytes
        free_ratio = GaugeMetricFamily(
            "balance_disk_free_ratio",
            "Share of the partition holding the install that is free (0..1).",
        )
        free_ratio.add_metric([], space.free_ratio)
        yield free_ratio


REGISTRY.register(_DiskSpace())


async def _refresh_bank_sync_freshness(db: AsyncSession = Depends(get_db)) -> None:
    """Re-read the sync history on the scrape itself, so the number is never older than the request.

    A ROUTE DEPENDENCY RATHER THAN MIDDLEWARE: middleware cannot take `Depends(get_db)`, so it
    would read the module-level engine's database, not the one the request is serving.

    THE SAME ANSWER `/sync/status` AND `/health` GIVE (#1296): `sync_history.last_success_at`,
    the newest logged round that fetched an account, with the active accounts' `last_synced` as a
    floor only on an install that ever held a bank session.

    A failed read leaves the previous value standing rather than reporting a false 1970. An
    unreachable database is what `/health` is for, and it must not masquerade as a stale sync.
    """
    global _bank_sync_last_success
    from app.services.sync_history import last_success_at

    try:
        newest = await last_success_at(db)
    except Exception:  # noqa: BLE001 - a metrics scrape never fails on its own bookkeeping
        logger.warning("bank-sync freshness gauge could not read the database")
        return

    _bank_sync_last_success = newest.timestamp() if newest is not None else None


def _routes_as_they_are_reached(routes: list[Any]) -> Iterator[Any]:
    """The instrumentator's `_effective_routes`, yielding each route as its router is reached
    (#2827, F4). The library builds the whole list before it matches one request, and FastAPI makes
    an included router's prefixed routes on first use, so the first request after a start rebuilt
    all 300-odd routes: about 0.3 s before the first byte of `/auth/status`. Read one at a time,
    the first full match ends the walk with its own router built and the rest left for later. Same
    routes, same order, so the same label; `_warm_route_names` builds the rest after the start."""
    for route in routes:
        contexts = getattr(route, "effective_route_contexts", None)
        if callable(contexts):
            for context in contexts():
                starlette_route = getattr(context, "starlette_route", None)
                yield context if starlette_route is None else starlette_route
        else:
            yield route


_instrumentator_routing._effective_routes = _routes_as_they_are_reached


_requests_in_flight = 0


async def _warm_route_names(
    delay_seconds: float = 0.0, wait_at_most: float = 10.0, after: Future[None] | None = None
) -> None:
    """Build every route the first answers left unbuilt, one at a time and only while no request is
    in flight (#2827, F4): FastAPI matches the routers in order and builds each one it passes, so a
    first screen that arrives to unbuilt routes pays for every router before its own. Waiting for
    answers ends after `wait_at_most` seconds, so a long request cannot keep the rest unbuilt.

    `after`, the start's fill of the first screen's memos (#2973), goes first and is waited for at
    most `wait_at_most` seconds: on a long ledger it saves the first screen far more than the routes
    do, and the two side by side on the one event loop would only finish it later.

    Then the routers still waiting (#2973, `later_routers`): one module imported per pause, all
    included at once, and their routes built; the routes built before stay built (the placeholder,
    `later_routers._Placeholder`). The ones the first screen reads come first, so it never waits for
    the others."""
    import asyncio

    if after is not None:
        await asyncio.wait({after}, timeout=wait_at_most)
    await asyncio.sleep(delay_seconds)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + wait_at_most

    async def between_answers() -> None:
        while _requests_in_flight and loop.time() < deadline:
            await asyncio.sleep(0.01)

    async def build_every_route() -> None:
        routes = _routes_as_they_are_reached(app.routes)
        while True:
            await between_answers()
            if next(routes, None) is None:
                return
            await asyncio.sleep(0)

    await build_every_route()
    while True:
        await between_answers()
        if not later_routers.import_one():
            break
        await asyncio.sleep(0)
    await between_answers()
    if later_routers.include_the_rest():
        await build_every_route()


Instrumentator(
    should_group_status_codes=True,
    excluded_handlers=["/metrics", "/health"],
).instrument(app).expose(
    app,
    endpoint="/metrics",
    include_in_schema=False,
    dependencies=[Depends(_refresh_bank_sync_freshness)],
)


# The end of the import (`_GC_THRESHOLD` at the top): the young garbage goes first, what is left is
# frozen, and the collector gets its thresholds back.
gc.collect(1)
gc.freeze()
gc.set_threshold(*_GC_THRESHOLD)
