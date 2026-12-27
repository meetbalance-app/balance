"""The phone gets what its push switches say (#1628).

The notification grid drew a push switch for a large expense, a budget overrun and an upcoming
bill, and the phone's default subscription carries the first two. `send_push` was only ever
reached for a sync error, an expired token, the daily digest and the test button: the three daily
checks told the channels alone. They were also parked unless a channel existed, so a phone without
one would not have heard of them even once a sender was there.

Each check is fed what its detector returns since #1850: the upcoming bill an `Alert` carrying
`Money`, the large debit a row with its `amount_minor` twin. A float bill kept this file green while
the job, which formatted the amount as a float, failed on its first real bill and swallowed it; the
text each one sends is held too, with the sign of its currency.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.money import Money
from app.models.push_subscription import PushSubscription
from app.schemas.dashboard import Alert
from app.services import alerts, push_notifications
from app.services import notification_channels as nc

pytestmark = pytest.mark.asyncio

_CHECKS = [
    pytest.param(
        main._scheduled_large_debit_check,
        "detect_large_debit_transactions",
        SimpleNamespace(
            id="t_garage",
            counterparty_name="Garage",
            description=None,
            amount=-480.0,
            amount_minor=-48000,
            currency="EUR",
            booking_date=date(2026, 9, 25),
        ),
        "large_debit",
        "Garage: €480.00 on 2026-09-25",
        id="large_debit",
    ),
    pytest.param(
        main._scheduled_budget_check,
        "budget_overrun_alerts",
        SimpleNamespace(severity="critical", label="Groceries", pct=112.0),
        "budget",
        "Groceries: 112% of budget spent",
        id="budget",
    ),
    pytest.param(
        main._scheduled_upcoming_bill_check,
        "upcoming_bill_alerts",
        Alert(
            id="upcoming_bill:rent",
            kind="upcoming_bill",
            severity="warning",
            label="Rent",
            base_currency="USD",
            amount=Money(Decimal("950.00"), "USD"),
            deadline=date(2026, 9, 28),
        ),
        "upcoming_bill",
        "Rent: ~$950.00 expected 2026-09-28",
        id="upcoming_bill",
    ),
]


@pytest.mark.parametrize(("check", "detector", "found", "expected", "text"), _CHECKS)
async def test_each_daily_check_pushes_what_it_tells_the_channels(
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
    check: Callable[[], Awaitable[None]],
    detector: str,
    found: object,
    expected: str,
    text: str,
) -> None:
    told: list[tuple[str, str, str]] = []

    async def _found(*_args: object, **_kwargs: object) -> list[object]:
        return [found]

    async def _channels(
        _db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None
    ) -> int:
        told.append(("channels", trigger, body))
        return 1

    async def _push(
        _db: AsyncSession, trigger: str, *, title: str, body: str, url: str = "/"
    ) -> tuple[int, int]:
        told.append(("push", trigger, body))
        return 1, 1

    monkeypatch.setattr(alerts, detector, _found)
    monkeypatch.setattr(nc, "dispatch_apprise_notification", _channels)
    monkeypatch.setattr(push_notifications, "send_push", _push)

    await check()

    # A push that never happens is only visible as a list that stops at the channels.
    assert told == [("channels", expected, text), ("push", expected, text)]


async def test_a_phone_alone_arms_the_three_daily_checks(
    db_session: AsyncSession, own_session: None
) -> None:
    """No channel, one phone: the checks that now push must not stay parked, or their sender would
    exist and never run."""
    db_session.add(
        PushSubscription(
            endpoint="https://push.invalid/phone",
            keys={"p256dh": "p", "auth": "a"},
            triggers="budget,sync_error,token_expiry,large_debit,daily_alerts",
            is_active=True,
        )
    )
    await db_session.commit()

    answers = await main.job_prerequisites()
    armed = {job for job, need in main._JOB_PREREQUISITE.items() if answers[need]}

    assert answers["notification_channel"] is False
    assert {"daily_large_debit_check", "daily_upcoming_bill_check", "daily_budget_check"} <= armed
