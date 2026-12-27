"""What one hosted installation may send through the hosting side's mail server (#2334).

Mails in the past hour, mails in the past 24 hours and different addresses in the past 24 hours are
counted in the installation's own database and refused past their limit with one sentence, before
anything reaches the server. Self-hosted, nothing is counted. The limits come from the process
environment alone on a cloud tenant.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.app_setting import AppSetting
from app.models.auth import AuthUser
from app.schemas.dashboard import Alert
from app.services import email_alerts, hosted_mail_limit, outbound_destination, report_mailer
from app.services.hosted_mail_limit import MailLimitReached
from tests.test_cloud_deployment import _cloud

START = datetime(2026, 11, 18, 9, 0, 0)

HOUR_SENTENCE = (
    "This installation has sent its limit of 3 emails in the past hour; please try again later."
)
DAY_SENTENCE = "This installation has sent its limit of 5 emails in the past 24 hours; please try again tomorrow."
RECIPIENT_SENTENCE = (
    "This installation has emailed its limit of 2 different addresses in the past 24 hours; "
    "send to an address used in that time, or try again tomorrow."
)


class _Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    clock = _Clock()
    monkeypatch.setattr(hosted_mail_limit, "now_utc", clock)
    return clock


@pytest.fixture
def hosted(
    monkeypatch: pytest.MonkeyPatch, own_session: None, db_session: AsyncSession, clock: _Clock
) -> None:
    """A cloud tenant on the hosting side's mail server, with small limits.

    After `db_session`, whose setup builds the settings afresh: set before it, the limits are lost."""
    settings = get_settings()
    for name, value in {
        "SMTP_HOSTED_PER_HOUR": 3,
        "SMTP_HOSTED_PER_DAY": 5,
        "SMTP_HOSTED_RECIPIENTS_PER_DAY": 2,
    }.items():
        monkeypatch.setattr(settings, name, value, raising=False)
    monkeypatch.setattr(
        outbound_destination, "hosting_side_mail_server", lambda: ("relay.example.test", 587)
    )


async def _stored(db: AsyncSession) -> list[Any]:
    db.expire_all()
    row = await db.get(AppSetting, hosted_mail_limit.SENDS_KEY)
    return [] if row is None else json.loads(row.value)


# ── The limits ───────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_hour_limit_refuses_with_its_sentence_and_frees_up_an_hour_later(
    hosted: None, clock: _Clock, db_session: AsyncSession
) -> None:
    for _ in range(3):
        await hosted_mail_limit.reserve("owner@example.test")
    with pytest.raises(MailLimitReached) as refused:
        await hosted_mail_limit.reserve("owner@example.test")
    assert (str(refused.value), refused.value.reason) == (HOUR_SENTENCE, "hour")
    # A refusal counts nothing.
    assert len(await _stored(db_session)) == 3

    clock.now = START + timedelta(minutes=61)
    await hosted_mail_limit.reserve("owner@example.test")
    assert len(await _stored(db_session)) == 4


@pytest.mark.asyncio
async def test_the_day_limit_refuses_with_its_sentence_and_frees_up_a_day_later(
    hosted: None, clock: _Clock, db_session: AsyncSession
) -> None:
    for minutes in (0, 70, 140, 210, 280):
        clock.now = START + timedelta(minutes=minutes)
        await hosted_mail_limit.reserve("owner@example.test")
    clock.now = START + timedelta(hours=10)
    with pytest.raises(MailLimitReached) as refused:
        await hosted_mail_limit.reserve("owner@example.test")
    assert (str(refused.value), refused.value.reason) == (DAY_SENTENCE, "day")

    # The first send leaves the 24-hour window; the stored log drops it.
    clock.now = START + timedelta(hours=24, minutes=1)
    await hosted_mail_limit.reserve("owner@example.test")
    assert len(await _stored(db_session)) == 5


@pytest.mark.asyncio
async def test_the_recipient_rule_refuses_a_new_address_past_the_limit_but_not_a_known_one(
    hosted: None, clock: _Clock, db_session: AsyncSession
) -> None:
    await hosted_mail_limit.reserve("owner@example.test")
    clock.now = START + timedelta(minutes=70)
    await hosted_mail_limit.reserve("accountant@example.test")
    clock.now = START + timedelta(minutes=140)
    with pytest.raises(MailLimitReached) as refused:
        await hosted_mail_limit.reserve("stranger@example.test")
    assert (str(refused.value), refused.value.reason) == (RECIPIENT_SENTENCE, "recipients")
    # An address used in the window may be mailed again, whatever its case or spacing.
    await hosted_mail_limit.reserve("  Owner@Example.TEST ")
    # A new address goes through once the first two have left the window.
    clock.now = START + timedelta(hours=26)
    await hosted_mail_limit.reserve("stranger@example.test")
    # The log keeps a digest per send, never the address.
    stored = await _stored(db_session)
    assert "example.test" not in json.dumps(stored)


@pytest.mark.asyncio
async def test_check_refuses_like_reserve_and_counts_nothing(
    hosted: None, db_session: AsyncSession
) -> None:
    for _ in range(3):
        await hosted_mail_limit.check("owner@example.test")
    assert await _stored(db_session) == []
    for _ in range(3):
        await hosted_mail_limit.reserve("owner@example.test")
    with pytest.raises(MailLimitReached, match="in the past hour"):
        await hosted_mail_limit.check("owner@example.test")


@pytest.mark.parametrize(
    "value", ["not json", '{"a": 1}', '[["yesterday", "x"]]', "[[1, 2]]", "[[1, 2, 3]]"]
)
@pytest.mark.asyncio
async def test_a_log_this_module_did_not_write_counts_as_a_full_day_not_an_empty_one(
    hosted: None, clock: _Clock, db_session: AsyncSession, value: str
) -> None:
    db_session.add(AppSetting(key=hosted_mail_limit.SENDS_KEY, value=value))
    await db_session.commit()
    with pytest.raises(MailLimitReached, match="past hour|past 24 hours"):
        await hosted_mail_limit.check("owner@example.test")
    with pytest.raises(MailLimitReached, match="past hour|past 24 hours"):
        await hosted_mail_limit.reserve("owner@example.test")
    # Written back as a readable full day, which ages out: mail goes again a day later.
    assert len(await _stored(db_session)) == 5
    clock.now = START + timedelta(hours=24, minutes=1)
    await hosted_mail_limit.reserve("owner@example.test")
    assert len(await _stored(db_session)) == 1


@pytest.mark.asyncio
async def test_a_self_hosted_installation_counts_nothing(
    monkeypatch: pytest.MonkeyPatch, own_session: None, db_session: AsyncSession
) -> None:
    monkeypatch.setattr(outbound_destination, "hosting_side_mail_server", lambda: None)
    monkeypatch.setattr(get_settings(), "SMTP_HOSTED_PER_HOUR", 1, raising=False)
    for _ in range(5):
        await hosted_mail_limit.check("owner@example.test")
        await hosted_mail_limit.reserve("owner@example.test")
    assert await _stored(db_session) == []


# ── Every sender is held to it before the server is contacted ────────────────────────────────


@pytest.mark.asyncio
async def test_a_report_mail_past_the_limit_never_reaches_the_server(
    hosted: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []

    def _send(**kwargs: Any) -> report_mailer.ReportMailDelivery:
        sent.append(kwargs["recipient_email"])
        return report_mailer.ReportMailDelivery(provider="smtp", mocked=False)

    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)
    monkeypatch.setattr(report_mailer, "_send_via_smtp", _send)

    async def _mail() -> None:
        await report_mailer.send_report_email(
            recipient_email="owner@example.test",
            report_name="Monthly",
            generated_at=START,
            custom_message=None,
            attachment_name="report.pdf",
            pdf_bytes=b"%PDF-1.4",
        )

    for _ in range(3):
        await _mail()
    with pytest.raises(MailLimitReached, match="in the past hour"):
        await _mail()
    assert sent == ["owner@example.test"] * 3


@pytest.mark.asyncio
async def test_the_alert_mail_past_the_limit_never_reaches_the_server(
    hosted: None, monkeypatch: pytest.MonkeyPatch, db_session: AsyncSession
) -> None:
    settings = get_settings()
    for name, value in {
        "SMTP_HOST": "relay.example.test",
        "ALERT_EMAIL_TO": "owner@example.test",
        "ALERT_EMAIL_ENABLED": True,
    }.items():
        monkeypatch.setattr(settings, name, value, raising=False)
    delivered: list[str] = []
    monkeypatch.setattr(email_alerts, "check_address", lambda *_a, **_k: None)
    monkeypatch.setattr(
        email_alerts, "_deliver", lambda _s, _f, to_addr, _m: delivered.append(to_addr)
    )
    alert = Alert(id="low:1", kind="low_balance", severity="critical", label="Checking")

    for _ in range(3):
        await email_alerts.send_alert_email(db_session, alerts=[alert])
    with pytest.raises(MailLimitReached, match="in the past hour"):
        await email_alerts.send_alert_email(db_session, alerts=[alert])
    assert delivered == ["owner@example.test"] * 3


# ── The refusal reaches the user as the one sentence ─────────────────────────────────────────


async def _fill_the_hour() -> None:
    for _ in range(3):
        await hosted_mail_limit.reserve("owner@example.test")


@pytest.mark.asyncio
async def test_sharing_a_report_past_the_limit_is_refused_before_the_render(
    hosted: None, client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _not_setup(_db: AsyncSession) -> bool:
        return False

    async def _render(**_kwargs: Any) -> bytes:
        raise AssertionError("rendered although the mail could not go out")

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_setup)
    monkeypatch.setattr("app.api.v1.endpoints.reports.generate_report_pdf_bytes", _render)
    db_session.add(AuthUser(username="limit_share_owner", password_hash="dummy_hash"))
    await db_session.commit()
    await _fill_the_hour()

    resp = await client.post(
        "/api/v1/reports/share",
        json={
            "recipient_email": "owner@example.test",
            "report_html": "<div id='report-builder-print-target'>Share content</div>",
            "stylesheet_hrefs": [],
            "inline_style_blocks": [],
            "file_name": "Board Pack",
            "export_profile": "standard",
        },
    )
    assert resp.status_code == 429
    assert resp.json()["detail"] == {"code": "mail_limit.hour", "message": HOUR_SENTENCE}


@pytest.mark.asyncio
async def test_a_send_refused_after_the_render_answers_with_the_sentence(
    hosted: None, client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _not_setup(_db: AsyncSession) -> bool:
        return False

    async def _render(**_kwargs: Any) -> bytes:
        # Another mail takes the last place while this one renders.
        await _fill_the_hour()
        return b"%PDF-1.4\nmock"

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_setup)
    monkeypatch.setattr("app.api.v1.endpoints.reports.generate_report_pdf_bytes", _render)
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)

    def _send(**_kwargs: Any) -> report_mailer.ReportMailDelivery:
        raise AssertionError("reached the mail server")

    monkeypatch.setattr(report_mailer, "_send_via_smtp", _send)
    db_session.add(AuthUser(username="limit_race_owner", password_hash="dummy_hash"))
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/share",
        json={
            "recipient_email": "owner@example.test",
            "report_html": "<div id='report-builder-print-target'>Share content</div>",
            "stylesheet_hrefs": [],
            "inline_style_blocks": [],
            "file_name": "Board Pack",
            "export_profile": "standard",
        },
    )
    assert resp.status_code == 429
    assert resp.json()["detail"] == {"code": "mail_limit.hour", "message": HOUR_SENTENCE}


# ── The limits are the hosting side's: from the process environment alone ────────────────────

LIMIT_ENV = ("SMTP_HOSTED_PER_HOUR", "SMTP_HOSTED_PER_DAY", "SMTP_HOSTED_RECIPIENTS_PER_DAY")


@pytest.fixture
def clean_limit_env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name in LIMIT_ENV:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_cloud_takes_the_limits_from_the_environment_only(
    clean_limit_env: pytest.MonkeyPatch,
) -> None:
    clean_limit_env.setenv("SMTP_HOSTED_PER_HOUR", "7")
    # Keyword arguments are how get_settings() lays saved settings over the rest: ignored here.
    settings = _cloud(
        SMTP_HOSTED_PER_HOUR=1000, SMTP_HOSTED_PER_DAY=1000, SMTP_HOSTED_RECIPIENTS_PER_DAY=1000
    )
    assert (
        settings.SMTP_HOSTED_PER_HOUR,
        settings.SMTP_HOSTED_PER_DAY,
        settings.SMTP_HOSTED_RECIPIENTS_PER_DAY,
    ) == (
        7,
        50,
        10,
    )


@pytest.mark.parametrize("value", ["0", "-1"])
def test_cloud_refuses_to_start_on_a_limit_below_one(
    clean_limit_env: pytest.MonkeyPatch, value: str
) -> None:
    clean_limit_env.setenv("SMTP_HOSTED_PER_DAY", value)
    with pytest.raises(ValueError, match="SMTP_HOSTED_PER_DAY must be a whole number of 1 or more"):
        _cloud()


def test_cloud_refuses_to_start_on_a_limit_that_is_not_a_number(
    clean_limit_env: pytest.MonkeyPatch,
) -> None:
    clean_limit_env.setenv("SMTP_HOSTED_PER_HOUR", "many")
    with pytest.raises(ValueError, match="SMTP_HOSTED_PER_HOUR"):
        _cloud()


def test_the_settings_routes_cannot_reach_the_send_log() -> None:
    from app.services.settings_store import DB_MANAGED_KEYS

    assert hosted_mail_limit.SENDS_KEY not in DB_MANAGED_KEYS
    assert not any(key.startswith("SMTP_HOSTED") for key in DB_MANAGED_KEYS)
