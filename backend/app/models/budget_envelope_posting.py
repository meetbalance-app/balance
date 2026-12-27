from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base
from app.models.money_minor_triggers import minor_twin

if TYPE_CHECKING:
    from app.models.budget_envelope import BudgetEnvelope


class BudgetEnvelopePosting(Base):
    """Immutable-ish audit posting for envelope lifecycle events (A2)."""

    __tablename__ = "budget_envelope_postings"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    envelope_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("budget_envelopes.id", ondelete="CASCADE"),
        nullable=False,
    )
    posting_type: Mapped[str] = mapped_column(String(24), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    # `amount` in whole minor units of the base currency (#1847); written by triggers
    # (the migration's, or `money_minor_triggers`' after a `create_all`) and read back after
    # every flush (#1849); no money path reads them yet.
    amount_minor: Mapped[int | None] = minor_twin()
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )

    envelope: Mapped[BudgetEnvelope] = relationship("BudgetEnvelope", back_populates="postings")

    __table_args__ = (
        CheckConstraint(
            "posting_type IN ('allocate','spend','adjust','rollover_in','rollover_out','close')",
            name="ck_budget_envelope_postings_type",
        ),
        CheckConstraint(
            "source_type IN ('manual','transaction','month_close','system')",
            name="ck_budget_envelope_postings_source",
        ),
        Index("ix_budget_envelope_postings_envelope_id", "envelope_id"),
    )
