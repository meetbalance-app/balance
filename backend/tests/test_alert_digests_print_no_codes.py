"""The daily digests print a goal's target date in words, not as the code the screen reads (#2122, item 1).

A goal behind its pace carries `target:<date>` as its message, a code the dashboard sets aside for
its own figures. The mail, the channel digest and the push digest have no dictionary and printed
it as it came: "[WARNING] Holiday fund: target:2027-03-01". `collect_active_alerts`, the one door
they read through, already turned the sync's keys into English (#1973); it now turns the goal's
code into a sentence with its pace and the pace it needs.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.dashboard import Alert, SyncStatus
from app.services import email_alerts, push_notifications
from app.services import notification_channels as nc

pytestmark = pytest.mark.asyncio

EXPIRED = SyncStatus(status="expired", days_until_expiry=-2, expiry_date=today_local() - timedelta(days=2))
GOAL = "Holiday fund"


async def _a_goal_behind(db: AsyncSession) -> str:
    target = today_local() + timedelta(days=300)
    # Seen a year, EUR 10 arrived last month: a pace far below the one 3000 by the target needs.
    db.add(Account(id="acc_goal_2122", iban="NL05TEST0000021221", name=GOAL, balance=100.0,
                   currency="EUR", is_active=True, is_manual=False, savings_goal=3000.0,
                   savings_target_date=target,
                   created_at=datetime.combine(today_local() - timedelta(days=365), time(9, 0))))
    await db.flush()
    last_month = (today_local().replace(day=1) - timedelta(days=1)).replace(day=1)
    db.add(Transaction(id="txn_goal_2122", account_id="acc_goal_2122", booking_date=last_month,
                       value_date=last_month, amount=10.0, currency="EUR", description="Transfer",
                       is_internal_transfer=True))
    await db.flush()
    return target.isoformat()


async def test_the_mail_the_channels_and_the_push_print_no_code(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email_alerts, "get_sync_status", lambda: EXPIRED)
    by = await _a_goal_behind(db_session)

    collected = await email_alerts.collect_active_alerts(db_session)

    goal = next(a for a in collected if a.kind == "goal_risk")
    token = next(a for a in collected if a.id == "sync:token")
    assert isinstance(goal.amount, Money) and isinstance(goal.limit, Money)
    pace, needed = push_notifications.amount_text(goal.amount), push_notifications.amount_text(goal.limit)
    assert goal.message == f"Behind schedule: {pace} a month against the {needed} a month it needs by {by}."
    pair = [goal, token]
    critical = [a for a in pair if a.severity == "critical"]
    warnings = [a for a in pair if a.severity == "warning"]
    texts = {
        "channels": nc.build_alert_digest(pair)[1],
        "mail": email_alerts._build_text(critical, warnings),
        "mail html": email_alerts._build_html(critical, warnings),
        "push": push_notifications._build_daily_alert_payload(pair)[1],
    }
    for where, text in texts.items():
        assert GOAL in text and "Bank connection" in text, (where, text)
        assert "target:" not in text and "alert." not in text, (where, text)


async def test_the_daily_job_tells_the_goal_in_words(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    by = await _a_goal_behind(db_session)
    await db_session.commit()
    told: list[str] = []

    async def _channels(_db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None) -> int:
        told.append(body)
        return 1

    async def _push(_db: AsyncSession, trigger: str, *, title: str, body: str, url: str = "/") -> tuple[int, int]:
        told.append(body)
        return 1, 1

    monkeypatch.setattr(nc, "dispatch_apprise_notification", _channels)
    monkeypatch.setattr(push_notifications, "send_push", _push)

    await main._scheduled_alert_email()

    assert len(told) == 2, told
    channels = told[0]
    assert f"{GOAL}: Behind schedule: €" in channels and f"a month it needs by {by}." in channels, channels
    assert all("target:" not in body for body in told), told


@pytest.mark.parametrize(
    ("alert", "words"),
    [
        (
            Alert(id="goal_risk:a", kind="goal_risk", severity="warning", label=GOAL, base_currency="EUR",
                  amount=None, limit=Money(Decimal("290.00"), "EUR"), message="target:2027-03-01"),
            "Behind schedule to reach its target by 2027-03-01.",
        ),
        (
            Alert(id="sync:last_error", kind="sync_error", severity="critical", label="Sync",
                  message="target:unreachable"),
            "target:unreachable",
        ),
    ],
    ids=["a withheld pace names no figure", "only a goal's message is its target"],
)
async def test_the_sentence_holds_back_what_it_cannot_say(alert: Alert, words: str) -> None:
    assert email_alerts._message_in_words(alert) == words
