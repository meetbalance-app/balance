"""The preflight row carries `already_imported` (#1023).

The service set it per row as the FIRST signal and the commit read it, so nothing was inserted
twice — but the preflight route built `BankImportPreviewRow` without the kwarg, so the schema
default `False` went up the wire on every row. The dialog read exactly that field for its bar, the
disabled checkbox, the badge, the row hint and three default-selection filters, and none of them
ever fired: rows the account already carried stood ticked by default and were silently counted
after the commit. Schema, docs and UI promised the opposite.
"""

from __future__ import annotations

import json

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_transactions_import import _ABN_TEXT_SAMPLE, _seed_account_with_iban

pytestmark = pytest.mark.asyncio


async def _preflight(client: AsyncClient) -> list[dict]:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert response.status_code == 200, response.text
    return response.json()["rows"]


async def test_a_line_the_account_already_carries_arrives_as_already_imported(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_abn", iban="NL12ABNA0123456789", name="ABN Main")
    await db_session.commit()

    before = await _preflight(client)
    assert [row["already_imported"] for row in before] == [False, False], "a fresh statement: nothing carried yet"

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": "acc_abn", "selected_tokens_json": json.dumps([r["import_token"] for r in before])},
        files={"file": ("statement.txt", _ABN_TEXT_SAMPLE.encode("utf-8"), "text/plain")},
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == 2

    after = await _preflight(client)
    assert [row["already_imported"] for row in after] == [True, True], "the same statement again: both lines are carried"
