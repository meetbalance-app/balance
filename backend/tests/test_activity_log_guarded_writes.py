"""The two rows the guarded third of the activity log writes: the sync behind the button, and a
committed statement import. Written by the apply script beside the hunks it proves."""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity_event import ActivityEvent
from tests.test_transactions_import import _ABN_TEXT_SAMPLE, _seed_account_with_iban

pytestmark = pytest.mark.asyncio


async def _rows(db: AsyncSession) -> list[ActivityEvent]:
    return list((await db.execute(select(ActivityEvent).order_by(ActivityEvent.id))).scalars().all())


async def test_the_sync_behind_the_button_leaves_its_row(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1.endpoints import sync as sync_endpoint
    from app.schemas.dashboard import SyncStatus
    from app.services import sync_service

    async def ran(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=1, transactions_synced=4)

    monkeypatch.setattr(sync_service, "sync_all_accounts", ran)
    await sync_endpoint._run_sync()

    async def half(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=1, last_error="one account refused")

    monkeypatch.setattr(sync_service, "sync_all_accounts", half)
    await sync_endpoint._run_sync()

    async def down(session: AsyncSession, **_: object) -> SyncStatus:
        raise RuntimeError("bank did not answer")

    monkeypatch.setattr(sync_service, "sync_all_accounts", down)
    await sync_endpoint._run_sync()

    rows = await _rows(db_session)
    assert [(r.event, r.failed) for r in rows] == [
        ("sync.ran", False),
        ("sync.failed", True),
        ("sync.failed", True),
    ]
    assert rows[0].detail_json == {"scheduled": False, "accounts": 1, "transactions": 4, "error": None}
    assert rows[1].detail_json["error"] == "one account refused"
    assert rows[2].detail_json["error"] == "bank did not answer"


async def test_the_button_round_that_synced_no_account_is_a_failure(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1296, the owner's rule: no account synced while a bank is linked is a failed round.
    `sync_all_accounts` returns rather than raises when every account fails, and a session whose
    accounts are all skipped leaves no account error at all — so the rule reads the session table,
    and both shapes are written as `sync.failed`."""
    from app.api.v1.endpoints import sync as sync_endpoint
    from app.models.enable_banking_session import EnableBankingSession
    from app.schemas.dashboard import SyncStatus
    from app.services import sync_service

    db_session.add(EnableBankingSession(session_id="sess-button", aspsp_name="Test Bank", authorized=True))
    await db_session.commit()

    async def every_account_failed(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=0, accounts_total=2,
                          account_errors={"acc-a": "502 from the bank", "acc-b": "502 from the bank"})

    monkeypatch.setattr(sync_service, "sync_all_accounts", every_account_failed)
    await sync_endpoint._run_sync()

    async def no_account_to_sync(session: AsyncSession, **_: object) -> SyncStatus:
        return SyncStatus(status="ok", accounts_synced=0)

    monkeypatch.setattr(sync_service, "sync_all_accounts", no_account_to_sync)
    await sync_endpoint._run_sync()

    rows = await _rows(db_session)
    assert [(r.event, r.failed) for r in rows] == [("sync.failed", True), ("sync.failed", True)]
    assert rows[0].detail_json == {
        "scheduled": False, "accounts": 0, "transactions": 0,
        "error": "2 account(s) could not be synchronized",
    }
    assert rows[1].detail_json["error"] == "No account could be synchronized"


async def test_a_committed_statement_says_what_it_brought_in(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_abn", iban="NL12ABNA0123456789", name="ABN Main")
    await db_session.commit()

    preflight = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert preflight.status_code == 200, preflight.text
    tokens = [row["import_token"] for row in preflight.json()["rows"]]
    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": "acc_abn", "selected_tokens_json": json.dumps(tokens)},
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert commit.status_code == 200, commit.text

    rows = [r for r in await _rows(db_session) if r.kind == "import"]
    assert [r.event for r in rows] == ["import.committed"]
    assert rows[0].detail_json == {
        "filename": "statement.txt",
        "imported": 2,
        "duplicates": 0,
        "skipped": 0,
        "already": 0,
    }
    # Never a row's contents: the file's name and four counts are the whole of it.
    assert set(rows[0].detail_json) == {"filename", "imported", "duplicates", "skipped", "already"}
