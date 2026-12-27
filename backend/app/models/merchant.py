"""
SQLAlchemy models for the merchant-enrichment layer.

merchants           — canonical brand name + category
merchant_aliases    — all search terms (normalized names + IBANs)
                      that point to a merchant
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base


class Merchant(Base):
    """Canonical merchant entity (e.g. 'Albert Heijn', 'Netflix')."""

    __tablename__ = "merchants"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    clean_name: Mapped[str] = mapped_column(String(200), nullable=False)
    category_id: Mapped[str] = mapped_column(
        String(50), ForeignKey("categories.id", ondelete="SET NULL"), nullable=False
    )
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="builtin"
    )
    # Optional enrichment (Wikidata / OSM)
    website: Mapped[str | None] = mapped_column(String(200))
    country_code: Mapped[str | None] = mapped_column(String(2))  # ISO 3166-1
    wikidata_id: Mapped[str | None] = mapped_column(String(20))  # 'Q12345'
    osm_id: Mapped[str | None] = mapped_column(String(20))

    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    aliases: Mapped[list[MerchantAlias]] = relationship(
        "MerchantAlias",
        back_populates="merchant",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def __repr__(self) -> str:
        return f"<Merchant id={self.id} name={self.clean_name!r} cat={self.category_id}>"


class MerchantAlias(Base):
    """
    Search terms linked to a merchant.

    alias_type:
        'name'  — normalized counterparty name or description fragment
        'iban'  — normalized IBAN (uppercase, no spaces)

    source:
        'builtin'   — built-in dictionary (baked in at install time)
        'wikidata'  — fetched via Wikidata SPARQL
        'curated'   — the shipped curated list (app/data/curated_merchants.json)
        'places'    — the shipped places fixture: Overture Maps + Foursquare chains
                      (data/merchant_fixture.jsonl.gz; replaced 'osm' on 21 September 2026)
        'user'      — learned from a manual correction by the user
    """

    __tablename__ = "merchant_aliases"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    merchant_id: Mapped[int] = mapped_column(
        ForeignKey("merchants.id", ondelete="CASCADE"), nullable=False
    )
    # Denormalized for fast lookup without a JOIN
    category_id: Mapped[str] = mapped_column(String(50), nullable=False)
    search_string: Mapped[str] = mapped_column(String(200), nullable=False)
    alias_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default="name"
    )
    source: Mapped[str] = mapped_column(
        String(20), nullable=False, default="builtin"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )

    merchant: Mapped[Merchant] = relationship("Merchant", back_populates="aliases")

    __table_args__ = (
        UniqueConstraint("search_string", "alias_type", name="uq_merchant_aliases_str_type"),
        Index("ix_merchant_aliases_search", "search_string", "alias_type"),
        # BY MERCHANT (#1378). Deleting a merchant cascades to its aliases, and a retired seed
        # source deletes its merchants by the hundred thousand: with this key unindexed, SQLite
        # scanned the whole alias table once for every merchant it deleted.
        Index("ix_merchant_aliases_merchant_id", "merchant_id"),
    )

    def __repr__(self) -> str:
        return f"<MerchantAlias {self.alias_type}:{self.search_string!r} → {self.category_id}>"
