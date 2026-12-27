from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin


class CryptoWallet(Base, TimestampMixin):
    """A crypto wallet whose balance is fetched automatically (K1).

    Only the public address is stored; no private key.
    The balance (`balance_native` + `balance_eur`) is updated every
    `CRYPTO_SYNC_INTERVAL_HOURS` hours and counts toward net worth.
    """

    __tablename__ = "crypto_wallets"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    label: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Human-readable name, e.g. 'My BTC savings'.",
    )
    blockchain: Mapped[str] = mapped_column(
        String(10),
        nullable=False,
        doc="'BTC' or 'ETH'.",
    )
    address: Mapped[str] = mapped_column(
        String(128),
        nullable=False,
        unique=True,
        doc="Public wallet address.",
    )
    balance_native: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        doc="Balance in the native currency (BTC or ETH).",
    )
    balance_eur: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        doc=(
            "Balance valued in the installation's base currency at the last sync (#1849): the coins "
            "times CoinGecko's euro price times the base's ECB quote. Named after the euro until "
            "#1852 renames it."
        ),
    )
    balance_eur_minor: Mapped[int | None] = minor_twin(
        "`balance_eur` in whole minor units of the base currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); read by the money paths #1849 has converted."
    )
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        doc="Timestamp of the last successful synchronization.",
    )
    last_error: Mapped[str | None] = mapped_column(
        String(512),
        nullable=True,
        doc="Error message from the last failed synchronization (null = no error).",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        doc="Inactive wallets do not count toward net worth.",
    )

    __table_args__ = (
        Index("ix_crypto_wallets_is_active", "is_active"),
    )

    def __repr__(self) -> str:
        return (
            f"<CryptoWallet id={self.id!r} label={self.label!r} "
            f"blockchain={self.blockchain!r} balance_eur={self.balance_eur!r}>"
        )
