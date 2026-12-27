"""An entry into net worth is not growth — the day the total gained a leg it never had.

THE DEFECT THIS PINS. Net worth is five legs and a step function, and a leg joins the series on the
first day its value is known — or on the day its row was created, when that is earlier (#1559).
Every surface that states a change over a window therefore has a question it cannot answer from
the numbers alone: did the money move, or did the counting change? The owner ruled on the shape of
the answer — mark the day, condition what runs through it — and this is the marker.

The condition it replaces read one table (`min(ManualAssetValuation.as_of)`) and had no test at
all. The marker was `created_at` alone until #1559, because the series was the frozen snapshots
and a backdated valuation moved no past day; it moves them at read time now, and the marker with it.
"""

from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz, today_local
from app.models.account import Account
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.services import net_worth_entries

pytestmark = pytest.mark.asyncio


def _utc_stamp(day: date, hour: int = 12) -> datetime:
    """A naive UTC `created_at` the way `server_default=func.now()` writes one in SQLite."""
    return datetime(day.year, day.month, day.day, hour, 0, 0)


async def test_no_entries_when_everything_predates_the_window(db_session: AsyncSession) -> None:
    """The only case in which a change over a window is a change in the money."""
    today = today_local()
    db_session.add(
        Account(
            id="acc_old",
            iban="NL01BANK0000000001",
            name="Checking",
            balance=1000.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
            created_at=_utc_stamp(today - timedelta(days=400)),
        )
    )
    await db_session.commit()

    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=365), to_date=today
    )
    assert entries == []


async def test_an_account_added_inside_the_window_is_an_entry(db_session: AsyncSession) -> None:
    """The tester's case: the leg the old condition could not see at all."""
    today = today_local()
    added = today - timedelta(days=30)
    db_session.add(
        Account(
            id="acc_new",
            iban="NL02BANK0000000002",
            name="Savings",
            balance=5000.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="savings",
            created_at=_utc_stamp(added),
        )
    )
    await db_session.commit()

    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=365), to_date=today
    )
    assert [(e.entry_date, e.leg, e.count) for e in entries] == [
        (added, net_worth_entries.LEG_ACCOUNT, 1)
    ]


async def test_an_investment_and_a_liability_are_their_own_legs(db_session: AsyncSession) -> None:
    """Five legs, five names — the sentence a reader is shown differs per leg."""
    today = today_local()
    day = today - timedelta(days=10)
    db_session.add(
        Investment(
            id="inv_1",
            name="VWRL",
            kind="etf",
            current_value=2000.0,
            currency="EUR",
            is_active=True,
            created_at=_utc_stamp(day),
        )
    )
    db_session.add(
        ManualAsset(
            id="ast_mortgage",
            name="Mortgage",
            kind="mortgage",
            current_value=250000.0,
            currency="EUR",
            is_active=True,
            created_at=_utc_stamp(day),
        )
    )
    await db_session.commit()

    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=365), to_date=today
    )
    assert {(e.leg, e.count) for e in entries} == {
        (net_worth_entries.LEG_INVESTMENT, 1),
        (net_worth_entries.LEG_LIABILITY, 1),
    }


async def test_a_backdated_valuation_moves_the_entry_day_back(db_session: AsyncSession) -> None:
    """The owner's house (#1559): typed in five days ago, valued 300 days ago.

    The series carries the asset from its first valuation now, so that is the day it entered — and
    the last month, which the old marker pointed at, holds no entry at all.
    """
    today = today_local()
    created = today - timedelta(days=5)
    db_session.add(
        ManualAsset(
            id="ast_house",
            name="House",
            kind="property",
            current_value=440000.0,
            currency="EUR",
            is_active=True,
            created_at=_utc_stamp(created),
        )
    )
    db_session.add(
        ManualAssetValuation(
            id="val_backdated",
            asset_id="ast_house",
            as_of=today - timedelta(days=300),
            value=410000.0,
            source="manual",
            created_at=_utc_stamp(created),
        )
    )
    await db_session.commit()

    recent = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=30), to_date=today
    )
    assert recent == []
    year = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=365), to_date=today
    )
    assert [(e.entry_date, e.leg) for e in year] == [
        (today - timedelta(days=300), net_worth_entries.LEG_ASSET)
    ]


async def test_a_deactivated_leg_still_entered(db_session: AsyncSession) -> None:
    """It moved the total while it was there; reading only the active rows goes quiet about it."""
    today = today_local()
    added = today - timedelta(days=20)
    db_session.add(
        Investment(
            id="inv_gone",
            name="Sold",
            kind="stock",
            current_value=0.0,
            currency="EUR",
            is_active=False,
            created_at=_utc_stamp(added),
        )
    )
    await db_session.commit()

    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=today - timedelta(days=365), to_date=today
    )
    assert [e.leg for e in entries] == [net_worth_entries.LEG_INVESTMENT]


async def test_a_stamp_just_after_local_midnight_lands_on_the_local_day(
    db_session: AsyncSession,
) -> None:
    """UTC is behind Amsterdam, so 00:30 local is stamped on the previous UTC day.

    Comparing the raw stamp against a local window drops that entry out of a window it belongs in
    — a silence at exactly the boundary the reader is most likely to be looking at.
    """
    today = today_local()
    local_day = today - timedelta(days=3)
    db_session.add(
        Account(
            id="acc_midnight",
            iban="NL03BANK0000000003",
            name="Just after midnight",
            balance=10.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
            # 00:30 LOCAL on `local_day`, stated as the local time it is and converted to the
            # naive UTC the column holds — so the fixture carries its premise, not an offset. That
            # is 23:30 UTC the day before under CET (UTC+1) and 22:30 under CEST (UTC+2). The line
            # this replaces hard-coded 22:30 UTC, which is 00:30 local only in summer: from late
            # October to late March it was 23:30 local the day BEFORE, outside the window, and the
            # test failed for a reason that was its own (#770).
            created_at=(
                datetime(local_day.year, local_day.month, local_day.day, 0, 30, tzinfo=local_tz())
                .astimezone(UTC)
                .replace(tzinfo=None)
            ),
        )
    )
    await db_session.commit()

    entries = await net_worth_entries.entries_in_window(
        db_session, from_date=local_day, to_date=today
    )
    assert [e.entry_date for e in entries] == [local_day]


async def test_the_endpoint_reports_the_day_over_http(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The card asks over HTTP, so that is where the answer has to be right.

    Driven end to end rather than through the service alone: the trend drawer's whole reason for
    calling is to learn whether its own window contains an entry, and a serialiser that dropped
    the day would leave it silently confident again.
    """
    today = today_local()
    added = today - timedelta(days=45)
    db_session.add(
        Account(
            id="acc_http",
            iban="NL04BANK0000000004",
            name="Linked later",
            balance=2500.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
            created_at=_utc_stamp(added),
        )
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/dashboard/net-worth-entries",
        params={"from_date": (today - timedelta(days=365)).isoformat()},
    )
    assert response.status_code == 200
    assert response.json() == [
        {"date": added.isoformat(), "leg": "account", "count": 1}
    ]

    # A window that starts after the entry has nothing in it — the card then states its split.
    narrow = await client.get(
        "/api/v1/dashboard/net-worth-entries",
        params={"from_date": (today - timedelta(days=10)).isoformat()},
    )
    assert narrow.status_code == 200
    assert narrow.json() == []
