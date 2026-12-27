"""Archived reports and orphaned attachments older than their retention leave the disk (#1110).

Three archives older than the retention and one younger: after the prune only the young one
exists, row and file. An attachment a transaction still holds is never pruned, however old; an
unlinked one older than the retention is, file included (the model's `after_delete` hook). Zero
means keep. The dates are set on the rows explicitly, because `created_at` defaults to now.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.account import Account
from app.models.auth import AuthUser
from app.models.report_template import ReportArchive
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import retention

pytestmark = pytest.mark.asyncio

NOW = datetime(2026, 9, 19, 12, 0, 0)


async def _owner(db: AsyncSession) -> int:
    db.add(AuthUser(username="retention_owner", password_hash="dummy_hash"))
    await db.flush()
    return int((await db.execute(select(AuthUser.id))).scalars().first() or 0)


async def test_three_old_archives_go_and_the_young_one_stays(db_session: AsyncSession) -> None:
    owner = await _owner(db_session)
    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)
    ages = {"a": 400, "b": 366, "c": 1000, "young": 30}
    for name, days in ages.items():
        path = archive_dir / f"ret_{name}.pdf"
        path.write_bytes(b"%PDF")
        db_session.add(
            ReportArchive(
                id=f"ret_{name}", user_id=owner, filename=path.name, storage_path=str(path),
                created_at=NOW - timedelta(days=days),
            )
        )
    await db_session.commit()

    pruned = await retention.prune_report_archives(db_session, retention_days=365, now=NOW)

    assert pruned == 3
    left = set((await db_session.execute(select(ReportArchive.id))).scalars().all())
    assert left == {"ret_young"}
    assert (archive_dir / "ret_young.pdf").exists()
    assert not any((archive_dir / f"ret_{n}.pdf").exists() for n in ("a", "b", "c"))


async def test_zero_keeps_everything(db_session: AsyncSession) -> None:
    owner = await _owner(db_session)
    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    archive_dir.mkdir(parents=True, exist_ok=True)
    path = archive_dir / "ret_keep.pdf"
    path.write_bytes(b"%PDF")
    db_session.add(
        ReportArchive(
            id="ret_keep", user_id=owner, filename=path.name, storage_path=str(path),
            created_at=NOW - timedelta(days=3000),
        )
    )
    await db_session.commit()
    assert await retention.prune_report_archives(db_session, retention_days=0, now=NOW) == 0
    assert path.exists()


async def test_an_orphaned_attachment_goes_and_a_held_one_stays(
    db_session: AsyncSession, tmp_path
) -> None:
    """The held receipt is older than the orphan and stays: the booking owns it, not the calendar."""
    owner = await _owner(db_session)
    db_session.add(
        Account(
            id="acc_ret", iban="NL91RETENTION001", name="Account", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    day = NOW.date()
    db_session.add(
        Transaction(
            id="txn_ret", account_id="acc_ret", booking_date=day, value_date=day, amount=-10.0,
            currency="EUR", counterparty_name="Shop", is_internal_transfer=False,
        )
    )
    await db_session.flush()
    files = {}
    for name in ("held", "orphan_old", "orphan_young"):
        path = tmp_path / f"{name}.jpg"
        path.write_bytes(b"jpg")
        files[name] = path
    db_session.add_all(
        [
            TransactionAttachment(
                user_id=owner, transaction_id="txn_ret", filename="held.jpg",
                storage_path=str(files["held"]), content_type="image/jpeg", file_size=3,
                created_at=NOW - timedelta(days=2000),
            ),
            TransactionAttachment(
                user_id=owner, transaction_id=None, filename="orphan_old.jpg",
                storage_path=str(files["orphan_old"]), content_type="image/jpeg", file_size=3,
                created_at=NOW - timedelta(days=400),
            ),
            TransactionAttachment(
                user_id=owner, transaction_id=None, filename="orphan_young.jpg",
                storage_path=str(files["orphan_young"]), content_type="image/jpeg", file_size=3,
                created_at=NOW - timedelta(days=10),
            ),
        ]
    )
    await db_session.commit()

    pruned = await retention.prune_orphan_attachments(db_session, retention_days=365, now=NOW)

    assert pruned == 1
    left = set((await db_session.execute(select(TransactionAttachment.filename))).scalars().all())
    assert left == {"held.jpg", "orphan_young.jpg"}
    assert files["held"].exists() and files["orphan_young"].exists()
    assert not files["orphan_old"].exists(), "the file follows the row"
