from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class DashboardAlertAcknowledgement(Base, TimestampMixin):
    """Persisted user acknowledgement state for dashboard alerts."""

    __tablename__ = "dashboard_alert_acknowledgements"

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    alert_id: Mapped[str] = mapped_column(String(120), primary_key=True)
    alert_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    acknowledged_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    __table_args__ = (
        Index("ix_dashboard_alert_ack_user_time", "user_id", "acknowledged_at"),
    )
