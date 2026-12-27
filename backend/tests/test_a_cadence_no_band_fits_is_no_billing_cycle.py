"""A subscription whose bookings fit no cadence band is not stored as monthly (#2151, item 1).

A pinned or mandate-backed group is admitted without the interval gates, and when its median
interval fits no band (weekly 5-10, monthly 24-38, quarterly 80-100, yearly 330-400 days) the
detector filed it as "monthly" so that it had a cadence to price ("unknown" since #2164). That
default is a guess, not a reading, and `sync_subscription_profiles` stored it as the profile's
billing cycle once there were two bookings, where the reader's drawer shows it as the cycle. Two
bookings 75 days apart now give the profile "unknown", the value the profile keeps for a cadence it
cannot name; two bookings a month apart still give "monthly". Two bookings on one day give no
interval at all: the cycle waits, as it does for one booking (#2107), and a booking a month later
fills it with "monthly".
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services.recurring_expenses import (
    detect_recurring_expenses,
    invalidate_recurring_cache,
    sync_subscription_profiles,
)
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

_KEY = ("iban", "NL00NFLX0000021511")
_FIRST = date(2025, 9, 1)
_MANDATE = {
    "bank_transaction_code": {"description": "SDD-CREDITOR"},
    "reference_number_schema": "SDDM",
    "remittance_information": ["SEPA Incasso algemeen doorlopend", "Machtiging: 2151"],
}


def _booking(id_: str, day: date, *, pinned: bool, mandate: bool) -> Transaction:
    """A Netflix payment, pinned as recurring by the reader and/or under a recurring SEPA mandate."""
    return Transaction(
        id=id_, account_id="acc_2151_sub", booking_date=day, amount=-12.99, currency="EUR",
        counterparty_iban=_KEY[1], counterparty_name="Netflix.com",
        description="SEPA Incasso algemeen doorlopend Machtiging: 2151" if mandate else "Netflix.com",
        sepa_mandate_ref="2151" if mandate else None,
        raw_payload=_MANDATE if mandate else None,
        is_internal_transfer=False, is_recurring_override=True if pinned else None,
    )


async def _two_bookings(db: AsyncSession, gap: int, *, pinned: bool, mandate: bool) -> date:
    db.add(_account("acc_2151_sub", "NL94SUBS0000021511"))
    await db.flush()
    second = _FIRST + timedelta(days=gap)
    db.add(_booking("t2151_sub_1", _FIRST, pinned=pinned, mandate=mandate))
    db.add(_booking("t2151_sub_2", second, pinned=pinned, mandate=mandate))
    await db.commit()
    return second + timedelta(days=3)


@pytest.mark.parametrize(
    ("pinned", "mandate"),
    [(True, True), (True, False), (False, True)],
    ids=["pinned-and-mandate", "pinned", "mandate"],
)
async def test_bookings_no_band_fits_store_an_unknown_cycle(
    db_session: AsyncSession, pinned: bool, mandate: bool
) -> None:
    """75 days apart fits no band."""
    reference = await _two_bookings(db_session, 75, pinned=pinned, mandate=mandate)
    invalidate_recurring_cache()
    groups = await detect_recurring_expenses(db_session, reference=reference, active_only=True)
    found = [g for g in groups if (g.key_kind, g.key_value) == _KEY]
    # The case under test: a subscription with no band to back its cadence ("unknown" since #2164).
    assert len(found) == 1 and found[0].is_subscription and found[0].cadence_guessed

    invalidate_recurring_cache()
    await sync_subscription_profiles(db_session, reference=reference)
    await db_session.commit()
    profile = await db_session.get(SubscriptionProfile, _KEY)
    assert profile is not None
    # Before: "monthly", the detector's default, stored as the reader's cycle.
    assert profile.billing_cycle == "unknown"


async def test_bookings_a_month_apart_still_store_monthly(db_session: AsyncSession) -> None:
    reference = await _two_bookings(db_session, 30, pinned=True, mandate=True)
    invalidate_recurring_cache()
    await sync_subscription_profiles(db_session, reference=reference)
    await db_session.commit()
    profile = await db_session.get(SubscriptionProfile, _KEY)
    assert profile is not None
    assert profile.billing_cycle == "monthly"


@pytest.mark.parametrize(
    ("pinned", "mandate"), [(True, True), (True, False)], ids=["pinned-and-mandate", "pinned"]
)
async def test_bookings_on_one_day_wait_for_a_cadence(
    db_session: AsyncSession, pinned: bool, mandate: bool
) -> None:
    """No interval, so the detector's cadence is a guess (the default median of 30 days) the sync
    must not store, as "monthly" or as "unknown", since it fills only an empty cycle."""
    reference = await _two_bookings(db_session, 0, pinned=pinned, mandate=mandate)
    invalidate_recurring_cache()
    groups = await detect_recurring_expenses(db_session, reference=reference, active_only=True)
    found = [g for g in groups if (g.key_kind, g.key_value) == _KEY]
    assert len(found) == 1 and found[0].is_subscription and found[0].cadence_guessed

    invalidate_recurring_cache()
    await sync_subscription_profiles(db_session, reference=reference)
    await db_session.commit()
    profile = await db_session.get(SubscriptionProfile, _KEY)
    assert profile is not None
    # Before: "unknown" (and "monthly" on 36241f794), kept for good once stored.
    assert profile.billing_cycle is None

    a_month_later = _FIRST + timedelta(days=30)
    db_session.add(_booking("t2151_sub_3", a_month_later, pinned=pinned, mandate=mandate))
    await db_session.commit()
    invalidate_recurring_cache()
    await sync_subscription_profiles(db_session, reference=a_month_later + timedelta(days=3))
    await db_session.commit()
    db_session.expire_all()
    profile = await db_session.get(SubscriptionProfile, _KEY)
    assert profile is not None
    assert profile.billing_cycle == "monthly"
