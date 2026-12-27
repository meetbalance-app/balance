"""Tests for SMTP error handling on hosted vs self-hosted installations.

On a hosted installation (BALANCE_DEPLOYMENT=cloud), a failed mail send catches
smtplib.SMTPException and OSError, logs the detail (redacted), and raises a generic
sentence ("Email delivery failed.") so the hosting side's mail host isn't leaked to the user.
A self-hosted installation keeps the original error text unchanged.
"""

from __future__ import annotations

import logging
import smtplib
from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import now_utc
from app.models.auth import AuthUser
from app.models.report_template import ReportArchive
from app.services import report_mailer
from app.services import report_subscriptions as subscription_service
from tests.test_report_schedule_delivery import _schedule


@pytest.mark.asyncio
async def test_hosted_installation_hides_smtp_error_detail(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "BALANCE_DEPLOYMENT", "cloud", raising=False)
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)

    fake_host_error = "550 5.7.1 Host smtp-internal.cloud-host.net rejected sender"

    def _failing_smtp(*args: object, **kwargs: object) -> None:
        raise smtplib.SMTPException(fake_host_error)

    monkeypatch.setattr(smtplib, "SMTP", _failing_smtp)

    caplog.set_level(logging.WARNING)

    with pytest.raises(RuntimeError) as exc_info:
        await report_mailer.send_report_email(
            recipient_email="customer@example.test",
            report_name="Monthly Report",
            generated_at=now_utc(),
            custom_message=None,
            attachment_name="report.pdf",
            pdf_bytes=b"%PDF-1.4",
        )

    assert str(exc_info.value) == "Email delivery failed."
    assert "smtp-internal.cloud-host.net" not in str(exc_info.value)

    # Check that log holds the redacted detail
    assert "SMTP send failed:" in caplog.text
    assert "SMTPException" in caplog.text


@pytest.mark.asyncio
async def test_hosted_installation_hides_os_error_detail(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "BALANCE_DEPLOYMENT", "cloud", raising=False)
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)

    fake_os_error = "Connection refused by smtp-gateway.cloud-host.net:25"

    def _failing_connect(*args: object, **kwargs: object) -> None:
        raise OSError(fake_os_error)

    monkeypatch.setattr(smtplib, "SMTP", _failing_connect)

    caplog.set_level(logging.WARNING)

    with pytest.raises(RuntimeError) as exc_info:
        await report_mailer.send_report_email(
            recipient_email="customer@example.test",
            report_name="Monthly Report",
            generated_at=now_utc(),
            custom_message=None,
            attachment_name="report.pdf",
            pdf_bytes=b"%PDF-1.4",
        )

    assert str(exc_info.value) == "Email delivery failed."
    assert "smtp-gateway.cloud-host.net" not in str(exc_info.value)

    assert "SMTP send failed:" in caplog.text
    assert "OSError" in caplog.text


@pytest.mark.asyncio
async def test_selfhost_installation_keeps_smtp_error_detail(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    settings = get_settings()
    monkeypatch.setattr(settings, "BALANCE_DEPLOYMENT", "selfhost", raising=False)
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)

    fake_host_error = "550 5.7.1 Host mail.my-own-domain.com rejected sender"

    def _failing_smtp(*args: object, **kwargs: object) -> None:
        raise smtplib.SMTPException(fake_host_error)

    monkeypatch.setattr(smtplib, "SMTP", _failing_smtp)

    caplog.set_level(logging.WARNING)

    with pytest.raises(smtplib.SMTPException) as exc_info:
        await report_mailer.send_report_email(
            recipient_email="owner@example.test",
            report_name="Monthly Report",
            generated_at=now_utc(),
            custom_message=None,
            attachment_name="report.pdf",
            pdf_bytes=b"%PDF-1.4",
        )

    assert fake_host_error in str(exc_info.value)
    assert "SMTP send failed:" in caplog.text


@pytest.mark.asyncio
async def test_subscription_last_error_on_hosted_and_selfhost(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)

    async def _render(**_kwargs: object) -> bytes:
        return b"%PDF-1.4 stub"

    async def _cannot_answer(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr("app.services.report_pdf_renderer.generate_template_pdf_bytes", _render)
    monkeypatch.setattr("app.services.report_pdf_renderer.fetch_period_words", _cannot_answer)

    fake_error = "550 5.7.1 Host secret-mail-node.cloud.internal refused"

    def _failing_smtp(*args: object, **kwargs: object) -> None:
        raise smtplib.SMTPException(fake_error)

    monkeypatch.setattr(smtplib, "SMTP", _failing_smtp)

    # 1. On Cloud
    monkeypatch.setattr(settings, "BALANCE_DEPLOYMENT", "cloud", raising=False)
    sub_cloud = await _schedule(db_session, "cloud_sub", day_of_month=1)

    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 6, 20)
    )
    assert stats["failed"] == 1
    assert "secret-mail-node.cloud.internal" not in (sub_cloud.last_error or "")
    assert "Email delivery failed." in (sub_cloud.last_error or "")

    # 2. On Selfhost
    sub_cloud.is_active = False
    await db_session.commit()

    monkeypatch.setattr(settings, "BALANCE_DEPLOYMENT", "selfhost", raising=False)
    sub_selfhost = await _schedule(db_session, "selfhost_sub", day_of_month=1)

    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 6, 20)
    )
    assert stats["failed"] == 1
    assert "secret-mail-node.cloud.internal" in (sub_selfhost.last_error or "")


@pytest.mark.asyncio
@pytest.mark.parametrize(("deployment", "host_shown"), [("cloud", False), ("selfhost", True)])
async def test_the_502_answer_names_the_mail_host_only_on_a_self_hosted_installation(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    deployment: str,
    host_shown: bool,
) -> None:
    """The answer the reader sees (#2523): a share whose send fails answers 502 with the reason."""
    settings = get_settings()
    monkeypatch.setattr(settings, "BALANCE_DEPLOYMENT", deployment, raising=False)
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: True)

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    def _failing_smtp(*args: object, **kwargs: object) -> None:
        raise smtplib.SMTPException("550 5.7.1 Host relay-7.mail.hosting.internal rejected sender")

    monkeypatch.setattr(smtplib, "SMTP", _failing_smtp)

    db_session.add(AuthUser(username="share_mail_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    archive_dir = settings.REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)
    stored = archive_dir / "rpt_arc_mail_fail.pdf"
    stored.write_bytes(b"%PDF-1.4 stub")
    db_session.add(
        ReportArchive(
            id="rpt_arc_mail_fail",
            user_id=owner_id,
            filename="mail-fail.pdf",
            storage_path=str(stored),
            created_at=datetime(2026, 6, 5, 9, 0, 0),
        )
    )
    await db_session.commit()

    answer = await client.post(
        "/api/v1/reports/archive/rpt_arc_mail_fail/share",
        json={"recipient_email": "board@example.com"},
    )

    assert answer.status_code == 502
    assert ("relay-7.mail.hosting.internal" in answer.json()["detail"]) is host_shown
