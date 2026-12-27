"""An entry is not growth — on every leg, not only the one table that had a reader.

WHAT THIS PINS AND WHY IT HAD NO TEST. The dashboard already dropped its percentage when a manual
asset was valued for the first time inside the period: net worth gaining the value of a house on
the day the house was typed in reads as +1.230% growth, and the owner ruled that an entry is not
growth. That condition read `manual_asset_valuations` and nothing else, so it stayed silent for
the other three legs a reader can add — an account, an investment, a wallet — and it shipped with
no assertion anywhere in the suite.

The tester found the account case: link a bank later and the same fabricated percentage appears.
Same defect, three more entry routes, one card.
"""

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset

pytestmark = pytest.mark.asyncio


def _utc_stamp(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 12, 0, 0)


async def _summary(client: AsyncClient, *, from_date: date, to_date: date) -> dict:
    response = await client.get(
        "/api/v1/dashboard/summary",
        params={"from_date": from_date.isoformat(), "to_date": to_date.isoformat()},
    )
    assert response.status_code == 200
    return response.json()


async def test_an_account_linked_inside_the_period_is_an_entry(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The tester's case. The old condition read one table and could not see this at all."""
    today = today_local()
    period_from = today.replace(day=1)
    db_session.add(
        Account(
            id="acc_late",
            iban="NL10BANK0000000010",
            name="Linked this month",
            balance=8000.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="savings",
            created_at=_utc_stamp(period_from),
        )
    )
    await db_session.commit()

    body = await _summary(client, from_date=period_from, to_date=today)
    assert body["entry_in_period"] is True


async def test_an_investment_added_inside_the_period_is_an_entry(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    today = today_local()
    period_from = today.replace(day=1)
    db_session.add(
        Investment(
            id="inv_late",
            name="VWRL",
            kind="etf",
            current_value=4000.0,
            currency="EUR",
            is_active=True,
            created_at=_utc_stamp(period_from),
        )
    )
    await db_session.commit()

    body = await _summary(client, from_date=period_from, to_date=today)
    assert body["entry_in_period"] is True


async def test_a_house_typed_in_this_month_is_still_an_entry(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The case that produced the ruling keeps working — the broadening must not lose it."""
    today = today_local()
    period_from = today.replace(day=1)
    db_session.add(
        ManualAsset(
            id="ast_house",
            name="House",
            kind="property",
            current_value=440000.0,
            currency="EUR",
            is_active=True,
            created_at=_utc_stamp(period_from),
        )
    )
    await db_session.commit()

    body = await _summary(client, from_date=period_from, to_date=today)
    assert body["entry_in_period"] is True


async def test_nothing_added_leaves_the_percentage_alone(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The control: a period whose legs all predate it is a period whose change is money."""
    today = today_local()
    period_from = today.replace(day=1)
    db_session.add(
        Account(
            id="acc_old",
            iban="NL11BANK0000000011",
            name="Long-standing",
            balance=8000.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
            created_at=_utc_stamp(period_from - timedelta(days=400)),
        )
    )
    await db_session.commit()

    body = await _summary(client, from_date=period_from, to_date=today)
    assert body["entry_in_period"] is False
