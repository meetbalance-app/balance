from __future__ import annotations

"""Omnichannel notification delivery targets (Epic 4).

Stores configured outbound channels (currently Apprise URL targets) with
trigger preferences. Sensitive target URLs are encrypted before persistence.
"""

from sqlalchemy import Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class NotificationChannel(Base, TimestampMixin):
    """A user-managed outbound notification channel target."""

    __tablename__ = "notification_channels"
    # ON EVERY REAL DATABASE SINCE MIGRATION 041, AND IN NO TEST DATABASE (#666): the suite
    # builds its schema from these models, so an index only a migration created was invisible
    # to every test. Six siblings moved in the same round; this one waited for a hand, because
    # the model sits behind the guard's auth rule.
    __table_args__ = (Index("ix_notification_channels_is_active", "is_active"),)


    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    channel_type: Mapped[str] = mapped_column(String(32), nullable=False, default="apprise")
    target_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    triggers: Mapped[str] = mapped_column(
        String(256),
        nullable=False,
        default="sync_error,token_expiry,daily_alerts",
    )
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
