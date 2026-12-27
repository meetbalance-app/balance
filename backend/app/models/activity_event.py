from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# One row per thing a person would ask about (a sync, an import, a changed rule), never the access
# log's noise. The kinds are a closed list; a new one is a decision (#2080). Logins stay in
# `login_audit`, and the read endpoint merges them in as the kind "access".
#
# The detail holds counts, file names, patterns, ids, a bank's name, an error's sentence. NEVER an
# amount or a counterparty: any browser tab on the LAN can open this log.
#
# The event is a key, not a sentence: the screen renders it in the reader's own language.


class ActivityEvent(Base):
    """Something that happened, as the reader would ask about it — not as the server logged it."""

    __tablename__ = "activity_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Naive UTC, like every audit column — `now_utc()` writes it, the screen reads it in local time.
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # access · sync · import · rule · category · receipt · backup · update · setting · waitlist
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    # `<kind>.<what>`, e.g. `rule.created`, `sync.ran`, `import.committed` — a key the UI translates.
    event: Mapped[str] = mapped_column(String(48), nullable=False)
    detail_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # The one flag the screen shouts about: a failed sync, an aborted import, a refused login.
    failed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index("ix_activity_events_occurred", "occurred_at"),
        Index("ix_activity_events_kind_occurred", "kind", "occurred_at"),
    )
