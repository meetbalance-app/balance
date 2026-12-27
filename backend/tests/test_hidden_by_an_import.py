"""What an import hid, found by that import (#1546): the list filter, the count on the run, and
"put back all" as the Hidden tab does it.

WHAT THIS PINS. Rows an import marked as a duplicate of a row from another source (#1455) stood
under Hidden as "merged on {date}", with nothing saying an import did it or which file, and the
done panel had no way to them. The Hidden tab now asks for them by import
(`GET /transactions?merged_only=true&import_run_ids=…`), draws one head per import with the number
the runs list gives (`marked_duplicate`), and "put back all" gathers the ids by the same filter and
restores them through `unmerge` in one call (#1597).

HOW EACH FAILS WITHOUT THE CHANGE. The filter test fails because the list ignored an unknown
parameter and answered every hidden row of the ledger; the count test fails on a missing
`marked_duplicate` key; the put-back test fails on the filter, as the first does.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_hidden_by_import"


def _row(tid: str, **kw: object) -> Transaction:
    day = date(2026, 8, 3)
    fields: dict = {
        "account_id": ACCOUNT,
        "booking_date": day,
        "value_date": day,
        "amount": -10.0,
        "currency": "EUR",
        "counterparty_name": "Shop",
        "description": "Pin",
        "is_internal_transfer": False,
        "is_manual_override": False,
    }
    fields.update(kw)
    return Transaction(id=tid, **fields)


async def _ledger(db: AsyncSession) -> None:
    """Two imports. The first marked two of its rows as already there from the sync and wrote one
    visible row; the second was undone, and its row is hidden as its own survivor."""
    db.add(Account(id=ACCOUNT, iban="NL05INGB9000000795", name="Betaal", balance=0.0, currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all(
        [
            ImportRun(id="run_marked", created_at=datetime(2026, 9, 1, 9, 0), filename="ABN-augustus.pdf", account_id=ACCOUNT, source_format="bank-statement", imported=3),
            ImportRun(id="run_undone", created_at=datetime(2026, 9, 2, 9, 0), filename="ING.csv", account_id=ACCOUNT, source_format="csv", imported=1, undone_at=datetime(2026, 9, 2, 9, 5)),
        ]
    )
    await db.flush()
    db.add_all(
        [
            _row("eb_shop_1"),
            _row("eb_shop_2", amount=-20.0),
            _row("imp_stmt_marked_1", import_run_id="run_marked", duplicate_of_id="eb_shop_1"),
            _row("imp_stmt_marked_2", amount=-20.0, import_run_id="run_marked", duplicate_of_id="eb_shop_2"),
            _row("imp_stmt_new", amount=-30.0, import_run_id="run_marked"),
            _row("imp_csv_undone", amount=-40.0, import_run_id="run_undone", duplicate_of_id="imp_csv_undone"),
            # Hidden by hand, from no import: never under an import's head.
            _row("eb_by_hand", amount=-50.0, duplicate_of_id="eb_by_hand"),
        ]
    )
    await db.commit()


async def _hidden_ids(client: AsyncClient, **params: str) -> list[str]:
    response = await client.get(
        "/api/v1/transactions", params={"merged_only": "true", "page_size": "1000", **params}
    )
    assert response.status_code == 200, response.text
    return sorted(t["id"] for t in response.json()["items"])


async def test_the_list_answers_what_one_import_left_hidden(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)

    assert await _hidden_ids(client, import_run_ids="run_marked") == [
        "imp_stmt_marked_1",
        "imp_stmt_marked_2",
    ]
    # One import panel can stand for several files: the ids are a list.
    assert await _hidden_ids(client, import_run_ids="run_marked,run_undone") == [
        "imp_csv_undone",
        "imp_stmt_marked_1",
        "imp_stmt_marked_2",
    ]
    assert "eb_by_hand" in await _hidden_ids(client)


async def test_a_run_says_how_many_rows_it_left_behind_another_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The number on the import's head: the rows hidden behind ANOTHER row. An undo's rows are
    their own survivors, counted as hidden and not as marked."""
    await _ledger(db_session)

    response = await client.get("/api/v1/transactions/import/runs")
    assert response.status_code == 200, response.text
    runs = {run["id"]: run for run in response.json()}

    assert (runs["run_marked"]["hidden"], runs["run_marked"]["marked_duplicate"]) == (2, 2)
    assert (runs["run_undone"]["hidden"], runs["run_undone"]["marked_duplicate"]) == (1, 0)


async def test_put_back_all_of_an_import_restores_every_row_it_marked(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The tab's "put back all": gather by the import, restore through `unmerge`. Every marked row
    is visible again, and nothing of another import or hidden by hand moved."""
    await _ledger(db_session)

    ids = await _hidden_ids(client, import_run_ids="run_marked")
    restored = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ids})
    assert restored.status_code == 200, restored.text
    assert restored.json() == {"restored": 2}

    hidden = {
        str(txn_id)
        for txn_id in (
            await db_session.execute(
                select(Transaction.id)
                .where(Transaction.duplicate_of_id.is_not(None))
                .execution_options(populate_existing=True)
            )
        ).scalars()
    }
    assert {"imp_stmt_marked_1", "imp_stmt_marked_2"}.isdisjoint(hidden)
    assert {"imp_csv_undone", "eb_by_hand"} <= hidden
    runs = {run["id"]: run for run in (await client.get("/api/v1/transactions/import/runs")).json()}
    assert runs["run_marked"]["marked_duplicate"] == 0
