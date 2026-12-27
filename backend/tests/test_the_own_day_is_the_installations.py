"""A daily balance row is measured on its own day when it was written before that day ended in the
installation's time zone (#1983).

`_first_measured` counted a row as written on its own day when `created_at`, naive UTC, lay before
22:00 UTC of that day: local midnight in an Amsterdam summer, 23:00 in its winter. The nightly
writer runs at 23:55 local time, so from the last Sunday of October no row it wrote counted, and an
account the bank sends no bookings for started on no measured day at all. And since the zone is a
setting (#1799), 22:00 UTC is mid-afternoon in New York.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_db_overrides
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.services import net_worth_history

pytestmark = pytest.mark.asyncio


@contextmanager
def _zone(name: str) -> Iterator[None]:
    """An installation in `name`, the way the settings layer loads one."""
    apply_db_overrides({"INSTALLATION_TIMEZONE": name})
    try:
        yield
    finally:
        apply_db_overrides({})


async def _written(db: AsyncSession, rows: dict[str, tuple[date, datetime]]) -> None:
    """One account per entry, with one daily row: (its day, when it was written, in naive UTC)."""
    for n, account_id in enumerate(rows):
        db.add(Account(id=account_id, iban=f"NL00OWND{n:010d}", name=account_id,
                       balance=100.0, currency="EUR", is_active=True, is_manual=False,
                       is_own_account=True, balance_source="provider"))
    await db.flush()
    db.add_all(
        AccountBalanceSnapshot(account_id=account_id, snapshot_date=day, balance=100.0, created_at=stamp)
        for account_id, (day, stamp) in rows.items()
    )
    await db.commit()


async def test_the_nightly_row_of_a_winter_day_is_measured_on_that_day(db_session: AsyncSession) -> None:
    """23:55 on 15 January in Amsterdam is 22:55 UTC: written on the 15th, so measured on the 15th."""
    await _written(db_session, {"acc_winter": (date(2026, 1, 15), datetime(2026, 1, 15, 22, 55))})

    with _zone("Europe/Amsterdam"):
        assert await net_worth_history._first_measured(db_session) == {"acc_winter": date(2026, 1, 15)}


async def test_a_row_written_after_its_midnight_is_no_measurement(db_session: AsyncSession) -> None:
    """A row written once its day was over is the backfill's walk: 00:30 on the 16th in Amsterdam,
    summer (22:30 UTC) and winter (23:30 UTC). The summer night's 23:55 (21:55 UTC) is measured."""
    await _written(
        db_session,
        {
            "acc_summer_late": (date(2026, 7, 15), datetime(2026, 7, 15, 22, 30)),
            "acc_winter_late": (date(2026, 1, 15), datetime(2026, 1, 15, 23, 30)),
            "acc_summer": (date(2026, 7, 15), datetime(2026, 7, 15, 21, 55)),
        },
    )

    with _zone("Europe/Amsterdam"):
        assert await net_worth_history._first_measured(db_session) == {"acc_summer": date(2026, 7, 15)}


async def test_the_day_ends_at_the_installations_midnight(db_session: AsyncSession) -> None:
    """The same two rows in two zones. 04:55 UTC on 16 January is 23:55 on the 15th in New York and
    05:55 on the 16th in Amsterdam; 05:30 UTC is past midnight in both."""
    await _written(
        db_session,
        {
            "acc_before_midnight": (date(2026, 1, 15), datetime(2026, 1, 16, 4, 55)),
            "acc_after_midnight": (date(2026, 1, 15), datetime(2026, 1, 16, 5, 30)),
        },
    )

    with _zone("America/New_York"):
        assert await net_worth_history._first_measured(db_session) == {
            "acc_before_midnight": date(2026, 1, 15)
        }
    with _zone("Europe/Amsterdam"):
        assert await net_worth_history._first_measured(db_session) == {}


async def test_the_first_day_measured_is_the_earliest_and_ids_narrow_it(db_session: AsyncSession) -> None:
    """Of an account's rows, the earliest day measured is its first; a backfilled day before it is
    not. `ids` keeps the accounts named."""
    await _written(db_session, {"acc_other": (date(2026, 3, 1), datetime(2026, 3, 1, 12))})
    db_session.add(Account(id="acc_many", iban="NL00OWND0000000099", name="Many", balance=100.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                           balance_source="provider"))
    await db_session.flush()
    db_session.add_all(
        AccountBalanceSnapshot(account_id="acc_many", snapshot_date=day, balance=100.0, created_at=stamp)
        for day, stamp in (
            (date(2026, 2, 1), datetime(2026, 2, 12, 9)),
            (date(2026, 2, 10), datetime(2026, 2, 10, 22, 55)),
            (date(2026, 2, 11), datetime(2026, 2, 11, 22, 55)),
        )
    )
    await db_session.commit()

    with _zone("Europe/Amsterdam"):
        assert await net_worth_history._first_measured(db_session, ["acc_many"]) == {
            "acc_many": date(2026, 2, 10)
        }
