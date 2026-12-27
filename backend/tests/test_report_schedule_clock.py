"""A scheduled PDF says when it was made in the reader's clock (#1800).

The dispatcher handed the render page its moment as naive UTC (`now_utc().isoformat()`), and the
page formatted it in the headless browser, where a moment without a zone is read as local time and
printed as it stands: a report made at 23:30 UTC on 15 January said "15 Jan, 23:30" where the
reader's clock read 00:30 on the 16th. The moment now travels with its offset and the zone travels
by name, as it already did for the mail's line (`fetch_period_words`).
"""

from __future__ import annotations

from datetime import UTC, date, datetime

import httpx
import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.report_template import ReportSubscription, ReportTemplate
from app.services import report_subscriptions as subscription_service
from app.services.report_mailer import ReportMailDelivery
from tests.test_report_pdf_renderer import _TEMPLATE_CONFIG

pytestmark = pytest.mark.asyncio


async def test_a_report_made_at_2330_utc_in_winter_carries_the_amsterdam_date_and_hour(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payloads: list[dict[str, object]] = []

    def _capture_session(payload: dict[str, object], **_kwargs: object) -> str:
        payloads.append(payload)
        return "sess_clock"

    async def _fake_post(_self: object, _url: str, **_kwargs: object) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.4 clock")

    async def _stub_send(**_kwargs: object) -> ReportMailDelivery:
        return ReportMailDelivery(provider="smtp", mocked=False)

    async def _no_words(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr("app.services.report_render_session.create_render_session", _capture_session)
    monkeypatch.setattr("httpx.AsyncClient.post", _fake_post)
    monkeypatch.setattr(subscription_service, "send_report_email", _stub_send)
    monkeypatch.setattr("app.services.report_pdf_renderer.fetch_period_words", _no_words)

    db_session.add(AuthUser(username="clock_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    db_session.add(
        ReportTemplate(
            id="tpl_clock",
            user_id=owner_id,
            name="Board pack",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    subscription = ReportSubscription(
        id="rpt_sub_clock",
        user_id=owner_id,
        name="Board pack PDF",
        recipient_email="board@example.com",
        report_format="pdf",
        template_id="tpl_clock",
        period_strategy="previous_month",
        locale="en",
        day_of_month=16,
        is_active=True,
    )
    db_session.add(subscription)
    await db_session.commit()

    with time_machine.travel(datetime(2026, 1, 15, 23, 30, tzinfo=UTC), tick=False):
        await subscription_service.dispatch_subscription_once(
            db=db_session,
            subscription=subscription,
            run_date=date(2026, 1, 16),
            mark_sent=True,
        )

    assert len(payloads) == 1, payloads
    payload = payloads[0]
    assert payload["generated_at"] == "2026-01-16T00:30:00+01:00"
    assert payload["time_zone"] == "Europe/Amsterdam"
