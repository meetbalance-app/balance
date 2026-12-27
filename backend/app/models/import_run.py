from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# ONE ROW PER IMPORT RUN (#1041). A row's id prefix (`imp_…`) says only that it came from a
# statement, not WHICH statement or WHEN, and a wrong file on the wrong account makes no duplicate
# pair to undo. This table is the stamp — the moment, the file's name, the account, how many rows —
# and `transactions.import_run_id` points each imported row at it. Undoing a run hides its untouched
# rows the way a merged duplicate is hidden (ADR-0013, each row its own survivor), never deletes,
# and says how many it left alone because the reader had worked on them since.
#
# NEVER AN AMOUNT AND NEVER A COUNTERPARTY here — a file name and counts, like the activity log.


class ImportRun(Base):
    """A statement import as one thing that happened: when, which file, which account, how many rows."""

    __tablename__ = "import_runs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    # Naive UTC, like every audit column.
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    filename: Mapped[str | None] = mapped_column(String(120), nullable=True)
    account_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
    )
    # csv · camt053 · mt940 · bank-statement (the two-step review path)
    source_format: Mapped[str] = mapped_column(String(24), nullable=False)
    imported: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # The moment an undo of this run last hid a row (naive UTC); null while the run stands. The
    # duplicates dialog puts one head over those rows — the file's name and this date — instead of
    # a reason on every row (her rule of 21 September 2026). Never an amount here either.
    undone_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
