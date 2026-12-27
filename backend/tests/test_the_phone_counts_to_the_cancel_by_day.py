"""The phone's "Cancel within N days" counts to the cancel-by day, not the contract end (TIME-2).

A contract that ends on day E with a notice period of P days must be cancelled by E - P. The
dashboard alert (`alerts._subscription_notice_alerts`) and the desktop subscriptions card
(`subscriptions-card.tsx`, `cancelBy`) both count to that cancel-by day, within 45 days of it.
`GET /dashboard/recurring` filled `notice_warning_days` (what the phone renders as "Cancel within
{days} days", `mobile-dashboard-cards.tsx`) with the days to the contract END, and only once fewer
than P days were left: only on or after the cancel-by day. With the deadline five days away the
phone said nothing, and twenty days after it, "Cancel within 10 days".
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.services import alerts
from app.services.recurring_expenses import _refresh_flags
from tests.test_engine import _account, _txn

pytestmark = pytest.mark.asyncio

_IBAN = "NL33SPOT0000000013"


async def _subscription_with_contract(
    client: AsyncClient, db: AsyncSession, *, ends_in_days: int, notice_days: int
) -> dict:
    today = today_local()
    account = _account("acc_a13_notice", "NL96SUBS0000000013")
    db.add(account)
    for idx, days_back in enumerate([120, 90, 60, 30], start=1):
        db.add(
            _txn(
                f"tx_a13_notice_{idx}",
                account_id=account.id,
                amount=-14.99,
                booking_date=today - timedelta(days=days_back),
                counterparty_name="Spotify AB",
                counterparty_iban=_IBAN,
                description="Spotify Premium",
            )
        )
    await db.commit()
    await _refresh_flags(db, reference=today)
    await db.commit()

    upsert = await client.put(
        f"/api/v1/dashboard/subscriptions/profiles/iban/{_IBAN}",
        json={
            "start_date": None,
            "contract_end_date": (today + timedelta(days=ends_in_days)).isoformat(),
            "notice_period_days": notice_days,
            "billing_cycle": "monthly",
            "status": "active",
        },
    )
    assert upsert.status_code == 200, upsert.text
    response = await client.get("/api/v1/dashboard/recurring")
    assert response.status_code == 200
    return next(item for item in response.json() if item["key_value"] == _IBAN)


async def test_the_phone_warns_while_the_cancel_by_day_is_still_ahead(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Ends in 35 days, 30 days' notice: cancel by 5 days from now.
    item = await _subscription_with_contract(client, db_session, ends_in_days=35, notice_days=30)

    # The alert of the same surface says so (cancel-by within its window) ...
    notice = [a for a in await alerts._subscription_notice_alerts(db_session, today_local()) if a.kind == "subscription_notice"]
    assert notice and notice[0].deadline == today_local() + timedelta(days=5)

    # ... the phone's field does not.
    assert item["notice_warning_days"] == 5, (
        f"the cancel-by day is 5 days away (alert deadline {notice[0].deadline}), but the phone gets "
        f"notice_warning_days={item['notice_warning_days']!r}: no 'Cancel within N days' while cancelling still works"
    )


async def test_the_phone_does_not_say_cancel_within_after_the_deadline(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Ends in 10 days, 30 days' notice: the cancel-by day was 20 days ago.
    item = await _subscription_with_contract(client, db_session, ends_in_days=10, notice_days=30)

    assert not [a for a in await alerts._subscription_notice_alerts(db_session, today_local()) if a.kind == "subscription_notice"]
    assert item["notice_warning_days"] is None, (
        f"the cancel-by day passed 20 days ago (no alert, no desktop badge), but the phone gets "
        f"notice_warning_days={item['notice_warning_days']!r} and shows 'Cancel within "
        f"{item['notice_warning_days']} days'"
    )


@pytest.mark.parametrize(("ends_in_days", "expected"), [(30, 0), (75, 45), (76, None)])
async def test_the_phone_warns_in_the_alerts_window_only(
    client: AsyncClient, db_session: AsyncSession, ends_in_days: int, expected: int | None
) -> None:
    # 30 days' notice: cancel by today, by 45 days from now (the alert's window), by 46.
    item = await _subscription_with_contract(
        client, db_session, ends_in_days=ends_in_days, notice_days=30
    )
    assert item["notice_warning_days"] == expected
    alerted = [
        a for a in await alerts._subscription_notice_alerts(db_session, today_local())
        if a.kind == "subscription_notice"
    ]
    assert bool(alerted) == (expected is not None), "the phone and the alert disagree on the window"
