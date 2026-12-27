"""A scheduled report on the last day, and one with no mail server to go through (#1629).

Two ways a schedule failed its reader, both driven here through the dispatcher on the clock:

1. THE LAST DAY NEVER WENT OUT WHILE FIGURES WERE LATE. The three days of grace (section 24) were
   a sum of day numbers, and a schedule due on the 31st asked for day 34, which no month has.
   Measured: due on the last day with figures through 20 September and dispatched every morning
   from 31 October to 31 December, nothing was sent at all. The days are calendar days now, they
   run into the next month, and the send they held carries the window of the day it fell due.
2. WITHOUT A MAIL SERVER A REPORT COUNTED AS SENT. With `SMTP_HOST` empty the mailer writes the
   mail to a local outbox and says so; the dispatcher stored the row as `sent`, moved on to the
   next window, and the dialog counted a report nobody had received.

Every pass runs without a `run_date`, so the dispatcher reads today off the clock the way the
08:10 job does, and time_machine moves that clock one morning at a time.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import local_tz
from app.models.auth import AuthUser
from app.models.report_template import (
    ReportSubscription,
    ReportSubscriptionDispatch,
    ReportTemplate,
)
from app.services import report_mailer
from app.services import report_subscriptions as subscription_service
from app.services.report_mailer import ReportMailDelivery
from tests.test_report_templates import _seed_account, _txn

_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {
                "key": "top_merchants",
                "dimensions": ["merchant"],
                "metrics": ["amount"],
            },
        }
    ],
}


def _morning(day: date) -> time_machine.travel:
    """The 08:10 job's moment on `day`, on the reader's clock."""
    return time_machine.travel(datetime.combine(day, time(8, 10), tzinfo=local_tz()), tick=False)


async def _schedule(db: AsyncSession, tag: str, *, day_of_month: int) -> ReportSubscription:
    """A monthly PDF schedule on a saved report, owned by the one user."""
    owner = AuthUser(username=f"sched_{tag}", password_hash="dummy_hash")
    db.add(owner)
    await db.flush()
    db.add(
        ReportTemplate(
            id=f"tpl_{tag}",
            user_id=owner.id,
            name="Cashflow",
            config_json=_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    subscription = ReportSubscription(
        id=f"rpt_sub_{tag}",
        user_id=owner.id,
        name="Monthly",
        recipient_email="reader@example.test",
        report_format="pdf",
        template_id=f"tpl_{tag}",
        period_strategy="previous_month",
        locale="en",
        day_of_month=day_of_month,
        is_active=True,
    )
    db.add(subscription)
    await db.commit()
    return subscription


def _no_frontend(monkeypatch: pytest.MonkeyPatch) -> None:
    """The render and the mail's words both ask the frontend; they are answered here instead."""

    async def _render(**_kwargs: object) -> bytes:
        return b"%PDF-1.4 stub"

    async def _cannot_answer(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr("app.services.report_pdf_renderer.generate_template_pdf_bytes", _render)
    monkeypatch.setattr("app.services.report_pdf_renderer.fetch_period_words", _cannot_answer)


async def _history(db: AsyncSession) -> list[tuple[str, date, date]]:
    rows = (
        await db.execute(
            select(ReportSubscriptionDispatch).order_by(ReportSubscriptionDispatch.sent_at)
        )
    ).scalars()
    return [(row.status, row.period_from, row.period_to) for row in rows]


@pytest.mark.asyncio
async def test_the_last_day_goes_out_after_its_three_days_carrying_its_own_window(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _no_frontend(monkeypatch)

    async def _mail_server_took_it(**_kwargs: object) -> ReportMailDelivery:
        return ReportMailDelivery(provider="smtp", mocked=False)

    monkeypatch.setattr(subscription_service, "send_report_email", _mail_server_took_it)
    subscription = await _schedule(db_session, "lastday", day_of_month=31)
    account = await _seed_account(db_session, account_id="acc_lastday")
    # A stalled bank link: the ledger ends on 20 September and does not move again.
    db_session.add(
        _txn(
            txn_id="lastday1",
            account_id=account.id,
            booking_date=date(2026, 9, 20),
            amount=-12.0,
            category_id=None,
            counterparty_name="Shop",
        )
    )
    await db_session.commit()

    sent_on: list[date] = []
    day = date(2026, 10, 31)
    while day <= date(2026, 12, 31):
        with _morning(day):
            stats = await subscription_service.dispatch_due_report_subscriptions(db_session)
        assert stats["failed"] == 0, day
        if stats["sent"]:
            sent_on.append(day)
        day += timedelta(days=1)

    # Due on 31 October and on 30 November; each waits its three days, then goes regardless.
    assert sent_on == [date(2026, 11, 3), date(2026, 12, 3)]
    # Each carries the window of the day it FELL DUE -- September, then October -- and not the
    # one of the morning it left on, which would have skipped September altogether.
    assert await _history(db_session) == [
        ("sent", date(2026, 9, 1), date(2026, 9, 30)),
        ("sent", date(2026, 10, 1), date(2026, 10, 31)),
    ]
    assert subscription.last_sent_period == "2026-10-01..2026-10-31"


@pytest.mark.asyncio
async def test_a_report_only_written_to_the_local_outbox_is_not_sent(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def _not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_setup)
    _no_frontend(monkeypatch)
    # The real mailer with no mail server behind it: it writes the mail to its outbox.
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: False)
    monkeypatch.setattr(
        report_mailer.get_settings(), "REPORT_SHARE_MOCK_DIR", tmp_path, raising=False
    )
    subscription = await _schedule(db_session, "nosmtp", day_of_month=1)

    with _morning(date(2026, 10, 1)):
        stats = await subscription_service.dispatch_due_report_subscriptions(db_session)

    assert (stats["sent"], stats["failed"]) == (0, 1)
    assert list(tmp_path.glob("*.pdf")), "the mail was written to the outbox, and only there"
    assert await _history(db_session) == [("failed", date(2026, 9, 1), date(2026, 9, 30))]
    assert subscription.last_error == subscription_service.NO_MAIL_SERVER
    assert subscription.last_sent_period is None, "September is still owed"
    assert subscription.last_sent_at is None
    listed = (await client.get("/api/v1/reports/subscriptions")).json()
    assert (listed[0]["sent_count"], listed[0]["last_sent_at"]) == (0, None)
    # The test button says the same thing, rather than a 200 over a mail nobody got.
    with _morning(date(2026, 10, 1)):
        tried = await client.post(f"/api/v1/reports/subscriptions/{subscription.id}/test")
    assert tried.status_code == 502, tried.text
    assert subscription_service.NO_MAIL_SERVER in tried.json()["detail"]

    # A mail server is set that day: the next morning's pass sends what is still owed.
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)
    monkeypatch.setattr(
        report_mailer,
        "_send_via_smtp",
        lambda **_kwargs: ReportMailDelivery(provider="smtp", mocked=False),
    )
    with _morning(date(2026, 10, 2)):
        stats = await subscription_service.dispatch_due_report_subscriptions(db_session)

    assert (stats["sent"], stats["failed"]) == (1, 0)
    assert subscription.last_sent_period == "2026-09-01..2026-09-30"
    assert subscription.last_error is None
