"""The transaction list's source filter narrows the list on the app's own database driver (#2075).

The help said that picking **Bank sync** in the source filter fails: the query matches an id
against a pattern, and the database was said to lack the function, so the card would show its
error bar. The filter (`_apply_filters` in `endpoints/transactions.py`) does use `regexp_match`,
and SQLAlchemy's SQLite dialect registers `regexp` on every connection it opens — the aiosqlite
dialect the app runs on inherits that. Nothing sent `import_source` before this file, so the claim
was never measured either way. Here it is, on the same dialect as the app's engine.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import engine as app_engine
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

# One row per shape the label test tells apart: two bank-sync rows (Enable Banking's
# `<account>:<id>` and SimpleFIN Bridge's `sfin_`), a statement import, a row typed by hand and a
# legacy sync, whose id starts with a digit.
ROWS = {
    "src_acc:eb-0001": "bank sync, Enable Banking",
    "sfin_TRN-0002": "bank sync, SimpleFIN Bridge",
    "imp_stmt_0003": "statement import",
    "manual_0004": "typed by hand",
    "20260101-0005": "legacy sync",
}


async def _ledger(db: AsyncSession) -> None:
    db.add(Account(
        id="src_acc", iban="NL00SRCF0000000001", name="Checking", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, balance_source="provider",
    ))
    day = today_local()
    for index, row_id in enumerate(ROWS, start=1):
        db.add(Transaction(
            id=row_id, account_id="src_acc", booking_date=day, value_date=day,
            amount=-float(index), currency="EUR", description=ROWS[row_id],
            counterparty_name="Party", is_manual_override=False, is_internal_transfer=False,
        ))
    await db.commit()


async def _ids(client: AsyncClient, **params: str) -> set[str]:
    response = await client.get("/api/v1/transactions", params=params)
    assert response.status_code == 200, response.text
    return {item["id"] for item in response.json()["items"]}


async def test_the_list_runs_on_the_dialect_of_the_apps_engine(db_session: AsyncSession) -> None:
    # The claim was about the driver: a sync sqlite3 engine proving it would prove nothing.
    bind = db_session.get_bind()
    assert bind.dialect.driver == "aiosqlite"
    assert type(bind.dialect) is type(app_engine.dialect)


async def test_bank_sync_answers_with_only_the_bank_rows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    # THE INSTRUMENT FIRST: with no filter every row is listed, so what the filter leaves out is
    # the filter's doing and not the date window's or the internal-transfer default's.
    assert await _ids(client) == set(ROWS)

    assert await _ids(client, import_source="psd2") == {"src_acc:eb-0001", "sfin_TRN-0002"}


async def test_legacy_sync_answers_with_only_the_row_whose_id_starts_with_a_digit(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)

    assert await _ids(client, import_source="legacy_sync") == {"20260101-0005"}
