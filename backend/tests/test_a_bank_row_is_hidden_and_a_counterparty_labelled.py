"""A bank row is hidden, reversibly, and a counterparty gets the reader's own name (#1234).

WHAT THIS PINS. Owner's decision of 20 September 2026 (inventory, point 10, form B): hiding a row
is the shape ADR-0013 already gave a merged duplicate — `duplicate_of_id` set, so every listing,
figure, detection and sync skips it — with the row pointing at ITSELF, because there is no
survivor; every one of the 85 exclusions holds without a new column, and the unmerge route brings
it back unchanged. A manual row's balance moves the way a merge moves it. The label is a column
of its own, display only: rules, the memory and the model keep matching on `counterparty_name`.

THE CONTRACT IS STRICT. The hide route, the label's PATCH and the migration live behind the guard
(`endpoints/transactions.py`, `alembic/versions/`) and land by applyscript; until then those tests
carry `xfail(strict=True)` under one name. The read model and the overview are free and run.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from tests.alembic_template import database_at

pytestmark = pytest.mark.asyncio

# APPLY-1234 LANDED THE HIDE ROUTE, THE PATCH HUNK AND THE MIGRATION on this commit. Until then this
# name was a strict xfail and the tests below were the contract; now it passes them through.
until_applyscript_1234 = pytest.mark.asyncio

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
MIGRATION_BEFORE = "c847a1b2d3e4"
MIGRATION_THIS = "311df03c8ac3"

_LIST = {"from_date": "2026-07-01", "to_date": "2026-07-31", "exclude_internal": "false", "page_size": 100}


async def _ledger(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="acc_1234_bank", iban="NL91BANK0000001234", name="Betaal", balance=500.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id="acc_1234_cash", iban="MANUAL-CASH-1234", name="Contant", balance=100.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        [
            Transaction(
                id="eb_1234_a", account_id="acc_1234_bank", booking_date=date(2026, 7, 3),
                value_date=date(2026, 7, 3), amount=-12.5, currency="EUR",
                counterparty_name="ALBERT HEIJN 1234 AMSTERDAM", description="Groceries",
                is_internal_transfer=False, is_manual_override=False,
            ),
            Transaction(
                id="eb_1234_b", account_id="acc_1234_bank", booking_date=date(2026, 7, 4),
                value_date=date(2026, 7, 4), amount=-8.0, currency="EUR",
                counterparty_name="ALBERT HEIJN 1234 AMSTERDAM", description="Groceries again",
                is_internal_transfer=False, is_manual_override=False,
            ),
            Transaction(
                id="manual_1234_c", account_id="acc_1234_cash", booking_date=date(2026, 7, 5),
                value_date=date(2026, 7, 5), amount=-30.0, currency="EUR",
                counterparty_name="Market", description="Cash",
                is_internal_transfer=False, is_manual_override=False,
            ),
        ]
    )
    await db.commit()


async def _ids_listed(client: AsyncClient) -> set[str]:
    response = await client.get("/api/v1/transactions", params=_LIST)
    assert response.status_code == 200, response.text
    return {row["id"] for row in response.json()["items"]}


async def _balance(db: AsyncSession, account_id: str) -> float:
    db.expire_all()
    account = await db.get(Account, account_id)
    assert account is not None
    return account.balance


async def test_the_read_model_carries_the_label_and_a_fresh_row_has_none(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    response = await client.get("/api/v1/transactions", params=_LIST)
    rows = {row["id"]: row for row in response.json()["items"]}
    assert rows["eb_1234_a"]["counterparty_label"] is None


async def test_the_overview_heads_with_the_readers_name_when_the_rows_carry_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    row = await db_session.get(Transaction, "eb_1234_a")
    assert row is not None
    row.counterparty_label = "Albert Heijn"
    await db_session.commit()
    response = await client.get("/api/v1/counterparties/ALBERT HEIJN 1234 AMSTERDAM")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["name"] == "ALBERT HEIJN 1234 AMSTERDAM", "the bank's text stays what the rows match on"
    assert body["label"] == "Albert Heijn"


@until_applyscript_1234
async def test_a_hidden_bank_row_leaves_every_list_and_comes_back_by_the_restore_route(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    response = await client.post("/api/v1/transactions/eb_1234_a/hide")
    assert response.status_code == 200, response.text
    assert response.json() == {"hidden": 1}
    assert "eb_1234_a" not in await _ids_listed(client)

    db_session.expire_all()
    row = await db_session.get(Transaction, "eb_1234_a")
    assert row is not None
    assert row.duplicate_of_id == "eb_1234_a", "hidden by the reader = pointing at itself (ADR-0013)"

    # Idempotent; and a row already merged into another is left as it is.
    response = await client.post("/api/v1/transactions/eb_1234_a/hide")
    assert response.status_code == 200 and response.json() == {"hidden": 0}

    # The restore list shows it, the restore route brings it back unchanged.
    listed = await client.get("/api/v1/transactions", params={"merged_only": "true", "page_size": 50})
    assert "eb_1234_a" in {r["id"] for r in listed.json()["items"]}
    response = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["eb_1234_a"]})
    assert response.status_code == 200, response.text
    assert "eb_1234_a" in await _ids_listed(client)

    response = await client.post("/api/v1/transactions/eb_nobody/hide")
    assert response.status_code == 404


@until_applyscript_1234
async def test_hiding_a_cash_row_gives_the_jar_its_money_back_and_restoring_takes_it_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    assert await _balance(db_session, "acc_1234_cash") == 100.0
    response = await client.post("/api/v1/transactions/manual_1234_c/hide")
    assert response.status_code == 200, response.text
    assert abs(await _balance(db_session, "acc_1234_cash") - 130.0) < 0.005
    response = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["manual_1234_c"]}
    )
    assert response.status_code == 200, response.text
    assert abs(await _balance(db_session, "acc_1234_cash") - 100.0) < 0.005


@until_applyscript_1234
async def test_the_label_is_saved_by_patch_without_touching_the_banks_text_or_the_engine(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session)
    response = await client.patch(
        "/api/v1/transactions/eb_1234_a", json={"counterparty_label": "  Albert Heijn  "}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["counterparty_label"] == "Albert Heijn"
    assert body["counterparty_name"] == "ALBERT HEIJN 1234 AMSTERDAM"
    assert body["is_manual_override"] is False, "a name is an annotation, not an override"

    response = await client.patch("/api/v1/transactions/eb_1234_a", json={"counterparty_label": ""})
    assert response.status_code == 200
    assert response.json()["counterparty_label"] is None


def _alembic(db: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )


@until_applyscript_1234
async def test_the_migration_adds_the_label_column_and_leaves_every_row_as_it_was(tmp_path: pathlib.Path) -> None:
    db = tmp_path / "counterparty_label.db"
    database_at(db, MIGRATION_BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, is_manual, is_own_account)"
            " VALUES ('acc_m', 'NL91MIG0000001234', 'Betaal', 12.5, 'EUR', 1, 0, 1)"
        )
        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency, counterparty_name,"
            " description, is_internal_transfer, is_manual_override, created_at, updated_at)"
            " VALUES ('txn_m', 'acc_m', '2026-07-03', -12.5, 'EUR', 'ALBERT HEIJN 1234', 'Groceries',"
            " 0, 0, '2026-07-03 11:00:00', '2026-07-03 11:00:00')"
        )
    this = _alembic(db, "upgrade", MIGRATION_THIS)
    assert this.returncode == 0, this.stderr or this.stdout
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info('transactions')")}
        row = conn.execute("SELECT id, counterparty_name, counterparty_label FROM transactions").fetchone()
    assert "counterparty_label" in columns
    assert row == ("txn_m", "ALBERT HEIJN 1234", None)
