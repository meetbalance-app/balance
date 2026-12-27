"""An unlinked receipt keeps its retention from the day it was unlinked, not from its upload (#1973).

`prune_orphan_attachments` counted the year from `created_at`: a receipt uploaded two years ago and
unlinked from its booking today went at the next weekly sweep, file and all. The unlink route now
stamps `unlinked_at`, the sweep counts from it, and a receipt that never had a booking still counts
from its upload. The route is driven for real; only the sweep's clock is set.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services import retention

pytestmark = pytest.mark.asyncio

YEAR = 365


async def _old_receipt_on_a_booking(db: AsyncSession, path) -> int:
    db.add(
        Account(
            id="acc_unlink", iban="NL91UNLINK000001", name="Account", balance=0.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    day = today_local()
    db.add(
        Transaction(
            id="txn_unlink", account_id="acc_unlink", booking_date=day, value_date=day,
            amount=-10.0, currency="EUR", counterparty_name="Shop", is_internal_transfer=False,
        )
    )
    await db.flush()
    path.write_bytes(b"jpg")
    receipt = TransactionAttachment(
        user_id=None, transaction_id="txn_unlink", filename="bon.jpg", storage_path=str(path),
        content_type="image/jpeg", file_size=3, ocr_status=AttachmentOcrStatus.matched,
        created_at=now_utc() - timedelta(days=2 * YEAR),
    )
    db.add(receipt)
    await db.commit()
    return receipt.id


async def _left(db: AsyncSession) -> list[str]:
    return list((await db.execute(select(TransactionAttachment.filename))).scalars())


async def test_an_old_receipt_unlinked_today_survives_the_next_sweep(
    client: AsyncClient, db_session: AsyncSession, tmp_path
) -> None:
    receipt_id = await _old_receipt_on_a_booking(db_session, tmp_path / "bon.jpg")

    response = await client.post(f"/api/v1/transactions/attachments/{receipt_id}/unlink")
    assert response.status_code == 200, response.text

    pruned = await retention.prune_orphan_attachments(db_session, retention_days=YEAR)
    assert pruned == 0
    assert await _left(db_session) == ["bon.jpg"]
    assert (tmp_path / "bon.jpg").exists()


async def test_the_year_runs_from_the_unlink(
    client: AsyncClient, db_session: AsyncSession, tmp_path
) -> None:
    receipt_id = await _old_receipt_on_a_booking(db_session, tmp_path / "bon.jpg")
    response = await client.post(f"/api/v1/transactions/attachments/{receipt_id}/unlink")
    assert response.status_code == 200, response.text

    almost = now_utc() + timedelta(days=YEAR - 1)
    assert await retention.prune_orphan_attachments(db_session, retention_days=YEAR, now=almost) == 0
    past = now_utc() + timedelta(days=YEAR + 1)
    assert await retention.prune_orphan_attachments(db_session, retention_days=YEAR, now=past) == 1
    assert await _left(db_session) == []
    assert not (tmp_path / "bon.jpg").exists(), "the file follows the row"


async def test_a_receipt_that_never_had_a_booking_counts_from_its_upload(
    db_session: AsyncSession, tmp_path
) -> None:
    path = tmp_path / "inbox.jpg"
    path.write_bytes(b"jpg")
    db_session.add(
        TransactionAttachment(
            user_id=None, transaction_id=None, filename="inbox.jpg", storage_path=str(path),
            content_type="image/jpeg", file_size=3, created_at=now_utc() - timedelta(days=YEAR + 1),
        )
    )
    await db_session.commit()

    assert await retention.prune_orphan_attachments(db_session, retention_days=YEAR) == 1
    assert not path.exists()
