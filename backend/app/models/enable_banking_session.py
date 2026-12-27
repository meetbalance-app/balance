from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin


class EnableBankingSession(Base, TimestampMixin):
    """Persisted Enable Banking OAuth session metadata."""

    __tablename__ = "enable_banking_sessions"

    session_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    # THE APP-ID THIS SESSION WAS MADE UNDER (#1104), written once on creation and never moved by
    # a refresh: a rotated ENABLE_BANKING_APP_ID leaves the old sessions standing, and this is
    # what lets a save say how many, and a later sync tell a mismatch from a bank that is down.
    # Null on a row that predates the column and was never backfilled (no app-id configured then).
    app_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    aspsp_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    aspsp_country: Mapped[str | None] = mapped_column(String(2), nullable=True)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    authorized: Mapped[bool] = mapped_column(nullable=False, default=False)
    closed: Mapped[bool] = mapped_column(nullable=False, default=False)
    psu_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    psu_id_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    accounts: Mapped[list[EnableBankingSessionAccount]] = relationship(
        "EnableBankingSessionAccount",
        back_populates="session",
        cascade="all, delete-orphan",
        lazy="select",
    )

    __table_args__ = (
        Index("ix_enable_banking_sessions_valid_until", "valid_until"),
    )


class EnableBankingSessionAccount(Base, TimestampMixin):
    """Account entries returned within an Enable Banking session."""

    __tablename__ = "enable_banking_session_accounts"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("enable_banking_sessions.session_id", ondelete="CASCADE"),
        nullable=False,
    )
    uid: Mapped[str] = mapped_column(String(128), nullable=False)
    account_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    iban: Mapped[str | None] = mapped_column(String(34), nullable=True)
    currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    raw_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    session: Mapped[EnableBankingSession] = relationship(
        "EnableBankingSession",
        back_populates="accounts",
        lazy="select",
    )

    __table_args__ = (
        UniqueConstraint("session_id", "uid", name="uq_enable_banking_session_account_uid"),
        Index("ix_enable_banking_session_accounts_session_id", "session_id"),
        Index("ix_enable_banking_session_accounts_uid", "uid"),
        Index("ix_enable_banking_session_accounts_iban", "iban"),
    )
