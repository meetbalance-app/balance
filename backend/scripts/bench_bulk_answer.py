"""Time one answer of the question screen on a synthetic ledger (#1531).

WHAT IS TIMED. The work behind `POST /transactions/bulk-categorize` with `remember: true`: the rows
read by id, `record_feedback_bulk`, the commit. A question of `--question` rows (130) on a ledger of
`--rows` transactions (26,000), the size of the production copy on which one such answer took
34-42 s before #1531. It prints the wall-clock seconds, the SQL statements, and how many of those
scan the IBAN column through `upper(replace(...))`, which no index serves. The issue's target is
under 4 s; it is measured here, on the box, and asserted nowhere.

NEVER THE INSTALL'S DATABASE. The ledger is built in a throwaway SQLite file in a temporary
directory, from the models' schema (as the tests build theirs) and with the pragmas the app sets on
its own connections, and it is removed afterwards. The install's settings are read (the switch for
the model's answers, and the trained model beside the database) and nothing of it is written.

THE SHAPES, because what an answer costs depends on how its rows relate:

  distinct  every row its own card line and IBAN, one memory key for all of them: no row re-files
            another, so every row is filed by itself and re-files its own two older rows. The
            default, and the shape of the question the issue measured.
  one       one name and one IBAN: the first row re-files the rest, which then did not move.
  refused   `one`, answered with an income category on payments out: the direction refuses the
            answer for every other row, so each row is filed by itself, and before #1531 every
            propagation sent the engine all the rows the first had left.

`--per-row` also files the same answer on a fresh copy of the ledger the way the route did before
#1531, one `record_feedback` per row, for the comparison. On `refused` that takes minutes.

    cd backend && uv run python -m scripts.bench_bulk_answer
    cd backend && uv run python -m scripts.bench_bulk_answer --per-row
    cd backend && uv run python -m scripts.bench_bulk_answer --shape refused --per-row
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter
from typing import Any

# Ensure backend/ is on sys.path when invoked directly.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import event, insert, select, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import app.models  # noqa: F401 — registers every table on Base.metadata
from app.core.database import _configure_sqlite_pragmas
from app.models.base import Base
from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.money_minor_writer import minor_of
from app.models.transaction import Transaction
from app.services.categorization_governance import record_feedback, record_feedback_bulk

# The tree the rows are filed in: the income root with two leaves, and the spending categories the
# synthetic counterparties are filed under.
_CATEGORIES = [
    ("cat_income", None),
    ("cat_salary", "cat_income"),
    ("cat_income_other", "cat_income"),
    ("cat_uncategorized", None),
    ("cat_internal", None),
    ("cat_groceries", None),
    ("cat_shopping", None),
    ("cat_dining", None),
    ("cat_transport", None),
    ("cat_housing", None),
    ("cat_fixed_costs", None),
    ("cat_personal_care", None),
    ("cat_entertainment", None),
    ("cat_health", None),
    ("cat_cash", None),
]
_FILED = ["cat_groceries", "cat_shopping", "cat_dining", "cat_transport", "cat_fixed_costs", "cat_entertainment"]
_COUNTERPARTIES = 800
_SHOP = "BAKKERIJ DE ZON"


def _row(
    id_: str,
    day: int,
    name: str | None,
    iban: str | None,
    category_id: str,
    *,
    amount: float = -24.5,
    source: str | None = "dictionary",
    by_hand: bool = False,
) -> dict[str, Any]:
    return {
        "id": id_,
        "account_id": None,
        "booking_date": date(2024, 1, 1) + timedelta(days=day % 900),
        "amount": amount,
        "amount_minor": minor_of(amount, "EUR"),  # a Core insert passes no writer event (#1852)
        "currency": "EUR",
        "counterparty_name": name,
        "counterparty_iban": iban,
        "description": "Pinbetaling",
        "category_id": category_id,
        "categorization_source": source,
        "is_manual_override": by_hand,
        "is_locked_by_user": by_hand,
        "is_internal_transfer": False,
    }


def _synthetic_iban(bank: str, number: int) -> str:
    return f"NL{10 + number % 89:02d}{bank}{number:010d}"


def _background(count: int) -> list[dict[str, Any]]:
    """The rest of the ledger: 800 counterparties, seven in ten with an IBAN, one row in twenty filed by hand."""
    rows = []
    for i in range(count):
        k = (i * 7919) % _COUNTERPARTIES
        iban = _synthetic_iban("SYNT", k) if k % 10 < 7 else None
        rows.append(_row(f"bg{i:06d}", i, f"Winkel{k:03d} Centrum", iban, _FILED[k % len(_FILED)], by_hand=i % 20 == 0))
    return rows


def _memory() -> list[dict[str, Any]]:
    """What the reader taught about those counterparties: a name key each, and the IBAN where there is one."""
    rows: list[dict[str, Any]] = []
    for k in range(_COUNTERPARTIES):
        category_id = _FILED[k % len(_FILED)]
        rows.append({"key_kind": "name", "key_value": f"winkel{k:03d}centrum", "category_id": category_id, "hit_count": 3})
        if k % 10 < 7:
            rows.append({"key_kind": "iban", "key_value": _synthetic_iban("SYNT", k), "category_id": category_id, "hit_count": 3})
    return rows


def _question(shape: str, count: int) -> tuple[list[dict[str, Any]], list[str], str]:
    """The rows the question asks about with two older rows of each counterparty that the engine
    filed elsewhere (what a propagation re-files), the ids asked about, and the answer."""
    rows: list[dict[str, Any]] = []
    ids: list[str] = []
    for i in range(count):
        if shape == "distinct":
            # A card line: the terminal's number differs on every row, the shop does not.
            name = f"BEA, Betaalpas | CCV*{_SHOP},PAS{301 + i % 5} | NR:{i:06d}"
            iban = _synthetic_iban("ZONB", i)
            older = [f"BEA, Betaalpas | CCV*{_SHOP},PAS301 | NR:H{i:05d}{j}" for j in range(2)]
        else:
            name, iban = "Bakkerij De Zon", _synthetic_iban("ZONB", 1)
            older = [name, name]
        amount = -(4.0 + i % 9)
        ids.append(f"q{i:05d}")
        rows.append(_row(f"q{i:05d}", i, name, iban, "cat_uncategorized", amount=amount, source=None))
        rows.extend(_row(f"h{i:05d}{j}", i + j, other, iban, "cat_shopping", amount=amount) for j, other in enumerate(older))
    return rows, ids, "cat_income_other" if shape == "refused" else "cat_groceries"


async def _row_by_row(session: AsyncSession, rows: list[Transaction], category_id: str) -> None:
    """The route's loop before #1531: one `record_feedback` per row, each reading the ledger afresh."""
    for txn in rows:
        previous = txn.category_id
        if txn.default_category_id is None and not txn.is_manual_override:
            txn.default_category_id = previous
        txn.is_manual_override = True
        txn.is_locked_by_user = True
        txn.category_id = category_id
        txn.memory_declined = False
        await record_feedback(
            session,
            transaction_id=txn.id,
            previous_category_id=previous,
            corrected_category_id=category_id,
            feedback_source="bulk_action",
        )


async def _build(
    engine: AsyncEngine, factory: async_sessionmaker[AsyncSession], args: argparse.Namespace
) -> tuple[list[str], str]:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    question, ids, category_id = _question(args.shape, args.question)
    background = _background(max(args.rows - len(question), 0))
    async with factory() as session:
        session.add_all(
            Category(id=cid, name=cid, monthly_budget=0.0, is_system=True, parent_id=parent)
            for cid, parent in _CATEGORIES
        )
        await session.flush()
        for start in range(0, len(background), 5_000):
            await session.execute(insert(Transaction), background[start : start + 5_000])
        await session.execute(insert(Transaction), question)
        await session.execute(insert(CategoryMemory), _memory())
        await session.commit()
    async with engine.begin() as conn:
        # The statistics a maintained install has; without them the planner guesses.
        await conn.execute(text("ANALYZE"))
    return ids, category_id


async def _answer(args: argparse.Namespace, *, per_row: bool) -> None:
    with tempfile.TemporaryDirectory(prefix="balance-bench-") as folder:
        engine = create_async_engine(
            f"sqlite+aiosqlite:///{Path(folder) / 'ledger.db'}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )
        event.listen(engine.sync_engine, "connect", _configure_sqlite_pragmas)
        factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
        statements: list[str] = []

        def _count(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
            statements.append(statement)

        try:
            ids, category_id = await _build(engine, factory, args)
            event.listen(engine.sync_engine, "before_cursor_execute", _count)
            async with factory() as session:
                started = perf_counter()
                txns = (await session.execute(select(Transaction).where(Transaction.id.in_(ids)))).scalars().all()
                rows = [txn for txn in txns if not txn.is_internal_transfer]
                if per_row:
                    await _row_by_row(session, rows, category_id)
                else:
                    await record_feedback_bulk(session, rows, category_id, remember=True)
                await session.commit()
                seconds = perf_counter() - started
            event.remove(engine.sync_engine, "before_cursor_execute", _count)
        finally:
            await engine.dispose()
    scans = sum("replace(transactions.counterparty_iban" in statement for statement in statements)
    label = "row by row" if per_row else "one pass"
    print(f"{label:>10}: {seconds:7.2f} s, {len(statements):6d} statements, {scans:5d} scans of the IBAN column")


async def _main(args: argparse.Namespace) -> None:
    print(f"ledger of {args.rows:,} rows, a question of {args.question} rows, shape {args.shape}")
    await _answer(args, per_row=False)
    if args.per_row:
        await _answer(args, per_row=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Time one answer of the question screen on a synthetic ledger (#1531).")
    parser.add_argument("--rows", type=int, default=26_000, help="transactions in the ledger (default: 26000)")
    parser.add_argument("--question", type=int, default=130, help="rows the question files (default: 130)")
    parser.add_argument(
        "--shape",
        choices=("distinct", "one", "refused"),
        default="distinct",
        help="how the question's rows relate; see the module docstring (default: distinct)",
    )
    parser.add_argument(
        "--per-row",
        action="store_true",
        help="also time the same answer filed one record_feedback per row, as the route did before",
    )
    asyncio.run(_main(parser.parse_args()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
