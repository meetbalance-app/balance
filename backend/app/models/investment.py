from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin


class Investment(Base, TimestampMixin):
    """An investment/asset held outside the bank accounts (gap 11).

    Think of securities, ETFs, funds or other assets — coins are a crypto wallet, not a
    holding (#1221). The current value (`current_value` in `currency`) counts toward total
    net worth.
    Pension positions (kind='pension') have additional fields (K2).
    """

    __tablename__ = "investments"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Human-readable name, e.g. 'VWRL ETF' or 'Bitcoin'.",
    )
    kind: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="other",
        doc="Type: 'stock', 'etf', 'fund', 'real_estate', 'pension', 'other'.",
    )
    quantity: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Optional number of units (shares/coins).",
    )
    current_value: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        doc="Current market value in `currency`.",
    )
    current_value_minor: Mapped[int | None] = minor_twin(
        "`current_value` in whole minor units of `currency` (#1847); written by triggers (the "
        "migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); read by the money paths #1849 has converted."
    )
    cost_basis: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Optional purchase value for return calculation.",
    )
    cost_basis_minor: Mapped[int | None] = minor_twin(
        "`cost_basis` in whole minor units of `currency` (#1847); written by triggers (the "
        "migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="EUR",
    )
    ticker_symbol: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        doc="Exchange ticker, e.g. 'VWRL.AS' or 'BTC-EUR'. Used for automatic price sync.",
    )
    isin: Mapped[str | None] = mapped_column(
        String(12),
        nullable=True,
        doc="ISO 6166 ISIN code, e.g. 'IE00B3RBWM25'. Optional identifier alongside ticker.",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        doc="Soft-delete flag; inactive investments do not count toward net worth.",
    )
    last_valued: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        doc="When the value was last updated.",
    )

    pension_provider: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="Name of the pension provider, e.g. 'Zwitserleven', 'ABP'.",
    )
    pension_type: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
        doc="'ouderdomspensioen', 'lijfrente', 'orv' or 'werkgeverspensioen'.",
    )
    retirement_age: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        doc="Retirement age in years.",
    )
    expected_monthly_payout: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Expected monthly payout from the UPO (EUR).",
    )
    expected_monthly_payout_minor: Mapped[int | None] = minor_twin(
        "`expected_monthly_payout` in whole minor units of the base currency (#1847); written "
        "by triggers (the migration's, or `money_minor_triggers`' after a `create_all`) and "
        "read back after every flush (#1849); no money path reads it yet."
    )
    upo_year: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        doc="Year of the most recent Uniform Pension Statement (UPO).",
    )

    __table_args__ = (
        Index("ix_investments_is_active", "is_active"),
    )

    def __repr__(self) -> str:
        return (
            f"<Investment id={self.id!r} name={self.name!r} "
            f"value={self.current_value!r} {self.currency}>"
        )
