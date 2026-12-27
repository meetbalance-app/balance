"""The balance walk's filter reads the bank's pending status from a column, not from the payload (#2827, F1).

`duplicate_pairs.moved_its_balance` leaves out a row the bank has not booked (#1743). It found one by
searching every row's stored payload text for a pending status and reading the JSON where it matched,
on every row of every balance walk: measured on an invented five-year ledger with bank-sized payloads,
11 of the first screen's 382 statements carried it and took 1,474 of its 3,067 ms. The status now has
a column of its own, `transactions.bank_pending`, which SQLite keeps by trigger on every write (the
ORM, a Core update, raw SQL).

Three halves. The filter reads the column and no payload. The column says
what `same_booking.is_pending` says, for every shape a payload can take and on every kind of write,
including a write that names the column with a wrong value. And the walk counts the same rows the
payload's own rule counts.
"""
from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import Table, create_engine, func, select, text, update
from sqlalchemy.dialects import sqlite
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import Select

from app.models.account import Account
from app.models.base import Base
from app.models.transaction import Transaction
from app.services.duplicate_pairs import moved_its_balance
from app.services.same_booking import PENDING_STATUSES, REFUSED_STATUSES, is_pending

ACCOUNT = "acc_2827_f1"

# Every shape a stored payload can take, and what `is_pending` makes of it.
PAYLOADS: dict[str, Any] = {
    "pending": {"status": "PDNG"},
    "on_hold": {"status": "HOLD"},
    "pending_lower": {"status": "pdng"},
    "hold_mixed": {"status": "Hold"},
    "booked": {"status": "BOOK"},
    "refused": {"status": "RJCT"},
    "no_status": {"remittance_information": ["coffee"]},
    "status_null": {"status": None},
    "status_number": {"status": 5},
    "status_padded": {"status": " PDNG"},
    "status_nested": {"status": {"code": "PDNG"}},
    "word_elsewhere": {"status": "BOOK", "note": "was PDNG", "kind": "HOLD"},
    # A number Python's json.dumps writes as NaN or Infinity, which strict JSON has not.
    "pending_nan": {"status": "PDNG", "amount": float("nan")},
    "hold_infinity": {"status": "HOLD", "amount": float("inf")},
    "booked_minus_infinity": {"status": "BOOK", "amount": float("-inf")},
    "a_list": ["PDNG"],
    "a_string": "PDNG",
    "none": None,
}


def _sql(statement: Select[Any]) -> str:
    return str(statement.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))


# The statement of the walk the audit timed: financial-health's per-account span of the ledger.
_SPAN = (
    select(
        Transaction.account_id,
        Transaction.currency,
        func.min(Transaction.booking_date),
        func.max(Transaction.booking_date),
        func.count(),
    )
    .where(moved_its_balance())
    .group_by(Transaction.account_id, Transaction.currency)
)


@pytest.fixture(scope="module")
def schema(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An empty database built by `create_all`, as the suite's own."""
    db = tmp_path_factory.mktemp("bank-pending") / "schema.db"
    engine = create_engine(f"sqlite:///{db}")
    Base.metadata.create_all(engine)
    engine.dispose()
    return db


def test_the_walk_reads_no_payload(schema: Path) -> None:
    """SQLite's authorizer names every column a statement reads, as it prepares it."""
    reads: set[tuple[str, str]] = set()

    def authorizer(action: int, table: str | None, column: str | None, _db: str | None, _src: str | None) -> int:
        if action == sqlite3.SQLITE_READ and table and column:
            reads.add((table, column))
        return sqlite3.SQLITE_OK

    conn = sqlite3.connect(schema)
    try:
        conn.set_authorizer(authorizer)
        conn.execute(_sql(_SPAN)).fetchall()
    finally:
        conn.close()
    assert ("transactions", "raw_payload") not in reads, "the balance walk still reads every row's payload"
    assert ("transactions", "bank_pending") in reads, sorted(reads)


def _column() -> Any:
    return cast(Table, Transaction.__table__).c.bank_pending


async def _account(db: AsyncSession) -> None:
    db.add(Account(id=ACCOUNT, iban="NL00TEST0028270001", name="Current", balance=1000.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()


async def _stored(db: AsyncSession) -> dict[str, bool]:
    rows = await db.execute(
        select(Transaction.id, _column()).where(Transaction.account_id == ACCOUNT)
    )
    return {txn_id: bool(flag) for txn_id, flag in rows.all()}


def _row(key: str, payload: Any, day: int = 1) -> Transaction:
    return Transaction(id=f"t_2827_{key}", account_id=ACCOUNT, booking_date=date(2026, 10, day),
                       amount=-10.0, currency="EUR", raw_payload=payload)


def test_the_rule_is_the_one_the_code_reads() -> None:
    """The payloads above hold six pending rows and twelve others, by `is_pending` itself."""
    assert sorted(key for key, payload in PAYLOADS.items() if is_pending(payload)) == [
        "hold_infinity", "hold_mixed", "on_hold", "pending", "pending_lower", "pending_nan",
    ]


@pytest.mark.asyncio
async def test_an_orm_insert_stores_what_is_pending_says(db_session: AsyncSession) -> None:
    """Every payload above, and each status the code knows, so a word added to the code's list and
    not to the triggers' fails here."""
    payloads = {**PAYLOADS, **{f"word_{s}": {"status": s} for s in sorted(PENDING_STATUSES | REFUSED_STATUSES)}}
    await _account(db_session)
    db_session.add_all([_row(key, payload) for key, payload in payloads.items()])
    await db_session.flush()
    assert await _stored(db_session) == {f"t_2827_{key}": is_pending(p) for key, p in payloads.items()}


@pytest.mark.asyncio
async def test_an_orm_update_of_the_payload_follows(db_session: AsyncSession) -> None:
    await _account(db_session)
    rows = {key: _row(key, payload) for key, payload in PAYLOADS.items()}
    db_session.add_all(rows.values())
    await db_session.flush()
    # Every row takes the next shape's payload: each kind of change, both ways.
    keys = list(PAYLOADS)
    for key, nxt in zip(keys, keys[1:] + keys[:1], strict=True):
        rows[key].raw_payload = PAYLOADS[nxt]
    await db_session.flush()
    assert await _stored(db_session) == {
        f"t_2827_{key}": is_pending(PAYLOADS[nxt]) for key, nxt in zip(keys, keys[1:] + keys[:1], strict=True)
    }


@pytest.mark.asyncio
async def test_a_core_update_and_raw_sql_follow(db_session: AsyncSession) -> None:
    await _account(db_session)
    db_session.add_all([_row("core", {"status": "BOOK"}), _row("held", {"status": "HOLD"})])
    await db_session.flush()
    await db_session.execute(
        update(Transaction).where(Transaction.id == "t_2827_core").values(raw_payload={"status": "PDNG"})
    )
    await db_session.execute(
        text("UPDATE transactions SET raw_payload = '{\"status\": \"BOOK\"}' WHERE id = 't_2827_held'")
    )
    # Raw inserts: one that leaves the column out, one with no JSON at all, one that names it wrongly.
    for txn_id, payload, claim in (
        ("t_2827_raw", '{"status": "PDNG"}', None),
        ("t_2827_bad", 'not json "PDNG"', None),
        ("t_2827_claim", '{"status": "BOOK"}', 1),
    ):
        named = "" if claim is None else ", bank_pending"
        await db_session.execute(text(
            f"INSERT INTO transactions (id, account_id, booking_date, amount, currency, raw_payload{named}, "  # noqa: S608 — a constant column name; every value is bound
            "is_manual_override, is_locked_by_user, is_internal_transfer, is_subscription, is_fixed_cost, "
            f"created_at, updated_at) VALUES (:id, :a, '2026-10-02', -5.0, 'EUR', :p{', :c' if named else ''}, "
            "0, 0, 0, 0, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        ), {"id": txn_id, "a": ACCOUNT, "p": payload, "c": claim})
    assert await _stored(db_session) == {
        "t_2827_core": True, "t_2827_held": False, "t_2827_raw": True, "t_2827_bad": False, "t_2827_claim": False,
    }
    # A write to the column itself is put back to what the payload says.
    await db_session.execute(text("UPDATE transactions SET bank_pending = 0 WHERE id = 't_2827_core'"))
    await db_session.execute(text("UPDATE transactions SET bank_pending = 1 WHERE id = 't_2827_held'"))
    stored = await _stored(db_session)
    assert (stored["t_2827_core"], stored["t_2827_held"]) == (True, False)


@pytest.mark.asyncio
async def test_the_walk_counts_the_rows_the_payloads_rule_counts(db_session: AsyncSession) -> None:
    await _account(db_session)
    db_session.add_all([_row(key, payload, day) for day, (key, payload) in enumerate(PAYLOADS.items(), 1)])
    await db_session.flush()
    counted = set((await db_session.execute(
        select(Transaction.id).where(Transaction.account_id == ACCOUNT, moved_its_balance())
    )).scalars())
    assert counted == {f"t_2827_{key}" for key, payload in PAYLOADS.items() if not is_pending(payload)}
