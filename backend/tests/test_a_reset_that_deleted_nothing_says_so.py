"""A full reset that deleted nothing does not answer that it cleared (#2148, item 4).

When the bank lists a row without an id the reset deletes nothing (#2101), and the account's note
says so. The answer still said `cleared: true`, a field that promises existing transactions were
deleted, and the panel said "Reload complete" whatever came back. The note is cut at 500 characters
(`_kept`), and the reset's sentence came last: with two stored gaps ahead of it, it was the part
that was cut.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.app_setting import AppSetting
from app.services import sync_service
from tests.test_a_reset_deletes_only_what_the_bank_sends_again import (
    FROM,
    IN_1,
    IN_2,
    OLD,
    _copies,
    _eb,
    _ledger,
)


async def _force(db: AsyncSession, page: list[dict]) -> dict:
    client = AsyncMock()
    client.get_balances.return_value = []

    async def get_transactions(uid: str, date_from: date, date_to: date, on_truncation=None) -> list[dict]:
        return page

    client.get_transactions = get_transactions
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    sync_service._is_syncing = False
    with patch("app.services.sync_service.EnableBankingClient", return_value=client):
        return await sync_service.force_sync_account(
            db, session_id="s-1706", account_uid="uid-1706", from_date=FROM, clear=True
        )


def _without_an_id() -> dict:
    row = _eb("bank-in", IN_1, "20.00")
    del row["entry_reference"]
    return row


async def test_a_reset_that_deleted_nothing_answers_not_cleared(db_session: AsyncSession, tmp_path: Path) -> None:
    await _ledger(db_session, tmp_path)
    copies, copying = _copies(tmp_path)
    with copying:
        result = await _force(db_session, [_without_an_id(), _eb("bank-in-2", IN_2, "30.00")])

    assert copies == [], "nothing was deleted, so nothing was copied first"
    assert result["deleted"] == 0
    # Before: True, the request's own flag handed back.
    assert result["cleared"] is False


async def test_a_reset_that_deleted_answers_cleared(db_session: AsyncSession, tmp_path: Path) -> None:
    await _ledger(db_session, tmp_path)
    _copies_made, copying = _copies(tmp_path)
    with copying:
        result = await _force(db_session, [_eb("bank-in", IN_1, "20.00"), _eb("bank-in-2", IN_2, "30.00")])

    assert result["deleted"] > 0
    assert result["cleared"] is True


async def test_the_note_keeps_the_reset_sentence_beside_two_stored_gaps(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    await _ledger(db_session, tmp_path)
    gaps = [(OLD - timedelta(days=100), OLD - timedelta(days=90)), (OLD - timedelta(days=50), OLD - timedelta(days=40))]
    db_session.add(
        AppSetting(
            key=sync_service.LISTING_GAPS_KEY,
            value=json.dumps({"acc-1706": [[start.isoformat(), end.isoformat()] for start, end in gaps]}),
        )
    )
    await db_session.commit()
    _copies_made, copying = _copies(tmp_path)
    with copying:
        await _force(db_session, [_without_an_id(), _eb("bank-in-2", IN_2, "30.00")])

    note = sync_service.get_sync_status().account_errors.get("acc-1706", "")
    assert note.startswith("transactions_missing:"), note
    assert all(start.isoformat() in note for start, _end in gaps), "both stored gaps are in the note"
    # Before: the 500-character cap cut the reset's sentence, the last one in the note.
    assert "deleted nothing" in note, note
