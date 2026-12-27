"""A subscription profile keeps what the reader set, and what the sync may still fill (#2167).

Item 1: the drawers' undo of a delete wrote the row back through the PUT, whose create branch
counted the billing cycle as the reader's only when it was not empty. A cycle the reader had
cleared came back as one no reader set, and the next sync filled it; a cycle the sync had written
came back as the reader's. The reads now carry `billing_cycle_by_reader`, the undo sends it back,
and the PUT sets the flag as given.

Item 2: the sync filled any empty start date, so one the reader cleared came back at the next sync.
The sync now sets the start date only on the row it makes. A save that leaves the start date out
keeps it, so a panel that does not edit it (the dashboard's) cannot clear one the sync made while
it stood open.

Item 3: the sync filled only an empty cycle, so an "unknown" it stored (two bookings 75 days apart)
stayed when later bookings settled on a month, beside a detected cadence of monthly. A stored
"unknown" no reader set now gives way to a cycle the bookings show.

Item 4: the drawers sent the billing cycle their copy of the list held with every save, and the PUT
compared it with the row. A sync that filled the cycle while a drawer stood open, then a save of the
status only, emptied the cycle and marked it the reader's, so no sync filled it again. The drawers
now send the cycle only when the reader changed it, and the PUT keeps a cycle the body leaves out.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache, sync_subscription_profiles
from tests.test_engine import _account

pytestmark = pytest.mark.asyncio

_KEY = ("iban", "NL00NFLX0000021670")
_ACCOUNT = "acc_2167_profile"


def _first() -> date:
    """The first booking's day: half a year back, so every booking of a test lies before today."""
    return today_local() - timedelta(days=180)


def _booking(day: int) -> Transaction:
    """A payment `day` days after the first, under a recurring SEPA mandate, pinned by the reader."""
    return Transaction(
        id=f"t2167_profile_{day}", account_id=_ACCOUNT,
        booking_date=_first() + timedelta(days=day), amount=-12.99, currency="EUR",
        counterparty_iban=_KEY[1], counterparty_name="Netflix.com",
        description="SEPA Incasso algemeen doorlopend Machtiging: 21670", sepa_mandate_ref="21670",
        raw_payload={
            "bank_transaction_code": {"description": "SDD-CREDITOR"},
            "reference_number_schema": "SDDM",
            "remittance_information": ["SEPA Incasso algemeen doorlopend", "Machtiging: 21670"],
        },
        is_internal_transfer=False, is_recurring_override=True,
    )


async def _booked(db: AsyncSession, *days: int) -> None:
    """Book a payment on each of `days` (days after the first), the account made with the first."""
    if await db.get(Transaction, "t2167_profile_0") is None:
        db.add(_account(_ACCOUNT, "NL94SUBS0000021670"))
        await db.flush()
    db.add_all(_booking(day) for day in days)
    await db.commit()


async def _synced(db: AsyncSession, day: int) -> SubscriptionProfile:
    """Sync on `day` days after the first booking, and read the profile back."""
    invalidate_recurring_cache()
    await sync_subscription_profiles(db, reference=_first() + timedelta(days=day))
    await db.commit()
    db.expire_all()
    profile = await db.get(SubscriptionProfile, _KEY)
    assert profile is not None
    return profile


async def _stored(db: AsyncSession) -> SubscriptionProfile:
    db.expire_all()
    profile = await db.get(SubscriptionProfile, _KEY)
    assert profile is not None
    return profile


def _url(route: str) -> str:
    return (
        f"/api/v1/dashboard/subscriptions/profiles/{_KEY[0]}/{_KEY[1]}"
        if route == "profile"
        else "/api/v1/transactions/t2167_profile_0/subscription-profile"
    )


async def _put(client: AsyncClient, route: str, body: dict[str, object]) -> dict[str, object]:
    resp = await client.put(_url(route), json=body)
    assert resp.status_code == 200, resp.text
    return dict(resp.json())


async def _undo_of_delete(client: AsyncClient, route: str) -> None:
    """What both drawers do: read the profile, delete it, and write back the fields it held."""
    if route == "profile":
        resp = await client.get("/api/v1/dashboard/recurring")
        assert resp.status_code == 200, resp.text
        item = next(row for row in resp.json() if row["key_value"] == _KEY[1])
        gone = {
            "start_date": item["subscription_start_date"],
            "contract_end_date": item["contract_end_date"],
            "notice_period_days": item["notice_period_days"],
            "billing_cycle": item["subscription_billing_cycle"],
            "billing_cycle_by_reader": item.get("subscription_billing_cycle_by_reader"),
            "status": item["subscription_status"],
        }
    else:
        resp = await client.get(_url(route))
        assert resp.status_code == 200, resp.text
        held = resp.json()
        gone = {
            field: held.get(field)
            for field in (
                "start_date", "contract_end_date", "notice_period_days", "billing_cycle",
                "billing_cycle_by_reader", "status",
            )
        }
    resp = await client.delete(_url(route))
    assert resp.status_code == 204, resp.text
    await _put(client, route, gone)


_ROUTES = pytest.mark.parametrize("route", ["profile", "transaction"])


# ── Item 1: the undo of a delete gives the row back with its flag ─────────────


@_ROUTES
async def test_a_cleared_cycle_given_back_by_the_undo_stays_cleared(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 30)
    assert (await _synced(db_session, 33)).billing_cycle == "monthly"
    await _put(client, route, {"start_date": _first().isoformat(), "billing_cycle": None})

    await _undo_of_delete(client, route)
    await _booked(db_session, 60)

    # Before: "monthly" again, the undo having come back as a row no reader had set.
    assert (await _synced(db_session, 63)).billing_cycle is None


@_ROUTES
async def test_a_cycle_the_sync_wrote_given_back_by_the_undo_is_still_the_syncs(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 30)
    assert (await _synced(db_session, 33)).billing_cycle == "monthly"

    await _undo_of_delete(client, route)

    restored = await _stored(db_session)
    assert restored.billing_cycle == "monthly"
    # Before: true, the cycle the sync wrote counted as one the reader chose.
    assert restored.billing_cycle_by_reader is False


@_ROUTES
async def test_the_reads_say_whose_the_cycle_is(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 30)
    await _synced(db_session, 33)
    field = "subscription_billing_cycle_by_reader" if route == "profile" else "billing_cycle_by_reader"

    async def read() -> object:
        held = (await client.get(_url(route))).json()["billing_cycle_by_reader"]
        if route == "profile":
            resp = await client.get("/api/v1/dashboard/recurring")
            listed = next(row for row in resp.json() if row["key_value"] == _KEY[1])[field]
            assert listed is held, "the list and the profile say the same"
        return held

    assert await read() is False
    await _put(client, route, {"start_date": _first().isoformat(), "billing_cycle": "yearly"})
    assert await read() is True


# ── Item 2: a start date the reader cleared is not filled again ──────────────


@_ROUTES
async def test_a_start_date_the_reader_cleared_stays_cleared(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 30)
    assert (await _synced(db_session, 33)).start_date == _first()

    await _put(client, route, {"start_date": None, "billing_cycle": "monthly"})
    await _booked(db_session, 60)

    # Before: the first booking's day again, written over the reader's empty start date.
    assert (await _synced(db_session, 63)).start_date is None


@_ROUTES
async def test_a_save_that_leaves_the_start_date_out_keeps_it(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 30)
    await _synced(db_session, 33)

    held = await _put(client, route, {"notice_period_days": 30, "billing_cycle": "monthly"})

    # Before: emptied by the save, and filled again only by the next sync.
    assert held["start_date"] == _first().isoformat()
    assert (await _stored(db_session)).start_date == _first()


@_ROUTES
async def test_a_contract_end_before_a_kept_start_date_is_refused(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """The kept start date is the one the end is held to: a 422, not a row the database refuses."""
    await _booked(db_session, 0, 30)
    await _synced(db_session, 33)

    resp = await client.put(
        _url(route),
        json={"contract_end_date": (_first() - timedelta(days=1)).isoformat(), "billing_cycle": "monthly"},
    )

    assert resp.status_code == 422, resp.text
    assert (await _stored(db_session)).start_date == _first()


# ── Item 3: an "unknown" the sync stored gives way to a cadence that settles ─


async def test_an_unknown_cycle_the_sync_stored_gives_way_to_a_monthly_one(db_session: AsyncSession) -> None:
    await _booked(db_session, 0, 75)
    assert (await _synced(db_session, 78)).billing_cycle == "unknown"

    await _booked(db_session, 105, 135, 165)

    # Before: "unknown" for good, beside a detected cadence of monthly.
    profile = await _synced(db_session, 168)
    assert profile.billing_cycle == "monthly"
    assert profile.billing_cycle_by_reader is False


@_ROUTES
async def test_an_unknown_cycle_the_reader_chose_stays(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 75)
    await _synced(db_session, 78)
    await _put(client, route, {"billing_cycle": "yearly"})
    await _put(client, route, {"billing_cycle": "unknown"})

    await _booked(db_session, 105, 135, 165)

    assert (await _synced(db_session, 168)).billing_cycle == "unknown"


# ── Item 4: a save that leaves the cycle out keeps it ────────────────────────


@_ROUTES
async def test_a_save_of_the_status_keeps_the_cycle_the_sync_filled(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """The stale panel: opened while the cycle was empty, saved after the sync filled it."""
    await _booked(db_session, 0)
    assert (await _synced(db_session, 3)).billing_cycle is None
    await _booked(db_session, 30)
    assert (await _synced(db_session, 33)).billing_cycle == "monthly"

    held = await _put(client, route, {"status": "paused"})

    # Before: emptied, and marked the reader's, so no sync filled it again.
    assert held["billing_cycle"] == "monthly"
    stored = await _stored(db_session)
    assert (stored.billing_cycle, stored.billing_cycle_by_reader, stored.status) == ("monthly", False, "paused")


@_ROUTES
async def test_a_save_that_names_the_cycle_still_sets_it(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    await _booked(db_session, 0, 30)
    await _synced(db_session, 33)

    await _put(client, route, {"billing_cycle": None})

    stored = await _stored(db_session)
    assert (stored.billing_cycle, stored.billing_cycle_by_reader) == (None, True)
