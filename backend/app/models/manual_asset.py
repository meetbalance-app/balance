from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin

# Kinds that represent a debt rather than an asset; their value is subtracted
# from net worth. Single source of truth for asset-vs-liability classification.
LIABILITY_KINDS: frozenset[str] = frozenset(
    {"mortgage", "loan", "credit", "other_liability"}
)


class ManualAsset(Base, TimestampMixin):
    """A manually tracked asset or liability outside the bank accounts (F7).

    Think of a house, a car, valuables or an external account (assets), or a
    mortgage, personal loan or other debt (liabilities). The ``current_value`` is
    always stored as a positive number in ``currency``; whether it adds to or
    subtracts from net worth follows from ``kind`` (see :data:`LIABILITY_KINDS`).
    Periodic value updates are kept in :class:`ManualAssetValuation`.
    """

    __tablename__ = "manual_assets"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(
        String(255), nullable=False, doc="Human-readable name, e.g. 'House' or 'Mortgage'."
    )
    kind: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="other_asset",
        doc=(
            "Asset kind ('property', 'vehicle', 'valuable', 'cash', 'receivable', "
            "'other_asset') or liability kind ('mortgage', 'loan', 'credit', "
            "'other_liability')."
        ),
    )
    current_value: Mapped[float] = mapped_column(
        Float, nullable=False, default=0.0, doc="Current value in `currency`, always positive."
    )
    current_value_minor: Mapped[int | None] = minor_twin(
        "`current_value` in whole minor units of `currency` (#1847); written by triggers (the "
        "migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); read by the money paths #1849 has converted."
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="EUR")
    notes: Mapped[str | None] = mapped_column(
        String(2000), nullable=True, doc="Optional free-text note."
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        doc="Soft-delete flag; inactive items do not count toward net worth.",
    )
    last_valued: Mapped[datetime | None] = mapped_column(
        DateTime, nullable=True, doc="When the value was last updated."
    )

    __table_args__ = (Index("ix_manual_assets_is_active", "is_active"),)

    @property
    def is_liability(self) -> bool:
        return self.kind in LIABILITY_KINDS

    def __repr__(self) -> str:
        return (
            f"<ManualAsset id={self.id!r} name={self.name!r} "
            f"kind={self.kind!r} value={self.current_value!r} {self.currency}>"
        )


class ManualAssetValuation(Base):
    """A dated value observation for a :class:`ManualAsset` (periodic updates)."""

    __tablename__ = "manual_asset_valuations"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    asset_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("manual_assets.id", ondelete="CASCADE"),
        nullable=False,
    )
    as_of: Mapped[date] = mapped_column(Date, nullable=False, doc="Date the value applies to.")
    value: Mapped[float] = mapped_column(
        Float, nullable=False, doc="Observed value on `as_of`, in the asset's currency."
    )
    value_minor: Mapped[int | None] = minor_twin(
        "`value` in whole minor units of the asset's currency (#1847); written by triggers (the "
        "migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="manual", doc="Origin of the value, e.g. 'manual'."
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, doc="When the observation was recorded."
    )

    __table_args__ = (
        Index("ix_manual_asset_valuations_asset_date", "asset_id", "as_of"),
    )

    def __repr__(self) -> str:
        return (
            f"<ManualAssetValuation asset_id={self.asset_id!r} "
            f"as_of={self.as_of!r} value={self.value!r}>"
        )
