from __future__ import annotations

from datetime import date

from sqlalchemy import Boolean, CheckConstraint, Date, Integer, String, false
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class SubscriptionProfile(Base, TimestampMixin):
    """Persistent subscription metadata keyed by recurring counterparty key."""

    __tablename__ = "subscription_profiles"

    key_kind: Mapped[str] = mapped_column(String(10), primary_key=True)
    key_value: Mapped[str] = mapped_column(String(256), primary_key=True)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    contract_end_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    notice_period_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    billing_cycle: Mapped[str | None] = mapped_column(String(16), nullable=True)
    billing_cycle_by_reader: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        doc="#2151: a save of the reader's set or changed the cycle, \"Auto from detection\" "
            "(empty) included. `sync_subscription_profiles` fills only an empty cycle no reader set.",
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")

    __table_args__ = (
        CheckConstraint("notice_period_days IS NULL OR notice_period_days >= 0", name="ck_subscription_profiles_notice_period"),
        CheckConstraint(
            "start_date IS NULL OR contract_end_date IS NULL OR start_date <= contract_end_date",
            name="ck_subscription_profiles_start_before_end",
        ),
        CheckConstraint(
            "billing_cycle IS NULL OR billing_cycle IN ('weekly','monthly','quarterly','yearly','unknown')",
            name="ck_subscription_profiles_billing_cycle",
        ),
        CheckConstraint(
            "status IN ('active','paused','pending_cancel','canceled')",
            name="ck_subscription_profiles_status",
        ),
    )
