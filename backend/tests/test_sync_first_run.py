"""The first sync after a start comes from the ledger, not from the clock (#1112).

`IntervalTrigger(hours=6)` counts from process start: the first run is six hours after boot, and
every restart puts the clock back — a box that goes off at night, or a container that is rolled
every few hours, never syncs by itself. `sync_first_run` derives the first run from the newest
`last_synced` instead, and `_sync_first_run_from_ledger` reads that value from the accounts table
through the app's own session factory (swapped for the test one here, the way
`test_the_close_nobody_presses.py` does it).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.main import sync_first_run
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession

from .conftest import TestAsyncSessionLocal

NOW = datetime(2026, 9, 15, 12, 0, tzinfo=UTC)


def test_nothing_ever_synced_leaves_the_trigger_its_own_clock() -> None:
    """No `last_synced` anywhere means no bank was ever linked: there is nothing to catch up on,
    and the link flow syncs on its own callback, so the interval from boot is the right first run."""
    assert sync_first_run(None, 6, 0, NOW) is None


def test_overdue_runs_a_minute_after_the_start() -> None:
    """Seven hours since the last sync against a six-hour interval: the run is due, and it comes a
    minute after boot — not six hours after, which is what the trigger alone would say."""
    seven_hours_ago = NOW - timedelta(hours=7)
    assert sync_first_run(seven_hours_ago, 6, 0, NOW) == NOW + timedelta(seconds=60)


def test_overdue_carries_this_instance_s_spread() -> None:
    """N containers rolled on one clock must not all sync at boot. The spread is in SECONDS and
    spans the whole interval — see `interval_phase_seconds` for why the thirty-minute cron offset
    was not enough — so this run lands a minute after the start plus that many seconds."""
    assert sync_first_run(NOW - timedelta(days=1), 6, 9_137, NOW) == NOW + timedelta(seconds=60 + 9_137)


def test_the_spread_stays_within_one_interval_of_the_start() -> None:
    """The phase is taken modulo the interval, so the worst case is one interval — plus the minute
    every overdue run waits anyway. "Overdue" therefore means "inside the next cycle", never "up
    to a day from now", however the instance id hashes.

    The minute is asserted here rather than rounded away: the first draft of this test claimed
    the run lands STRICTLY inside one interval, and it does not — the floor is added to the phase,
    so the largest phase overshoots by exactly those 59 seconds.
    """
    largest = 6 * 3600 - 1
    first = sync_first_run(NOW - timedelta(days=1), 6, largest, NOW)
    assert first is not None
    assert timedelta(hours=6) < first - NOW <= timedelta(hours=6, seconds=60)


def test_not_yet_due_runs_at_last_synced_plus_interval() -> None:
    """One hour since the last sync: the next run is five hours from now, exactly where it would
    have been had the process never restarted."""
    one_hour_ago = NOW - timedelta(hours=1)
    assert sync_first_run(one_hour_ago, 6, 0, NOW) == one_hour_ago + timedelta(hours=6)


def test_a_naive_column_value_is_read_as_utc() -> None:
    """`Account.last_synced` is a naive `DateTime` written from `datetime.now(tz=UTC)`; read back
    it has no tzinfo, and treating it as local time would shift the run by the offset of
    Europe/Amsterdam. It is UTC, and the arithmetic says so."""
    naive = (NOW - timedelta(hours=1)).replace(tzinfo=None)
    assert sync_first_run(naive, 6, 0, NOW) == NOW - timedelta(hours=1) + timedelta(hours=6)


@pytest.fixture
def own_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """`_sync_first_run_from_ledger` opens its own session; point it at the test database."""
    import app.main as main_module

    monkeypatch.setattr(main_module, "AsyncSessionLocal", TestAsyncSessionLocal)


@pytest.mark.asyncio
async def test_the_ledger_read_finds_the_newest_sync(db_session: AsyncSession, own_session: None) -> None:
    """The issue's sentence: with `last_synced` seven hours old and a six-hour interval, the job's
    first run lies within minutes of the start. Two accounts, so MAX is what is read — the newer
    one is the one that decides, and it is still overdue."""
    from app.main import _sync_first_run_from_ledger

    now = datetime.now(tz=UTC)
    db_session.add_all([
        Account(
            id="acc_sync_old", iban="NL91ABNA0417164301", name="Older", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
            last_synced=(now - timedelta(days=3)).replace(tzinfo=None),
        ),
        Account(
            id="acc_sync_new", iban="NL91ABNA0417164302", name="Newer", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
            last_synced=(now - timedelta(hours=7)).replace(tzinfo=None),
        ),
    ])
    await db_session.commit()

    first_run = await _sync_first_run_from_ledger(6, 0)

    assert first_run is not None
    assert timedelta(seconds=0) <= first_run - now <= timedelta(minutes=3)


@pytest.mark.asyncio
async def test_an_empty_ledger_reads_as_none(db_session: AsyncSession, own_session: None) -> None:
    """A fresh install has accounts with no `last_synced`, or no accounts at all: MAX is NULL and
    the job keeps the trigger's clock."""
    from app.main import _sync_first_run_from_ledger

    assert await _sync_first_run_from_ledger(6, 0) is None


@pytest.mark.asyncio
async def test_the_boards_last_sync_survives_a_restart(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#765 §6: `get_sync_status().last_sync_at` is a module variable only a completed run writes,
    so after a restart "never synced" and "restarted since the last sync" were the same empty row.
    The ledger knows; the start seeds the variable from MAX(last_synced), read as UTC, and never
    moves it backwards."""
    from app.main import restore_last_sync_at_from_ledger
    from app.services import sync_service

    monkeypatch.setattr(sync_service, "_last_sync_at", None)
    assert sync_service.get_sync_status().last_sync_at is None, "a fresh process knows nothing"

    newest = datetime(2026, 9, 21, 6, 30)
    # A bank was linked once: that is what makes the accounts' stamps a bank's (#1296).
    db_session.add(EnableBankingSession(session_id="sess_restore", aspsp_name="Test Bank", authorized=True))
    db_session.add_all([
        Account(
            id="acc_sync_a", iban="NL91ABNA0417164303", name="A", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
            last_synced=datetime(2026, 9, 20, 18, 0),
        ),
        Account(
            id="acc_sync_b", iban="NL91ABNA0417164304", name="B", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True, last_synced=newest,
        ),
    ])
    await db_session.commit()

    restored = await restore_last_sync_at_from_ledger()

    assert restored == newest.replace(tzinfo=UTC)
    assert sync_service.get_sync_status().last_sync_at == newest.replace(tzinfo=UTC)

    # A run that already happened in this process is newer than the ledger's stamp: it stays.
    later = datetime(2026, 9, 21, 9, 0, tzinfo=UTC)
    monkeypatch.setattr(sync_service, "_last_sync_at", later)
    assert await restore_last_sync_at_from_ledger() == later


@pytest.mark.asyncio
async def test_a_fresh_install_restores_nothing(db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.main import restore_last_sync_at_from_ledger
    from app.services import sync_service

    monkeypatch.setattr(sync_service, "_last_sync_at", None)
    assert await restore_last_sync_at_from_ledger() is None
    assert sync_service.get_sync_status().last_sync_at is None


@pytest.mark.asyncio
async def test_a_seeded_ledger_with_no_bank_restores_nothing(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1296: the review instance's accounts carry stamps the seed wrote within half a millisecond
    of each other, and no bank session exists there. Those stamps are not a sync that happened."""
    from app.main import restore_last_sync_at_from_ledger
    from app.services import sync_service
    monkeypatch.setattr(sync_service, "_last_sync_at", None)
    db_session.add(Account(
        id="acc_seeded", iban="NL91ABNA0417164309", name="Seeded", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, last_synced=datetime(2026, 8, 19, 8, 50),
    ))
    await db_session.commit()
    assert await restore_last_sync_at_from_ledger() is None
    assert sync_service.get_sync_status().last_sync_at is None


@pytest.mark.asyncio
async def test_the_restart_seed_reads_the_same_last_success_as_the_screen(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1296: the seed read MAX(last_synced) on its own; it now reads `sync_history.last_success_at`,
    the answer `/sync/status`, `/health` and the gauge give — here a logged round and no account
    stamp at all."""
    from app.main import restore_last_sync_at_from_ledger
    from app.services import sync_service
    from app.services.activity_log import record

    monkeypatch.setattr(sync_service, "_last_sync_at", None)
    record(db_session, kind="sync", event="sync.ran",
           detail={"scheduled": True, "accounts": 1, "transactions": 2, "error": None},
           occurred_at=datetime(2026, 9, 21, 6, 30))
    await db_session.commit()
    assert await restore_last_sync_at_from_ledger() == datetime(2026, 9, 21, 6, 30, tzinfo=UTC)
