"""The import-runs list asks as many statements for six runs as for one (#1597).

`GET /transactions/import/runs` counted each run's hidden rows, and the ones among them standing
behind another row, with two statements per run: 401 for a list of 200. One grouped count answers
both for every run now. The numbers are the ones each run's own two counts gave (#1546), a run with
nothing hidden included.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from tests.conftest import test_engine

pytestmark = pytest.mark.asyncio

ACCOUNT = "acc_1597_runs"


def _row(tid: str, **kw: object) -> Transaction:
    day = date(2026, 8, 3)
    return Transaction(
        id=tid, account_id=ACCOUNT, booking_date=day, value_date=day, amount=-10.0,
        currency="EUR", counterparty_name="Shop", is_internal_transfer=False,
        is_manual_override=False, **kw,
    )


async def _run(db: AsyncSession, n: int, *, hidden: bool = True) -> None:
    """One import of three rows: one hidden behind a synced row (what the import marked), one hidden
    on its own (what an undo hides) and one visible; with ``hidden=False``, three visible."""
    run_id = f"run_1597_{n}"
    db.add(ImportRun(id=run_id, created_at=datetime(2026, 9, 1, 9, n), filename=f"statement-{n}.csv",
                     account_id=ACCOUNT, source_format="csv", imported=3))
    await db.flush()
    db.add(_row(f"eb_1597_{n}"))
    await db.flush()
    db.add_all([
        _row(f"imp_1597_{n}_a", import_run_id=run_id,
             duplicate_of_id=f"eb_1597_{n}" if hidden else None),
        _row(f"imp_1597_{n}_b", import_run_id=run_id,
             duplicate_of_id=f"imp_1597_{n}_b" if hidden else None),
        _row(f"imp_1597_{n}_c", import_run_id=run_id),
    ])
    await db.commit()


async def _listed(client: AsyncClient) -> tuple[int, dict[str, tuple[int, int]]]:
    """The SELECTs the list sent, and each run's (hidden, marked_duplicate)."""
    selects = {"n": 0}

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        response = await client.get("/api/v1/transactions/import/runs", params={"limit": 200})
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    assert response.status_code == 200, response.text
    return selects["n"], {run["id"]: (run["hidden"], run["marked_duplicate"]) for run in response.json()}


async def test_the_runs_list_asks_as_much_for_six_runs_as_for_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Account(id=ACCOUNT, iban="NL05INGB9000015970", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False))
    await db_session.flush()
    await _run(db_session, 0)

    await _listed(client)  # whatever a first call pays once, it pays here
    one_run, one = await _listed(client)
    for n in range(1, 5):
        await _run(db_session, n)
    await _run(db_session, 5, hidden=False)
    six_runs, six = await _listed(client)

    assert one_run == six_runs, f"{one_run} SELECTs for one run, {six_runs} for six"
    # Hidden: the marked row and the one hidden on its own; behind another row: the marked one.
    assert one == {"run_1597_0": (2, 1)}
    assert six == {**{f"run_1597_{n}": (2, 1) for n in range(5)}, "run_1597_5": (0, 0)}
