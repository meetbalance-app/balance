"""Audit 13 (TIME-3): a subscription the reader marked Canceled (or Paused) is still set aside and announced.

The subscription drawer lets the reader set a status: Active, Pending cancel, Paused, Canceled
(`subscription-profile-drawer.tsx`). The status is read in exactly two places -- the cancel-by
alert and `notice_warning_days` skip a profile that is not active (#2060). Everything that books the
next charge ahead ignores it: Safe to spend keeps the next charge in `upcoming_bills` (less room to
spend), and the daily upcoming-bill alert still says the charge books in two days, for a
subscription the reader told the app was canceled. Detection only notices on its own after a whole
missed cadence (a month here, a year for a yearly plan).
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.subscription_profile import SubscriptionProfile
from app.services import alerts
from app.services.recurring_expenses import _refresh_flags, invalidate_recurring_cache
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

_IBAN = "NL11FLIX0000000013"
_TODAY = date(2026, 8, 10)  # charges on the 12th: the next one is due in two days


async def _netflix(db: AsyncSession, status: str) -> None:
    account = _account("acc_a13_cancel", "NL91SUBS0000000013")
    db.add(account)
    for idx, month in enumerate([4, 5, 6, 7], start=1):
        db.add(
            _txn(
                f"tx_a13_cancel_{idx}",
                account_id=account.id,
                amount=-15.99,
                booking_date=date(2026, month, 12),
                counterparty_name="Netflix.com Amsterdam B.V.",
                counterparty_iban=_IBAN,
                description="Netflix monthly",
            )
        )
    await db.commit()
    await _refresh_flags(db, reference=_TODAY)
    db.add(SubscriptionProfile(key_kind="iban", key_value=_IBAN, status=status, billing_cycle="monthly"))
    await db.commit()
    invalidate_recurring_cache()


@pytest.mark.parametrize("status", ["canceled", "paused"])
async def test_a_canceled_subscription_is_not_announced_as_booking_in_two_days(
    db_session: AsyncSession, status: str
) -> None:
    await _netflix(db_session, status)

    announced = [a for a in await alerts.upcoming_bill_alerts(db_session, _TODAY) if "FLIX" in a.id.upper()]

    assert announced == [], (
        f"the reader set Netflix to {status!r}, yet the upcoming-bill alert still says it books on "
        f"{announced[0].deadline if announced else None} ({announced[0].amount if announced else None})"
    )


@pytest.mark.parametrize("status", ["canceled", "paused"])
async def test_a_canceled_subscription_is_not_set_aside_in_safe_to_spend(
    client: AsyncClient, db_session: AsyncSession, status: str
) -> None:
    await _netflix(db_session, status)

    with time_machine.travel("2026-08-10 12:00:00", tick=False):
        response = await client.get("/api/v1/dashboard/safe-to-spend")
    assert response.status_code == 200, response.text
    body = response.json()
    netflix = [b for b in body["bills"] if "netflix" in (b["label"] or "").lower()]

    assert netflix == [], (
        f"the reader set Netflix to {status!r}, yet Safe to spend still sets aside "
        f"{[(b['expected_date'], b['amount']) for b in netflix]} (upcoming_bills={body['upcoming_bills']})"
    )


# ── Beyond the repro: every place that sets the bill aside, and the reader's word against the bank's ──

from datetime import datetime  # noqa: E402 — imported beside the tests that use it, below the first section

from sqlalchemy import update  # noqa: E402 — imported beside the tests that use it, below the first section

from app.models.transaction import Transaction  # noqa: E402 — imported beside the tests that use it, below the first section
from app.services import assistant, budget_planned  # noqa: E402 — imported beside the tests that use it, below the first section


async def _filed_as_subscription(db: AsyncSession) -> None:
    await db.execute(
        update(Transaction).where(Transaction.id.like("tx_a13_cancel_%")).values(category_id="cat_entertainment")
    )
    await db.commit()
    invalidate_recurring_cache()


@pytest.mark.parametrize("status", ["canceled", "paused"])
async def test_the_forecast_the_copilot_and_the_envelope_leave_it_out(
    client: AsyncClient, db_session: AsyncSession, status: str
) -> None:
    await _netflix(db_session, status)
    await _filed_as_subscription(db_session)

    with time_machine.travel("2026-08-10 12:00:00", tick=False):
        forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    assert [u for u in forecast["upcoming_recurring"] if "netflix" in (u["label"] or "").lower()] == []

    bills = await assistant._projected_bills(db_session, today=_TODAY, until=date(2026, 8, 31))
    assert [bill.label for bill, _ in bills if "netflix" in (bill.label or "").lower()] == []

    planned = await budget_planned.planned_for_month(
        db_session, month_key="2026-08", category_ids=["cat_entertainment"], today=_TODAY
    )
    assert "cat_entertainment" not in planned or planned["cat_entertainment"].count == 0


@pytest.mark.parametrize("status", ["active", "pending_cancel"])
async def test_a_bill_that_still_charges_is_still_set_aside(
    client: AsyncClient, db_session: AsyncSession, status: str
) -> None:
    """A pending cancellation charges until its contract ends: it stays, as an active one does."""
    await _netflix(db_session, status)
    await _filed_as_subscription(db_session)

    announced = [a for a in await alerts.upcoming_bill_alerts(db_session, _TODAY) if "FLIX" in a.id.upper()]
    assert len(announced) == 1
    with time_machine.travel("2026-08-10 12:00:00", tick=False):
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [b["expected_date"] for b in body["bills"] if "netflix" in (b["label"] or "").lower()] == ["2026-08-12"]
    planned = await budget_planned.planned_for_month(
        db_session, month_key="2026-08", category_ids=["cat_entertainment"], today=_TODAY
    )
    assert planned["cat_entertainment"].count == 1


async def test_a_charge_booked_after_the_reader_canceled_brings_the_bill_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The cancellation did not take: the bank booked July's charge after the reader said Canceled on
    1 July. The bank's word is the later one, so August's charge is set aside and announced again."""
    await _netflix(db_session, "canceled")
    await db_session.execute(
        update(SubscriptionProfile)
        .where(SubscriptionProfile.key_value == _IBAN)
        .values(updated_at=datetime(2026, 7, 1, 9, 0))
    )
    await db_session.commit()
    invalidate_recurring_cache()

    announced = [a for a in await alerts.upcoming_bill_alerts(db_session, _TODAY) if "FLIX" in a.id.upper()]
    assert len(announced) == 1
    with time_machine.travel("2026-08-10 12:00:00", tick=False):
        body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert [b["expected_date"] for b in body["bills"] if "netflix" in (b["label"] or "").lower()] == ["2026-08-12"]


async def test_the_day_of_the_last_charge_is_still_the_readers(db_session: AsyncSession) -> None:
    """Canceled on the day of the last charge (the charge that made the reader cancel): stopped."""
    await _netflix(db_session, "canceled")
    await db_session.execute(
        update(SubscriptionProfile)
        .where(SubscriptionProfile.key_value == _IBAN)
        .values(updated_at=datetime(2026, 7, 12, 20, 0))
    )
    await db_session.commit()
    invalidate_recurring_cache()

    assert [a for a in await alerts.upcoming_bill_alerts(db_session, _TODAY) if "FLIX" in a.id.upper()] == []


# ── The stamp a later charge is weighed against (review of the first round) ──

from app.services.recurring_expenses import stopped_by_reader, sync_subscription_profiles  # noqa: E402 — imported beside the tests that use it, below the first section


async def _canceled_on(db: AsyncSession, stamp: datetime, *, cycle: str | None = "monthly") -> None:
    await _netflix(db, "canceled")
    await db.execute(
        update(SubscriptionProfile)
        .where(SubscriptionProfile.key_value == _IBAN)
        .values(updated_at=stamp, billing_cycle=cycle)
    )
    await db.commit()
    invalidate_recurring_cache()


async def _is_stopped(db: AsyncSession) -> bool:
    from app.services.recurring_expenses import detect_recurring_expenses

    groups = await detect_recurring_expenses(db, reference=_TODAY)
    return ("iban", _IBAN) in await stopped_by_reader(db, groups)


async def test_an_edit_that_keeps_the_status_keeps_the_day_it_was_stopped(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Canceled on 1 July, charged on 12 July: the bill is back. Typing a notice period in later,
    status still Canceled, does not move the day the bill was stopped past that charge."""
    await _canceled_on(db_session, datetime(2026, 7, 1, 9, 0))
    assert not await _is_stopped(db_session), "sanity: the July charge brought it back"

    saved = await client.put(
        f"/api/v1/dashboard/subscriptions/profiles/iban/{_IBAN}",
        json={"status": "canceled", "notice_period_days": 30, "billing_cycle": "monthly"},
    )
    assert saved.status_code == 200, saved.text
    invalidate_recurring_cache()
    db_session.expire_all()

    assert not await _is_stopped(db_session)
    assert saved.json()["updated_at"].startswith("2026-07-01")


async def test_a_new_status_is_a_new_day(client: AsyncClient, db_session: AsyncSession) -> None:
    """Canceled again after the charge that brought it back: the reader's later word holds."""
    await _canceled_on(db_session, datetime(2026, 7, 1, 9, 0))
    saved = await client.put(
        f"/api/v1/dashboard/subscriptions/profiles/iban/{_IBAN}", json={"status": "paused"}
    )
    assert saved.status_code == 200, saved.text
    invalidate_recurring_cache()
    db_session.expire_all()

    assert await _is_stopped(db_session)


async def test_the_sync_filling_in_a_cycle_keeps_the_day_it_was_stopped(db_session: AsyncSession) -> None:
    await _canceled_on(db_session, datetime(2026, 7, 1, 9, 0), cycle=None)
    assert not await _is_stopped(db_session), "sanity: the July charge brought it back"

    await sync_subscription_profiles(db_session, reference=_TODAY)
    await db_session.commit()
    invalidate_recurring_cache()
    db_session.expire_all()

    profile = await db_session.get(SubscriptionProfile, ("iban", _IBAN))
    assert profile is not None and profile.billing_cycle == "monthly", "sanity: the sync filled the cycle in"
    assert profile.updated_at == datetime(2026, 7, 1, 9, 0)
    assert not await _is_stopped(db_session)


async def test_the_day_it_was_stopped_is_the_readers_local_day(db_session: AsyncSession) -> None:
    """23:30 UTC on 11 July is 01:30 on 12 July in Amsterdam, the day of the last charge: stopped."""
    await _canceled_on(db_session, datetime(2026, 7, 11, 23, 30))

    assert await _is_stopped(db_session)
