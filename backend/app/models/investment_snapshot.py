from __future__ import annotations

from datetime import date

from sqlalchemy import Date, Float, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin


class InvestmentSnapshot(Base, TimestampMixin):
    """Historical value snapshot of an investment (K2 / UPO import).

    Stores the value in EUR per date — either via manual entry,
    or by parsing a UPO CSV export.
    """

    __tablename__ = "investment_snapshots"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    investment_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("investments.id", ondelete="CASCADE"),
        nullable=False,
    )
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    value_eur: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Value on the reference date, in the investment's currency; the name is historical.",
    )
    value_eur_minor: Mapped[int | None] = minor_twin(
        "`value_eur` in whole minor units of the investment's currency (#1847); written by "
        "triggers (the migration's, or `money_minor_triggers`' after a `create_all`) and read "
        "back after every flush (#1849); no money path reads it yet."
    )
    source: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="manual",
        doc="'manual' or 'upo_import'.",
    )

    __table_args__ = (
        Index("ix_investment_snapshots_investment_id", "investment_id"),
        Index("ix_investment_snapshots_date", "snapshot_date"),
    )

    def __repr__(self) -> str:
        return (
            f"<InvestmentSnapshot id={self.id!r} "
            f"investment_id={self.investment_id!r} "
            f"date={self.snapshot_date!r} value={self.value_eur!r}>"
        )
