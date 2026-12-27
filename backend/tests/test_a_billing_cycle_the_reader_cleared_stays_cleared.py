"""A billing cycle the reader set back to automatic is not filled in again (#2151, item 2).

The drawers save "Auto from detection" as an empty billing cycle, and `sync_subscription_profiles`
fills an empty cycle with what the detector reads, so the next sync wrote the detector's cycle back
into the field the drawer shows as the reader's own choice. An empty cycle meant two things: not
known yet (a subscription seen once, which a second booking fills, #2107) and the reader's
automatic. The profile now records that the reader set the cycle, and the sync leaves a cycle the
reader set, empty included. A save that leaves an empty cycle empty sets nothing, so a second
booking still fills it.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache, sync_subscription_profiles
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

_KEY = ("iban", "NL00NFLX0000021512")
_FIRST = date(2025, 9, 1)


def _booking(n: int) -> Transaction:
    """The n-th monthly Netflix payment under a recurring SEPA mandate, pinned by the reader."""
    return Transaction(
        id=f"t2151_cleared_{n}", account_id="acc_2151_cleared",
        booking_date=_FIRST + timedelta(days=30 * (n - 1)), amount=-12.99, currency="EUR",
        counterparty_iban=_KEY[1], counterparty_name="Netflix.com",
        description="SEPA Incasso algemeen doorlopend Machtiging: 21512", sepa_mandate_ref="21512",
        raw_payload={
            "bank_transaction_code": {"description": "SDD-CREDITOR"},
            "reference_number_schema": "SDDM",
            "remittance_information": ["SEPA Incasso algemeen doorlopend", "Machtiging: 21512"],
        },
        is_internal_transfer=False, is_recurring_override=True,
    )


async def _booked(db: AsyncSession, *numbers: int) -> None:
    if await db.get(Transaction, "t2151_cleared_1") is None:
        db.add(_account("acc_2151_cleared", "NL94SUBS0000021512"))
        await db.flush()
    for n in numbers:
        db.add(_booking(n))
    await db.commit()


async def _synced(db: AsyncSession, after: int) -> SubscriptionProfile:
    """Sync three days after the `after`-th booking, and read the profile back."""
    invalidate_recurring_cache()
    await sync_subscription_profiles(db, reference=_FIRST + timedelta(days=30 * (after - 1) + 3))
    await db.commit()
    db.expire_all()
    profile = await db.get(SubscriptionProfile, _KEY)
    assert profile is not None
    return profile


async def _save(client: AsyncClient, route: str, cycle: str | None) -> None:
    """The drawer's save: every field it holds, the billing cycle as chosen (None is automatic)."""
    body = {"start_date": _FIRST.isoformat(), "notice_period_days": 30, "billing_cycle": cycle}
    url = (
        f"/api/v1/dashboard/subscriptions/profiles/{_KEY[0]}/{_KEY[1]}"
        if route == "profile"
        else "/api/v1/transactions/t2151_cleared_1/subscription-profile"
    )
    resp = await client.put(url, json=body)
    assert resp.status_code == 200, resp.text
    assert resp.json()["billing_cycle"] == cycle


_ROUTES = pytest.mark.parametrize("route", ["profile", "transaction"])


@_ROUTES
async def test_a_detected_cycle_the_reader_cleared_stays_cleared(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 1, 2)
    assert (await _synced(db_session, after=2)).billing_cycle == "monthly"

    await _save(client, route, None)
    await _booked(db_session, 3)
    # Before: "monthly" again, written over the reader's automatic.
    assert (await _synced(db_session, after=3)).billing_cycle is None


@_ROUTES
async def test_a_cycle_the_reader_chose_and_then_cleared_stays_cleared(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """Chosen and cleared before the sync ever filled it: the empty cycle is still the reader's."""
    await _booked(db_session, 1)
    assert (await _synced(db_session, after=1)).billing_cycle is None

    await _save(client, route, "yearly")
    await _save(client, route, None)
    await _booked(db_session, 2)
    assert (await _synced(db_session, after=2)).billing_cycle is None


@_ROUTES
async def test_a_save_that_leaves_an_empty_cycle_empty_lets_the_second_booking_fill_it(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """The notice period saved on a subscription seen once: the cycle was not touched, so it is
    still the detector's to fill (#2107)."""
    await _booked(db_session, 1)
    assert (await _synced(db_session, after=1)).billing_cycle is None

    await _save(client, route, None)
    await _booked(db_session, 2)
    assert (await _synced(db_session, after=2)).billing_cycle == "monthly"
