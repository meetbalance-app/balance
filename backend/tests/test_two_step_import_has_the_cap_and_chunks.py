"""The two-step import routes carry the one-step route's row cap, and every `IN` is chunked (#1025).

`_IMPORT_MAX_ROWS` bound only `/import`; `/import/bank/preflight` and `/import/bank/commit` had no
row cap, the commit route looked existing ids up in ONE `IN` over every prepared id, and the
preflight's duplicate-candidate read did ONE `IN` over every distinct amount — with 5 MB of room a
statement could exceed SQLite's bound-variable limit exactly where the one-step route's chunker
prevents it.
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as tx_endpoints
from app.services import bank_statement_import
from app.services.bank_importers import BankImporterFactory
from tests.test_transactions_import import _seed_account_with_iban

pytestmark = pytest.mark.asyncio


def _abn_statement(rows: int) -> str:
    lines = ["ABN AMRO Rekeningoverzicht", "IBAN: NL12ABNA0123456789"]
    for i in range(rows):
        day = 1 + i % 28
        lines.append(f"{day:02d}-05-2026 BEA Shop {i} {1 + i % 997},{i % 100:02d} AF")
    return "\n".join(lines) + "\n"


async def test_the_preflight_and_the_commit_refuse_more_rows_than_the_cap(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_abn", iban="NL12ABNA0123456789", name="ABN Main")
    await db_session.commit()
    monkeypatch.setattr(tx_endpoints, "_IMPORT_MAX_ROWS", 5)
    files = {"file": ("statement.txt", _abn_statement(6).encode(), "text/plain")}

    preflight = await client.post("/api/v1/transactions/import/bank/preflight", files=files)
    assert preflight.status_code == 413, preflight.text
    assert "more than 5 rows" in preflight.json()["detail"]

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": "acc_abn", "selected_tokens_json": json.dumps([])},
        files=files,
    )
    assert commit.status_code == 413, commit.text

    within = {"file": ("statement.txt", _abn_statement(5).encode(), "text/plain")}
    assert (await client.post("/api/v1/transactions/import/bank/preflight", files=within)).status_code == 200


async def test_the_commit_looks_existing_ids_up_in_chunks(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_abn", iban="NL12ABNA0123456789", name="ABN Main")
    await db_session.commit()
    monkeypatch.setattr(tx_endpoints, "_IMPORT_ID_LOOKUP_CHUNK", 4)
    calls: list[int] = []
    real = tx_endpoints._existing_transaction_ids

    async def counting(db, ids):
        calls.append(len(ids))
        return await real(db, ids)

    monkeypatch.setattr(tx_endpoints, "_existing_transaction_ids", counting)
    files = {"file": ("statement.txt", _abn_statement(10).encode(), "text/plain")}
    tokens = [r["import_token"] for r in (await client.post("/api/v1/transactions/import/bank/preflight", files=files)).json()["rows"]]

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": "acc_abn", "selected_tokens_json": json.dumps(tokens)},
        files=files,
    )

    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == 10
    assert calls == [10], "the chunker is the one lookup the commit makes"


async def test_the_duplicate_candidates_are_read_in_chunks_of_amounts(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_abn", iban="NL12ABNA0123456789", name="ABN Main")
    await db_session.commit()
    monkeypatch.setattr(bank_statement_import, "_AMOUNT_LOOKUP_CHUNK", 3)
    parsed = BankImporterFactory().parse_text(_abn_statement(10))
    executed: list[str] = []
    real_execute = db_session.execute

    async def spying(statement, *args, **kwargs):
        executed.append(str(statement))
        return await real_execute(statement, *args, **kwargs)

    monkeypatch.setattr(db_session, "execute", spying)

    candidates = await bank_statement_import.load_duplicate_candidates(db_session, "acc_abn", parsed.transactions)

    assert candidates == []
    assert sum(1 for s in executed if "amount_minor IN" in s) == 4, "ten distinct amounts, chunks of three"
