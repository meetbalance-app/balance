"""The retention cut-off is on the clock of the columns it is compared with (#1800).

`created_at` on an archived report and on an attachment is stamped by the database
(`server_default=func.now()`, which SQLite keeps in UTC), and the weekly prune compared it with a
cut-off taken from the Amsterdam wall clock, one hour ahead in winter and two in summer. So a row
went up to two hours before its retention had run out. Measured at the boundary hour, in summer:
a row thirty minutes younger than the retention stays, one thirty minutes older goes.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import time_machine
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import now_utc
from app.models.auth import AuthUser
from app.models.report_template import ReportArchive
from app.models.transaction_attachment import TransactionAttachment
from app.services import retention

pytestmark = pytest.mark.asyncio

#: 12:00 in Amsterdam on a summer day, two hours ahead of UTC.
NOW_UTC = datetime(2026, 7, 15, 10, 0, 0)
RETENTION_DAYS = 365
#: The moment the retention runs out, on the columns' clock.
BOUNDARY = NOW_UTC - timedelta(days=RETENTION_DAYS)


async def _owner(db: AsyncSession) -> int:
    db.add(AuthUser(username="cutoff_owner", password_hash="dummy_hash"))
    await db.flush()
    return int((await db.execute(select(AuthUser.id))).scalars().first() or 0)


@pytest.mark.wall_clock("its subject is the stamp SQLite's func.now() writes")
async def test_the_columns_are_stamped_in_utc(db_session: AsyncSession) -> None:
    """The instrument: a row the database stamps carries the UTC clock, not the local one."""
    owner = await _owner(db_session)
    db_session.add(
        ReportArchive(
            id="cut_stamp", user_id=owner, filename="stamp.pdf", storage_path="/nonexistent/stamp.pdf",
        )
    )
    await db_session.commit()

    stamped = (await db_session.execute(select(ReportArchive.created_at))).scalar_one()

    assert abs(stamped - now_utc()) < timedelta(minutes=5), (stamped, now_utc())


async def test_an_archive_goes_when_its_retention_runs_out_and_not_two_hours_before(
    db_session: AsyncSession,
) -> None:
    owner = await _owner(db_session)
    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)
    for name, created in (("older", BOUNDARY - timedelta(minutes=30)), ("younger", BOUNDARY + timedelta(minutes=30))):
        path = archive_dir / f"cut_{name}.pdf"
        path.write_bytes(b"%PDF")
        db_session.add(
            ReportArchive(
                id=f"cut_{name}", user_id=owner, filename=path.name, storage_path=str(path),
                created_at=created,
            )
        )
    await db_session.commit()

    with time_machine.travel(NOW_UTC.replace(tzinfo=UTC), tick=False):
        pruned = await retention.prune_report_archives(db_session, retention_days=RETENTION_DAYS)

    left = set((await db_session.execute(select(ReportArchive.id))).scalars().all())
    assert left == {"cut_younger"}
    assert pruned == 1


async def test_an_orphaned_attachment_goes_when_its_retention_runs_out_and_not_two_hours_before(
    db_session: AsyncSession, tmp_path
) -> None:
    owner = await _owner(db_session)
    for name, created in (("older", BOUNDARY - timedelta(minutes=30)), ("younger", BOUNDARY + timedelta(minutes=30))):
        path = tmp_path / f"{name}.jpg"
        path.write_bytes(b"jpg")
        db_session.add(
            TransactionAttachment(
                user_id=owner, transaction_id=None, filename=f"{name}.jpg", storage_path=str(path),
                content_type="image/jpeg", file_size=3, created_at=created,
            )
        )
    await db_session.commit()

    with time_machine.travel(NOW_UTC.replace(tzinfo=UTC), tick=False):
        pruned = await retention.prune_orphan_attachments(db_session, retention_days=RETENTION_DAYS)

    left = set((await db_session.execute(select(TransactionAttachment.filename))).scalars().all())
    assert left == {"younger.jpg"}
    assert pruned == 1
