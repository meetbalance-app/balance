"""The sender's own subject line, and the newline that must never reach a header.

HER §14 (4 September 2026): the send dialog carries "één regel onderwerp voorgevuld als
`titel · periode`". Prefilled with what the server would have written anyway, so an untouched
field sends exactly what a recurring delivery sends — and an edited one says what the sender
wants.

WHY THIS FILE EXISTS AT ALL, given the field is optional and small: a subject is a mail HEADER.
A string with a carriage return in it does not render badly, it ENDS the header and starts the
next one, so a reader-supplied subject is the classic header-injection surface. Both halves are
tested: the schema (the API's own door) and `_sanitize_subject` (the sink every caller passes).
Two checks for one property is deliberate, and the sink is the one that survives a new caller.
"""

from __future__ import annotations

import email
import smtplib
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.report_template import ReportArchiveShareRequest
from app.services import report_mailer
from app.services.report_mailer import _build_email_subject, _sanitize_subject


class TestSubjectSanitising:
    def test_a_newline_cannot_start_a_second_header(self) -> None:
        injected = "Report\r\nBcc: someone@example.com"
        assert _sanitize_subject(injected) == "Report Bcc: someone@example.com"
        assert "\r" not in (_sanitize_subject(injected) or "")
        assert "\n" not in (_sanitize_subject(injected) or "")

    def test_the_schema_refuses_it_at_the_door_too(self) -> None:
        body = ReportArchiveShareRequest(
            recipient_email="reader@example.com",
            subject="Augustus\nBcc: someone@example.com",
        )
        assert body.subject == "Augustus Bcc: someone@example.com"

    def test_blank_is_absent_rather_than_an_empty_subject(self) -> None:
        assert _sanitize_subject("   ") is None
        assert _sanitize_subject(None) is None
        assert ReportArchiveShareRequest(recipient_email="a@b.com", subject="  ").subject is None

    def test_a_subject_that_is_too_long_is_refused(self) -> None:
        with pytest.raises(ValidationError):
            ReportArchiveShareRequest(recipient_email="a@b.com", subject="x" * 201)


class TestSubjectFallback:
    def test_an_untouched_field_sends_what_the_server_would_have_written(self) -> None:
        """The prefill and the fallback are the same sentence, which is why blank is safe."""
        assert _build_email_subject("Huishoudelijke cashflow", "1 – 31 augustus 2026") == (
            "Huishoudelijke cashflow · 1 – 31 augustus 2026"
        )


class TestTheReportNameInTheSubject:
    """The report's own name reaches the Subject too (#2026), and the API takes it with only a
    strip: a subscription or a shared file named with a line break stopped every send of it."""

    @pytest.mark.parametrize("name", ["Monthly\nreport", "Monthly\r\nBcc: someone@example.com"])
    async def test_a_line_break_in_the_name_is_mailed_as_one_line(
        self, monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        mailed: list[str] = []

        class _SMTP:
            def __init__(self, *_args: object, **_kwargs: object) -> None: ...
            def __enter__(self) -> _SMTP:
                return self
            def __exit__(self, *_exc: object) -> None: ...
            def ehlo(self) -> None: ...
            def starttls(self, **_kwargs: object) -> None: ...
            def sendmail(self, _sender: str, _to: list[str], message: str) -> None:
                mailed.append(message)

        settings = get_settings()
        monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.test", raising=False)
        monkeypatch.setattr(settings, "SMTP_USER", "", raising=False)
        monkeypatch.setattr(report_mailer, "check_address", lambda *_args, **_kwargs: None)
        monkeypatch.setattr(smtplib, "SMTP", _SMTP)

        await report_mailer.send_report_email(
            recipient_email="reader@example.com",
            report_name=name,
            generated_at=datetime(2026, 9, 1, tzinfo=UTC),
            custom_message=None,
            attachment_name="monthly.pdf",
            pdf_bytes=b"%PDF-1.4",
        )

        assert len(mailed) == 1
        message = email.message_from_string(mailed[0])
        assert message["Subject"] == " ".join(name.split())
        assert message["Bcc"] is None
