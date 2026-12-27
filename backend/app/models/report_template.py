from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.auth import AuthUser


class ReportTemplate(Base, TimestampMixin):
    """User-defined report template configuration for the A10 builder flow."""

    __tablename__ = "report_templates"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    versions: Mapped[list[ReportTemplateVersion]] = relationship(
        "ReportTemplateVersion",
        back_populates="template",
        cascade="all, delete-orphan",
    )
    runs: Mapped[list[ReportRun]] = relationship(
        "ReportRun",
        back_populates="template",
        cascade="all, delete-orphan",
    )
    user: Mapped[AuthUser | None] = relationship("AuthUser", lazy="select")

    __table_args__ = (
        Index("ix_report_templates_user", "user_id"),
        CheckConstraint("json_valid(config_json)", name="ck_report_templates_config_json"),
    )


class ReportTemplateVersion(Base):
    """Immutable snapshots of template config updates."""

    __tablename__ = "report_template_versions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    template_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("report_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    created_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="SET NULL"),
        nullable=True,
    )

    template: Mapped[ReportTemplate] = relationship("ReportTemplate", back_populates="versions")

    __table_args__ = (
        UniqueConstraint(
            "template_id",
            "version_no",
            name="uq_report_template_versions_template_version",
        ),
        CheckConstraint(
            "json_valid(config_json)",
            name="ck_report_template_versions_config_json",
        ),
    )


class ReportRun(Base):
    """Stored output snapshot for template render calls."""

    __tablename__ = "report_runs"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    template_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("report_templates.id", ondelete="CASCADE"),
        nullable=False,
    )
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    output_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    template: Mapped[ReportTemplate] = relationship("ReportTemplate", back_populates="runs")

    __table_args__ = (
        Index("ix_report_runs_template", "template_id"),
        CheckConstraint("json_valid(params_json)", name="ck_report_runs_params_json"),
        CheckConstraint("json_valid(output_json)", name="ck_report_runs_output_json"),
    )


class ReportArchive(Base):
    """Stored PDF snapshot metadata for generated report exports/shares."""

    __tablename__ = "report_archives"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    # The name the reader saw, verbatim. `filename` is a slug — every run of non-[a-z0-9] becomes
    # a dash — so a report named in any script but Latin leaves nothing behind: Greek, Japanese
    # and Bulgarian all collapse to "balance-report". NULL means the row predates this column,
    # and it cannot be repaired: the name was never written anywhere else.
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    storage_path: Mapped[str] = mapped_column(String(700), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    # WHAT HER REGISTER SHOWS PER PRINT (section 16): the window it covered, how many pages it is,
    # and which report it was printed from — the last is what lets a row say `maandelijks` (its
    # report has a schedule) and what `Openen` opens. All four are nullable: a print made before
    # these columns existed cannot be repaired, and reads as a dash where the register would show
    # a value. Owner's decision, 12 September 2026.
    period_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)
    template_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("report_templates.id", ondelete="SET NULL"),
        nullable=True,
    )

    __table_args__ = (
        Index("ix_report_archives_user_created", "user_id", "created_at"),
        Index("ix_report_archives_template", "template_id"),
    )


class ReportSubscription(Base, TimestampMixin):
    """Persistent report delivery preferences for scheduled board-pack emails."""

    __tablename__ = "report_subscriptions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    recipient_email: Mapped[str] = mapped_column(String(254), nullable=False)
    report_format: Mapped[str] = mapped_column(String(16), nullable=False, default="pdf")
    # When set, the scheduled run renders this saved builder template instead of the
    # legacy annual report. SET NULL on delete → the subscription falls back to annual.
    template_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("report_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Reporting window for a template-based run, relative to the dispatch date.
    period_strategy: Mapped[str] = mapped_column(
        String(32), nullable=False, default="previous_month", server_default="previous_month"
    )
    locale: Mapped[str] = mapped_column(String(8), nullable=False, default="nl")
    day_of_month: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_sent_period: Mapped[str | None] = mapped_column(String(7), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[AuthUser | None] = relationship("AuthUser", lazy="select")
    template: Mapped[ReportTemplate | None] = relationship("ReportTemplate", lazy="select")

    __table_args__ = (
        Index("ix_report_subscriptions_user_active", "user_id", "is_active"),
        Index("ix_report_subscriptions_template", "template_id"),
        CheckConstraint(
            "day_of_month >= 1 AND day_of_month <= 31",
            name="ck_report_subscriptions_day_of_month",
        ),
        CheckConstraint(
            "report_format IN ('pdf', 'xlsx')",
            name="ck_report_subscriptions_format",
        ),
        # THE THREE RHYTHMS THE API ACCEPTS (section 24: the window follows the rhythm), held by
        # `test_a_quarterly_schedule_can_be_saved.py`.
        CheckConstraint(
            "period_strategy IN ('previous_month', 'previous_quarter', 'previous_year')",
            name="ck_report_subscriptions_period_strategy",
        ),
    )

    recipients: Mapped[list[ReportSubscriptionRecipient]] = relationship(
        "ReportSubscriptionRecipient",
        cascade="all, delete-orphan",
        lazy="selectin",
        order_by="ReportSubscriptionRecipient.created_at",
    )


class ReportSubscriptionRecipient(Base):
    """One address on a schedule's list — her section 24: "de ontvangers", several, each removable.

    `report_subscriptions.recipient_email` stays and keeps holding the first address, so code that
    predates this table still sends to somebody; the dispatcher reads this list and falls back to
    that column when the list is empty (a schedule made before the table existed)."""

    __tablename__ = "report_subscription_recipients"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    subscription_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("report_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        UniqueConstraint("subscription_id", "email", name="uq_report_subscription_recipient"),
        Index("ix_report_subscription_recipients_subscription", "subscription_id"),
    )


class ReportSubscriptionDispatch(Base):
    """One send of a schedule — her section 24: the dialog shows how many were sent, and one line
    per send with a button that opens the version the recipient got.

    The version the recipient got IS the archived PDF, so the row points at the archive; the archive
    row outlives the ninety days of section 19 because nothing prunes archives. A failed send is a
    row too, with its reason, so the history says what did not arrive as well as what did."""

    __tablename__ = "report_subscription_dispatches"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    subscription_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("report_subscriptions.id", ondelete="CASCADE"),
        nullable=False,
    )
    sent_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    period_from: Mapped[date] = mapped_column(Date, nullable=False)
    period_to: Mapped[date] = mapped_column(Date, nullable=False)
    archive_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("report_archives.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The addresses this send went to, as sent — a recipient removed later still received it.
    recipients: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="sent")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (
        Index("ix_report_subscription_dispatches_subscription", "subscription_id", "sent_at"),
        CheckConstraint(
            "status IN ('sent', 'failed')",
            name="ck_report_subscription_dispatches_status",
        ),
    )
