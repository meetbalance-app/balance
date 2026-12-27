from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.money_minor_triggers import minor_twin


class AccountBalanceSnapshot(Base):
    """A point-in-time record of a single account's balance.

    One snapshot is created (or updated) per account per day after each
    successful sync, alongside the aggregate :class:`NetWorthSnapshot`.
    The ``(account_id, snapshot_date)`` unique constraint makes upserts
    idempotent: re-running the sync on the same day refreshes the balance.

    Backs the per-account balance sparklines on the dashboard.
    """

    __tablename__ = "account_balance_snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=False,
    )
    snapshot_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        doc="The date this snapshot represents (a local date in the installation's timezone).",
    )
    balance: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="The account balance at the time of this snapshot (account currency).",
    )
    balance_minor: Mapped[int | None] = minor_twin(
        "`balance` in whole minor units of the account's currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint(
            "account_id", "snapshot_date", name="uq_account_balance_snapshot_day"
        ),
        Index(
            "ix_account_balance_snapshots_account_date",
            "account_id",
            "snapshot_date",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<AccountBalanceSnapshot account={self.account_id!r} "
            f"date={self.snapshot_date!r} balance={self.balance!r}>"
        )
