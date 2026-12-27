from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class ExchangeRate(Base):
    """Exchange rate of a currency to the base currency (EUR).

    `rate` is the number of EUR per 1 unit of `currency` (EUR→EUR = 1.0).
    One row per currency; refreshed from an external rate source (F7).
    """

    __tablename__ = "exchange_rates"

    currency: Mapped[str] = mapped_column(
        String(3),
        primary_key=True,
        doc="ISO 4217 currency code (e.g. USD, GBP).",
    )
    rate: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Number of EUR per 1 unit of this currency.",
    )
    quote: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        doc="The ECB's figure as published, units of this currency per 1 EUR, as exact text (#1847). "
            "NULL for a CoinGecko rate (published the other way round) and for a rate written since "
            "without one: a trigger empties a quote whose rate changed, so a quote is exact or absent.",
    )
    source: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        doc="Origin of the rate (e.g. 'ecb' or 'manual').",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (Index("ix_exchange_rates_currency", "currency"),)

    def __repr__(self) -> str:
        return f"<ExchangeRate {self.currency}={self.rate} EUR>"


class ExchangeRateHistory(Base):
    """One ECB publication of one currency: EUR per 1 unit on `day` (#1642).

    `exchange_rates` keeps one row per currency, the latest, so a booking in another currency was
    converted at whatever rate stood when it was converted — a move taken back a month later used
    that month's rate. This keeps every publication the refresh has seen, so a booking converts at
    the rate of its own day, or the last publication before it (the ECB skips weekends and TARGET
    holidays).
    """

    __tablename__ = "exchange_rate_history"

    currency: Mapped[str] = mapped_column(
        String(3), primary_key=True, doc="ISO 4217 currency code (e.g. USD, GBP)."
    )
    day: Mapped[date] = mapped_column(
        Date, primary_key=True, doc="The ECB's publication date for this rate."
    )
    rate: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Number of EUR per 1 unit of this currency on that day."
    )
    quote: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        doc="The ECB's figure as published that day, units per 1 EUR, as exact text (#1847); exact "
            "or NULL, as on `ExchangeRate.quote`.",
    )
    source: Mapped[str | None] = mapped_column(
        String(50), nullable=True, doc="Origin of the rate (e.g. 'ecb')."
    )

    def __repr__(self) -> str:
        return f"<ExchangeRateHistory {self.currency} {self.day}={self.rate} EUR>"
