"""A large debit is told once, also when the bank lists it late or the morning check was missed (#1973).

The check ran at 08:15 for yesterday's bookings alone. A debit the bank listed after it (the next
sync is at noon), one it dated a few days back, and every debit of a morning the box was down were
never told; and a booking that replaced a pending row a notice had named was told a second time. It
reads the last week now, from the first day it ever read, and keeps what it told in the database.
Its sentence names the counterparty or no one: without one it printed the bank's raw description,
IBAN, name and e-mail address included, where the help promises "not your transactions".

The real job runs on the test database; only the two senders are caught.
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.transaction import Transaction
from app.services import notification_channels as nc
from app.services import push_notifications

pytestmark = pytest.mark.asyncio

RAW = "SEPA Overboeking IBAN: NL91ABNA0417164300 Naam: J. Jansen Omschrijving: j.jansen@example.com"


@pytest.fixture
def told(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    bodies: list[str] = []

    async def _channels(_db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None) -> int:
        bodies.append(body)
        return 1

    async def _push(_db: AsyncSession, trigger: str, *, title: str, body: str, url: str = "/") -> tuple[int, int]:
        return 1, 1

    monkeypatch.setattr(nc, "dispatch_apprise_notification", _channels)
    monkeypatch.setattr(push_notifications, "send_push", _push)
    return bodies


async def _debit(db: AsyncSession, txn_id: str, days_ago: int, *, who: str | None = "Garage", **extra: object) -> None:
    if await db.get(Account, "acc_large") is None:
        db.add(
            Account(
                id="acc_large", iban="NL91LARGE0000001", name="Betaalrekening", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True,
            )
        )
    day = today_local() - timedelta(days=days_ago)
    db.add(
        Transaction(
            id=txn_id, account_id="acc_large", booking_date=day, value_date=day, amount=-900.0,
            currency="EUR", counterparty_name=who, description=RAW, is_internal_transfer=False, **extra,
        )
    )
    await db.commit()


async def _checked_since(db: AsyncSession, days_ago: int) -> None:
    """As if the check had been running since that day."""
    since = (today_local() - timedelta(days=days_ago)).isoformat()
    db.add(AppSetting(key="alerts.large_debits_told", value=json.dumps({"since": since, "told": {}})))
    await db.commit()


def _days_ago(days: int) -> str:
    return str(today_local() - timedelta(days=days))


async def test_a_debit_is_told_once(db_session: AsyncSession, own_session: None, told: list[str]) -> None:
    await _debit(db_session, "t_once", 1)

    await main._scheduled_large_debit_check()
    await main._scheduled_large_debit_check()

    assert told == [f"Garage: €900.00 on {_days_ago(1)}"]


async def test_a_debit_listed_late_or_on_a_missed_morning_is_told(
    db_session: AsyncSession, own_session: None, told: list[str]
) -> None:
    await _checked_since(db_session, 30)
    await _debit(db_session, "t_late", 3)
    await _debit(db_session, "t_missed", 6)
    await _debit(db_session, "t_too_old", 9)

    await main._scheduled_large_debit_check()

    assert sorted(told) == sorted([f"Garage: €900.00 on {_days_ago(3)}", f"Garage: €900.00 on {_days_ago(6)}"])


async def test_the_first_run_reads_yesterday_only(db_session: AsyncSession, own_session: None, told: list[str]) -> None:
    """What the check that ran before this one already told is not told again."""
    await _debit(db_session, "t_yesterday", 1)
    await _debit(db_session, "t_before", 3)

    await main._scheduled_large_debit_check()

    assert told == [f"Garage: €900.00 on {_days_ago(1)}"]


async def test_a_booking_that_replaced_a_told_pending_row_is_not_told_again(
    db_session: AsyncSession, own_session: None, told: list[str]
) -> None:
    await _debit(db_session, "t_pending", 1, raw_payload={"status": "PDNG"})
    await main._scheduled_large_debit_check()
    assert len(told) == 1

    await _debit(db_session, "t_booked", 1)
    pending = await db_session.get(Transaction, "t_pending")
    assert pending is not None
    pending.duplicate_of_id = "t_booked"
    await db_session.commit()
    await main._scheduled_large_debit_check()

    assert len(told) == 1, told


async def test_a_booking_dated_after_its_told_pending_row_stays_told_once_that_row_is_a_week_old(
    db_session: AsyncSession, own_session: None, told: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A card payment made on a Friday is booked on the Monday. The told pending row's mark was
    forgotten a week after its own day, at the next notice; the booking, three days younger and
    still inside the week, was then told a second time."""

    async def morning(days_ago: int) -> None:
        monkeypatch.setattr(main, "today_local", lambda: today_local() - timedelta(days=days_ago))
        await main._scheduled_large_debit_check()

    await _debit(db_session, "t_pending", 12, raw_payload={"status": "PDNG"})
    await morning(11)
    await _debit(db_session, "t_booked", 9)
    pending = await db_session.get(Transaction, "t_pending")
    assert pending is not None
    pending.duplicate_of_id = "t_booked"
    await db_session.commit()
    await morning(8)
    await _debit(db_session, "t_other", 5)
    await morning(4)
    await morning(3)

    assert told == [f"Garage: €900.00 on {_days_ago(12)}", f"Garage: €900.00 on {_days_ago(5)}"]


async def test_without_a_counterparty_no_description_leaves(
    db_session: AsyncSession, own_session: None, told: list[str]
) -> None:
    await _debit(db_session, "t_nameless", 1, who=None)

    await main._scheduled_large_debit_check()

    assert told == [f"€900.00 on {_days_ago(1)}"]
    assert all(part not in told[0] for part in ("NL91", "Jansen", "@", "SEPA"))
