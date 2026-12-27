"""A subscription seen once gets no billing cycle until a second booking shows it (#2107, item 4).

A subscription the reader pinned is listed, and profiled, from its first payment (one booking the
reader did not pin is not active, #2006), and with no interval to classify the detector calls it
monthly. `sync_subscription_profiles` wrote that guess into the profile's billing cycle, which it
only ever fills while empty, so a yearly contract seen once stayed "monthly" for good. One booking
now leaves the cycle empty, the drawer's "Auto-detection", and the sync fills it once a second
booking makes the cadence known. A cycle the reader chose, "Unknown" included, stays.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache, sync_subscription_profiles
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

_KEY = ("iban", "NL00NFLX0000021071")
_FIRST = date(2025, 9, 1)


def _booking(id_: str, day: date) -> Transaction:
    """A Netflix payment under a recurring SEPA mandate, which the reader marked recurring."""
    return Transaction(
        id=id_, account_id="acc_2107_sub", booking_date=day, amount=-12.99, currency="EUR",
        counterparty_iban=_KEY[1], counterparty_name="Netflix.com",
        description="SEPA Incasso algemeen doorlopend Machtiging: 2107", sepa_mandate_ref="2107",
        raw_payload={
            "bank_transaction_code": {"description": "SDD-CREDITOR"},
            "reference_number_schema": "SDDM",
            "remittance_information": ["SEPA Incasso algemeen doorlopend", "Machtiging: 2107"],
        },
        is_internal_transfer=False, is_recurring_override=True,
    )


async def _synced(db: AsyncSession, reference: date) -> SubscriptionProfile:
    invalidate_recurring_cache()
    await sync_subscription_profiles(db, reference=reference)
    await db.commit()
    profile = await db.get(SubscriptionProfile, _KEY)
    assert profile is not None, "the pinned subscription is profiled from its first payment"
    return profile


async def _first_booking(db: AsyncSession) -> None:
    db.add(_account("acc_2107_sub", "NL94SUBS0000021071"))
    await db.flush()
    db.add(_booking("t2107_sub_1", _FIRST))
    await db.commit()


@pytest.mark.parametrize(("gap", "cycle"), [(30, "monthly"), (365, "yearly")])
async def test_one_booking_leaves_the_cycle_empty_and_a_second_fills_it(
    db_session: AsyncSession, gap: int, cycle: str
) -> None:
    await _first_booking(db_session)
    profile = await _synced(db_session, _FIRST + timedelta(days=3))
    # Before: "monthly", the detector's guess for a single payment, kept for good.
    assert profile.billing_cycle is None
    assert profile.start_date == _FIRST

    second = _FIRST + timedelta(days=gap)
    db_session.add(_booking("t2107_sub_2", second))
    await db_session.commit()
    profile = await _synced(db_session, second + timedelta(days=3))
    assert profile.billing_cycle == cycle


async def test_a_cycle_the_reader_chose_stays_after_the_second_booking(db_session: AsyncSession) -> None:
    await _first_booking(db_session)
    profile = await _synced(db_session, _FIRST + timedelta(days=3))
    # As a reader's save writes it since #2151: an "unknown" no reader set gives way (#2167).
    profile.billing_cycle = "unknown"
    profile.billing_cycle_by_reader = True
    await db_session.commit()

    second = _FIRST + timedelta(days=365)
    db_session.add(_booking("t2107_sub_2", second))
    await db_session.commit()
    profile = await _synced(db_session, second + timedelta(days=3))
    assert profile.billing_cycle == "unknown"


async def test_a_sync_that_learns_nothing_new_changes_nothing(db_session: AsyncSession) -> None:
    await _first_booking(db_session)
    await _synced(db_session, _FIRST + timedelta(days=3))
    invalidate_recurring_cache()
    assert await sync_subscription_profiles(db_session, reference=_FIRST + timedelta(days=4)) == 0
