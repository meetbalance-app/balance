"""The daily digest names the bank connection in words, not by its message keys (#1973).

The sync's alerts carry keys the dashboard translates (`alert.label.bankConnection`,
`alert.msg.tokenExpiringDays:2`). The channel digest, the alert mail and the push digest have no
dictionary, and printed them as they came: "[CRITICAL] alert.label.bankConnection:
alert.msg.tokenExpired". `collect_active_alerts`, the one door all three read through, now hands
them English. The dashboard's own alerts keep their keys.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.timezone import today_local
from app.schemas.dashboard import SyncStatus
from app.services import alerts as alerts_service
from app.services import email_alerts, push_notifications
from app.services import notification_channels as nc

pytestmark = pytest.mark.asyncio

EXPIRED = SyncStatus(status="expired", days_until_expiry=-2, expiry_date=today_local() - timedelta(days=2))
EXPIRING = SyncStatus(status="warning", days_until_expiry=2, expiry_date=today_local() + timedelta(days=2))


def _sync_status(status: SyncStatus, error: str | None = None) -> SyncStatus:
    return status.model_copy(update={"last_error": error})


@pytest.mark.parametrize(
    ("status", "words"),
    [
        (EXPIRED, "The bank connection has expired; link the bank again."),
        (EXPIRING, "The bank connection expires in 2 day(s)."),
    ],
    ids=["expired", "expiring"],
)
async def test_the_mail_the_channels_and_the_push_print_words(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, status: SyncStatus, words: str
) -> None:
    monkeypatch.setattr(email_alerts, "get_sync_status", lambda: _sync_status(status, "Provider error"))

    collected = await email_alerts.collect_active_alerts(db_session)

    sync = [a for a in collected if a.kind == "sync_error"]
    assert {a.label for a in sync} == {"Bank connection", "Sync"}, sync
    assert words in [a.message for a in sync]
    critical = [a for a in collected if a.severity == "critical"]
    warnings = [a for a in collected if a.severity == "warning"]
    texts = {
        "channels": nc.build_alert_digest(collected)[1],
        "mail": email_alerts._build_text(critical, warnings),
        "mail html": email_alerts._build_html(critical, warnings),
        "push": push_notifications._build_daily_alert_payload(collected)[1],
    }
    for where, text in texts.items():
        assert "alert." not in text, (where, text)
    assert f"Bank connection: {words}" in texts["channels"]


async def test_the_daily_job_hands_the_channels_words(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(email_alerts, "get_sync_status", lambda: _sync_status(EXPIRED))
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
    assert all("alert." not in body and "Bank connection" in body for body in told), told


async def test_the_dashboard_keeps_its_keys(db_session: AsyncSession) -> None:
    found = await alerts_service.detect_alerts(
        db_session, low_balance_threshold=0, sync_status=EXPIRED, reference=today_local()
    )
    assert "alert.label.bankConnection" in [a.label for a in found], "the screen translates them itself"
