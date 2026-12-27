"""One clock offset per instance, so N containers do not all start the same job at 08:10.

WHY (#1123). Every install runs the same scheduler table: six daily jobs between 08:00 and 08:30,
the report send at 08:10 starting a Chromium, the backup at 02:30, four prunes on Sunday night.
On one box that is fine. In Balance Cloud, N containers on one server share one wall clock, and at
08:10 N Chromiums start at once: the measured peak per pair is 547 MiB against 276–332 MiB at
rest, before the browser. The server that fits twenty at rest swaps at 08:10 — once a day, at the
hour a customer expects the report. The owner's decision of 13 September 2026: an offset per
instance, derived from its name so it is stable across restarts and a customer gets the report at
the same minute every day.

THE OFFSET is `crc32(INSTANCE_ID) % 30` minutes — thirty because the morning cluster spans
08:00–08:30 and the night cluster 03:00–03:55, and a spread wider than the cluster's own width
gains nothing. An explicit `SCHEDULE_OFFSET_MINUTES` overrides the derivation (a manual spread);
an empty `INSTANCE_ID` means offset 0, so a self-hosted box keeps every time it has today.

THE DATE BOUNDARY IS THE ONE THING THE OFFSET MAY NOT CROSS FORWARD. `daily_net_worth_snapshot`
runs at 23:55 and the snapshot carries the day as its key: shifted past midnight it would stamp
tomorrow. That job takes the offset BACKWARD (23:55 − n). `monthly_envelope_close` on the 1st at
00:30 + 29 stays on the 1st. No other job sits within thirty minutes of midnight; `cron_at` refuses
a forward crossing rather than letting a job silently move a day.

WHOSE MIDNIGHT (#1631). The day the snapshot keys on is `today_local()`'s, so a `backward` trigger
runs on that clock whatever zone the host is set to. It ran on the host's: a `CronTrigger` built
without a zone takes `tzlocal`'s, and the scheduler's own `timezone` never reaches a trigger
instance. On a UTC host 23:55 is already TOMORROW in Amsterdam (01:55 in summer, 00:55 in winter),
so every row held the previous day's close and no day received its own. `monthly_envelope_close`
takes the same zone (#1648): it closes the month before the one `today_local()` is in, and on a
host ahead of Amsterdam 00:30 on the host's 1st is still the last day of the month there.

EVERY JOB SINCE #1799. The installation has a timezone of its own now (`INSTALLATION_TIMEZONE`), and
a job whose DATES are counted in it while its HOUR came from the host's clock ran on two clocks at
once: the 08:10 report of a New York installation on a UTC box went out at 04:10 in New York. So
every trigger `cron_at` builds is on the installation's clock, `local_tz()`, unless a zone is
passed; a change of zone moves the running jobs (`main.reschedule_to_installation_zone`).
"""

from __future__ import annotations

import zlib

from apscheduler.triggers.cron import CronTrigger

from app.core.timezone import local_tz

MAX_OFFSET_MINUTES = 30


def instance_offset_minutes(instance_id: str, explicit: int | None) -> int:
    """The minutes every cron job on this instance is shifted by; 0 on a self-hosted box."""
    if explicit is not None:
        if not 0 <= explicit < 60:
            raise ValueError(f"SCHEDULE_OFFSET_MINUTES must be 0..59, got {explicit}")
        return explicit
    if not instance_id:
        return 0
    return zlib.crc32(instance_id.encode("utf-8")) % MAX_OFFSET_MINUTES


def cron_at(hour: int, minute: int, *, offset: int, backward: bool = False, **fields: object) -> CronTrigger:
    """A CronTrigger at hour:minute shifted by the instance offset, hour overflow included.

    `backward` is for the one job that must not cross midnight forward. A forward shift that
    would cross it is refused: a job that silently lands on the next day is the bug this exists
    to prevent, and none of the registered jobs sits within thirty minutes of midnight.

    Every trigger is on the installation's clock unless a `timezone` is passed (#1799): the hour a
    job runs at is the hour of the days `today_local()` counts, and for `backward` the midnight
    that job may not cross is the one `today_local()` turns its day at (#1631).
    """
    fields.setdefault("timezone", local_tz())
    total = hour * 60 + minute + (-offset if backward else offset)
    if total < 0:
        total += 24 * 60
    if total >= 24 * 60:
        raise ValueError(f"{hour:02d}:{minute:02d} + {offset} min would cross midnight; shift that job backward")
    return CronTrigger(hour=total // 60, minute=total % 60, **fields)


def jitter_seconds(offset: int) -> int:
    """The `jitter` for interval jobs: the same spread, in seconds, so the intervals de-align too."""
    return offset * 60


def interval_phase_seconds(instance_id: str, interval_hours: float) -> int:
    """Where inside a repeating interval THIS instance sits — 0..interval, stable across restarts.

    WHY THIS IS NOT `instance_offset_minutes`. That offset spans thirty minutes, which is the width
    of the morning cron cluster it was built for. The bank sync is not a cron job: it repeats every
    `SYNC_INTERVAL_HOURS`, so the room to spread it in is the whole interval — 240 minutes at the
    default of four hours, eight times what the offset uses.

    The overdue path is the one that clusters: a fleet restart makes every overdue instance fire
    `now + 1 min + spread`. Thirty buckets cannot separate a thousand instances however they are
    filled; 14400 can. The derivation is the same crc32 so it is stable across restarts — a customer
    keeps their minute — and an empty `INSTANCE_ID` is still 0, so a self-hosted box syncs exactly
    when it does today.
    """
    span = max(1, int(interval_hours * 3600))
    if not instance_id:
        return 0
    return zlib.crc32(instance_id.encode("utf-8")) % span
