from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CategoryMemory(Base):
    """Counterparty → category association, built up from user overrides.

    ``key_kind`` is ``'iban'`` or ``'name'``. ``key_value`` is normalized
    via the ``app.services.category_memory.normalize_*`` helpers. One row per
    (key_kind, key_value, category_id); ``hit_count`` counts how often that
    combination has been confirmed.
    """

    __tablename__ = "category_memory"
    __table_args__ = (
        UniqueConstraint(
            "key_kind", "key_value", "category_id", name="uq_category_memory_key_cat"
        ),
    # ON EVERY REAL DATABASE SINCE ITS MIGRATION, AND IN NO TEST DATABASE (#666): the suite
    # builds its schema from these models, so an index only a migration created was invisible here.
        Index("ix_category_memory_lookup", "key_kind", "key_value"),

    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key_kind: Mapped[str] = mapped_column(String(10), nullable=False)
    key_value: Mapped[str] = mapped_column(String(128), nullable=False)
    category_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="CASCADE"),
        nullable=False,
    )
    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    last_seen: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
