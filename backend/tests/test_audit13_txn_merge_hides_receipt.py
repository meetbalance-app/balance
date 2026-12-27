"""Audit 13 (functional, TXN-5): merging duplicates by hand hides the copy's receipt with the copy.

`POST /transactions/duplicate-suspects/merge` (the duplicates dialog's Merge button) sets
`duplicate_of_id` on the copy and leaves the survivor untouched. A receipt linked to the copy stays
linked to a row no listing shows: it is not on the survivor, and it is not in the receipt inbox
(which lists only `transaction_id IS NULL`). The automatic repair that "uses the screen's own
soft-merge" moves a hidden copy's receipts to the row that stays (`duplicate_import.apply`, #1964);
the button itself does not.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.auth import AuthUser
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment

pytestmark = pytest.mark.asyncio


async def test_a_receipt_on_a_merged_copy_stays_where_the_reader_can_see_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(id="acc_a13m", iban="NL22ABNA0555000777", name="Betaal", balance=0.0,
                currency="EUR", is_active=True, is_manual=False)
    )
    for tid in ("t_a13m_bank", "imp_stmt_a13m_copy"):
        db_session.add(
            Transaction(id=tid, account_id="acc_a13m", booking_date=date(2026, 10, 2),
                        amount=-84.30, currency="EUR", counterparty_name="Gamma Bouwmarkt",
                        is_manual_override=False, is_internal_transfer=False)
        )
    await db_session.flush()
    user_id = await db_session.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    receipt = TransactionAttachment(
        user_id=user_id,
        transaction_id="imp_stmt_a13m_copy",
        filename="bon-gamma.pdf",
        storage_path="data/attachments/audit13/bon-gamma.pdf",
        content_type="application/pdf",
        file_size=1234,
        ocr_status=AttachmentOcrStatus.matched,
    )
    db_session.add(receipt)
    await db_session.commit()

    merged = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge",
        json={"keep_id": "t_a13m_bank", "hide_ids": ["imp_stmt_a13m_copy"]},
    )
    assert merged.status_code == 200, merged.text
    assert merged.json()["merged"] == 1

    on_survivor = (await client.get("/api/v1/transactions/t_a13m_bank/attachments")).json()
    inbox = (await client.get("/api/v1/transactions/attachments/inbox")).json()
    listed = (
        await client.get("/api/v1/transactions", params={"account_id": "acc_a13m", "exclude_internal": "false"})
    ).json()["items"]
    shown = {item["id"]: item["attachment_count"] for item in listed}
    visible = [a["filename"] for a in on_survivor] + [a["filename"] for a in inbox]
    assert "bon-gamma.pdf" in visible, (
        f"after Merge on the duplicates screen the list shows {shown} (the survivor with "
        f"{shown.get('t_a13m_bank')} receipts), the survivor's receipts are {on_survivor} and the inbox "
        f"is {inbox}: the receipt attached to the copy is reachable from nowhere the reader can see; "
        "the automatic repair moves it to the row that stays, the button should too"
    )


async def test_the_copys_label_goes_to_a_survivor_without_one_and_a_put_back_keeps_the_receipt_in_sight(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(id="acc_a13n", iban="NL22ABNA0555000778", name="Betaal", balance=0.0,
                currency="EUR", is_active=True, is_manual=False)
    )
    rows = {"t_a13n_bank": None, "imp_stmt_a13n_copy": "Gamma", "t_a13n_named": "My shop",
            "imp_stmt_a13n_other": "Other name"}
    for tid, label in rows.items():
        db_session.add(
            Transaction(id=tid, account_id="acc_a13n", booking_date=date(2026, 10, 3),
                        amount=-12.00, currency="EUR", counterparty_name="GAMMA 0042",
                        counterparty_label=label, is_manual_override=False, is_internal_transfer=False)
        )
    await db_session.flush()
    user_id = await db_session.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    db_session.add(TransactionAttachment(
        user_id=user_id, transaction_id="imp_stmt_a13n_copy", filename="bon.pdf",
        storage_path="data/attachments/audit13/bon.pdf", content_type="application/pdf",
        file_size=10, ocr_status=AttachmentOcrStatus.matched,
    ))
    await db_session.commit()

    for keep, hide in (("t_a13n_bank", "imp_stmt_a13n_copy"), ("t_a13n_named", "imp_stmt_a13n_other")):
        merged = await client.post("/api/v1/transactions/duplicate-suspects/merge",
                                   json={"keep_id": keep, "hide_ids": [hide]})
        assert merged.status_code == 200, merged.text

    db_session.expire_all()
    labels = dict((await db_session.execute(
        select(Transaction.id, Transaction.counterparty_label).where(Transaction.id.in_(list(rows)))
    )).tuples().all())
    assert labels["t_a13n_bank"] == "Gamma", "a survivor without a name takes the copy's"
    assert labels["t_a13n_named"] == "My shop", "a survivor's own name stands"

    restored = await client.post("/api/v1/transactions/duplicate-suspects/unmerge",
                                 json={"ids": ["imp_stmt_a13n_copy"]})
    assert restored.status_code == 200, restored.text
    on_bank = [a["filename"] for a in (await client.get("/api/v1/transactions/t_a13n_bank/attachments")).json()]
    assert on_bank == ["bon.pdf"], "put back, the copy leaves its receipt on the row that stayed, still in sight"


async def test_deleting_the_row_that_stayed_gives_the_receipt_to_the_copy_that_comes_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # Two hand-typed rows, merged; the receipt goes to the survivor; the survivor is deleted.
    db_session.add(Account(id="acc_a13d", iban="NL00TEST0000013013", name="Cash", balance=-24.0,
                           currency="EUR", is_active=True, is_manual=True))
    for tid in ("manual_a13d_1", "manual_a13d_2"):
        db_session.add(Transaction(id=tid, account_id="acc_a13d", booking_date=date(2026, 10, 3),
                                   amount=-12.0, currency="EUR", counterparty_name="GAMMA",
                                   is_manual_override=False, is_internal_transfer=False))
    await db_session.flush()
    user_id = await db_session.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    db_session.add(TransactionAttachment(
        user_id=user_id, transaction_id="manual_a13d_2", filename="bon.pdf",
        storage_path="data/attachments/audit13/fixture-canary.pdf", content_type="application/pdf",
        file_size=10, ocr_status=AttachmentOcrStatus.matched,
    ))
    await db_session.commit()

    merged = await client.post("/api/v1/transactions/duplicate-suspects/merge",
                               json={"keep_id": "manual_a13d_1", "hide_ids": ["manual_a13d_2"]})
    assert merged.status_code == 200, merged.text
    deleted = await client.delete("/api/v1/transactions/manual_a13d_1")
    assert deleted.status_code == 204, deleted.text

    db_session.expire_all()
    back = await db_session.get(Transaction, "manual_a13d_2")
    assert back is not None and back.duplicate_of_id is None, "the copy came back"
    held = (await db_session.execute(select(TransactionAttachment.transaction_id))).scalars().all()
    assert held == ["manual_a13d_2"], f"the receipt is the booking's that is left, not gone: {held}"
