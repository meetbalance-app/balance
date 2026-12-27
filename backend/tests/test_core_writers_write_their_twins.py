"""The writers that pass no mapper event set the `*_minor` twin themselves (#1852, PR2).

`models/money_minor_writer` writes every twin on an ORM insert or update; a Core `update()` and a
raw SQL statement pass no mapper event, so their writer sets the twin. Three such writers move
money: the transfer matcher's pot move (`_shift`), the sync's rescue of a balance from the running
balance on the pages, and the erase script's reset of the shipped categories. Each test drops the
triggers first, as PR5 will, so a twin the writer forgot stays stale and is seen. The pot move
writes the account's own row alone: a move does not change the currency the account's adjustments and
snapshots follow, so their twins stand and no row of them is written (#2692).

Only the pot move is here, in mutmut's selection: the other two are in
`test_writers_write_their_twins.py`, outside it, because the erase builds its database from the
migrations and the mutation run's sandbox holds none.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.core.money import Money
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.money_minor_triggers import MAX_EXACT_MINOR
from app.models.money_minor_writer import restamp_sql
from app.services.transfer_matcher import _shift
from tests.test_writers_write_their_twins import (  # noqa: F401 — fixtures, asked for by name
    engine,
    triggerless_db,
    wrong_twins,
)


async def test_a_pot_move_in_sql_moves_the_twin_with_the_figure(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add(Account(id="pot", iban="NL00MINR0000000099", name="Pot", balance=100.0, currency="EUR", is_active=True, is_manual=True))
        await session.commit()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        account = await session.get(Account, "pot")
        assert account is not None

        # THE INSTRUMENT: a persistent row with nothing unflushed takes the SQL path, not Python.
        assert await _shift(session, account, Money(Decimal("12.34"), "EUR"), -1) is True
        await session.commit()

    async with engine.connect() as conn:
        stored = (await conn.exec_driver_sql("SELECT balance, balance_minor FROM accounts WHERE id = 'pot'")).one()
    assert stored[0] == pytest.approx(87.66)
    assert stored[1] == 8766
    assert (await wrong_twins(engine))[0] == {}


@pytest.mark.parametrize(
    ("currency", "held", "moved", "sign", "figure", "twin"),
    [
        ("EUR", 100.0, "12.34", 1, 112.34, 11234),
        ("JPY", -500.0, "1234", -1, -1734.0, -1734),
        ("KWD", 1.5, "0.125", 1, 1.625, 1625),
    ],
)
async def test_a_pot_move_writes_the_twin_in_the_currency_s_own_units(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
    currency: str,
    held: float,
    moved: str,
    sign: int,
    figure: float,
    twin: int,
) -> None:
    """Up and down, a balance below zero, and a currency of no decimals and one of three (#1852)."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add(Account(id="pot", iban="NL00MINR0000000099", name="Pot", balance=held, currency=currency, is_active=True, is_manual=True))
        await session.commit()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        account = await session.get(Account, "pot")
        assert account is not None
        assert await _shift(session, account, Money(Decimal(moved), currency), sign) is True
        await session.commit()

    async with engine.connect() as conn:
        stored = (await conn.exec_driver_sql("SELECT balance, balance_minor FROM accounts WHERE id = 'pot'")).one()
    assert stored[0] == pytest.approx(figure)
    assert stored[1] == twin
    assert (await wrong_twins(engine))[0] == {}


async def test_a_pot_move_writes_the_account_and_no_row_of_its_history(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
) -> None:
    """A move changes the balance, not the account's currency, so the rows that follow that currency
    (its adjustments and its daily snapshots) keep their twins and are not written: a pot with a
    year of snapshots would otherwise rewrite each of them on every move. The database records the
    table of every row it updates, through triggers of this connection alone."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add(Account(id="pot", iban="NL00MINR0000000099", name="Pot", balance=100.0, currency="EUR", is_active=True, is_manual=True))
        await session.flush()
        session.add(
            AccountBalanceAdjustment(account_id="pot", old_balance=90.0, new_balance=100.0, delta=10.0)
        )
        session.add_all(
            AccountBalanceSnapshot(account_id="pot", snapshot_date=date(2026, 10, day), balance=100.0)
            for day in (1, 2, 3)
        )
        await session.commit()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        account = await session.get(Account, "pot")
        assert account is not None
        await session.execute(text("CREATE TEMP TABLE written (tbl TEXT NOT NULL)"))
        for table in ("accounts", "account_balance_adjustments", "account_balance_snapshots"):
            await session.execute(
                text(
                    f"CREATE TEMP TRIGGER written_{table} AFTER UPDATE ON main.{table} "
                    f"BEGIN INSERT INTO written VALUES ('{table}'); END"
                )
            )

        assert await _shift(session, account, Money(Decimal("12.34"), "EUR"), 1) is True
        written = {row[0] for row in (await session.execute(text("SELECT tbl FROM written"))).all()}
        await session.commit()

    assert written == {"accounts"}
    async with engine.connect() as conn:
        stored = (await conn.exec_driver_sql("SELECT balance, balance_minor FROM accounts WHERE id = 'pot'")).one()
    assert stored[0] == pytest.approx(112.34)
    assert stored[1] == 11234
    assert (await wrong_twins(engine))[0] == {}


async def test_a_pot_move_past_the_exact_range_drops_the_twin_as_the_trigger_does(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
) -> None:
    """Past `MAX_EXACT_MINOR` the trigger writes NULL; the pot move writes the same, not the sum."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add(Account(id="pot", iban="NL00MINR0000000099", name="Pot", balance=float(MAX_EXACT_MINOR), currency="JPY", is_active=True, is_manual=True))
        await session.commit()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        account = await session.get(Account, "pot")
        assert account is not None
        assert account.balance_minor == MAX_EXACT_MINOR, "the instrument: the last figure that has a twin"
        assert await _shift(session, account, Money(Decimal("1"), "JPY"), 1) is True
        await session.commit()

    async with engine.connect() as conn:
        twin = (await conn.exec_driver_sql("SELECT balance_minor FROM accounts WHERE id = 'pot'")).scalar_one()
    assert twin is None
    assert (await wrong_twins(engine))[0] == {}


async def test_a_large_pot_move_inside_the_range_writes_the_trigger_s_twin_not_the_sum(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
) -> None:
    """Inside the range too: the twin is read from the stored figure, as the trigger reads it.

    The exact sum is 7919611350256413 cents; the figure it stores is a double that the triggers'
    rule turns into ...412. The twin follows the rule, so it agrees with what a trigger would write.
    """
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        session.add(Account(id="pot", iban="NL00MINR0000000099", name="Pot", balance=79196113510073.20, currency="EUR", is_active=True, is_manual=True))
        await session.commit()
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        account = await session.get(Account, "pot")
        assert account is not None
        assert account.balance_minor == 7919611351007320, "the instrument: the seed's twin"
        assert await _shift(session, account, Money(Decimal("7509.07"), "EUR"), -1) is True
        await session.commit()

    async with engine.connect() as conn:
        twin = (await conn.exec_driver_sql("SELECT balance_minor FROM accounts WHERE id = 'pot'")).scalar_one()
    assert twin == 7919611350256412
    assert (await wrong_twins(engine))[0] == {}


def test_a_restamp_of_a_table_without_money_refuses() -> None:
    """A table with no twin of its own and no followers restamps nothing: a typo, said out loud."""
    with pytest.raises(ValueError, match="no_such_table"):
        restamp_sql("no_such_table", followers=True)
