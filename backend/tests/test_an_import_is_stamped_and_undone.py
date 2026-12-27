"""Every import carries its run, and a run is undone from the app — reversibly, saying what it kept (#1041).

WHAT THIS PINS. Owner's decision of 20 September 2026 (inventory, point 6, form A). A row knew it
came from a statement only by its id prefix, and a wrong file on the wrong account had no way back
short of a database copy — the only undo worked on duplicate PAIRS, and a wrong file makes none.
Now every import writes an `import_runs` row and stamps its new rows with it; `POST
/transactions/import/runs/{id}/undo` hides the run's rows the way a merged duplicate is hidden
(ADR-0013, each row its own survivor — #1234's shape), leaves every row the reader has worked on
since in place and SAYS SO ("312 of 318; 6 edited since" — her F64), never deletes, and the
duplicates dialog's Put back reverses it. `GET /transactions/import/runs` lists the runs.

THE CONTRACT IS STRICT. The stamp calls and the undo route live in `endpoints/transactions.py`
and the migration in `alembic/versions/` — both guarded — and land by applyscript; until then
those tests carry `xfail(strict=True)` under one name. The list route and the service are free.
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
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services.import_runs import plan_undo, stamp_import_run
from tests.alembic_template import database_at

pytestmark = pytest.mark.asyncio

# APPLY-1041 LANDED THE STAMP, THE UNDO ROUTE AND THE MIGRATION on this commit. Until then this
# name was a strict xfail and the tests below were the contract; now it passes them through.
until_applyscript_1041 = pytest.mark.asyncio

# HER RULE OF 21 SEPTEMBER 2026 for the Hidden tab: what an import undo hid stands under one head
# per import — the file's name and the date of the undo. The date is `import_runs.undone_at`, set
# by the undo route; the route is on the money-path guard and the migration is a migration, so both
# land by applyscript. Until then the two tests under this name are the contract (strict: a pass
# before the script would mean the rule landed by another road), and the free ones hold today.
until_applyscript_1041b = pytest.mark.asyncio

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
MIGRATION_BEFORE = "311df03c8ac3"
MIGRATION_THIS = "6b1e9d0c4f27"
MIGRATION_UNDONE_AT = "d4e7f1a2b3c9"

CSV = (
    "booking_date,amount,counterparty_name,counterparty_iban,description\n"
    "2026-05-10,-12.34,Coffee Shop,NL22RABO0111111111,Coffee beans\n"
    "2026-05-11,1000.00,Employer,NL33INGB0222222222,Salary\n"
    "2026-05-12,-40.00,Bakery,NL44ABNA0333333333,Bread\n"
)


async def _account(db: AsyncSession, account_id: str = "acc_1041") -> None:
    db.add(
        Account(
            id=account_id, iban="NL01BANK0000001041", name="Import Target", balance=0.0,
            currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking",
        )
    )
    await db.commit()


def _post_csv(client: AsyncClient, account_id: str, csv_text: str):
    return client.post(
        "/api/v1/transactions/import",
        data={"account_id": account_id},
        files={"file": ("statement.csv", csv_text.encode("utf-8"), "text/csv")},
    )


async def _rows(db: AsyncSession, account_id: str = "acc_1041") -> list[Transaction]:
    db.expire_all()
    return list(
        (await db.execute(select(Transaction).where(Transaction.account_id == account_id))).scalars().all()
    )


async def _seed_rows(db: AsyncSession) -> list[Transaction]:
    """Three rows as an import would have written them, without going through the route — the
    free tests drive the service directly, so they hold before AND after the route stamps."""
    rows = [
        Transaction(
            id=f"imp_1041_{i}", account_id="acc_1041", booking_date=date(2026, 5, 10 + i),
            value_date=date(2026, 5, 10 + i), amount=amount, currency="EUR",
            counterparty_name=name, description=name, is_internal_transfer=False, is_manual_override=False,
        )
        for i, (amount, name) in enumerate([(-12.34, "Coffee Shop"), (1000.0, "Employer"), (-40.0, "Bakery")])
    ]
    db.add_all(rows)
    await db.commit()
    return rows


async def test_the_service_stamps_the_rows_and_plans_an_undo_that_keeps_the_readers_work(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The free half, driven directly: the stamp, and the plan that sorts hide / keep / already hidden."""
    await _account(db_session)
    rows = await _seed_rows(db_session)
    assert len(rows) == 3
    run_id = await stamp_import_run(
        db_session, {r.id for r in rows}, filename="statement.csv", account_id="acc_1041", source_format="csv"
    )
    assert run_id and run_id.startswith("run_")
    await db_session.commit()
    rows = await _rows(db_session)
    assert {r.import_run_id for r in rows} == {run_id}

    # The reader's hand on one row, a duplicate merge on another.
    rows[0].notes = "paid back"
    rows[1].duplicate_of_id = rows[1].id
    await db_session.commit()
    plan = await plan_undo(db_session, run_id)
    assert (plan.total, len(plan.hide), plan.kept_edited, plan.already_hidden) == (3, 1, 1, 1)
    assert plan.hide[0].id == rows[2].id

    assert await stamp_import_run(db_session, set(), filename="x", account_id="acc_1041", source_format="csv") is None


async def test_the_runs_are_listed_newest_first_with_what_is_hidden_today(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    rows = await _seed_rows(db_session)
    run_id = await stamp_import_run(
        db_session, {r.id for r in rows}, filename="statement.csv", account_id="acc_1041", source_format="csv"
    )
    older = ImportRun(
        id="run_older", created_at=now_utc().replace(year=2020), filename="old.csv",
        account_id="acc_1041", source_format="csv", imported=5,
    )
    db_session.add(older)
    rows[0].duplicate_of_id = rows[0].id
    await db_session.commit()

    listed = await client.get("/api/v1/transactions/import/runs")
    assert listed.status_code == 200, listed.text
    body = listed.json()
    assert [run["id"] for run in body] == [run_id, "run_older"]
    assert body[0] == {
        **body[0],
        "filename": "statement.csv",
        "account_id": "acc_1041",
        "source_format": "csv",
        "imported": 3,
        "hidden": 1,
    }
    assert body[1]["hidden"] == 0

    empty = await client.get("/api/v1/transactions/import/runs", params={"limit": 1})
    assert [run["id"] for run in empty.json()] == [run_id]


@until_applyscript_1041
async def test_an_import_answers_with_its_run_and_every_row_carries_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    resp = await _post_csv(client, "acc_1041", CSV)
    assert resp.status_code == 200, resp.text
    run_id = resp.json()["import_run_id"]
    assert run_id and run_id.startswith("run_")
    rows = await _rows(db_session)
    assert {r.import_run_id for r in rows} == {run_id}
    run = await db_session.get(ImportRun, run_id)
    assert run is not None
    assert (run.filename, run.account_id, run.source_format, run.imported) == ("statement.csv", "acc_1041", "csv", 3)

    # The same file again writes nothing new and stamps nothing: no run.
    again = await _post_csv(client, "acc_1041", CSV)
    assert again.json()["imported"] == 0
    assert again.json()["import_run_id"] is None


@until_applyscript_1041
async def test_undoing_a_run_hides_the_untouched_rows_and_says_what_it_kept(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    resp = await _post_csv(client, "acc_1041", CSV)
    run_id = resp.json()["import_run_id"]
    rows = await _rows(db_session)
    edited = next(r for r in rows if r.description == "Bread")
    resp = await client.patch(f"/api/v1/transactions/{edited.id}", json={"notes": "kept: I worked on this"})
    assert resp.status_code == 200, resp.text

    resp = await client.post(f"/api/v1/transactions/import/runs/{run_id}/undo")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["row_count"], body["hidden"], body["kept_edited"], body["already_hidden"]) == (3, 2, 1, 0)
    assert edited.id not in body["hidden_ids"] and len(body["hidden_ids"]) == 2

    rows = {r.id: r for r in await _rows(db_session)}
    for hid in body["hidden_ids"]:
        assert rows[hid].duplicate_of_id == hid, "hidden by the undo = its own survivor (#1234's shape)"
    assert rows[edited.id].duplicate_of_id is None

    listed = await client.get("/api/v1/transactions", params={"from_date": "2026-05-01", "to_date": "2026-05-31", "page_size": 50})
    assert {r["id"] for r in listed.json()["items"]} == {edited.id}

    # Idempotent: a second undo has nothing left to hide, and says the two were already hidden.
    resp = await client.post(f"/api/v1/transactions/import/runs/{run_id}/undo")
    assert resp.status_code == 200
    assert (resp.json()["hidden"], resp.json()["already_hidden"], resp.json()["kept_edited"]) == (0, 2, 1)

    # The runs list counts what is hidden; Put back reverses it.
    runs = await client.get("/api/v1/transactions/import/runs")
    assert runs.json()[0]["hidden"] == 2
    resp = await client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": body["hidden_ids"]})
    assert resp.status_code == 200, resp.text
    listed = await client.get("/api/v1/transactions", params={"from_date": "2026-05-01", "to_date": "2026-05-31", "page_size": 50})
    assert len(listed.json()["items"]) == 3

    resp = await client.post("/api/v1/transactions/import/runs/run_nobody/undo")
    assert resp.status_code == 404


@until_applyscript_1041
async def test_undoing_a_cash_import_gives_the_account_its_balance_back(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A manual account's balance moved by the import? No — an import never moves a balance; only a
    hand-typed (`manual_`) row does. So undoing leaves the balance where it was, whichever account."""
    await _account(db_session)
    resp = await _post_csv(client, "acc_1041", CSV)
    run_id = resp.json()["import_run_id"]
    db_session.expire_all()
    before = (await db_session.get(Account, "acc_1041")).balance
    resp = await client.post(f"/api/v1/transactions/import/runs/{run_id}/undo")
    assert resp.status_code == 200
    db_session.expire_all()
    after = (await db_session.get(Account, "acc_1041")).balance
    assert abs(after - before) < 0.005


def _alembic(db: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )


@until_applyscript_1041
async def test_the_migration_adds_the_runs_table_and_the_stamp_and_leaves_every_row_as_it_was(
    tmp_path: pathlib.Path,
) -> None:
    db = tmp_path / "import_runs.db"
    database_at(db, MIGRATION_BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO accounts (id, iban, name, balance, currency, is_active, is_manual, is_own_account)"
            " VALUES ('acc_m', 'NL91MIG0000001041', 'Betaal', 12.5, 'EUR', 1, 0, 1)"
        )
        conn.execute(
            "INSERT INTO transactions (id, account_id, booking_date, amount, currency, counterparty_name,"
            " description, is_internal_transfer, is_manual_override, created_at, updated_at)"
            " VALUES ('imp_m', 'acc_m', '2026-05-10', -12.34, 'EUR', 'Coffee Shop', 'Coffee beans',"
            " 0, 0, '2026-05-10 11:00:00', '2026-05-10 11:00:00')"
        )
    this = _alembic(db, "upgrade", MIGRATION_THIS)
    assert this.returncode == 0, this.stderr or this.stdout
    with sqlite3.connect(db) as conn:
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        columns = {row[1] for row in conn.execute("PRAGMA table_info('transactions')")}
        indexes = {row[1] for row in conn.execute("PRAGMA index_list('transactions')")}
        row = conn.execute("SELECT id, amount, import_run_id FROM transactions").fetchone()
    assert "import_runs" in tables
    assert "import_run_id" in columns
    assert "ix_transactions_import_run_id" in indexes
    assert row == ("imp_m", -12.34, None), "a row imported before the stamp carries no run"


async def test_a_hidden_row_carries_its_run_and_a_standing_run_has_no_undo_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The half the dialog reads without the applyscript: every listed row says which import wrote
    it (`import_run_id`, from the stamp), and a run nobody undid answers `undone_at: null` — so a
    row hidden by hand from a standing import gets no head."""
    await _account(db_session)
    resp = await _post_csv(client, "acc_1041", CSV)
    run_id = resp.json()["import_run_id"]
    rows = await _rows(db_session)
    by_hand = next(r for r in rows if r.description == "Bread")
    resp = await client.post(f"/api/v1/transactions/{by_hand.id}/hide")
    assert resp.status_code == 200, resp.text

    hidden = await client.get(
        "/api/v1/transactions",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31", "page_size": 50, "merged_only": "true"},
    )
    assert hidden.status_code == 200, hidden.text
    items = hidden.json()["items"]
    assert [r["id"] for r in items] == [by_hand.id]
    assert items[0]["import_run_id"] == run_id
    runs = await client.get("/api/v1/transactions/import/runs")
    assert runs.status_code == 200
    assert runs.json()[0]["id"] == run_id and runs.json()[0]["undone_at"] is None


@until_applyscript_1041b
async def test_undoing_a_run_dates_it_and_an_undo_that_hides_nothing_moves_the_date_not(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session)
    resp = await _post_csv(client, "acc_1041", CSV)
    run_id = resp.json()["import_run_id"]
    runs = await client.get("/api/v1/transactions/import/runs")
    assert runs.json()[0]["undone_at"] is None, "a run that stands has no undo date"

    resp = await client.post(f"/api/v1/transactions/import/runs/{run_id}/undo")
    assert resp.status_code == 200, resp.text
    assert resp.json()["hidden"] == 3
    runs = await client.get("/api/v1/transactions/import/runs")
    dated = runs.json()[0]["undone_at"]
    assert dated is not None and dated[:4] == str(now_utc().year)

    # The same date after a repeat that hid nothing: the head names the undo that moved rows.
    resp = await client.post(f"/api/v1/transactions/import/runs/{run_id}/undo")
    assert resp.status_code == 200 and resp.json()["hidden"] == 0
    runs = await client.get("/api/v1/transactions/import/runs")
    assert runs.json()[0]["undone_at"] == dated

    # And every hidden row still names its run, which is what the dialog groups on.
    hidden = await client.get(
        "/api/v1/transactions",
        params={"from_date": "2026-05-01", "to_date": "2026-05-31", "page_size": 50, "merged_only": "true"},
    )
    assert {r["import_run_id"] for r in hidden.json()["items"]} == {run_id}


@until_applyscript_1041b
async def test_the_migration_adds_the_undo_date_and_leaves_every_run_standing(
    tmp_path: pathlib.Path,
) -> None:
    db = tmp_path / "undone_at.db"
    database_at(db, MIGRATION_THIS)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO import_runs (id, created_at, filename, account_id, source_format, imported)"
            " VALUES ('run_m', '2026-09-21 09:12:03', 'ing-september.csv', NULL, 'csv', 318)"
        )
    this = _alembic(db, "upgrade", MIGRATION_UNDONE_AT)
    assert this.returncode == 0, this.stderr or this.stdout
    with sqlite3.connect(db) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info('import_runs')")}
        row = conn.execute("SELECT id, imported, undone_at FROM import_runs").fetchone()
    assert "undone_at" in columns
    assert row == ("run_m", 318, None), "a run undone before the column existed has no date"
