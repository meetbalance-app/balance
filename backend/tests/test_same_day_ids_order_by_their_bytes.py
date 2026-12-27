"""#2924 — two bookings of one day are ordered by their ids' bytes on every database.

WHAT WAS WRONG. The list's date sort breaks a day's tie by id, and the running-balance walk takes
the rows newer and older than the page by the same comparison. SQLite compares text by its bytes;
PostgreSQL compares it by the database's collation, which can put `b_1` before `bA` where the bytes
put it after. The walk finds the page's newest and oldest id with Python's `max` and `min` (code
points, the bytes' order), and the envelope detail merges its groups of a hundred ids by code point
too, so on such a database the three could disagree about a same-day row.

WHAT HOLDS NOW. The tie is `byte_order(Transaction.id)`: the bare column on SQLite, `COLLATE "C"` on
PostgreSQL, in the list's sort and in the walk's order and comparisons alike.
"""
from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import Select, select
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql_functions import byte_order
from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_DAY = date(2026, 9, 3)
# Code-point order: "-" (2D) < "A" (41) < "_" (5F) < "a" (61). A collation that weighs letters first
# ("en_US") reads them otherwise.
_IDS = ["b-1", "bA", "b_1", "ba"]


async def test_byte_order_is_the_bare_column_on_sqlite_and_collate_c_on_postgresql() -> None:
    query = (
        select(Transaction.id).where(byte_order(Transaction.id) > "x").order_by(byte_order(Transaction.id).desc())
    )
    assert str(query.compile(dialect=sqlite.dialect())).split("FROM")[1].strip() == (
        "transactions \nWHERE transactions.id > ? ORDER BY transactions.id DESC"
    )
    rendered = str(query.compile(dialect=postgresql.dialect()))
    assert 'WHERE transactions.id COLLATE "C" > %(param_1)s' in rendered
    assert rendered.endswith('ORDER BY transactions.id COLLATE "C" DESC')


async def _seed(db: AsyncSession) -> None:
    """1,000 now, after five bookings: one on the 1st and four on the 3rd, ten apart."""
    db.add(Account(id="acc_ids", iban="NL00BYTE0000002924", name="Current", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add(Transaction(id="z_first", account_id="acc_ids", booking_date=date(2026, 9, 1), amount=500.0,
                       currency="EUR"))
    for n, tid in enumerate(_IDS):
        db.add(Transaction(id=tid, account_id="acc_ids", booking_date=_DAY, amount=-10.0 * (n + 1),
                           currency="EUR"))
    await db.commit()


async def _list(client: AsyncClient, **params: int) -> dict[str, Any]:
    response = await client.get(
        "/api/v1/transactions",
        params={"account_ids": "acc_ids", "exclude_internal": "false", "sort_by": "booking_date",
                "sort_dir": "desc", **params},
    )
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_a_days_ids_list_newest_first_by_their_bytes_and_the_walk_follows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    body = await _list(client)
    assert [item["id"] for item in body["items"]] == [*sorted(_IDS, reverse=True), "z_first"]
    balances = [item["running_balance"] for item in body["items"]]
    amounts = [item["amount"] for item in body["items"]]
    assert balances[0] == pytest.approx(1000.0)
    for at in range(1, len(balances)):
        assert balances[at] == pytest.approx(balances[at - 1] - amounts[at - 1])

    # A page that starts and ends inside the day: the walk's newer and older are the same split.
    page = await _list(client, page_size=2, page=2)
    assert [item["id"] for item in page["items"]] == sorted(_IDS, reverse=True)[2:]
    assert [item["running_balance"] for item in page["items"]] == pytest.approx(balances[2:4])


async def test_the_list_and_the_walk_order_by_bytes_on_postgresql(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The statements one page sends, compiled for PostgreSQL: every date-and-id order and the
    walk's comparisons carry `COLLATE "C"`."""
    await _seed(db_session)
    sent: list[Select[Any]] = []
    execute = AsyncSession.execute

    async def spy(self: AsyncSession, statement: Any, *args: Any, **kwargs: Any) -> Any:
        if isinstance(statement, Select):
            sent.append(statement)
        return await execute(self, statement, *args, **kwargs)

    monkeypatch.setattr(AsyncSession, "execute", spy)
    await _list(client, page_size=2, page=2)
    monkeypatch.undo()

    rendered = [str(statement.compile(dialect=postgresql.dialect())) for statement in sent]
    ordered = [sql for sql in rendered if "ORDER BY transactions.booking_date DESC, transactions.id" in sql]
    assert len(ordered) >= 2, "the list's page and the walk's window"
    assert all('transactions.booking_date DESC, transactions.id COLLATE "C" DESC' in sql for sql in ordered)
    walked = [sql for sql in rendered if "transactions.booking_date = " in sql and "transactions.id " in sql]
    assert any('transactions.id COLLATE "C" > ' in sql for sql in walked)
    assert any('transactions.id COLLATE "C" < ' in sql for sql in walked)
    assert not any(" transactions.id > " in sql or " transactions.id < " in sql for sql in walked)
