"""The Hidden tab's "put back all" and its Undo are one call each (#1597).

"Put back all" of an import or a filter sent the restore route a hundred ids per call, and its Undo
sent one call for every row that was its own survivor and one for the rows behind every survivor:
an import's rows each stand behind a different synced row, so the Undo of 300 of them was 300
requests, each a commit. The restore takes the whole group now, and
`POST /transactions/duplicate-suspects/hide-again` hides every row of it again the way it was, in
one call. The money is what the per-row calls moved: a hand-typed row gives its account the amount
back when it is hidden again, as hiding it on its own does.

Without the change the first test gets a 422 (a hundred ids at most) and the second finds no route.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from tests.conftest import test_engine

pytestmark = pytest.mark.asyncio

BANK = "acc_1597_bank"
CASH = "acc_1597_cash"
UNMERGE = "/api/v1/transactions/duplicate-suspects/unmerge"
HIDE_AGAIN = "/api/v1/transactions/duplicate-suspects/hide-again"


def _row(tid: str, *, account_id: str = BANK, amount: float = -10.0, **kw: object) -> Transaction:
    day = date(2026, 8, 3)
    return Transaction(
        id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_name="Shop", is_internal_transfer=False,
        is_manual_override=False, **kw,
    )


async def _accounts(db: AsyncSession) -> None:
    db.add_all([
        Account(id=BANK, iban="NL05INGB9000015971", name="Current", balance=0.0, currency="EUR",
                is_active=True, is_manual=False),
        # Kept by hand: 100 before the hand-typed row below, 80 with it.
        Account(id=CASH, iban="NL05CASH9000015972", name="Cash", balance=80.0, currency="EUR",
                is_active=True, is_manual=True),
    ])
    await db.flush()


async def _survivors(db: AsyncSession) -> dict[str, str | None]:
    rows = (await db.execute(select(Transaction.id, Transaction.duplicate_of_id))).all()
    return {str(tid): survivor for tid, survivor in rows}


async def _cash(db: AsyncSession) -> float:
    return float((await db.execute(select(Account.balance).where(Account.id == CASH))).scalar_one())


async def test_put_back_all_restores_three_hundred_rows_in_one_call(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    db_session.add_all([_row(f"eb_{i}") for i in range(150)])
    await db_session.flush()
    db_session.add_all([_row(f"imp_{i}", duplicate_of_id=f"eb_{i}") for i in range(150)])
    db_session.add_all([_row(f"own_{i}", duplicate_of_id=f"own_{i}") for i in range(150)])
    await db_session.commit()
    ids = [f"imp_{i}" for i in range(150)] + [f"own_{i}" for i in range(150)]

    response = await client.post(UNMERGE, json={"ids": ids})

    assert response.status_code == 200, response.text
    assert response.json() == {"restored": 300}
    survivors = await _survivors(db_session)
    assert [tid for tid in ids if survivors[tid] is not None] == []


async def test_its_undo_hides_each_row_again_the_way_it_was_in_one_call(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _accounts(db_session)
    db_session.add_all([_row("eb_a"), _row("eb_b"), _row("eb_gone", duplicate_of_id="eb_gone")])
    await db_session.flush()
    db_session.add_all([
        _row("imp_a"),  # stood behind eb_a
        _row("imp_self"),  # was hidden on its own
        _row("imp_chain"),  # stood behind imp_self, which was hidden on its own after that
        _row("manual_cash_1597", account_id=CASH, amount=-20.0),  # typed by hand, hidden on its own
        _row("imp_orphan"),  # stood behind eb_gone, hidden since the put back
        _row("imp_moved", amount=-99.0),  # stood behind eb_b; outside the duplicate band now
    ])
    await db_session.commit()
    back = [
        {"id": "imp_a", "duplicate_of_id": "eb_a"},
        {"id": "imp_self", "duplicate_of_id": "imp_self"},
        {"id": "imp_chain", "duplicate_of_id": "imp_self"},
        {"id": "manual_cash_1597", "duplicate_of_id": "manual_cash_1597"},
        {"id": "imp_orphan", "duplicate_of_id": "eb_gone"},
        {"id": "imp_moved", "duplicate_of_id": "eb_b"},
    ]

    response = await client.post(HIDE_AGAIN, json={"rows": back})

    assert response.status_code == 200, response.text
    assert response.json() == {"hidden": 4, "left": 2}
    survivors = await _survivors(db_session)
    assert {tid: survivors[tid] for tid in ("imp_a", "imp_self", "imp_chain", "manual_cash_1597")} == {
        "imp_a": "eb_a",
        "imp_self": "imp_self",
        # Back behind its survivor although that survivor was hidden too: as it stood before.
        "imp_chain": "imp_self",
        "manual_cash_1597": "manual_cash_1597",
    }
    # The safe side: a row its survivor cannot take back stays visible.
    assert (survivors["imp_orphan"], survivors["imp_moved"]) == (None, None)
    # The hand-typed row gave its account the amount back, as hiding it on its own does.
    assert await _cash(db_session) == pytest.approx(100.0)

    again = await client.post(HIDE_AGAIN, json={"rows": back})
    assert again.status_code == 200, again.text
    assert again.json() == {"hidden": 0, "left": 2}
    assert await _cash(db_session) == pytest.approx(100.0), "a row already hidden moves nothing"


@pytest.mark.parametrize("route", [UNMERGE, HIDE_AGAIN])
async def test_a_group_call_reads_its_rows_once_not_once_a_row(
    client: AsyncClient, db_session: AsyncSession, route: str
) -> None:
    """#2115: `_load_rows` read the group a chunk per statement and dropped the rows, and the session
    keeps a row only while something holds it, so every `db.get` after it read the row again."""
    await _accounts(db_session)
    db_session.add_all([_row(f"eb_{i}") for i in range(50)])
    await db_session.flush()
    hidden = route == UNMERGE
    db_session.add_all([_row(f"imp_{i}", duplicate_of_id=f"eb_{i}" if hidden else None) for i in range(50)])
    await db_session.commit()
    db_session.expunge_all()
    body = (
        {"ids": [f"imp_{i}" for i in range(50)]}
        if hidden
        else {"rows": [{"id": f"imp_{i}", "duplicate_of_id": f"eb_{i}"} for i in range(50)]}
    )
    per_row: list[str] = []

    def _on_exec(conn, cursor, statement, params, context, executemany):
        if "FROM transactions" in statement and "WHERE transactions.id = ?" in statement:
            per_row.append(statement)

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        response = await client.post(route, json=body)
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)

    assert response.status_code == 200, response.text
    assert response.json() == ({"restored": 50} if hidden else {"hidden": 50, "left": 0})
    assert per_row == []
