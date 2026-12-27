from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class WaitlistSignup(Base):
    __tablename__ = "waitlist_signups"
    # Declared here too (#666): the suite builds its schema from these models, not the migrations.
    __table_args__ = (
        Index("ix_waitlist_signups_created_at", "created_at"),
    )


    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False, unique=True)
    source: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    locale: Mapped[str | None] = mapped_column(String(8))
    # Naive UTC, set only by the reader's own click: until then on no list and in no export.
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    confirmation_sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    launch_mailed_at: Mapped[datetime | None] = mapped_column(DateTime)


class WaitlistUnsubscribe(Base):
    """What an unsubscribe leaves (#2080): an HMAC of the address under the waitlist's key, and when."""

    __tablename__ = "waitlist_unsubscribes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    unsubscribed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
