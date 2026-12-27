"""The digest is written only for a channel that wants it (#2070).

The weekly job built the digest first and asked the channel list afterwards. Building it ends in
`_prose`, which hands the week's figures to the configured language model, so with a cloud provider
the facts left the box every week even when no channel listed the weekly copilot digest: the
trigger filter only ran later, in `dispatch_apprise_notification`. The monthly report did the same
under its own trigger. Each case below counts the provider's calls and what the channels were
handed.

The clock stands at noon on Wednesday 16 September 2026, with income and spending in this week and
in August, so the week and the month that ended both have something to report.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.notification_channel import NotificationChannel
from app.models.transaction import Transaction
from app.services import copilot_digest, llm_providers
from app.services import notification_channels as nc

pytestmark = pytest.mark.asyncio

NOW = "2026-09-16 12:00:00"


async def _ledger(db: AsyncSession) -> None:
    db.add(Account(id="acc_2070", iban="NL00TEST0000020700", name="Main", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    rows = [
        (date(2026, 8, 10), -80.0, "cat_groceries"),
        (date(2026, 8, 25), 300.0, "cat_salary"),
        (date(2026, 9, 15), -50.0, "cat_groceries"),
        (date(2026, 9, 16), 200.0, "cat_salary"),
    ]
    db.add_all(
        Transaction(id=f"t2070_{n}", account_id="acc_2070", booking_date=day, value_date=day,
                    amount=amount, currency="EUR", category_id=category,
                    is_internal_transfer=False)
        for n, (day, amount, category) in enumerate(rows)
    )
    await db.flush()


async def _channel(db: AsyncSession, triggers: str, *, active: bool = True) -> None:
    db.add(NotificationChannel(name=f"Channel {triggers.strip()}", channel_type="apprise",
                               target_encrypted="x", triggers=triggers, is_active=active))
    await db.flush()


@pytest.fixture
async def watched(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> dict[str, list[Any]]:
    """A cloud provider whose every call is counted, and channels that only record."""
    seen: dict[str, list[Any]] = {"prose": [], "sent": []}

    async def chat_completion(*args: Any, **kwargs: Any) -> str:
        seen["prose"].append(kwargs.get("messages"))
        return "A calm week."

    async def dispatched(
        _db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None
    ) -> int:
        seen["sent"].append(trigger)
        return 1

    monkeypatch.setattr(llm_providers, "active_config", lambda: ("openai", "k", "m"))
    monkeypatch.setattr(llm_providers, "chat_completion", chat_completion)
    monkeypatch.setattr(nc, "dispatch_apprise_notification", dispatched)
    await _ledger(db_session)
    return seen


@time_machine.travel(NOW, tick=False)
async def test_no_channel_at_all_asks_the_provider_nothing(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    sent = await copilot_digest.dispatch_digest(db_session, period="week")

    assert watched["prose"] == []
    assert (sent, watched["sent"]) == (0, [])


@time_machine.travel(NOW, tick=False)
async def test_a_channel_without_the_digest_asks_the_provider_nothing(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    await _channel(db_session, "sync_error,daily_alerts,monthly_report")

    sent = await copilot_digest.dispatch_digest(db_session, period="week")

    assert watched["prose"] == []
    assert (sent, watched["sent"]) == (0, [])


@time_machine.travel(NOW, tick=False)
async def test_a_switched_off_channel_with_the_digest_asks_the_provider_nothing(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    await _channel(db_session, "copilot_digest", active=False)

    sent = await copilot_digest.dispatch_digest(db_session, period="week")

    assert watched["prose"] == []
    assert (sent, watched["sent"]) == (0, [])


@time_machine.travel(NOW, tick=False)
async def test_an_active_channel_with_the_digest_gets_it_written(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    """The positive control: the trigger is read the way the channels read it, padding and all."""
    await _channel(db_session, "sync_error, copilot_digest ")

    assert await copilot_digest.dispatch_digest(db_session, period="week") == 1
    assert len(watched["prose"]) == 1
    assert watched["sent"] == [nc.TRIGGER_COPILOT_DIGEST]


@time_machine.travel(NOW, tick=False)
async def test_the_monthly_report_waits_for_a_channel_of_its_own(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    await _channel(db_session, "copilot_digest")

    sent = await copilot_digest.dispatch_digest(
        db_session, period="month", trigger=nc.TRIGGER_MONTHLY_REPORT
    )

    assert watched["prose"] == []
    assert (sent, watched["sent"]) == (0, [])


@time_machine.travel(NOW, tick=False)
async def test_the_monthly_report_is_written_for_a_channel_that_lists_it(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    await _channel(db_session, "monthly_report")

    sent = await copilot_digest.dispatch_digest(
        db_session, period="month", trigger=nc.TRIGGER_MONTHLY_REPORT
    )

    assert sent == 1
    assert len(watched["prose"]) == 1
    assert watched["sent"] == [nc.TRIGGER_MONTHLY_REPORT]


@time_machine.travel(NOW, tick=False)
async def test_a_mistyped_trigger_is_refused_before_anything_is_written(
    db_session: AsyncSession, watched: dict[str, list[Any]]
) -> None:
    """The gate must not turn a trigger nothing knows into a quiet 0: the channels refuse it."""
    await _channel(db_session, "copilot_digest")

    with pytest.raises(ValueError, match="Unsupported trigger 'copilot_digset'"):
        await copilot_digest.dispatch_digest(db_session, period="week", trigger="copilot_digset")
    assert watched["prose"] == []
    assert watched["sent"] == []
