from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base
from app.models.money_minor_triggers import minor_twin


class NetWorthSnapshot(Base):
    """
    A point-in-time record of total household net worth across all active accounts.

    One snapshot is created (or updated) per day after each successful bank sync.
    The `snapshot_date` unique constraint ensures idempotent upserts:
    if the sync runs multiple times in a day, the total_balance is simply refreshed.

    Used exclusively by the 12-month Area Chart on the dashboard hero section.
    """

    __tablename__ = "net_worth_snapshots"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    snapshot_date: Mapped[date] = mapped_column(
        Date,
        unique=True,
        nullable=False,
        doc="The date this snapshot represents (UTC date).",
    )
    total_balance: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Sum of all active account balances at the time of this snapshot.",
    )
    total_balance_minor: Mapped[int | None] = minor_twin(
        "`total_balance` in whole minor units of the base currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    # `snapshot_date` is already indexed by its `unique=True` constraint — the separate
    # ix_net_worth_snapshots_date index was redundant and dropped in migration 76bbd9e0331f.

    def __repr__(self) -> str:
        return (
            f"<NetWorthSnapshot date={self.snapshot_date!r} "
            f"total={self.total_balance!r}>"
        )
