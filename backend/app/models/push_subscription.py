from __future__ import annotations

"""Web Push subscription model (X8).

One row per browser/device subscription. The `endpoint` uniquely identifies
a subscription; the `keys` JSON object holds the `p256dh` and `auth` values
returned by the browser's PushManager.subscribe() call.
"""

from sqlalchemy import JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class PushSubscription(Base, TimestampMixin):
    """A single browser/device Web Push subscription."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    keys: Mapped[dict] = mapped_column(JSON, nullable=False)
    user_agent: Mapped[str | None] = mapped_column(String(256), nullable=True)
    # Comma-separated list of enabled trigger types.
    triggers: Mapped[str] = mapped_column(
        String(256),
        nullable=False,
        default="budget,sync_error,token_expiry,large_debit,daily_alerts",
    )
    is_active: Mapped[bool] = mapped_column(nullable=False, default=True)
