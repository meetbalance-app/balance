from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class RecurringTabOverride(Base):
    """User-defined tab override for a recurring expense item.

    When the user manually moves an item from 'subscriptions' to 'fixed' (or
    vice versa) in the SubscriptionsCard, this preference is stored here so it
    survives page reloads and device changes.

    Composite PK on (key_kind, key_value) — one row per recurring item.
    ``tab`` is either ``'subscriptions'`` or ``'fixed'``.
    ``force_detect=True`` pins the counterparty into the recurring list even
    when automatic detection does not find a stable pattern (e.g. Odido with
    mixed contract/device charges).
    ``label`` stores a human-readable display name for pinned items.
    """

    __tablename__ = "recurring_tab_overrides"

    key_kind: Mapped[str] = mapped_column(String(10), primary_key=True)
    key_value: Mapped[str] = mapped_column(String(256), primary_key=True)
    tab: Mapped[str] = mapped_column(String(32), nullable=False)
    force_detect: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    label: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now()
    )
