from __future__ import annotations

from datetime import date

from sqlalchemy import Date, ForeignKey, Index, Integer, String, event, inspect, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.timezone import today_local
from app.models.account import HIDE_DAY_NOT_ON_FILE, Account
from app.models.base import Base


class AccountHidePeriod(Base):
    """A period an account counted in no total, hidden, switched off, closed or left out (#1974,
    #1078): a stored net-worth day inside one never held it (`net_worth_history.Holding.out`)."""

    __tablename__ = "account_hide_periods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(
        String, ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False
    )
    hidden_on: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        doc="The local day it left the totals; `HIDE_DAY_NOT_ON_FILE` when nothing kept that day.",
    )
    restored_on: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        doc="The local day it counted again; NULL while it still counts in none.",
    )

    __table_args__ = (Index("ix_account_hide_periods_account_id", "account_id"),)


@event.listens_for(Session, "before_flush")
def _a_period_follows_the_totals(
    session: Session, _flush_context: object, _instances: object
) -> None:
    """ONE WRITE POINT (#1974): out of the totals opens a period and back closes it, whoever writes
    the flag (a hide, a switch-off, a close, a leave-out, the sync). A new account opens none."""
    changed = [
        account
        for account in session.dirty
        if isinstance(account, Account)
        and any(
            inspect(account).attrs[key].history.has_changes()
            for key in ("is_active", "hidden_by_user", "counts_in", "closed_on")
        )
    ]
    if not changed:
        return
    today = today_local()
    with session.no_autoflush:
        for account in changed:
            counted_before_this_flush = session.execute(
                select(Account.counts_in_totals()).where(Account.id == account.id)
            ).scalar()
            counts = account.counts_today
            if counted_before_this_flush is None or bool(counted_before_this_flush) == counts:
                continue
            open_periods = session.execute(
                select(AccountHidePeriod).where(
                    AccountHidePeriod.account_id == account.id,
                    AccountHidePeriod.restored_on.is_(None),
                )
            ).scalars().all()
            if not counts:
                if not open_periods:
                    session.add(AccountHidePeriod(account_id=account.id, hidden_on=today))
            elif open_periods:
                for period in open_periods:
                    period.restored_on = today
            else:
                # Out since a day nothing kept: the stored days before today are read as written.
                session.add(
                    AccountHidePeriod(
                        account_id=account.id, hidden_on=HIDE_DAY_NOT_ON_FILE, restored_on=today
                    )
                )
