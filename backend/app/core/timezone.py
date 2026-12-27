"""Central timezone helpers.

All date-sensitive logic (snapshots, KPIs, period windows) uses the installation's timezone,
the `INSTALLATION_TIMEZONE` setting (#1799; Europe/Amsterdam until one is chosen, so an
installation from before it keeps its clock). Using naive ``date.today()`` or
``datetime.utcnow()`` can cause UTC-offset issues around midnight (a sync at 01:00 local time
would otherwise still be "yesterday").

THE ZONE IS READ, NOT HELD. A constant imported into another module keeps the zone of the moment
it was imported, so a change in Settings would reach no one until a restart. `local_tz()` reads
the setting on every call (a cached settings object and a cached `ZoneInfo`: a dictionary lookup).

Item 5.1.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.core.config import Settings, get_settings


def local_tz() -> ZoneInfo:
    """The installation's timezone (the `INSTALLATION_TIMEZONE` setting).

    Where the settings cannot be built at all — a script run on a machine without a `.env`, whose
    placeholder secret the settings refuse — the setting's default is the answer: a date needs no
    secret, and before the zone was a setting none of those scripts needed one.
    """
    try:
        return ZoneInfo(get_settings().INSTALLATION_TIMEZONE)
    except ValueError:  # pydantic's ValidationError: settings that cannot be built
        return ZoneInfo(Settings.model_fields["INSTALLATION_TIMEZONE"].default)


def now_local() -> datetime:
    """Current datetime in the installation's timezone (tz-aware)."""
    return datetime.now(tz=local_tz())


def now_utc() -> datetime:
    """Current UTC datetime as a **naive** value — the exact, non-deprecated replacement
    for ``datetime.utcnow()``. Naive on purpose: the audit/timestamp columns and their
    comparisons across the app are all naive UTC, so returning an aware value would break
    naive-vs-aware comparisons and change stored representations. Use for audit timestamps
    and column defaults; use ``now_local()``/``today_local()`` for date-sensitive logic."""
    return datetime.now(tz=UTC).replace(tzinfo=None)


def today_local() -> date:
    """Current date in the installation's timezone — use this instead of ``date.today()``."""
    return now_local().date()


def local_date_of(stamp: datetime) -> date:
    """The local calendar day a stored audit timestamp falls on.

    THE ONE CONVERSION THAT KEEPS GETTING RE-DERIVED. Every ``created_at``/``updated_at`` column
    in this app is naive UTC (``TimestampMixin``, ``now_utc`` above), while every date a reader
    sees — ``booking_date``, a period bound, a snapshot day — is a local date. Comparing the two
    means converting, and calling ``.date()`` on the naive value skips the conversion silently:
    a row written at 23:30 UTC on the 3rd was created on the **4th** in Amsterdam, so the
    bare ``.date()`` is a day early for every timestamp in the last one or two hours of UTC day.
    That is the same off-by-one this module was created to prevent, and it is invisible in any
    test whose fixtures sit in the middle of the day.

    A naive value is read as UTC, which is what the columns hold. An aware value is converted
    from whatever zone it carries, so passing one is not a silent no-op.
    """
    aware = stamp.replace(tzinfo=UTC) if stamp.tzinfo is None else stamp
    return aware.astimezone(local_tz()).date()
