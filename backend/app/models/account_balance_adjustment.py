from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.money_minor_triggers import minor_twin


class AccountBalanceAdjustment(Base):
    """Audit trail for manual balance adjustments on accounts.

    Written by PATCH /accounts/{id} when the balance field changes.
    """

    __tablename__ = "account_balance_adjustments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    old_balance: Mapped[float] = mapped_column(Float, nullable=False)
    new_balance: Mapped[float] = mapped_column(Float, nullable=False)
    delta: Mapped[float] = mapped_column(Float, nullable=False)
    # The three above in whole minor units of the account's currency (#1847); written by triggers
    # (the migration's, or `money_minor_triggers`' after a `create_all`) and read back after
    # every flush (#1849); no money path reads them yet.
    old_balance_minor: Mapped[int | None] = minor_twin()
    new_balance_minor: Mapped[int | None] = minor_twin()
    delta_minor: Mapped[int | None] = minor_twin()
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        Index("ix_account_balance_adjustments_account_id", "account_id"),
        Index("ix_account_balance_adjustments_created_at", "created_at"),
    )

    def __repr__(self) -> str:
        return (
            f"<AccountBalanceAdjustment account={self.account_id!r} "
            f"delta={self.delta!r} at={self.created_at!r}>"
        )
