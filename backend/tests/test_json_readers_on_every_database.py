"""The readers that look inside a JSON column give one answer on SQLite and PostgreSQL (#2966).

They read with `json_extract`, `json_each`, `json_array_length` and `json_type`, SQLite's own
functions, which PostgreSQL has not: on it the Budgets page's envelope detail could not list its
rows, and the card-payment questions, the transfer matcher, the bank's figures for the net-worth
history, the automatic filing's cut and the last successful sync failed the same way. They read
through `app.core.sql_functions` and SQLAlchemy's JSON operators now, and each case below runs on
both databases: SQLite always, PostgreSQL (`tests/postgres_database.a_database`) where
`BALANCE_TEST_POSTGRES_URL` names one; the CI job `backend-postgres` runs those (`-m postgres`).
"""
from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import pytest_asyncio
from sqlalchemy import Row, create_engine, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.v1.endpoints.transactions import _apply_filters
from app.core import database
from app.core.timezone import today_local
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.base import Base
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import (
    automatic_filing,
    net_worth_history,
    questions,
    sync_history,
    transfer_matcher,
)
from tests import postgres_database
from tests.schema_template import create_schema

_TABLES = [Base.metadata.tables[name] for name in (
    "accounts", "categories", "import_runs", "transactions", "activity_events", "account_balance_snapshots",
)]


@pytest_asyncio.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.postgres)])
async def db(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[AsyncSession]:
    """A session on a fresh database of each dialect."""
    engine: AsyncEngine
    if request.param == "sqlite":
        path = tmp_path / "balance.db"
        schema = create_engine(f"sqlite:///{path}")
        create_schema(schema)
        schema.dispose()
        engine = database.build_engine(f"sqlite+aiosqlite:///{path}")
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                yield session
        finally:
            await engine.dispose()
    else:
        async with postgres_database.a_database(request, _TABLES) as engine, \
                async_sessionmaker(engine, expire_on_commit=False)() as session:
            yield session


def _account(account_id: str, kind: str | None = None, **extra: Any) -> Account:
    # A SimpleFIN account carries its own id where an IBAN would be: no IBAN's shape.
    values: dict[str, Any] = {
        "id": account_id, "iban": f"sfin-{account_id}", "name": account_id, "balance": 0.0, "balance_minor": 0,
        "currency": "EUR",
        "is_active": True, "is_manual": False, "is_own_account": True, "manual_account_kind": kind,
    }
    return Account(**(values | extra))


def _row(row_id: str, **extra: Any) -> Transaction:
    values: dict[str, Any] = {
        "id": row_id, "account_id": "acc-2966", "booking_date": today_local() - timedelta(days=3),
        "amount": -10.0, "currency": "EUR", "counterparty_name": row_id, "description": row_id,
        "is_internal_transfer": False, "is_manual_override": False,
    }
    values |= extra
    # PostgreSQL derives no money twin (`models/money_minor_writer`): each row carries its own.
    values.setdefault("amount_minor", round(values["amount"] * 100))
    return Transaction(**values)


async def _ledger(db: AsyncSession, *rows: Transaction) -> None:
    db.add_all([
        _account("acc-2966"),
        _account("acc-2966-card", "card"),
        _account("acc-2966-savings", "savings", balance_source="provider"),
        Category(id="cat-food", name="Food"),
        Category(id="cat-fun", name="Fun"),
    ])
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def _ids(db: AsyncSession, params: dict[str, Any]) -> list[str]:
    return sorted((await db.execute(_apply_filters(select(Transaction.id), params))).scalars())


async def test_the_envelope_detail_lists_a_split_row_by_its_parts(db: AsyncSession) -> None:
    """The branch filter of the envelope detail: a split row by its parts, any other by its own
    category; an empty, a null and a JSON-null `splits` is not split, and a part that is no object
    names no category."""
    await _ledger(
        db,
        _row("whole-food", category_id="cat-food"),
        _row("whole-fun", category_id="cat-fun"),
        _row("split-into-food", category_id="cat-fun",
             splits=[{"category_id": "cat-fun", "amount": -4.0}, {"category_id": "cat-food", "amount": -6.0}]),
        _row("split-elsewhere", category_id="cat-food", splits=[{"category_id": "cat-fun", "amount": -10.0}]),
        _row("empty-splits", category_id="cat-food", splits=[]),
        _row("null-splits", category_id="cat-food", splits=None),
        _row("odd-part", category_id="cat-fun", splits=[["cat-food"], 3, {"amount": -10.0}]),
        _row("object-splits", category_id="cat-fun", splits={"category_id": "cat-food"}),
    )
    assert await _ids(db, {"category_ids": ["cat-food"]}) == [
        "empty-splits", "null-splits", "split-into-food", "whole-food"]
    assert await _ids(db, {"category_id": "cat-fun"}) == [
        "object-splits", "split-elsewhere", "split-into-food", "whole-fun"]
    # Elements of a value that is no array are none, on both: PostgreSQL's own function would raise.
    from sqlalchemy import JSON, column

    from app.core.sql_functions import json_elements, json_text_elements
    for elements in (json_elements, json_text_elements):
        each = elements(Transaction.splits).table_valued(column("value", JSON))
        found = select(Transaction.id).where(select(each.c.value).exists())
        assert sorted((await db.execute(found)).scalars()) == ["odd-part", "split-elsewhere", "split-into-food"]


async def test_a_tag_is_matched_whole_in_the_filter_and_the_search(db: AsyncSession) -> None:
    await _ledger(
        db,
        _row("work", tags=["work", "café"]),
        _row("homework", tags=["homework"]),
        _row("untagged", tags=None),
        _row("no-list", tags={"work": "work"}),
    )
    assert await _ids(db, {"tags": ["work"]}) == ["work"]
    assert await _ids(db, {"tags": ["café", "nothing"]}) == ["work"]


async def test_the_last_successful_sync_is_one_that_fetched_a_whole_number_of_accounts(db: AsyncSession) -> None:
    """`SYNC_SUCCESS`: a `sync.ran` that did not fail and fetched at least one account, a whole
    number of them; a count written as text, a fraction or `true` is none."""
    counts: dict[int, Any] = {1: 2, 2: 0, 3: "3", 4: 1.5, 5: True, 6: None, 7: -1, 8: 10**20}
    db.add_all([
        ActivityEvent(id=number, kind="sync", event="sync.ran", failed=False,
                      detail_json={} if count is None else {"accounts": count},
                      occurred_at=datetime(2026, 11, 1, number))
        for number, count in counts.items()
    ])
    await db.commit()
    found = sorted((await db.execute(select(ActivityEvent.id).where(sync_history.SYNC_SUCCESS))).scalars())
    assert found == [1, 8]
    assert await sync_history.last_success_at(db) == datetime(2026, 11, 1, 8, tzinfo=UTC)


async def test_the_automatic_filing_reads_the_bank_code_as_python_does(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The cut reads `bank_transaction_code.description` in SQL: a string, trimmed and upper-cased,
    or no code, as `transaction_code` reads the payload, on both databases."""
    payloads: dict[str, Any] = {
        "a-code": {"bank_transaction_code": {"description": " sepa credit "}},
        "a-number": {"bank_transaction_code": {"description": 7}},
        "an-object": {"bank_transaction_code": {"description": {"code": "X"}}},
        "no-code": {"status": "BOOK"},
        "a-list": [{"bank_transaction_code": {"description": "SEPA"}}],
        "no-payload": None,
    }
    seen: list[tuple[str, Any]] = []

    def spy(source: Any, bank_code: Any) -> bool:
        seen.append((source, bank_code))
        return False

    await _ledger(db, *(_row(name, raw_payload=payload, category_id="cat-food", categorization_source="ml")
                        for name, payload in payloads.items()))
    monkeypatch.setattr(automatic_filing, "outside_the_cut", spy)
    await automatic_filing.filings_outside_the_cut(db)
    codes = sorted((code or "") for _source, code in seen)
    expected = sorted((automatic_filing.transaction_code(payload) or "") for payload in payloads.values())
    assert codes == expected == ["", "", "", "", "", "SEPA CREDIT"]


_PENDING = {"status": "PDNG"}


@pytest.mark.parametrize("payload", [None, {"status": "BOOK"}, _PENDING])
async def test_the_transfer_matcher_pairs_booked_rows_alone(db: AsyncSession, payload: Any) -> None:
    """Two synced own accounts without an IBAN pair on amount, days and words, both rows booked: a
    pending leg is replaced by its booking under another id (`_match_without_iban`)."""
    await _ledger(
        db,
        _row("out", account_id="acc-2966", amount=-250.0, description="TRANSFER TO SAVINGS", raw_payload=payload),
        _row("in", account_id="acc-2966-savings", amount=250.0, description="TRANSFER FROM CHECKING"),
    )
    accounts = [("acc-2966", "sfin-acc-2966", "acc-2966", False, None, "checking"),
                ("acc-2966-savings", "sfin-acc-2966-savings", "acc-2966-savings", False, None, "savings")]
    pairs = await transfer_matcher._match_without_iban(
        db, iban_rows=cast(list[Row[Any]], accounts), window=4, reserved_ids=set())
    assert pairs == (0 if payload is _PENDING else 1)


@pytest.mark.parametrize("payload", [None, {"status": "BOOK"}, _PENDING])
async def test_a_card_payment_question_asks_about_booked_rows_alone(db: AsyncSession, payload: Any) -> None:
    """A card repayment in no bank's words becomes a question (`_card_payment_pairs`), never with a
    pending row on it."""
    await _ledger(
        db,
        _row("pay-out", account_id="acc-2966", amount=-240.0, description="CAPITAL ONE 8812", raw_payload=payload),
        _row("pay-in", account_id="acc-2966-card", amount=240.0, description="CREDIT RECEIVED"),
    )
    asked = await questions._card_payment_pairs(db, "EUR")
    assert len(asked) == (0 if payload is _PENDING else 1), asked


async def test_the_net_worth_walk_reads_the_banks_running_balance_of_booked_rows(db: AsyncSession) -> None:
    """`_bank_facts`: a booked row's running balance is an anchor; a pending row's, and a row that
    carries none, are not."""
    day = today_local() - timedelta(days=20)
    await _ledger(
        db,
        _row("stated", account_id="acc-2966-savings", booking_date=day, amount=5.0,
             raw_payload={"status": "BOOK", "balance_after_transaction": {"amount": "100.25", "currency": "EUR"}}),
        _row("pending", account_id="acc-2966-savings", booking_date=day + timedelta(days=1), amount=5.0,
             raw_payload={"status": "pdng", "balanceAfterTransaction": {"amount": "105.25", "currency": "EUR"}}),
        _row("silent", account_id="acc-2966-savings", booking_date=day + timedelta(days=2), amount=5.0,
             raw_payload={"status": "BOOK"}),
    )
    savings = await db.get(Account, "acc-2966-savings")
    anchors, still = await net_worth_history._bank_facts(db, [savings], "EUR")
    assert anchors == {"acc-2966-savings": ((day, 10025),)}
    assert still == set()


# SQLite's own, listed with their reason in docs/rules/backend-architecture.md.
_SQLITE_ONLY = {
    "services/sync_service.py": 'func.json_type(Transaction.raw_payload) == "object"',
    "api/v1/endpoints/activity.py": "func.json_tree(ActivityEvent.detail_json)",
    "api/v1/endpoints/categories.py": "func.json_tree(Transaction.splits)",
}


def test_no_reader_calls_a_sqlite_only_json_function() -> None:
    """The functions this issue replaced stay out of the app's SQL: a new reader that needs one
    reads through `app.core.sql_functions` or the JSON operators, which run on both databases.
    The three lines `_SQLITE_ONLY` names are SQLite's own still, each once."""
    root = Path(__file__).resolve().parents[1] / "app"
    called = re.compile(r"\bjson_(extract|each|type|array_length|tree)\s*\(")
    found = [f"{path.relative_to(root).as_posix()}:{line.strip()}" for path in sorted(root.rglob("*.py"))
             for line in path.read_text(encoding="utf-8").splitlines()
             if "func." in line and called.search(line)]
    allowed = [entry for entry in found
               if any(entry.startswith(f"{name}:") and needle in entry for name, needle in _SQLITE_ONLY.items())]
    assert sorted(set(found) - set(allowed)) == []
    assert len(allowed) == len(_SQLITE_ONLY), allowed
