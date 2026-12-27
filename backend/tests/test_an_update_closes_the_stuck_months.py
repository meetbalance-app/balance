"""An update clears a stuck backlog of past months, after a copy, and says what it did (#2186, part 2).

A month left open held every month after it for good: the scheduled close takes only the month
that just ended and the months its recording caught up, and refuses them behind an older open
month. The only remedy was `scripts.close_stuck_months`. The owner's decision of 6 October 2026:
the start that follows every update closes the recorded past months still open, foreign spend
included, after an encrypted copy, and changes nothing without one. What has to hold:

  THE COPY COMES FIRST, the months close oldest first through the script's own sweep, and the run
  is kept: an activity event and a stored outcome (2.1, 2.3, 2.10 a).
  NO COPY IS TAKEN WHEN NOTHING WOULD CLOSE: the oldest month spends a code without a rate the
  close needs, or its plan is not recorded yet; the reason is stored (2.10 b, f).
  NO COPY, NO CLOSE (2.10 c). AN UPDATE IN FLIGHT WAITS (2.10 d). THE DEMO DOES NOTHING (2.10 e).
  A LATER MONTH THAT REFUSES rolls back alone (2.10 g).
  THE ROUTINE CLOSE HANDS AN OLD BACKLOG TO THE CATCH-UP instead of failing behind it (2.2).
  THE ENDPOINT SAYS WHY the month the run stopped at is still open (2.4).

`own_session` hands the jobs the test database. Every figure is made up.
"""

from __future__ import annotations

import inspect
import json
import logging
import sqlite3
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import time_machine
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import main
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, database_backup
from app.services.budget_envelopes import PLANS_RECORDED_KEY

pytestmark = pytest.mark.asyncio

_SHOP = "cat_2186b_weekly_shop"
_TRAVEL = "cat_2186b_travel"
#: Mid-May: May runs, and February to April are past and still open.
# Aware: a naive string is read in the zone the session clock travels in, so a year-ahead run moved it two hours.
_TODAY = "2026-05-15 12:00:00+00:00"
_PAST = ("2026-02", "2026-03", "2026-04")
_RUNNING = "2026-05"


async def _stuck_since_february(db: AsyncSession, *, recorded_through: str = "2026-04") -> None:
    """A weekly shop of 400 with an open row in every month from February to May, and the plan
    recorded through ``recorded_through``."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2186b", iban="NL91SPN0000021862", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    db.add(Category(id=_TRAVEL, name="Travel", monthly_budget=0.0))
    await db.flush()
    for month in (*_PAST, _RUNNING):
        db.add(_row(month))
    db.add(AppSetting(key=PLANS_RECORDED_KEY, value=recorded_through))
    await db.commit()


def _row(month: str, *, status: str = "open") -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2186b_{month}", month_key=month, category_id=_SHOP, opening_balance=0.0,
        budgeted_amount=400.0, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
        closing_balance=400.0, status=status,
    )


async def _dirham(db: AsyncSession, day: date, category_id: str = _SHOP) -> None:
    """A spend in a code the test ledger has no rate for."""
    db.add(
        Transaction(
            id=f"txn_2186b_aed_{day.isoformat()}", account_id="acc_2186b", booking_date=day,
            value_date=day, amount=-80.0, currency="AED", category_id=category_id,
            counterparty_name="Market", is_internal_transfer=False,
        )
    )
    await db.commit()


def _steps(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, *, copy: object = "made") -> list[str]:
    """Record the copies asked for and the closes run, in order. ``copy`` is what the copy does:
    "made" writes a file and returns it, None returns None, an exception class raises it."""
    steps: list[str] = []

    def _copy(tag: str, database_url: str | None = None) -> Path | None:
        steps.append(f"copy:{tag}")
        if isinstance(copy, type) and issubclass(copy, BaseException):
            raise copy("disk I/O error")
        if copy is None:
            return None
        target = tmp_path / f"balance.db.{tag}.20260515_120000.bak"
        target.write_bytes(b"an encrypted copy")
        return target

    real_close = budget_envelopes.close_month

    async def _close(db: AsyncSession, *, month_key: str, carry_deficit: bool) -> budget_envelopes.CloseMonthResult:
        steps.append(f"close:{month_key}")
        return await real_close(db, month_key=month_key, carry_deficit=carry_deficit)

    monkeypatch.setattr(database_backup, "copy_database_aside", _copy)
    monkeypatch.setattr(budget_envelopes, "close_month", _close)
    return steps


async def _statuses(db: AsyncSession) -> dict[str, str]:
    rows = await db.execute(
        select(BudgetEnvelope.month_key, BudgetEnvelope.status).where(BudgetEnvelope.category_id == _SHOP)
    )
    return dict(rows.all())


async def _postings(db: AsyncSession) -> int:
    return int((await db.execute(select(func.count()).select_from(BudgetEnvelopePosting))).scalar_one())


async def _outcome(db: AsyncSession) -> dict[str, object] | None:
    value = (
        await db.execute(select(AppSetting.value).where(AppSetting.key == "budgets.month_catch_up"))
    ).scalar_one_or_none()
    return None if value is None else json.loads(value)


async def _events(db: AsyncSession) -> list[tuple[str, str, dict[str, object]]]:
    rows = await db.execute(
        select(ActivityEvent.kind, ActivityEvent.event, ActivityEvent.detail_json).where(
            ActivityEvent.event == "update.months_closed"
        )
    )
    return [(kind, event, dict(detail)) for kind, event, detail in rows.all()]


async def _unclosed(client: AsyncClient) -> list[dict[str, object]]:
    response = await client.get("/api/v1/budgets/envelopes/unclosed-months")
    assert response.status_code == 200, response.text
    return list(response.json())


async def test_after_a_copy_the_backlog_closes_oldest_first_and_the_run_is_kept(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.10 (a), 2.1, 2.3: the copy tagged `stuckmonths` before the first close, February to April
    closed in that order, the running month left open, and the run kept twice over."""
    await _stuck_since_february(db_session)
    steps = _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
        unclosed = await _unclosed(client)

    assert steps == ["copy:stuckmonths", "close:2026-02", "close:2026-03", "close:2026-04"]
    assert await _statuses(db_session) == {
        "2026-02": "closed", "2026-03": "closed", "2026-04": "closed", _RUNNING: "open",
    }
    assert unclosed == []
    copy_name = "balance.db.stuckmonths.20260515_120000.bak"
    outcome = await _outcome(db_session)
    assert outcome is not None
    assert {key: value for key, value in outcome.items() if key != "at"} == {
        "closed": 3, "first": "2026-02", "last": "2026-04", "backup": copy_name,
        "stopped_at": None, "reason": None, "codes": [],
    }
    assert datetime.fromisoformat(str(outcome["at"])) == datetime(2026, 5, 15, 12, 0)
    assert await _events(db_session) == [
        ("update", "update.months_closed", {"months": 3, "first": "2026-02", "last": "2026-04", "backup": copy_name})
    ]


async def test_a_second_run_takes_no_copy_and_changes_no_row(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.3: nothing is open any more, so the next start asks for no copy, writes no posting, and
    leaves the outcome of the run that closed the months as it was."""
    await _stuck_since_february(db_session)
    steps = _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
    first = (len(steps), await _postings(db_session), await _statuses(db_session), await _outcome(db_session))
    with time_machine.travel("2026-05-16 09:00:00", tick=False):
        await main._scheduled_close_past_months()

    assert (len(steps), await _postings(db_session), await _statuses(db_session), await _outcome(db_session)) == first
    assert len(await _events(db_session)) == 1


async def test_a_month_without_a_rate_takes_no_copy_and_says_why(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.10 (b), 2.4: February spends dirham on the weekly shop, which its close would carry as a
    1:1 guess (#166). No copy is made, nothing closes, and the line's endpoint names the reason and
    the code for February alone."""
    await _stuck_since_february(db_session)
    await _dirham(db_session, date(2026, 2, 12))
    steps = _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
        unclosed = await _unclosed(client)

    assert [step for step in steps if step.startswith("copy")] == []
    assert set((await _statuses(db_session)).values()) == {"open"}
    assert await _postings(db_session) == 0
    assert unclosed == [
        {"month_key": "2026-02", "reason": "no_rate", "currencies": ["AED"]},
        {"month_key": "2026-03", "reason": None, "currencies": []},
        {"month_key": "2026-04", "reason": None, "currencies": []},
    ]
    outcome = await _outcome(db_session)
    assert outcome is not None
    assert (outcome["closed"], outcome["stopped_at"], outcome["reason"], outcome["codes"]) == (
        0, "2026-02", "no_rate", ["AED"]
    )
    assert await _events(db_session) == []


async def test_a_code_without_a_rate_the_close_does_not_need_holds_no_month_back(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """The month's codes are the cheap first look, not the verdict: a dirham spent on travel, which
    has no envelope, converts nowhere in the close (#1626), and February closes with the rest."""
    await _stuck_since_february(db_session)
    await _dirham(db_session, date(2026, 2, 12), _TRAVEL)
    steps = _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()

    assert "copy:stuckmonths" in steps
    assert await _statuses(db_session) == {
        "2026-02": "closed", "2026-03": "closed", "2026-04": "closed", _RUNNING: "open",
    }


@pytest.mark.parametrize("copy", [None, sqlite3.DatabaseError], ids=["no-file", "raises"])
async def test_without_a_copy_no_row_changes(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, copy: object,
) -> None:
    """2.10 (c), 2.4: the copy returns nothing or raises; nothing closes and the reason is
    `no_backup`, on the oldest month."""
    await _stuck_since_february(db_session)
    steps = _steps(monkeypatch, tmp_path, copy=copy)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
        unclosed = await _unclosed(client)

    assert steps == ["copy:stuckmonths"]
    assert set((await _statuses(db_session)).values()) == {"open"}
    assert await _postings(db_session) == 0
    assert unclosed[0] == {"month_key": "2026-02", "reason": "no_backup", "currencies": []}
    assert [month["reason"] for month in unclosed[1:]] == [None, None]
    assert await _events(db_session) == []


async def test_while_an_update_is_in_flight_it_waits_and_closes_nothing(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.10 (d): the updater may still roll this code back, so the job asks again in five minutes."""
    await _stuck_since_february(db_session)
    steps = _steps(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_update_in_flight", lambda: True)
    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        before = datetime.now()
        await main._scheduled_close_past_months()
        again = scheduler.get_job("close_past_months")
        assert again is not None and again.func is main._scheduled_close_past_months
        assert again.trigger.run_date.replace(tzinfo=None) >= before + timedelta(minutes=5)
    finally:
        scheduler.shutdown(wait=False)

    assert steps == []
    assert set((await _statuses(db_session)).values()) == {"open"}
    assert await _outcome(db_session) is None


async def test_the_demo_does_nothing(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.10 (e): the demo's database is seeded again every night; it takes no copy and closes none."""
    await _stuck_since_february(db_session)
    steps = _steps(monkeypatch, tmp_path)
    monkeypatch.setattr(main, "_is_demo_subprocess", lambda: True)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()

    assert steps == []
    assert set((await _statuses(db_session)).values()) == {"open"}
    assert await _outcome(db_session) is None


async def test_the_running_month_and_a_month_not_recorded_are_never_closed(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.10 (f), 2.4: the plan is recorded through January only, so February's is not: the
    scheduled close records it first, and a close before it would get open rows afterwards. No
    copy, nothing closed, `not_recorded` on February -- and May, the running month, never."""
    await _stuck_since_february(db_session, recorded_through="2026-01")
    steps = _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
        unclosed = await _unclosed(client)

    assert steps == []
    assert set((await _statuses(db_session)).values()) == {"open"}
    assert unclosed[0] == {"month_key": "2026-02", "reason": "not_recorded", "currencies": []}


async def test_a_later_month_that_refuses_rolls_back_alone(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.10 (g): March spends dirham. February closes and stays closed, March is rolled back and
    named with its code, April waits behind it, and the run says one month closed."""
    await _stuck_since_february(db_session)
    await _dirham(db_session, date(2026, 3, 12))
    steps = _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
        unclosed = await _unclosed(client)

    assert steps[0] == "copy:stuckmonths"
    assert await _statuses(db_session) == {
        "2026-02": "closed", "2026-03": "open", "2026-04": "open", _RUNNING: "open",
    }
    assert unclosed == [
        {"month_key": "2026-03", "reason": "no_rate", "currencies": ["AED"]},
        {"month_key": "2026-04", "reason": None, "currencies": []},
    ]
    outcome = await _outcome(db_session)
    assert outcome is not None
    assert (outcome["closed"], outcome["first"], outcome["last"], outcome["stopped_at"]) == (
        1, "2026-02", "2026-02", "2026-03"
    )
    assert [detail["months"] for _kind, _event, detail in await _events(db_session)] == [1]


@pytest.mark.parametrize("restart", ["still_no_rate", "no_copy"])
async def test_a_restart_that_closes_nothing_keeps_the_notice_of_the_run_that_did(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, restart: str,
) -> None:
    """2.7 after a partial run: February closed and the run stopped at March. A start the next day
    closes nothing, March still without a rate or no copy made; the notice of February stays its
    fourteen days under the same id, so an acknowledgement of it holds, and the new stop is kept."""
    from app.services.alerts import _history_health_alerts

    await _stuck_since_february(db_session)
    await _dirham(db_session, date(2026, 3, 12))
    _steps(monkeypatch, tmp_path)
    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
    if restart == "no_copy":
        await db_session.delete(await db_session.get(Transaction, "txn_2186b_aed_2026-03-12"))
        await db_session.commit()
        _steps(monkeypatch, tmp_path, copy=None)
    with time_machine.travel("2026-05-16 12:00:00", tick=False):
        await main._scheduled_close_past_months()
    db_session.expire_all()

    with time_machine.travel("2026-05-28 12:00:00", tick=False):
        day_13 = await _history_health_alerts(db_session)
    with time_machine.travel("2026-05-30 12:00:00", tick=False):
        day_15 = await _history_health_alerts(db_session)

    told = [alert for alert in day_13 if alert.kind == "months_closed"]
    assert [(alert.id, alert.amount) for alert in told] == [("months_closed:2026-05-15T12:00:00", 1)]
    assert told[0].message is not None and "2026-02 to 2026-02" in told[0].message
    assert [alert for alert in day_15 if alert.kind == "months_closed"] == []
    outcome = await _outcome(db_session)
    assert outcome is not None
    assert (outcome["stopped_at"], outcome["reason"]) == (
        ("2026-03", "no_rate") if restart == "still_no_rate" else ("2026-03", "no_backup")
    )
    assert await _statuses(db_session) == {
        "2026-02": "closed", "2026-03": "open", "2026-04": "open", _RUNNING: "open",
    }


async def test_a_close_that_leaves_a_row_open_is_named_a_fault(
    client: AsyncClient, db_session: AsyncSession, own_session: None,
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """2.4: February's close is made to miss a row; it refuses (`left_open`, #2186 part 1), is
    rolled back, and the endpoint names that reason for February."""
    await _stuck_since_february(db_session)
    db_session.add(Category(id="cat_2186b_gifts", name="Gifts", monthly_budget=0.0))
    await db_session.flush()
    db_session.add(
        BudgetEnvelope(
            id="env_2186b_gifts", month_key="2026-02", category_id="cat_2186b_gifts",
            opening_balance=0.0, budgeted_amount=25.0, spent_amount=0.0, rollover_in=0.0,
            rollover_out=0.0, closing_balance=25.0, status="open",
        )
    )
    await db_session.commit()
    real = budget_envelopes.preview_month_close

    async def preview(db: AsyncSession, *, month_key: str, carry_deficit: bool) -> budget_envelopes.ClosePreview:
        full = await real(db, month_key=month_key, carry_deficit=carry_deficit)
        return replace(full, items=[i for i in full.items if i.category_id != "cat_2186b_gifts"])

    monkeypatch.setattr(budget_envelopes, "preview_month_close", preview)
    _steps(monkeypatch, tmp_path)

    with time_machine.travel(_TODAY, tick=False):
        await main._scheduled_close_past_months()
        unclosed = await _unclosed(client)

    assert set((await _statuses(db_session)).values()) == {"open"}
    assert unclosed[0] == {"month_key": "2026-02", "reason": "left_open", "currencies": []}


async def test_a_start_closes_an_old_backlog_and_the_month_that_just_ended_in_one_run(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """2.2: February is stuck, March closed, April has just ended. The start's routine close
    records April and hands the months to the catch-up instead of failing behind February (it
    logged `Envelope auto-close failed.`); the catch-up then closes February and April in one run,
    after one copy."""
    await _stuck_since_february(db_session, recorded_through="2026-03")
    for month in ("2026-03", "2026-04", _RUNNING):
        row = await db_session.get(BudgetEnvelope, f"env_2186b_{month}")
        assert row is not None
        if month == "2026-03":
            row.status = "closed"
        else:
            await db_session.delete(row)
    await db_session.commit()
    steps = _steps(monkeypatch, tmp_path)
    caplog.set_level(logging.INFO, logger="app.main")

    with time_machine.travel("2026-05-02 12:00:00", tick=False):
        await main._scheduled_envelope_close()
        handed_over = await _statuses(db_session)
        await main._scheduled_close_past_months()

    assert handed_over == {"2026-02": "open", "2026-03": "closed", "2026-04": "open"}
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert steps == ["copy:stuckmonths", "close:2026-02", "close:2026-04"]
    # May's row is April's carry, written while May runs (#1655).
    assert await _statuses(db_session) == {
        "2026-02": "closed", "2026-03": "closed", "2026-04": "closed", _RUNNING: "open",
    }


async def test_the_firsts_run_behind_an_older_open_month_logs_info_and_schedules_the_catch_up(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """2.2: on the 1st the scheduler runs, so the catch-up is scheduled at once; the run logs one
    info line naming the months, never an exception."""
    await _stuck_since_february(db_session, recorded_through="2026-03")
    steps = _steps(monkeypatch, tmp_path)
    caplog.set_level(logging.INFO, logger="app.main")
    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        with time_machine.travel("2026-05-01 12:00:00", tick=False):
            await main._scheduled_envelope_close()
        job = scheduler.get_job("close_past_months")
        assert job is not None and job.func is main._scheduled_close_past_months
    finally:
        scheduler.shutdown(wait=False)

    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    told = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO and "2026-02" in r.getMessage()]
    assert len(told) == 1, told
    assert steps == []


async def test_the_catch_up_is_registered_once_two_minutes_after_the_scheduler_starts() -> None:
    """2.1: after `scheduler.start()`, a one-shot date trigger at start + 120 s, `close_past_months`."""
    source = inspect.getsource(main)
    lifespan = source[source.index("async def lifespan(") :]
    call = lifespan.index("_schedule_close_past_months(datetime.now() + timedelta(seconds=120))")
    assert lifespan.index("scheduler.start()") < lifespan.index("_active_scheduler = scheduler") < call


async def test_the_catch_up_job_is_one_date_trigger_on_the_running_scheduler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2.1: what the start registers -- one job, `close_past_months`, a date trigger -- and nothing
    before the scheduler runs."""
    from apscheduler.triggers.date import DateTrigger

    monkeypatch.setattr(main, "_active_scheduler", None)
    main._schedule_close_past_months(datetime.now())
    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        main._schedule_close_past_months(datetime.now() + timedelta(seconds=120))
        main._schedule_close_past_months(datetime.now() + timedelta(seconds=120))
        (job,) = scheduler.get_jobs()
    finally:
        scheduler.shutdown(wait=False)
    assert (job.id, job.func, type(job.trigger)) == (
        "close_past_months", main._scheduled_close_past_months, DateTrigger
    )
