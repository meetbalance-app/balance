from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Float, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin

if TYPE_CHECKING:
    from app.models.budget_envelope_posting import BudgetEnvelopePosting
    from app.models.category import Category


class BudgetEnvelope(Base, TimestampMixin):
    """Persistent monthly envelope state per category (A2).

    One row represents the budget lifecycle for exactly one category in one month.
    """

    __tablename__ = "budget_envelopes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    month_key: Mapped[str] = mapped_column(
        String(7),
        nullable=False,
        doc="Month key in YYYY-MM format.",
    )
    category_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="CASCADE"),
        nullable=False,
    )

    opening_balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    budgeted_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    spent_amount: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rollover_in: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    rollover_out: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    closing_balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    # The six above in whole minor units of the base currency (#1847); written by triggers
    # (the migration's, or `money_minor_triggers`' after a `create_all`) and read back after
    # every flush (#1849); no money path reads them yet.
    opening_balance_minor: Mapped[int | None] = minor_twin()
    budgeted_amount_minor: Mapped[int | None] = minor_twin()
    spent_amount_minor: Mapped[int | None] = minor_twin()
    rollover_in_minor: Mapped[int | None] = minor_twin()
    rollover_out_minor: Mapped[int | None] = minor_twin()
    closing_balance_minor: Mapped[int | None] = minor_twin()

    status: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="open",
    )

    category: Mapped[Category] = relationship("Category", back_populates="budget_envelopes")
    postings: Mapped[list[BudgetEnvelopePosting]] = relationship(
        "BudgetEnvelopePosting",
        back_populates="envelope",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint("status IN ('open', 'closed')", name="ck_budget_envelopes_status"),
        UniqueConstraint("month_key", "category_id", name="uq_budget_envelopes_month_category"),
        Index("ix_budget_envelopes_category_id", "category_id"),
    )
