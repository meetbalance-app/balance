from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.insights_years import InsightsYears
from app.schemas.money import Mixed, MoneyNumber

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    normalized = value.strip().lower()
    if not _EMAIL_RE.match(normalized):
        raise ValueError("recipient_email must be a valid email address")
    return normalized


def _validate_recipient_list(value: list[str]) -> list[str]:
    """Every address valid, lower-cased, in the order given, without repeats."""
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in value:
        address = _validate_email(raw)
        if address in seen:
            continue
        seen.add(address)
        cleaned.append(address)
    return cleaned


class ReportRenderRequest(BaseModel):
    """Input payload for rendering a report template."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "locale": "en",
                "runtime_filters": {"account_id": "acc_123"},
            }
        }
    )

    from_date: date = Field(..., description="Start of the reporting period (inclusive).")
    to_date: date = Field(..., description="End of the reporting period (inclusive).")
    locale: str = Field(
        default="nl",
        min_length=2,
        max_length=8,
        description="Locale code used to format labels, dates and numbers in the report.",
    )
    runtime_filters: dict[str, Any] = Field(
        default_factory=dict,
        description="Ad-hoc filters applied at render time, keyed by filter name.",
    )

    @model_validator(mode="after")
    def _validate_date_window(self) -> ReportRenderRequest:
        if self.from_date > self.to_date:
            raise ValueError("from_date must be before or equal to to_date")
        return self


class ReportPreviewRequest(ReportRenderRequest):
    """Input payload for previewing a draft report template."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "locale": "en",
                "runtime_filters": {},
                "config_json": {"widgets": [{"type": "kpi", "id": "net_worth"}]},
            }
        }
    )

    config_json: dict[str, Any] = Field(
        ..., description="Draft template configuration to preview without persisting it."
    )


class ReportXlsxNote(BaseModel):
    """One annotation block, with the page it stands on — the client knows the page, the server
    does not: a flowed report is paginated on the sheet, by measured heights."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"page": 2, "heading": "Holiday", "text": "Two weeks in Italy, paid in cash."}
        }
    )

    page: int = Field(..., ge=1, description="The printed page the note stands on.")
    heading: str | None = Field(default=None, max_length=200, description="Its heading, when shown.")
    text: str = Field(..., min_length=1, max_length=500, description="The one paragraph.")


class ReportXlsxExportRequest(ReportPreviewRequest):
    """Input payload for exporting a report-builder template to an Excel workbook."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "locale": "en",
                "runtime_filters": {},
                "config_json": {"widgets": [{"type": "table", "id": "spend"}]},
                "file_name": "balance-report",
                "report_title": "Monthly cashflow",
            }
        }
    )

    file_name: str = Field(
        default="balance-report",
        min_length=1,
        max_length=120,
        description="Base file name (without extension) for the generated workbook.",
    )
    report_title: str | None = Field(
        default=None,
        max_length=200,
        description="Human-readable title shown on the workbook's overview sheet.",
    )
    labels: dict[str, str] = Field(
        default_factory=dict,
        max_length=400,
        description=(
            "The words the workbook prints, in the reader's own language. This app keeps every "
            "translation in the client, so the client sends the words rather than the server "
            "guessing at them: an English workbook on a Dutch report was the state before this "
            "field existed, down to the block type reading 'Sankey' in a column called 'Type'. "
            "Keys: overview, sheet, type, rows, period, source, updated, notes, page, note, "
            "empty_no_rows, empty_source_unavailable, empty_filtered_out, empty_source_deleted, "
            "plus 'column.<key>' for a dataset column, 'type.<widget_type>' for a block type, "
            "'category.<id>' for a category a cell names and 'cell.<column>.<name>' for a name the "
            "planner made up — both of which the planner writes in English. "
            "Anything absent falls back to the English the workbook has always printed, so an "
            "older client keeps working."
        ),
    )
    notes: list[ReportXlsxNote] = Field(
        default_factory=list,
        max_length=200,
        description=(
            "The report's annotation blocks, in reading order, each with the page it stands on. "
            "They are written on the Report sheet under the contents, each with its page number — "
            "the designer's rule for the annotation block. The planner never sees a note (it reads "
            "nothing), so the client sends them."
        ),
    )


class ReportPdfExportRequest(BaseModel):
    """Input payload for generating a report PDF from the rendered preview HTML."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "report_html": "<div class='report-builder-print-target'>...</div>",
                "stylesheet_hrefs": ["https://balance.example.com/report.css"],
                "inline_style_blocks": [".report { color: #111; }"],
                "file_name": "balance-report",
                "export_profile": "comfortable",
            }
        }
    )

    report_html: str = Field(
        min_length=20,
        max_length=2_000_000,
        description="Rendered report HTML; must contain the report-builder-print-target root.",
    )
    stylesheet_hrefs: list[str] = Field(
        default_factory=list,
        max_length=256,
        description=(
            "External stylesheet URLs (http/https) to load for PDF rendering; the first 32 are "
            "used, more than 256 is refused."
        ),
    )
    inline_style_blocks: list[str] = Field(
        default_factory=list,
        max_length=256,
        description=(
            "Inline CSS style blocks applied during PDF rendering; the first 40 are used, more than "
            "256 is refused."
        ),
    )
    file_name: str = Field(
        default="balance-report",
        min_length=1,
        max_length=120,
        description="Base file name (without extension) for the generated PDF.",
    )
    export_profile: Literal["standard", "comfortable"] = Field(
        default="comfortable",
        description="Layout density profile used when rendering the PDF.",
    )
    period_from: date | None = Field(
        default=None, description="First day of the window the print covers, for the archive row."
    )
    period_to: date | None = Field(
        default=None, description="Last day of the window the print covers, for the archive row."
    )
    template_id: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "The saved report this print was made from, for the archive row. Ignored when it "
            "names a report the reader does not own; a Balance preset that was never saved has "
            "none."
        ),
    )
    report_title: str | None = Field(
        default=None,
        max_length=255,
        description=(
            "The report's own name, in the reader's language, for the archive row. Without it the "
            "row is filed under the file name, which carries the window and the brand as well."
        ),
    )

    @field_validator("report_html")
    @classmethod
    def _validate_report_root(cls, value: str) -> str:
        if "report-builder-print-target" not in value:
            raise ValueError("report_html must contain report-builder-print-target")
        return value

    @field_validator("stylesheet_hrefs")
    @classmethod
    def _validate_stylesheet_hrefs(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for href in value:
            candidate = str(href).strip()
            if not candidate:
                continue
            if not (candidate.startswith("http://") or candidate.startswith("https://")):
                raise ValueError("stylesheet_hrefs only supports http(s) URLs")
            if len(candidate) > 2000:
                raise ValueError("stylesheet_hrefs entries must be <= 2000 chars")
            cleaned.append(candidate)
        return cleaned[:32]

    @field_validator("inline_style_blocks")
    @classmethod
    def _validate_inline_style_blocks(cls, value: list[str]) -> list[str]:
        cleaned: list[str] = []
        for block in value:
            candidate = str(block)
            if not candidate.strip():
                continue
            if len(candidate) > 300_000:
                raise ValueError("inline_style_blocks entries must be <= 300000 chars")
            cleaned.append(candidate)
        return cleaned[:40]

    @model_validator(mode="after")
    def _normalize_optionals(self) -> ReportPdfExportRequest:
        self.file_name = self.file_name.strip()
        return self


class ReportShareRequest(ReportPdfExportRequest):
    """Input payload for sharing a generated report PDF by email."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "report_html": "<div class='report-builder-print-target'>...</div>",
                "stylesheet_hrefs": [],
                "inline_style_blocks": [],
                "file_name": "balance-report",
                "export_profile": "comfortable",
                "recipient_email": "accountant@example.com",
                "message": "Please find the monthly report attached.",
            }
        }
    )

    recipient_email: str = Field(
        min_length=5,
        max_length=254,
        description="Email address that should receive the shared report PDF.",
    )
    message: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional message to include in the sharing email.",
    )
    subject: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "Optional subject line for the sharing email. Absent or blank keeps the server's own "
            "`title \u00b7 period`."
        ),
    )

    @field_validator("recipient_email")
    @classmethod
    def _validate_recipient_email(cls, value: str) -> str:
        return _validate_email(value)
    @field_validator("subject")
    @classmethod
    def _validate_subject(cls, value: str | None) -> str | None:
        """One line, and only a line.

        A subject is a mail HEADER, so a carriage return in it is not a formatting problem: it ends
        the header and starts another one, which is how a reader-supplied string becomes a Bcc.
        Newlines are stripped rather than rejected because a pasted title carries them by accident,
        and refusing the paste teaches nothing.
        """
        if value is None:
            return None
        collapsed = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        return collapsed or None


    @model_validator(mode="after")
    def _normalize_message(self) -> ReportShareRequest:
        if self.message is not None:
            self.message = self.message.strip() or None
        return self


class ReportShareResponse(BaseModel):
    """Result payload for report share operations."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "sent": True,
                "recipient_email": "accountant@example.com",
                "archive_id": "arch_123",
                "filename": "balance-report.pdf",
                "provider": "smtp",
                "mocked_delivery": False,
                "created_at": "2026-06-19T10:15:00Z",
            }
        }
    )

    sent: bool = Field(..., description="Whether the report email was dispatched successfully.")
    recipient_email: str = Field(..., description="Email address the report was sent to.")
    archive_id: str = Field(..., description="Identifier of the archived report PDF.")
    filename: str = Field(..., description="File name of the delivered report PDF.")
    provider: str = Field(..., description="Delivery provider used to send the email.")
    mocked_delivery: bool = Field(
        ..., description="True when the delivery was simulated instead of actually sent."
    )
    created_at: datetime = Field(..., description="Timestamp when the share was created.")


class ReportArchiveRead(BaseModel):
    """Read model for archived PDF metadata."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "arch_123",
                "filename": "balance-report.pdf",
                "title": "Household cashflow",
                "created_at": "2026-06-19T10:15:00Z",
            }
        },
    )

    id: str = Field(..., description="Unique identifier of the archived report.")
    filename: str = Field(..., description="File name of the archived report PDF.")
    title: str | None = Field(
        default=None,
        description=(
            "The report's name as the reader saw it, in their own language and script. Null on a "
            "row archived before the name was stored; the client then falls back to deriving a "
            "label from the filename, as it did before."
        ),
    )
    created_at: datetime = Field(..., description="Timestamp when the report was archived.")
    # THE REGISTER'S COLUMNS (the designer's section 16). Null where a print predates them.
    period_from: date | None = Field(
        default=None, description="First day of the window this print covered; null on older prints."
    )
    period_to: date | None = Field(
        default=None, description="Last day of the window this print covered; null on older prints."
    )
    pages: int | None = Field(
        default=None, description="How many pages the PDF holds, read off its bytes; null if unknown."
    )
    template_id: str | None = Field(
        default=None,
        description="The report this print was made from, when that report still exists.",
    )
    template_name: str | None = Field(
        default=None, description="That report's name today, so the row can open it by name."
    )
    description: str | None = Field(
        default=None,
        description="That report's description — the register's line under the name saying what it is.",
    )
    schedule: Literal["previous_month", "previous_quarter", "previous_year"] | None = Field(
        default=None,
        description=(
            "The rhythm of an active schedule on that report, when there is one — the register "
            "prints it as one muted word behind the name (monthly, quarterly, yearly)."
        ),
    )


class ReportArchiveListResponse(BaseModel):
    """Paginated archive list response."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [
                    {
                        "id": "arch_123",
                        "filename": "balance-report.pdf",
                        "created_at": "2026-06-19T10:15:00Z",
                    }
                ],
                "total": 1,
                "page": 1,
                "page_size": 20,
                "pages": 1,
            }
        }
    )

    items: list[ReportArchiveRead] = Field(
        default_factory=list, description="Archived reports on the current page."
    )
    total: int = Field(..., description="Total number of archived reports across all pages.")
    page: int = Field(..., description="Current page number (1-based).")
    page_size: int = Field(..., description="Number of items requested per page.")
    pages: int = Field(..., description="Total number of available pages.")


class ReportArchiveShareRequest(BaseModel):
    """Share request payload for an already archived report."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "recipient_email": "accountant@example.com",
                "message": "Sharing the archived report.",
            }
        }
    )

    recipient_email: str = Field(
        min_length=5,
        max_length=254,
        description="Email address that should receive the archived report PDF.",
    )
    message: str | None = Field(
        default=None,
        max_length=1000,
        description="Optional message to include in the sharing email.",
    )
    subject: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "Optional subject line for the sharing email. Absent or blank keeps the server's own "
            "`title \u00b7 period`."
        ),
    )

    @field_validator("recipient_email")
    @classmethod
    def _validate_recipient_email(cls, value: str) -> str:
        return _validate_email(value)
    @field_validator("subject")
    @classmethod
    def _validate_subject(cls, value: str | None) -> str | None:
        """One line, and only a line.

        A subject is a mail HEADER, so a carriage return in it is not a formatting problem: it ends
        the header and starts another one, which is how a reader-supplied string becomes a Bcc.
        Newlines are stripped rather than rejected because a pasted title carries them by accident,
        and refusing the paste teaches nothing.
        """
        if value is None:
            return None
        collapsed = " ".join(value.replace("\r", " ").replace("\n", " ").split())
        return collapsed or None


    @model_validator(mode="after")
    def _normalize_message(self) -> ReportArchiveShareRequest:
        if self.message is not None:
            self.message = self.message.strip() or None
        return self


class ReportSubscriptionRead(BaseModel):
    """Read model for scheduled report subscriptions."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "sub_123",
                "user_id": 1,
                "name": "Monthly summary",
                "recipient_email": "owner@example.com",
                "report_format": "pdf",
                "template_id": None,
                "period_strategy": "previous_month",
                "locale": "en",
                "day_of_month": 1,
                "is_active": True,
                "last_sent_at": "2026-06-01T06:00:00Z",
                "last_sent_period": "2026-05",
                "last_error": None,
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-06-01T06:00:00Z",
            }
        },
    )

    id: str = Field(..., description="Unique identifier of the report subscription.")
    user_id: int = Field(..., description="Identifier of the user who owns the subscription.")
    name: str = Field(..., description="Human-readable name of the subscription.")
    recipient_email: str = Field(..., description="Email address that receives the scheduled report.")
    report_format: Literal["pdf", "xlsx"] = Field(..., description="Output format of the scheduled report.")
    template_id: str | None = Field(
        default=None,
        description=(
            "The saved report delivered on schedule. Null only on a row from before #734, when it "
            "meant the retired annual report; the dispatcher switches such a row off."
        ),
    )
    period_strategy: str = Field(
        ...,
        description=(
            "Reporting window for a template run: previous_month, previous_quarter or "
            "previous_year. A PLAIN STRING on the read model on purpose -- a schedule stored "
            "before the choices changed still has to be readable, and a narrower read model than "
            "its writer turns one stale row into a 500 on the whole list."
        ),
    )
    locale: str = Field(..., description="Locale code used to format the scheduled report.")
    day_of_month: int = Field(..., description="Day of the month on which the report is sent (1-31).")
    is_active: bool = Field(..., description="Whether the subscription is currently active.")
    last_sent_at: datetime | None = Field(
        default=None, description="Timestamp of the most recent successful delivery, if any."
    )
    last_sent_period: str | None = Field(
        default=None, description="Reporting period of the most recent delivery (e.g. 2026-05)."
    )
    last_error: str | None = Field(
        default=None, description="Error message from the most recent failed delivery, if any."
    )
    created_at: datetime = Field(..., description="Timestamp when the subscription was created.")
    updated_at: datetime = Field(..., description="Timestamp when the subscription was last updated.")
    # HER DIALOG'S "STAAT AAN" STATE (section 24): who it goes to, when the next one goes, and how
    # many went. The first is read off the recipient rows; the other three are computed by the
    # endpoint, because a schedule row knows its day and its last window but not the calendar.
    recipients: list[str] = Field(
        default_factory=list,
        description="Every address on the schedule, in the order they were added.",
    )
    next_run_date: date | None = Field(
        default=None,
        description="The next day this schedule goes out, or null while it is stopped.",
    )
    next_period_from: date | None = Field(
        default=None, description="Start of the window the next send will cover."
    )
    next_period_to: date | None = Field(
        default=None, description="End of the window the next send will cover."
    )
    sent_count: int = Field(default=0, description="How many sends have gone out on this schedule.")

    @field_validator("recipients", mode="before")
    @classmethod
    def _recipient_addresses(cls, value: Any) -> Any:
        # From the ORM relationship the list holds recipient rows; over the wire it holds strings.
        if isinstance(value, list):
            return [getattr(item, "email", item) for item in value]
        return value


class ReportSubscriptionDispatchRead(BaseModel):
    """One send of a schedule — her section 24's history line: `1 aug · juli 2026 · 3 pagina's · Bekijken`."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "rpt_disp_1a2b3c",
                "sent_at": "2026-08-01T04:40:00Z",
                "period_from": "2026-07-01",
                "period_to": "2026-07-31",
                "archive_id": "arch_456",
                "pages": 3,
                "recipients": ["owner@example.com"],
                "status": "sent",
                "error": None,
            }
        },
    )

    id: str = Field(..., description="Unique identifier of the send.")
    sent_at: datetime = Field(..., description="When the send went out.")
    period_from: date = Field(..., description="Start of the window the send covered.")
    period_to: date = Field(..., description="End of the window the send covered.")
    archive_id: str | None = Field(
        default=None,
        description="The archived PDF the recipients got; null when nothing was archived.",
    )
    pages: int | None = Field(default=None, description="Page count of that PDF, when known.")
    recipients: list[str] = Field(
        default_factory=list, description="The addresses this send went to, as sent."
    )
    status: str = Field(..., description="`sent` or `failed`.")
    error: str | None = Field(default=None, description="Why it failed, when it did.")


class ReportSubscriptionCreate(BaseModel):
    """Payload for creating a report subscription."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Monthly summary",
                "recipient_email": "owner@example.com",
                "report_format": "xlsx",
                "template_id": "tpl_123",
                "period_strategy": "previous_month",
                "locale": "en",
                "day_of_month": 1,
                "is_active": True,
            }
        }
    )

    name: str = Field(
        min_length=1, max_length=255, description="Human-readable name of the subscription."
    )
    recipient_email: str | None = Field(
        default=None,
        min_length=5,
        max_length=254,
        description=(
            "Email address that should receive the scheduled report. Optional since `recipients` "
            "exists; when both are given the list wins and this becomes its first address."
        ),
    )
    recipients: list[str] | None = Field(
        default=None,
        description="Every address the schedule goes to (her section 24: several, each removable).",
    )
    report_format: Literal["pdf", "xlsx"] = Field(
        default="pdf", description="Output format of the scheduled report."
    )
    template_id: str = Field(
        min_length=1,
        description="The saved report to deliver on schedule — a schedule is a report (section 24).",
    )
    period_strategy: Literal["previous_month", "previous_quarter", "previous_year"] = Field(
        default="previous_month",
        description=(
            "Reporting window for a template-based run. It FOLLOWS THE RHYTHM and is not a "
            "separate choice: monthly sends the previous full month, quarterly the previous "
            "quarter, yearly the previous year. The two to-date windows this used to accept are "
            "gone -- a month-to-date report sent on the first of the month covers one day, and a "
            "window that overlaps the last one delivers the same figures twice."
        ),
    )
    locale: str = Field(
        default="nl",
        min_length=2,
        max_length=8,
        description="Locale code used to format the scheduled report.",
    )
    day_of_month: int = Field(
        default=1, ge=1, le=31, description="Day of the month on which the report is sent (1-31)."
    )
    is_active: bool = Field(default=True, description="Whether the subscription should be active.")

    @field_validator("name")
    @classmethod
    def _normalize_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name cannot be empty")
        return cleaned

    @field_validator("recipient_email")
    @classmethod
    def _normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_email(value)

    @field_validator("recipients")
    @classmethod
    def _normalize_recipients(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        return _validate_recipient_list(value)

    @field_validator("locale")
    @classmethod
    def _normalize_locale(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("locale cannot be empty")
        return cleaned

    @model_validator(mode="after")
    def _validate_format(self) -> ReportSubscriptionCreate:
        # ONE LIST, TWO FIELDS: the list wins, and its first address is what the old column holds.
        if self.recipients:
            self.recipient_email = self.recipients[0]
        elif self.recipient_email:
            self.recipients = [self.recipient_email]
        else:
            raise ValueError("a schedule needs at least one recipient")
        return self


class ReportSubscriptionUpdate(BaseModel):
    """Patch payload for report subscriptions."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Quarterly summary",
                "recipient_email": "owner@example.com",
                "report_format": "pdf",
                "locale": "en",
                "day_of_month": 5,
                "is_active": False,
            }
        }
    )

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="New human-readable name of the subscription.",
    )
    recipient_email: str | None = Field(
        default=None,
        min_length=5,
        max_length=254,
        description="New email address that should receive the scheduled report.",
    )
    recipients: list[str] | None = Field(
        default=None,
        description="The whole list of addresses, replacing the current one; at least one.",
    )
    report_format: Literal["pdf", "xlsx"] | None = Field(
        default=None, description="New output format of the scheduled report."
    )
    template_id: str | None = Field(
        default=None,
        min_length=1,
        description="New saved report to deliver. Omitted keeps the current one; it cannot be cleared.",
    )
    period_strategy: Literal["previous_month", "previous_quarter", "previous_year"] | None = Field(
        default=None,
        description="New reporting window for a template-based run; it follows the rhythm.",
    )
    locale: str | None = Field(
        default=None,
        min_length=2,
        max_length=8,
        description="New locale code used to format the scheduled report.",
    )
    day_of_month: int | None = Field(
        default=None,
        ge=1,
        le=31,
        description="New day of the month on which the report is sent (1-31).",
    )
    is_active: bool | None = Field(
        default=None, description="New active state of the subscription."
    )

    @field_validator("name")
    @classmethod
    def _normalize_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("name cannot be empty")
        return cleaned

    @field_validator("recipient_email")
    @classmethod
    def _normalize_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_email(value)

    @field_validator("recipients")
    @classmethod
    def _normalize_recipients(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = _validate_recipient_list(value)
        if not cleaned:
            raise ValueError("a schedule needs at least one recipient")
        return cleaned

    @field_validator("locale")
    @classmethod
    def _normalize_locale(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        if not cleaned:
            raise ValueError("locale cannot be empty")
        return cleaned

    @model_validator(mode="after")
    def _validate_has_changes(self) -> ReportSubscriptionUpdate:
        if (
            self.name is None
            and self.recipient_email is None
            and self.recipients is None
            and self.report_format is None
            and self.template_id is None
            and self.period_strategy is None
            and self.locale is None
            and self.day_of_month is None
            and self.is_active is None
        ):
            raise ValueError("At least one field must be provided for update")
        if self.recipients:
            self.recipient_email = self.recipients[0]
        return self


class ReportSubscriptionDispatchResponse(BaseModel):
    """Response payload for manual report subscription test dispatches."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "sent": True,
                "recipient_email": "owner@example.com",
                "recipients": ["owner@example.com"],
                "archive_id": "arch_456",
                "filename": "balance-report.pdf",
                "provider": "smtp",
                "mocked_delivery": False,
                "generated_at": "2026-06-19T10:15:00Z",
            }
        }
    )

    sent: bool = Field(..., description="Whether the test report email was dispatched successfully.")
    recipient_email: str = Field(..., description="Email address the test report was sent to.")
    recipients: list[str] = Field(
        default_factory=list, description="Every address that actually received the test."
    )
    archive_id: str | None = Field(
        default=None,
        description="Identifier of the archived report, when archived (PDF deliveries only).",
    )
    filename: str = Field(..., description="File name of the delivered report.")
    provider: str = Field(..., description="Delivery provider used to send the email.")
    mocked_delivery: bool = Field(
        ..., description="True when the delivery was simulated instead of actually sent."
    )
    generated_at: datetime = Field(..., description="Timestamp when the test report was generated.")


class ReportWidgetScope(BaseModel):
    """Which named scope a figure was measured over, and what that scope excluded.

    EVERY CLAUSE IS A SEPARATE FLAG, not a version number, so a reader comparing two widgets sees
    WHICH rule they disagree about and a cover page can decide whether one sentence is even true of
    all of them (#658). Mirrors `app.services.report_scope.ReportScope.as_dict()`.

    NO BOUNDS ON ANY FIELD, for the same reason `ReportWidgetQuestion` states below: this is a READ
    model, persisted verbatim into `report_runs.output_json`, and a bound here would make one
    unrepresentable archived row raise ValidationError for a whole response (#631).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "cashflow",
                "excludes_internal_transfers": True,
                "excludes_duplicates": True,
                "excludes_own_counterparties": True,
                "excludes_cashflow_excluded_categories": True,
                "restricts_accounts": True,
                "account_ids": ["acc_current"],
                "account_names": ["Current account"],
                "unscoped_fields": [],
            }
        }
    )

    name: str = Field(
        ...,
        description=(
            "Named scope: 'cashflow' (money in or out of the household — the dashboard "
            "definition), 'spend' (the same minus the payment-account restriction) or 'activity' "
            "(everything that happened, minus internal transfers and duplicates)."
        ),
    )
    excludes_internal_transfers: bool = Field(
        ..., description="Internal transfers were left out. False when the widget asked to keep them."
    )
    excludes_duplicates: bool = Field(..., description="Rows soft-merged as duplicates were left out.")
    excludes_own_counterparties: bool = Field(
        ..., description="Transactions whose counterparty IBAN is an account the household holds were left out."
    )
    excludes_cashflow_excluded_categories: bool = Field(
        ..., description="Transactions in a category the reader excluded from cashflow were left out."
    )
    restricts_accounts: bool = Field(
        ..., description="The figure could only draw from the accounts named below."
    )
    account_ids: list[str] | None = Field(
        default=None,
        description=(
            "Accounts the figure could draw from, or null when it was not restricted. Frozen at "
            "render time so an archived report reads as it did when it was produced."
        ),
    )
    account_names: list[str] | None = Field(
        default=None,
        description=(
            "The same accounts by name, in the same order, less an account closed before the "
            "first day the block reads: none of its rows count there (#2172)."
        ),
    )
    excluded_account_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Accounts the REPORT FILTER (designer's section 23) took out of this figure, as ids. "
            "Empty on an unfiltered report, which is also the neutral state: her filter excludes "
            "rather than includes, so the full list is the full report."
        ),
    )
    excluded_category_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Categories the report filter took out of this figure, as ids. A transaction with no "
            "category survives an exclusion by category — absence of a label is not evidence of "
            "that label."
        ),
    )
    unscoped_fields: list[str] = Field(
        default_factory=list,
        description=(
            "Fields of this dataset the scope does NOT cover — point-in-time figures that read no "
            "transaction. Empty for every datasource but 'formula', whose assets / liabilities / "
            "net_worth variables are balances as of now."
        ),
    )


class ReportWidgetLeftOut(BaseModel):
    """What a block's two exclusion nets dropped in its window (her answer of 24 September)."""

    model_config = ConfigDict(json_schema_extra={"example": {"categories": True, "single_bookings": False}})

    categories: bool = Field(
        ..., description="A booking in a category excluded from totals fell in this block's window."
    )
    single_bookings: bool = Field(
        ...,
        description=(
            "A booking the reader left out of the totals on its own fell in this block's window "
            "(one in an excluded category counts for the category instead)."
        ),
    )


class ReportWidgetQuestion(BaseModel):
    """The question a resolved dataset answers.

    WHY A DATASET MUST CARRY ITS OWN QUESTION. The client joins config to data on `widget_id`
    alone, so a dataset resolved for one set of metrics is drawn under whatever the widget now
    asks for. The renderer then guesses: `detectMetricKeys` falls back to "any numeric column row
    zero happens to have", so a widget switched from [income, expense] to [net] keeps drawing
    income and expense beneath a heading that says Net. With an instant loop the two are out of
    step on every edit, and a guess in that gap is a prettier wrong number.

    NO BOUNDS ON ANY FIELD, deliberately. This is a READ model, and a bound here would make one
    unrepresentable row raise ValidationError for the whole response — the #631 shape, where a
    single value 500s an entire listing. It reports what was asked; it never validates it.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "datasource_key": "income_vs_expense_trend",
                "dimensions": ["month"],
                "metrics": ["income", "expense"],
                "filters": {"exclude_internal": True},
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
            }
        }
    )

    datasource_key: str = Field(..., description="Datasource the dataset was resolved from.")
    dimensions: list[str] = Field(
        default_factory=list, description="Dimensions the dataset is grouped by."
    )
    metrics: list[str] = Field(
        default_factory=list, description="Metrics the dataset was asked to carry."
    )
    filters: dict[str, Any] = Field(
        default_factory=dict, description="The widget's own filters, as asked."
    )
    applied_limit: int | None = Field(
        default=None,
        description=(
            "The row limit that applied — the datasource's bounds and default applied to what was "
            "asked; null on a stamp written before it existed (#1269)."
        ),
    )
    from_date: date = Field(..., description="First day of the window that was asked for.")
    to_date: date = Field(..., description="Last day of the window that was asked for.")
    read_from_date: date | None = Field(
        default=None,
        description=(
            "First day of the window actually read, when the resolver widened it — null when the "
            "block simply followed the report."
        ),
    )
    read_to_date: date | None = Field(
        default=None,
        description="Last day of the window actually read, when it is not the one asked for.",
    )
    data_from: date | None = Field(
        default=None,
        description=(
            "First day this datasource has anything at all — set only when the window reaches back "
            "past it, so a block can say the period begins earlier than the data."
        ),
    )

    scope: ReportWidgetScope | None = Field(
        default=None,
        description=(
            "Which rows the figure counted, as opposed to what it was asked. Null for a datasource "
            "that reads no transaction — which a reader must NOT take to mean 'all accounts' — and "
            "for an archived payload rendered before the scope existed."
        ),
    )
    left_out: ReportWidgetLeftOut | None = Field(
        default=None,
        description=(
            "What this block's scope left out in its window: excluded categories, single bookings "
            "left out on their own, both or neither. Null for a scope that excludes no category, and "
            "for an archived payload rendered before this existed."
        ),
    )

    totals: dict[str, Mixed] = Field(
        default_factory=dict,
        description=(
            "What each metric summed to over the WHOLE dataset, before the row limit. "
            "A reader shown six of twenty-five rows can be told what the other nineteen "
            "were worth; without it the page can only add up what it was given."
        ),
    )

    unsummed: dict[str, int] = Field(
        default_factory=dict,
        description=(
            "How many rows the total refused, per metric, over the WHOLE dataset — the reason a "
            "kerncijfer prints under its not-measured mark (her F13: one row could not be "
            "summed). Absent for a metric with no hole; a page can only count the holes in the "
            "rows it was handed, which after the row limit is not all of them."
        ),
    )

    extremes: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description=(
            "The largest row per metric over the WHOLE dataset, before the row limit — the "
            "dimension values that identify it plus a `value`, ranked on absolute magnitude. A "
            "superlative is a claim about the whole set, and a page can only rank the rows it was "
            "handed. Absent for a metric whose values are not all numbers: the biggest of a set "
            "with a hole in it is as unanswerable as its total."
        ),
    )

class ReportResolvedWidget(BaseModel):
    """Normalized render payload for one widget in a planner result."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "widget_id": "w_net_worth",
                "widget_type": "kpi",
                "datasource_key": "net_worth",
                "dataset": [{"label": "Net worth", "value": 12500.0}],
            }
        }
    )

    widget_id: str = Field(..., description="Identifier of the widget within the template.")
    widget_type: str = Field(..., description="Type of the widget (e.g. kpi, chart, table).")
    datasource_key: str = Field(..., description="Key of the datasource feeding this widget.")
    dataset: list[dict[str, Any]] = Field(
        default_factory=list, description="Resolved rows of data rendered by the widget."
    )
    question: ReportWidgetQuestion | None = Field(
        default=None,
        description=(
            "What this dataset was asked. The client compares it against the widget's current "
            "settings and refuses to draw when the two disagree, rather than guessing which "
            "columns were meant. Optional so a report rendered from an archived payload that "
            "predates the stamp still opens."
        ),
    )
    total_rows: int | None = Field(
        default=None,
        description=(
            "Rows the datasource handed the resolver, BEFORE the row limit was applied. The "
            "document prints every row it is given and names the difference, so a limited "
            "dataset says so on the page instead of dropping rows in silence. Two datasources "
            "cut their own list first and are 'top N' by name, so for them this equals the rows "
            "delivered: top_merchants (25) and money_flow (8). None on a payload that predates "
            "the field."
        ),
    )
    empty_reason: str | None = Field(
        default=None,
        description=(
            "Why this block drew nothing, when it drew nothing — one of `no_rows`, "
            "`source_unavailable` or `filtered_out`. The designer's sections 5 and 23 separate "
            "three cases that look identical on a page: an empty period is an ANSWER, an "
            "unreachable source and an exclusion by the report filter are REFUSALS, and each gets "
            "its own sentence inside the block's own axes. Null when the block drew something, and "
            "null on an archived payload that predates the field — where the honest reading is "
            "'this payload does not say', not 'the period was empty'."
        ),
    )
    years: InsightsYears | None = Field(
        default=None,
        description=(
            "The years table's whole answer (#1668): the Insights page's own table for the block's "
            "lens, ending in the report's last year. Null on every other block."
        ),
    )
    drilldown_supported: bool = Field(
        default=False,
        description=(
            "Whether the drilldown endpoint will answer for this dataset. The single definition: "
            "the renderer offers the click only where this says so, instead of deciding a second "
            "time by widget type. False by default, which is the honest answer for an archived "
            "payload that predates the stamp — a promise of a click the endpoint would refuse is "
            "not."
        ),
    )


class ReportRenderResponse(BaseModel):
    """Response payload for report preview/render endpoints."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "template_id": "tpl_123",
                "resolved_widgets": [
                    {
                        "widget_id": "w_net_worth",
                        "widget_type": "kpi",
                        "datasource_key": "net_worth",
                        "dataset": [{"label": "Net worth", "value": 12500.0}],
                    }
                ],
                "warnings": [],
                "generated_at": "2026-06-19T10:15:00Z",
                "fx_estimate_currencies": [],
                "fx_stale_currencies": [],
            }
        }
    )

    template_id: str = Field(..., description="Identifier of the rendered template.")
    resolved_widgets: list[ReportResolvedWidget] = Field(
        ..., description="Widgets with their resolved datasets."
    )
    warnings: list[str] = Field(
        default_factory=list, description="Non-fatal warnings produced during rendering."
    )
    generated_at: datetime = Field(..., description="Timestamp when the render was produced.")
    fx_estimate_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies held in this install that no exact figure converts: no ECB quote and no "
            "coin price. Every figure of this report that holds one of them is withheld, never "
            "estimated 1:1. Empty when every held currency converts."
        ),
    )
    fx_stale_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Held currencies whose stored rate has missed too many ECB publications: the figures "
            "stand, converted at that older rate. A currency named in `fx_estimate_currencies` is "
            "not repeated here: its figures are withheld. Empty when every rate is current."
        ),
    )


class ReportTemplateRead(BaseModel):
    """Read model for report templates used by API internals/tests."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "tpl_123",
                "user_id": 1,
                "name": "Monthly overview",
                "description": "Default monthly report template.",
                "category": "monthly",
                "config_json": {"widgets": []},
                "is_system": False,
                "is_favorite": True,
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-06-01T00:00:00Z",
            }
        },
    )

    id: str = Field(..., description="Unique identifier of the report template.")
    user_id: int = Field(..., description="Identifier of the user who owns the template.")
    name: str = Field(..., description="Human-readable name of the template.")
    description: str | None = Field(default=None, description="Optional description of the template.")
    category: str | None = Field(default=None, description="Optional category grouping the template.")
    config_json: dict[str, Any] = Field(
        ..., description="Template configuration, including widgets and layout."
    )
    is_system: bool = Field(..., description="Whether this is a built-in system template.")
    is_favorite: bool = Field(..., description="Whether the user marked this template as favorite.")
    created_at: datetime = Field(..., description="Timestamp when the template was created.")
    updated_at: datetime = Field(..., description="Timestamp when the template was last updated.")


class ReportTemplateCreate(BaseModel):
    """Payload for creating a persisted report template."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Monthly overview",
                "description": "Default monthly report template.",
                "category": "monthly",
                "config_json": {"widgets": []},
                "is_favorite": False,
            }
        }
    )

    name: str = Field(
        min_length=1, max_length=255, description="Human-readable name of the template."
    )
    description: str | None = Field(
        default=None, max_length=1000, description="Optional description of the template."
    )
    category: str | None = Field(
        default=None, max_length=120, description="Optional category grouping the template."
    )
    config_json: dict[str, Any] = Field(
        ..., description="Template configuration, including widgets and layout."
    )
    is_favorite: bool = Field(
        default=False, description="Whether to mark the template as favorite on creation."
    )


class ReportTemplateUpdate(BaseModel):
    """Patch payload for report template metadata and config."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Quarterly overview",
                "description": "Updated description.",
                "category": "quarterly",
                "config_json": {"widgets": []},
                "is_favorite": True,
            }
        }
    )

    name: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="New human-readable name of the template.",
    )
    description: str | None = Field(
        default=None, max_length=1000, description="New description of the template."
    )
    category: str | None = Field(
        default=None, max_length=120, description="New category grouping the template."
    )
    config_json: dict[str, Any] | None = Field(
        default=None, description="New template configuration, including widgets and layout."
    )
    is_favorite: bool | None = Field(
        default=None, description="New favorite state of the template."
    )

    @model_validator(mode="after")
    def _validate_has_changes(self) -> ReportTemplateUpdate:
        if (
            self.name is None
            and self.description is None
            and self.category is None
            and self.config_json is None
            and self.is_favorite is None
        ):
            raise ValueError("At least one field must be provided for update")
        return self


class ReportTemplateVersionRead(BaseModel):
    """Read model for immutable template config versions."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "ver_123",
                "template_id": "tpl_123",
                "version_no": 3,
                "created_at": "2026-06-01T00:00:00Z",
                "created_by_user_id": 1,
            }
        },
    )

    id: str = Field(..., description="Unique identifier of the template version.")
    template_id: str = Field(..., description="Identifier of the template this version belongs to.")
    version_no: int = Field(..., description="Sequential version number of the template config.")
    created_at: datetime = Field(..., description="Timestamp when the version was created.")
    created_by_user_id: int | None = Field(
        default=None, description="Identifier of the user who created this version, if known."
    )
    #: Derived from the stored config rather than recorded beside it, so a version's description
    #: can never disagree with the version it describes. See `services/report_versions.py`.
    pages: int = Field(default=1, description="How many pages the report had in this version.")
    blocks: int = Field(default=0, description="How many blocks the report had in this version.")
    change_key: str | None = Field(
        default=None,
        description=(
            "The heaviest change in the session that closed this version, as a key the client "
            "turns into a sentence. Null when nothing structural changed."
        ),
    )
    change_count: int = Field(
        default=0, description="How many of that heaviest change there were."
    )
    author_initial: str | None = Field(
        default=None, description="First letter of the display name that saved this version."
    )


class ReportDrilldownRequest(BaseModel):
    """Input payload for transaction drilldown from a rendered widget data point."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "datasource_key": "spending_by_category",
                "widget_id": "w_categories",
                "dimensions": ["category_id"],
                "from_date": "2026-01-01",
                "to_date": "2026-01-31",
                "runtime_filters": {},
                "datasource_filters": {},
                "selected_row": {"category_id": "cat_groceries"},
                "limit": 150,
            }
        }
    )

    datasource_key: str = Field(
        min_length=1, max_length=120, description="Key of the datasource the drilldown targets."
    )
    widget_id: str | None = Field(
        default=None, description="Optional identifier of the widget the drilldown originates from."
    )
    dimensions: list[str] = Field(
        default_factory=list, description="Dimension keys that identify the selected data point."
    )
    from_date: date = Field(..., description="Start of the drilldown period (inclusive).")
    to_date: date = Field(..., description="End of the drilldown period (inclusive).")
    runtime_filters: dict[str, Any] = Field(
        default_factory=dict, description="Ad-hoc render-time filters applied to the drilldown."
    )
    datasource_filters: dict[str, Any] = Field(
        default_factory=dict, description="Datasource-specific filters applied to the drilldown."
    )
    selected_row: dict[str, Any] = Field(
        default_factory=dict, description="The selected data point's dimension values."
    )
    report_filter: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "The report's own filter (`config_json.filters`: `exclude_account_ids`, "
            "`exclude_category_ids`), so the rows behind a bar are the rows it counted (#2825, "
            "RPT-8). Read as the planner reads it; an unreadable one is no filter."
        ),
    )
    limit: int = Field(
        default=150, ge=1, le=1000, description="Maximum number of transaction rows to return."
    )

    @model_validator(mode="after")
    def _validate_date_window(self) -> ReportDrilldownRequest:
        if self.from_date > self.to_date:
            raise ValueError("from_date must be before or equal to to_date")
        return self


class ReportDrilldownRow(BaseModel):
    """Normalized transaction row returned by report drilldown."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "txn_123",
                "booking_date": "2026-01-15",
                "amount": -42.5,
                "currency": "EUR",
                "account_id": "acc_1",
                "account_name": "Main checking",
                "category_id": "cat_groceries",
                "category_name": "Groceries",
                "counterparty_name": "Supermarket",
                "description": "Weekly groceries",
                "is_internal_transfer": False,
            }
        }
    )

    id: str = Field(..., description="Unique identifier of the transaction.")
    booking_date: date = Field(..., description="Bank booking date of the transaction.")
    amount: MoneyNumber = Field(..., description="Signed transaction amount (negative for expenses).")
    currency: str = Field(..., description="ISO 4217 currency code of the transaction.")
    account_id: str | None = Field(
        default=None, description="Identifier of the account the transaction belongs to."
    )
    account_name: str | None = Field(
        default=None, description="Display name of the account the transaction belongs to."
    )
    category_id: str | None = Field(
        default=None, description="Identifier of the assigned category, if any."
    )
    category_name: str | None = Field(
        default=None, description="Display name of the assigned category, if any."
    )
    counterparty_name: str | None = Field(
        default=None, description="Name of the transaction counterparty, if known."
    )
    description: str | None = Field(
        default=None, description="Free-text description of the transaction, if any."
    )
    is_internal_transfer: bool = Field(
        ..., description="Whether the transaction is an internal transfer between own accounts."
    )


class ReportDrilldownResponse(BaseModel):
    """Result payload for widget drilldown queries."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "datasource_key": "spending_by_category",
                "total_rows": 1,
                "rows": [
                    {
                        "id": "txn_123",
                        "booking_date": "2026-01-15",
                        "amount": -42.5,
                        "currency": "EUR",
                        "account_id": "acc_1",
                        "account_name": "Main checking",
                        "category_id": "cat_groceries",
                        "category_name": "Groceries",
                        "counterparty_name": "Supermarket",
                        "description": "Weekly groceries",
                        "is_internal_transfer": False,
                    }
                ],
            }
        }
    )

    datasource_key: str = Field(..., description="Key of the datasource the drilldown was run on.")
    total_rows: int = Field(..., description="Total number of matching transaction rows.")
    rows: list[ReportDrilldownRow] = Field(
        default_factory=list, description="Transaction rows returned by the drilldown."
    )


class ReportTemplateLeaseClaim(BaseModel):
    """Who is asking, and whether they mean to take it."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"holder": "w7f3a91c2", "takeover": False, "release": False}}
    )

    holder: str = Field(
        ...,
        min_length=1,
        max_length=64,
        description="Opaque identifier of the editing session asking for the lease.",
    )
    takeover: bool = Field(
        default=False, description="Take the lease from whoever holds it. Never fails."
    )
    release: bool = Field(default=False, description="Give up a lease this session holds.")


class ReportTemplateLeaseRead(BaseModel):
    """Who holds a report right now."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"holder": "w7f3a91c2", "is_you": True, "held_for_seconds": 42.0}
        }
    )

    holder: str | None = Field(..., description="Session holding the lease, or null when free.")
    is_you: bool = Field(..., description="Whether the caller is the holder.")
    held_for_seconds: float = Field(
        ..., description="How long the current holder has been editing, in seconds."
    )
