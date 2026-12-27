"""#1123 — one clock offset per instance: derived from INSTANCE_ID, applied to every cron job,
carried as jitter by every interval job, backward for the one job that keys on the day.

What is measured on the trigger: the next fire time of `cron_at` for the shapes the table uses
(daily, weekly, monthly, and the backward snapshot). What is measured on the registration: by the
source of `app.main`, that no job is registered around the helper — the check that keeps a job
added next month inside the offset, the way `check_ci_shards.py` keeps a shard inside its count.

#1631 — and that job keys on Amsterdam's day, so it runs on Amsterdam's clock: measured on a host
whose zone is UTC, asking for the next run after 23:30 UTC.

#1648 — the month close takes the month before Amsterdam's, so it runs on Amsterdam's 1st too:
measured on hosts in Istanbul and Tokyo, with the trigger evaluated from the lifespan's source
and the month it hands `close_month` read at the moment it fires.
"""

from __future__ import annotations

import ast
import inspect
import zlib
from collections import Counter
from datetime import UTC, date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import time_machine
from apscheduler.triggers.cron import CronTrigger

from app.core.schedule_offset import (
    MAX_OFFSET_MINUTES,
    cron_at,
    instance_offset_minutes,
    interval_phase_seconds,
    jitter_seconds,
)
from app.core.timezone import local_tz, today_local

KLANT37 = zlib.crc32(b"klant37") % MAX_OFFSET_MINUTES


def _next(trigger, *, after: datetime) -> datetime:
    fired = trigger.get_next_fire_time(None, after)
    assert fired is not None
    return fired


# ── the offset ────────────────────────────────────────────────────────────────────────────────


def test_a_self_hosted_box_keeps_offset_zero() -> None:
    assert instance_offset_minutes("", None) == 0


def test_the_offset_is_derived_from_the_name_and_stable() -> None:
    assert 0 <= KLANT37 < MAX_OFFSET_MINUTES
    assert instance_offset_minutes("klant37", None) == KLANT37
    assert instance_offset_minutes("klant37", None) == instance_offset_minutes("klant37", None)


def test_two_names_two_offsets() -> None:
    names = ["klant37", "klant38", "klant39", "klant40", "klant41"]
    offsets = {instance_offset_minutes(n, None) for n in names}
    assert len(offsets) > 1  # five names cannot all land on one minute unless the hash is broken


def test_an_explicit_offset_wins_over_the_name() -> None:
    assert instance_offset_minutes("klant37", 7) == 7
    assert instance_offset_minutes("", 7) == 7


@pytest.mark.parametrize("bad", [-1, 60, 90])
def test_an_explicit_offset_outside_the_hour_is_refused(bad: int) -> None:
    with pytest.raises(ValueError, match="0..59"):
        instance_offset_minutes("klant37", bad)


def test_jitter_is_the_offset_in_seconds() -> None:
    assert jitter_seconds(0) == 0
    assert jitter_seconds(KLANT37) == KLANT37 * 60


# ── the triggers ──────────────────────────────────────────────────────────────────────────────

AFTER = datetime(2026, 9, 14, 0, 0, tzinfo=UTC)


def test_the_report_send_moves_from_08_10_to_08_10_plus_n() -> None:
    fired = _next(cron_at(8, 10, offset=KLANT37, timezone="UTC"), after=AFTER)
    assert (fired.hour, fired.minute) == divmod(8 * 60 + 10 + KLANT37, 60)


def test_offset_zero_is_the_old_time() -> None:
    fired = _next(cron_at(8, 10, offset=0, timezone="UTC"), after=AFTER)
    assert (fired.hour, fired.minute) == (8, 10)


def test_the_backup_at_02_30_moves_forward() -> None:
    fired = _next(cron_at(2, 30, offset=KLANT37, timezone="UTC"), after=AFTER)
    assert (fired.hour, fired.minute) == divmod(2 * 60 + 30 + KLANT37, 60)


def test_the_hour_overflows_within_the_day() -> None:
    fired = _next(cron_at(3, 55, offset=29, timezone="UTC"), after=AFTER)
    assert (fired.hour, fired.minute) == (4, 24)


def test_the_net_worth_snapshot_moves_backward_and_stays_on_its_day() -> None:
    fired = _next(cron_at(23, 55, offset=KLANT37, backward=True, timezone="UTC"), after=AFTER)
    assert fired.date() == AFTER.date()
    assert (fired.hour, fired.minute) == divmod(23 * 60 + 55 - KLANT37, 60)


def test_a_forward_crossing_of_midnight_is_refused_not_shifted_a_day() -> None:
    with pytest.raises(ValueError, match="cross midnight"):
        cron_at(23, 50, offset=20)


def test_the_monthly_close_on_the_first_stays_on_the_first() -> None:
    fired = _next(cron_at(0, 30, offset=29, day=1, timezone="UTC"), after=AFTER)
    assert fired.day == 1
    assert (fired.hour, fired.minute) == (0, 59)


def test_the_weekly_field_survives_the_shift() -> None:
    fired = _next(cron_at(3, 0, offset=KLANT37, day_of_week="sun", timezone="UTC"), after=AFTER)
    assert fired.weekday() == 6
    assert (fired.hour, fired.minute) == divmod(3 * 60 + KLANT37, 60)


# ── the snapshot runs on Amsterdam's clock (#1631) ────────────────────────────────────────────


@pytest.fixture
def utc_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """The host's zone is Etc/UTC, the default of many a VPS image. A `CronTrigger` built without a
    zone reads it itself (`tzlocal`), whatever zone the scheduler was given."""
    monkeypatch.setattr("apscheduler.triggers.cron.get_localzone", lambda: ZoneInfo("Etc/UTC"))


@pytest.mark.parametrize(
    ("host_clock", "expected_run", "stamped_day"),
    [
        # Summer, CEST: 23:30 UTC on the 25th is already 01:30 on the 26th in Amsterdam.
        (
            datetime(2026, 9, 25, 23, 30, tzinfo=UTC),
            datetime(2026, 9, 26, 21, 55, tzinfo=UTC),
            date(2026, 9, 26),
        ),
        # Winter, CET: 23:30 UTC on the 15th is 00:30 on the 16th in Amsterdam.
        (
            datetime(2026, 12, 15, 23, 30, tzinfo=UTC),
            datetime(2026, 12, 16, 22, 55, tzinfo=UTC),
            date(2026, 12, 16),
        ),
    ],
)
def test_on_a_utc_host_the_snapshot_runs_at_23_55_in_amsterdam(
    utc_host: None, host_clock: datetime, expected_run: datetime, stamped_day: date
) -> None:
    """On the host's clock the next run was 23:55 UTC, already the NEXT day in Amsterdam, and
    `record_net_worth_snapshot` keys its row on `today_local()`: every row held the previous day's
    close and no day received its own."""
    fired = _next(cron_at(23, 55, offset=0, backward=True), after=host_clock)

    assert fired == expected_run
    local = fired.astimezone(local_tz())
    assert (local.hour, local.minute) == (23, 55)
    with time_machine.travel(fired, tick=False):
        assert today_local() == stamped_day  # the day that is closing, not the one after it


def test_the_backward_offset_is_counted_on_amsterdams_clock(utc_host: None) -> None:
    """A Balance Cloud instance runs the snapshot at 23:55 − n in Amsterdam, not on the host."""
    fired = _next(cron_at(23, 55, offset=KLANT37, backward=True), after=AFTER).astimezone(local_tz())
    assert fired.date() == AFTER.date()
    assert (fired.hour, fired.minute) == divmod(23 * 60 + 55 - KLANT37, 60)


# ── the month close runs on Amsterdam's 1st (#1648) ───────────────────────────────────────────


def _registered_close_trigger(offset: int) -> CronTrigger:
    """The trigger `main.py` registers the month close with, on an instance with this offset.

    The scheduler exists only inside the lifespan, which no test runs, so the registration is read
    from the lifespan's syntax tree, the way `test_sync_interval_after_restart.py` reads the sync
    job: the lifespan's own `_cron` is defined over `offset`, and the trigger's expression is
    evaluated beside it in `app.main`'s namespace. The trigger is measured, not its spelling.
    """
    import app.main as main

    tree = ast.parse(inspect.getsource(main))
    namespace = {**vars(main), "offset": offset}
    (helper,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "_cron"
    ]
    exec(compile(ast.Module(body=[helper], type_ignores=[]), "<lifespan>", "exec"), namespace)
    (registration,) = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and getattr(node.func, "attr", None) == "add_job"
        and any(
            kw.arg == "id"
            and isinstance(kw.value, ast.Constant)
            and kw.value.value == "monthly_envelope_close"
            for kw in node.keywords
        )
    ]
    trigger = next(kw.value for kw in registration.keywords if kw.arg == "trigger")
    return eval(compile(ast.Expression(trigger), "<lifespan>", "eval"), namespace)


@pytest.mark.asyncio
@pytest.mark.parametrize("offset", [0, MAX_OFFSET_MINUTES - 1])
@pytest.mark.parametrize(
    ("host_zone", "host_clock", "first_of_the_month", "month_that_ended"),
    [
        # Summer, CEST: Istanbul is an hour ahead, so 00:30 there on 1 October was 23:30 on
        # 30 September in Amsterdam.
        (
            "Europe/Istanbul",
            datetime(2026, 9, 15, 12, 0, tzinfo=UTC),
            date(2026, 10, 1),
            "2026-09",
        ),
        # Winter, CET, across the year: Tokyo is eight hours ahead, so 00:30 there on 1 January
        # was the afternoon of 31 December in Amsterdam.
        (
            "Asia/Tokyo",
            datetime(2026, 12, 15, 12, 0, tzinfo=UTC),
            date(2027, 1, 1),
            "2026-12",
        ),
    ],
)
async def test_on_a_host_ahead_of_amsterdam_the_close_runs_on_the_first_there(
    monkeypatch: pytest.MonkeyPatch,
    own_session: None,
    host_zone: str,
    host_clock: datetime,
    first_of_the_month: date,
    month_that_ended: str,
    offset: int,
) -> None:
    """On the host's clock the close fired while Amsterdam was still on the month's last day:
    `today_local()` read that month, the close took the one before it, and the month that had just
    ended stayed open until a restart or the next 1st. A Balance Cloud offset keeps it on the 1st
    as well."""
    import app.main as main

    monkeypatch.setattr("apscheduler.triggers.cron.get_localzone", lambda: ZoneInfo(host_zone))
    fired = _next(_registered_close_trigger(offset), after=host_clock).astimezone(local_tz())

    assert fired.date() == first_of_the_month
    assert (fired.hour, fired.minute) == (0, 30 + offset)

    closed: list[str] = []

    async def _close_month(db: object, *, month_key: str, carry_deficit: bool) -> SimpleNamespace:
        closed.append(month_key)
        return SimpleNamespace(closed_count=0)

    async def _nothing_caught_up(db: object) -> list[str]:
        return []

    async def _none_older_open(db: object) -> None:
        return None

    # The month it closes, read where the close hands it over; what the close then does is pinned
    # by test_the_close_nobody_presses.py. With no month caught up: a marker an earlier test left in
    # the shared database would add the months it records (#1658), which
    # test_the_close_takes_the_months_the_recording_caught_up.py pins. And none older open: a row
    # left there would hand the months to the catch-up close (#2186), which
    # test_an_update_closes_the_stuck_months.py pins.
    monkeypatch.setattr(
        "app.services.budget_envelopes.record_the_month_that_ended", _nothing_caught_up
    )
    monkeypatch.setattr("app.services.budget_envelopes.oldest_open_month", _none_older_open)
    monkeypatch.setattr("app.services.budget_envelopes.close_month", _close_month)
    with time_machine.travel(fired, tick=False):
        await main._scheduled_envelope_close()

    assert closed == [month_that_ended]


# ── the registration ──────────────────────────────────────────────────────────────────────────


def test_every_scheduled_job_goes_through_the_helper() -> None:
    """A job registered around the helper would run on the shared clock again; the source says no."""
    import app.main as main

    source = inspect.getsource(main)
    assert "trigger=CronTrigger(" not in source
    # 22 since the activity log (19 September 2026): its nightly prune is the twenty-second;
    # 23 since the weekly disk-retention prune (#1110, 20 September 2026); 24 since the nightly
    # category proposals (#1310, 23 September 2026), which run only when the reader opted in;
    # 25 since the waitlist's daily terms (#2080, 5 October 2026), which run only on the landing.
    assert source.count("trigger=_cron(") == 25
    assert "cron_at(23, 55, offset=offset, backward=True)" in source
    assert source.count("IntervalTrigger(") == source.count("jitter=jitter_seconds(")
    # sync, crypto fx, crypto wallet, the hourly job-arming re-check, and the sync reschedule
    assert source.count("IntervalTrigger(") == 5


class TestIntervalPhase:
    """`interval_phase_seconds` — the spread for the bank sync, which is not a cron job.

    The owner's point of 17 September 2026: with a thousand instances they must not all hit
    Enable Banking at once. The thirty-minute cron offset cannot do it — thirty buckets for a
    thousand instances — and the sync has a whole interval to spread over.
    """

    def test_a_self_hosted_box_has_no_phase(self) -> None:
        """An empty INSTANCE_ID means one machine, and one machine collides with nobody: it keeps
        every sync moment it has today."""
        assert interval_phase_seconds("", 4) == 0

    def test_the_phase_stays_inside_the_interval(self) -> None:
        """A phase at or past the interval would delay the first run by more than the promise the
        word 'overdue' makes."""
        for name in ("a", "balance-cloud-00042", "x" * 200):
            assert 0 <= interval_phase_seconds(name, 4) < 4 * 3600

    def test_the_phase_is_stable_across_restarts(self) -> None:
        """Derived, not drawn: a customer keeps the same minute every day, which is the whole
        reason this is a crc and not `random`."""
        assert interval_phase_seconds("balance-cloud-00042", 4) == interval_phase_seconds("balance-cloud-00042", 4)

    def test_a_sub_hour_interval_still_yields_a_usable_span(self) -> None:
        """`SYNC_INTERVAL_HOURS` is typed as a float and the guard is `max(1, ...)`, so no interval
        can make the modulus zero."""
        assert 0 <= interval_phase_seconds("balance-cloud-00042", 0.0) < 2

    def test_a_thousand_instances_do_not_land_on_one_second(self) -> None:
        """THE MEASUREMENT THE CHANGE WAS MADE FOR, as an assertion rather than a claim: the
        overdue branch of `sync_first_run` puts every restarted instance at `now + 60s + spread`.
        With the thirty-minute offset that is 43 of 1000 on the same second; the numbers below are
        what the interval phase measures, and they are asserted loosely enough that a different
        crc distribution does not make this brittle and tightly enough that a regression to
        bucketing fails it.
        """
        ids = [f"balance-cloud-{i:05d}" for i in range(1000)]
        phases = [interval_phase_seconds(i, 4) for i in ids]
        busiest_second = max(Counter(phases).values())
        ordered = sorted(phases)
        busiest_minute = max(
            sum(1 for later in ordered[i:] if later < moment + 60) for i, moment in enumerate(ordered)
        )
        assert busiest_second <= 5, f"{busiest_second} instances on one second"
        assert busiest_minute <= 30, f"{busiest_minute} instances in one minute"
        assert len(set(phases)) > 900, f"only {len(set(phases))} distinct moments"
