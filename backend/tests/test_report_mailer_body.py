"""The email body must name the artefact it actually carries.

A scheduled PDF that failed to render used to fall back to the Excel workbook; since #734 the
send fails instead, and a workbook goes out only for a legacy `report_format: xlsx` schedule. The
sentence describing the attachment was a constant, so every workbook arrived under "A PDF copy of
your report is attached", and the subscriber's only evidence was a file whose extension disagreed
with the mail.

Nothing in the suite read an email body: the three dispatch tests stub ``send_report_email``
away entirely, which is why the wording could stay wrong for the life of the feature. These
tests stub one layer lower, at the mock outbox, so the builders themselves are under test.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.timezone import now_utc
from app.services import report_mailer

XLSX_SUBTYPE = "vnd.openxmlformats-officedocument.spreadsheetml.sheet"


async def _send(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **kwargs: object) -> tuple[str, str]:
    """Send through the mock outbox and return (html, text) of the one mail written."""
    settings = report_mailer.get_settings()
    monkeypatch.setattr(settings, "REPORT_SHARE_MOCK_DIR", tmp_path, raising=False)
    # An ambient SMTP_HOST would send this down the smtplib branch and write no outbox at all.
    monkeypatch.setattr(report_mailer, "_smtp_is_configured", lambda: False)

    await report_mailer.send_report_email(
        recipient_email="operator@example.test",
        report_name="Household report",
        pdf_bytes=b"%PDF-1.4 not really",
        attachment_name="report.bin",
        generated_at=now_utc(),
        custom_message=None,
        **kwargs,
    )
    html = next(tmp_path.glob("*.html")).read_text(encoding="utf-8")
    text = next(tmp_path.glob("*.txt")).read_text(encoding="utf-8")
    return html, text


@pytest.mark.asyncio
async def test_a_workbook_is_not_announced_as_a_pdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    html, text = await _send(tmp_path, monkeypatch, mime_subtype=XLSX_SUBTYPE)

    for body in (html, text):
        assert "PDF copy" not in body, "a degraded delivery still claimed to be a PDF"
        assert "Excel workbook" in body


@pytest.mark.asyncio
async def test_a_pdf_is_still_announced_as_a_pdf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The other half, so a repair that simply renames the sentence for everyone fails here.
    html, text = await _send(tmp_path, monkeypatch)

    for body in (html, text):
        assert "PDF copy" in body
        assert "Excel workbook" not in body


@pytest.mark.asyncio
async def test_the_mail_says_its_one_line_in_the_readers_words_and_names_the_period(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Her section 24: the mail carries the subject `titel · periode`, ONE line with the moment
    of updating, and the attachment. Measured 14 September (status slices 2, 8): the body said
    "Generated: 2026-09-01 06:12 UTC" in English under an English heading and named no period.
    The dispatcher now hands the line in the schedule's language (asked of the frontend, like the
    subject's window), and the heading carries the window."""
    html, text = await _send(
        tmp_path,
        monkeypatch,
        period_label="1–31 augustus 2026",
        body_line="Je maandelijkse rapport uit Balance. Cijfers bijgewerkt op 1 september 06:12.",
    )
    for body in (html, text):
        assert "Je maandelijkse rapport uit Balance. Cijfers bijgewerkt op 1 september 06:12." in body
        assert "Generated:" not in body, "the ISO/UTC stamp stands beside her line"
        assert " UTC" not in body
        assert "Household report · 1–31 augustus 2026" in body, "the heading names the window"


@pytest.mark.asyncio
async def test_without_the_readers_words_the_mail_keeps_its_own_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The frontend could not be asked: the delivery still goes, with the stamp it always had.
    html, text = await _send(tmp_path, monkeypatch, period_label="2026-08-01 – 2026-08-31")
    for body in (html, text):
        assert "Generated:" in body
