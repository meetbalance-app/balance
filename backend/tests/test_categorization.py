"""A choice the reader makes while a re-sort runs is the one that stays (#1982).

The reader's choice wins, always (the owner, 21 September 2026), and every automatic writer skips a
row filed by hand. But the re-sort read that from the rows it LOADED: it reads a batch, works on it
for a while, letting the rest of the app run every hundred rows (#1597), and then writes it. A
category the reader set in that window was overwritten by the engine's answer, and the row kept the
override, so it stood under the engine's answer and was never asked about again. The salary pass at
the end of the same run did the same. Both now write a row only while it is still the engine's.

Measured on a WAL file with two connections, as the app runs: the reader's choice is committed from
a session of its own after the run read its rows and before it writes them.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import insert, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.constants import CAT_SALARY
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization
from app.services.categorization import recategorize_all
from app.services.categorization_governance import ensure_active_policy
from tests.conftest import _DEFAULT_CATEGORIES
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def sessions(tmp_path: Path) -> AsyncIterator[Sessions]:
    """A WAL file with the schema, the default categories and the active policy, as an install has."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
            await conn.run_sync(create_schema)
            await conn.execute(
                insert(Category),
                [
                    {**row, "kind": "income" if "cat_income" in (row["id"], row.get("parent_id")) else "expense"}
                    for row in _DEFAULT_CATEGORIES
                ],
            )
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            await ensure_active_policy(session)
            await session.commit()
        yield maker
    finally:
        await engine.dispose()


def _row(id: str, name: str, amount: float, **extra: Any) -> Transaction:
    return Transaction(
        id=id,
        account_id=None,
        booking_date=extra.pop("booking_date", date(2026, 7, 1)),
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        description=extra.pop("description", "Card payment"),
        is_internal_transfer=False,
        is_manual_override=False,
        is_locked_by_user=False,
        **extra,
    )


async def _the_reader_files(sessions: Sessions, row_id: str, category_id: str) -> None:
    """What `PATCH /transactions/{id}` with a category writes, from a connection of its own."""
    async with sessions() as reader:
        await reader.execute(
            update(Transaction)
            .where(Transaction.id == row_id)
            .values(category_id=category_id, is_manual_override=True, is_locked_by_user=True)
        )
        await reader.commit()


def _choice_lands_inside(
    sessions: Sessions, row_id: str, category_id: str
) -> Callable[..., Awaitable[set[str]]]:
    """`waiting_for_the_labels` as the engine asks it, once per batch it files and once in the
    salary pass: after the rows are read and before anything is written. The first call lets the
    reader's choice land, then answers as the real one does."""
    real = categorization.waiting_for_the_labels
    landed: list[bool] = []

    async def asked(session: AsyncSession, *args: Any) -> set[str]:
        if not landed:
            landed.append(True)
            await _the_reader_files(sessions, row_id, category_id)
        return await real(session, *args)

    return asked


async def _stored(sessions: Sessions, row_id: str) -> Transaction:
    async with sessions() as session:
        row = await session.get(Transaction, row_id)
        assert row is not None
        return row


async def test_a_choice_made_during_recategorize_all_is_found_after_it(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with sessions() as session:
        session.add(Rule(pattern=r"proefzaak", match_field="counterparty_name", category_id="cat_groceries", priority=1))
        session.add_all([_row("txn_taken", "Proefzaak Oost", -12.5), _row("txn_left", "Proefzaak West", -8.0)])
        await session.commit()
    monkeypatch.setattr(
        categorization, "waiting_for_the_labels", _choice_lands_inside(sessions, "txn_taken", "cat_dining")
    )

    async with sessions() as session:
        changed = await recategorize_all(session, refresh_subscriptions=False)

    taken = await _stored(sessions, "txn_taken")
    assert (taken.category_id, taken.is_manual_override, taken.is_locked_by_user) == ("cat_dining", True, True)
    left = await _stored(sessions, "txn_left")
    assert left.category_id == "cat_groceries", "the rule still files the row nobody touched"
    assert changed == 1, "and the run counts only the row it filed"


async def test_a_choice_made_during_the_salary_pass_is_found_after_it(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The salary pass relabels an employer's payments as salary once one of them is (#1647); the
    reader filed one of them elsewhere while the pass weighed them."""
    employer = {"counterparty_iban": "NL00WERK0000019820"}
    async with sessions() as session:
        session.add_all(
            [
                _row("pay_1", "Werkgever", 3000.0, booking_date=date(2026, 4, 25), category_id=CAT_SALARY,
                     categorization_source="description", **employer),
                *(
                    _row(f"pay_{month}", "Werkgever", 3000.0, booking_date=date(2026, month, 25),
                         category_id="cat_income_other", categorization_source="fallback", **employer)
                    for month in (5, 6, 7)
                ),
            ]
        )
        await session.commit()
    monkeypatch.setattr(
        categorization, "waiting_for_the_labels", _choice_lands_inside(sessions, "pay_6", "cat_savings")
    )

    async with sessions() as session:
        changed = await categorization._propagate_employer_salary(session)
        await session.commit()

    taken = await _stored(sessions, "pay_6")
    assert (taken.category_id, taken.is_manual_override) == ("cat_savings", True)
    assert {(await _stored(sessions, f"pay_{month}")).category_id for month in (5, 7)} == {CAT_SALARY}
    assert changed == 2
