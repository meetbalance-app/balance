"""Retention for the two unbounded stores on disk: report archives and orphaned attachments (#1110).

Unbounded, every scheduled report send and every uploaded receipt would stay for ever: slow growth
on one household, and on hundreds of instances sharing a disk the largest unbounded grower after the
backups. Two settings, both in days, both `0` for unlimited, both defaulting to a year:

  `REPORT_ARCHIVE_RETENTION_DAYS`     an archived report older than this is deleted, row and file.
  `ATTACHMENT_ORPHAN_RETENTION_DAYS`  an attachment no transaction points at any more — its row
                                      has `transaction_id IS NULL` — is deleted, row and file,
                                      this long after it was unlinked (`unlinked_at`, #1973), or
                                      after its upload when it never had a booking. One a
                                      transaction holds is never touched here, whatever its age.

The rows carry the dates; the files follow the rows (`delete_archive_file`, and the attachment
model's `after_delete` hook). A weekly job in `main.py` calls both.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.report_template import ReportArchive
from app.models.transaction_attachment import TransactionAttachment
from app.services.report_archives import delete_archive_file

logger = logging.getLogger(__name__)


def _cutoff(retention_days: int, now: datetime | None) -> datetime | None:
    """The moment before which a row goes, in naive UTC: the clock `created_at` and `unlinked_at`
    are stamped in, not the Amsterdam wall clock (#1800)."""
    if retention_days <= 0:
        return None
    reference = now or now_utc()
    return reference - timedelta(days=retention_days)


async def prune_report_archives(
    db: AsyncSession, *, retention_days: int, now: datetime | None = None
) -> int:
    """Delete archived reports created before the cutoff, file first, then row. Returns the count."""
    cutoff = _cutoff(retention_days, now)
    if cutoff is None:
        return 0
    rows = (
        await db.execute(select(ReportArchive).where(ReportArchive.created_at < cutoff))
    ).scalars().all()
    for archive in rows:
        delete_archive_file(archive=archive)
        await db.delete(archive)
    if rows:
        await db.commit()
    return len(rows)


async def prune_orphan_attachments(
    db: AsyncSession, *, retention_days: int, now: datetime | None = None
) -> int:
    """Delete attachments no transaction points at, unlinked (or, never linked, uploaded) before
    the cutoff. Returns the count. The file goes with the row through the model's `after_delete`
    hook, the path the delete route takes, so this never has a second opinion about where it lives.
    """
    cutoff = _cutoff(retention_days, now)
    if cutoff is None:
        return 0
    rows = (
        await db.execute(
            select(TransactionAttachment).where(
                TransactionAttachment.transaction_id.is_(None),
                func.coalesce(TransactionAttachment.unlinked_at, TransactionAttachment.created_at) < cutoff,
            )
        )
    ).scalars().all()
    for attachment in rows:
        await db.delete(attachment)
    if rows:
        await db.commit()
    return len(rows)
