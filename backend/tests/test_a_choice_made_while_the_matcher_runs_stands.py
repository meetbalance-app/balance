"""A choice the reader makes while the transfer matcher runs is the one that stays (#1982).

The reader's choice wins, always (the owner, 21 September 2026), and the matcher skips a row filed
by hand. But it read that from the rows it LOADED: it reads its rows, weighs them, and wrote them a
while later through the session's flush, which asks nothing. A row the reader filed in that window
came out as a linked transfer all the same: still marked as the reader's, out of spending, and never
asked about again. The one-sided pass moved a hand-kept pot for it too. Both passes now write a row
only while it is still what they read it as, a pair both legs or neither, and a pot moves only for a
row that was written. What is left that way waits for the next round, which reads the reader's
choice as it reads any other.

Measured on a WAL file with two connections, as the app runs: the reader's filing is committed from
a connection of its own after the matcher read its rows and before it writes them.
"""

from __future__ import annotations

import inspect
import sqlite3
from collections.abc import AsyncIterator, Callable
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import transfer_matcher
from app.services.transfer_matcher import match_internal_transfers
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

Sessions = async_sessionmaker[AsyncSession]

IBAN_CHK = "NL00RACECHK000019821"
IBAN_SAV = "NL00RACESAV000019822"
IBAN_POT = "NL00RACEPOT000019823"
# What the SimpleFIN sync stores where an IBAN goes: a provider's uid, no IBAN (#1795).
US_CHECKING = "0b0b0b0b-1982-4222-8333-000000000001"
US_SAVINGS = "0b0b0b0b-1982-4222-8333-000000000002"
DAY = date(2026, 8, 18)
FILED = ("cat_groceries", True, False, None)
UNTOUCHED = (None, False, False, None)


@pytest.fixture
async def ledger(tmp_path: Path) -> AsyncIterator[tuple[Sessions, Path]]:
    """A WAL file with the schema, the minor-unit triggers included, and the own accounts."""
    path = tmp_path / "balance.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            session.add_all(
                [
                    Account(id="chk", iban=IBAN_CHK, name="Checking", balance=2500.0, currency="EUR",
                            is_active=True, is_manual=False, is_own_account=True),
                    Account(id="sav", iban=IBAN_SAV, name="Savings", balance=4000.0, currency="EUR",
                            is_active=True, is_manual=False, is_own_account=True),
                    Account(id="pot", iban=IBAN_POT, name="Holiday pot", balance=1000.0,
                            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                            manual_account_kind="savings", balance_as_of=date(2026, 1, 1)),
                    Account(id=US_CHECKING, iban=US_CHECKING, name="TOTAL CHECKING", balance=0.0,
                            currency="USD", is_active=True, is_manual=False, is_own_account=True,
                            manual_account_kind="checking"),
                    Account(id=US_SAVINGS, iban=US_SAVINGS, name="Premier Savings", balance=0.0,
                            currency="USD", is_active=True, is_manual=False, is_own_account=True,
                            manual_account_kind="savings"),
                ]
            )
            await session.commit()
        yield maker, path
    finally:
        await engine.dispose()


def _row(id: str, account_id: str, amount: float, **extra: Any) -> Transaction:
    return Transaction(
        id=id,
        account_id=account_id,
        booking_date=DAY,
        value_date=DAY,
        amount=amount,
        currency=extra.pop("currency", "EUR"),
        raw_payload={"status": "BOOK"},
        is_internal_transfer=False,
        is_manual_override=False,
        is_locked_by_user=False,
        **extra,
    )


async def _seed(sessions: Sessions, *rows: Transaction) -> None:
    async with sessions() as session:
        session.add_all(rows)
        await session.commit()


def _the_reader_files(path: Path, row_id: str) -> None:
    """What `PATCH /transactions/{id}` with a category writes, committed from a connection of its
    own. Plain sqlite3, so it lands inside a step of the pass that does not await."""
    reader = sqlite3.connect(path, timeout=1)
    try:
        changed = reader.execute(
            "UPDATE transactions SET category_id = 'cat_groceries', is_manual_override = 1, "
            "is_locked_by_user = 1 WHERE id = ?",
            (row_id,),
        ).rowcount
        reader.commit()
    finally:
        reader.close()
    assert changed == 1


def _lands_inside(
    monkeypatch: pytest.MonkeyPatch,
    path: Path,
    row_id: str,
    step: str,
    when: Callable[..., bool] = lambda *_args: True,
) -> list[bool]:
    """Let the reader's filing land at the first call of the matcher's `step` that `when` accepts:
    a step the pass takes after it read its rows and before it writes them."""
    real = getattr(transfer_matcher, step)
    landed: list[bool] = []

    def land(args: tuple[Any, ...]) -> None:
        if not landed and when(*args):
            landed.append(True)
            _the_reader_files(path, row_id)

    if inspect.iscoroutinefunction(real):

        async def asked_async(*args: Any) -> Any:
            land(args)
            return await real(*args)

        monkeypatch.setattr(transfer_matcher, step, asked_async)
    else:

        def asked(*args: Any) -> Any:
            land(args)
            return real(*args)

        monkeypatch.setattr(transfer_matcher, step, asked)
    return landed


async def _match(sessions: Sessions) -> int:
    async with sessions() as session:
        matched = await match_internal_transfers(session, timeframe_days=2)
        await session.commit()
        return matched


async def _stored(sessions: Sessions, row_id: str) -> tuple[str | None, bool, bool, str | None]:
    async with sessions() as session:
        row = await session.get(Transaction, row_id)
        assert row is not None
        return row.category_id, row.is_manual_override, row.is_internal_transfer, row.matched_transfer_id


async def _pot_balance(sessions: Sessions) -> float:
    async with sessions() as session:
        pot = await session.get(Account, "pot")
        assert pot is not None
        return pot.balance


@pytest.mark.parametrize("taken", ["out", "in"])
async def test_a_leg_filed_while_the_pair_path_weighs_it_leaves_the_pair_unlinked(
    ledger: tuple[Sessions, Path], monkeypatch: pytest.MonkeyPatch, taken: str
) -> None:
    """Either leg: the leg the reader filed stays filed, and the other is not linked to it either."""
    sessions, path = ledger
    await _seed(
        sessions,
        _row("out", "chk", -250.0, counterparty_iban=IBAN_SAV, counterparty_name="Savings"),
        _row("in", "sav", 250.0, counterparty_iban=IBAN_CHK, counterparty_name="Checking"),
        _row("out_2", "chk", -40.0, counterparty_iban=IBAN_SAV, counterparty_name="Savings"),
        _row("in_2", "sav", 40.0, counterparty_iban=IBAN_CHK, counterparty_name="Checking"),
    )
    landed = _lands_inside(monkeypatch, path, taken, "_same_currency")

    matched = await _match(sessions)

    assert landed, "the reader's filing landed inside the pass"
    other = "in" if taken == "out" else "out"
    assert await _stored(sessions, taken) == FILED, "the reader's filing stands"
    assert await _stored(sessions, other) == UNTOUCHED, "and its partner is linked to nothing"
    assert (await _stored(sessions, "out_2"))[2:] == (True, "in_2"), "the pair nobody touched links"
    assert (await _stored(sessions, "in_2"))[2:] == (True, "out_2")
    assert matched == 1


async def test_a_leg_filed_while_the_pass_without_an_iban_weighs_it_stays_filed(
    ledger: tuple[Sessions, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pass for two own accounts without an IBAN (#1795) writes the same way."""
    sessions, path = ledger
    await _seed(
        sessions,
        _row("us_out", US_CHECKING, -250.0, currency="USD", counterparty_name="Online Transfer to SAV",
             description="Online Transfer to SAV ...0002"),
        _row("us_in", US_SAVINGS, 250.0, currency="USD", counterparty_name="Online Transfer from CHK",
             description="Online Transfer from CHK ...0001"),
    )
    # Once the pass read both legs: it reads a credit's words after its query returned.
    landed = _lands_inside(monkeypatch, path, "us_out", "_says_transfer", lambda row: row.amount > 0)

    matched = await _match(sessions)

    assert landed, "the reader's filing landed inside the pass"
    assert await _stored(sessions, "us_out") == FILED
    assert await _stored(sessions, "us_in") == UNTOUCHED
    assert matched == 0


async def test_a_row_filed_while_the_one_sided_pass_weighs_it_moves_no_pot(
    ledger: tuple[Sessions, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A payment into a hand-kept pot is a transfer on its own and moves the pot (#1196). One the
    reader filed in the meantime is neither: the pot moves only for the row nobody touched."""
    sessions, path = ledger
    await _seed(
        sessions,
        _row("to_pot", "chk", -250.0, counterparty_iban=IBAN_POT, counterparty_name="Holiday pot"),
        _row("to_pot_2", "chk", -40.0, counterparty_iban=IBAN_POT, counterparty_name="Holiday pot"),
    )
    landed = _lands_inside(monkeypatch, path, "to_pot", "_in_pot_currency")

    matched = await _match(sessions)

    assert landed, "the reader's filing landed inside the pass"
    assert await _stored(sessions, "to_pot") == FILED
    assert (await _stored(sessions, "to_pot_2"))[2:] == (True, None)
    assert await _pot_balance(sessions) == pytest.approx(1040.0), "only the untouched row moved it"
    assert matched == 1
    async with sessions() as session:
        moved = await session.get(Transaction, "to_pot")
        assert moved is not None and moved.moved_manual_account_id is None
