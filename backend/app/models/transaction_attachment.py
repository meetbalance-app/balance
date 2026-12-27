from __future__ import annotations

import logging
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, Date, DateTime, Float, ForeignKey, Index, Integer, String, event, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import ATTACHMENTS_DIR, BASE_DIR, LEGACY_ATTACHMENTS_DIR
from app.models.base import Base
from app.models.money_minor_triggers import minor_twin

logger = logging.getLogger(__name__)


class AttachmentOcrStatus(str, Enum):  # noqa: UP042 — keep str+Enum; StrEnum would change str()/serialization of this DB-persisted status
    """Lifecycle state of a receipt attachment's OCR processing and transaction matching.

    ``processing`` while OCR runs in the background, ``unmatched`` when OCR finished
    but the receipt is not linked to a transaction, ``matched`` once linked, and
    ``ocr_failed`` when text extraction could not complete.
    """

    processing = "processing"
    unmatched = "unmatched"
    matched = "matched"
    ocr_failed = "ocr_failed"


class TransactionAttachment(Base):
    """Receipt/invoice metadata with OCR result (A8).

    The file itself lives in the local vault under ``data/attachments/{user_id}``. Rows written
    before that directory moved still name ``storage/attachments/{user_id}``, and both are read;
    the one-shot relocation in ``services.local_files`` converges them.
    This table holds only metadata + OCR extraction.
    """

    __tablename__ = "transaction_attachments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("auth_users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    transaction_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    filename: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Original filename as uploaded.",
    )
    storage_path: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        doc="Relative path within the backend root, e.g. data/attachments/42/abc.pdf.",
    )
    content_type: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        default="application/octet-stream",
    )
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ocr_status: Mapped[AttachmentOcrStatus] = mapped_column(
        SAEnum(AttachmentOcrStatus, name="attachment_ocr_status", native_enum=False),
        nullable=False,
        default=AttachmentOcrStatus.processing,
    )
    extracted_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    # `extracted_amount` in whole minor units of its booking's currency (#1847); written by triggers
    # (the migration's, or `money_minor_triggers`' after a `create_all`) and read back after
    # every flush (#1849); no money path reads them yet.
    extracted_amount_minor: Mapped[int | None] = minor_twin()
    extracted_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ocr_amount_candidates: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON,
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )
    unlinked_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        doc="Naive UTC, when the receipt last left its transaction: the orphan retention counts from it.",
    )

    transaction = relationship("Transaction", back_populates="attachments", lazy="joined")

    __table_args__ = (
        Index("ix_transaction_attachments_ocr_status", "ocr_status"),
    )

    def __repr__(self) -> str:
        return (
            f"<TransactionAttachment id={self.id!r} "
            f"txn={self.transaction_id!r} file={self.filename!r}>"
        )


@event.listens_for(TransactionAttachment, "after_delete")
def _cleanup_attachment_file(_mapper, _connection, target: TransactionAttachment) -> None:
    """Delete the physical file when the attachment row is removed."""
    if not target.storage_path:
        return

    path = Path(target.storage_path)
    if not path.is_absolute():
        path = BASE_DIR / path

    try:
        path.unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to delete attachment file %s: %s", path, exc)
        return

    # PRUNE ONLY INSIDE A ROOT WE OWN, and there are two of them: a receipt uploaded before the
    # move still lives under the legacy tree until the one-shot relocation copies it. Strict
    # containment on the resolved path, not `str().startswith()` — a sibling directory named
    # `attachments-old` passes a prefix test and is not inside anything.
    roots = (ATTACHMENTS_DIR.resolve(), LEGACY_ATTACHMENTS_DIR.resolve())
    try:
        for parent in path.resolve().parents:
            if parent in roots or not any(root in parent.parents for root in roots):
                break
            parent.rmdir()
    except OSError:
        # Directory not empty; this is expected when siblings exist.
        pass
