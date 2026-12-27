"""A row marked no transfer before #1609 gives its hand-kept pot the move back, once.

The transfer pass reads a bank row paid into a hand-kept pot as a transfer to it, moves the pot and
records which (`moved_manual_account_id`). Before #1609 saying the row was no transfer left that
move: a pot at 1000 read 1200 after the pass and still 1200 once the row counted as spending as
well. `scripts.fix_no_transfer_pot_moves` takes the step the three PATCH paths take since, for the
rows marked before. What has to hold:

  A DRY RUN WRITES NOTHING and takes no backup.
  IT REPAIRS EXACTLY THOSE ROWS. A real transfer keeps its move; a hidden row gave its move back
  when it was hidden; a row in another currency, into a card or typed by hand was never moved by
  the pass before the fix, so its record is left as it is. A move inside a balance stated since
  loses its record and moves nothing.
  A SECOND RUN CHANGES NOTHING.

Every figure here is made up.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from scripts import fix_no_transfer_pot_moves as tool

pytestmark = pytest.mark.asyncio

POT = "pot_fix1609"
CARD = "card_fix1609"
CHECKING = "chk_fix1609"
STATED = date(2026, 5, 1)
#: id: (amount, currency, the account it records a move on, marked a transfer, hidden, day).
ROWS: dict[str, tuple[float, str, str, bool, bool, date]] = {
    # Marked no transfer before #1609: the pot still holds its 200.
    "no-transfer": (-200.0, "EUR", POT, False, False, date(2026, 5, 10)),
    # A real transfer: its 300 belongs in the pot.
    "transfer": (-300.0, "EUR", POT, True, False, date(2026, 5, 11)),
    # Hidden, which gave its move back.
    "hidden": (-50.0, "EUR", POT, False, True, date(2026, 5, 12)),
    # Dated before the balance the reader stated, which holds it.
    "before-stated": (-70.0, "EUR", POT, False, False, date(2026, 4, 20)),
    # Dollars into a euro pot, and a payment into a card: the pass moved neither before the fix.
    "dollars": (-40.0, "USD", POT, False, False, date(2026, 5, 13)),
    "card": (-100.0, "EUR", CARD, False, False, date(2026, 5, 14)),
    # Typed by hand: the pass never moved a pot from a typed row, so its record is the backfill's.
    "manual_1609": (-60.0, "EUR", POT, False, False, date(2026, 5, 15)),
}
#: Stated 1000, then the 200 and the 300.
MOVED = 1500.0
RIGHT = 1300.0
CARD_BALANCE = -800.0


async def _ledger(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id=CHECKING, iban="NL00CHKN0000016091", name="Checking", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id=POT, iban="NL00POTN0000016092", name="Pot", balance=MOVED, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, balance_as_of=STATED,
            ),
            Account(
                id=CARD, iban="NL00CRDN0000016093", name="Card", balance=CARD_BALANCE,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", balance_as_of=STATED,
            ),
        ]
    )
    await db.flush()
    for txn_id, (amount, currency, moved, transfer, hidden, day) in ROWS.items():
        db.add(
            Transaction(
                id=txn_id, account_id=CHECKING, booking_date=day, amount=amount,
                currency=currency, counterparty_name="Pot", is_internal_transfer=transfer,
                is_manual_override=not transfer, moved_manual_account_id=moved,
                duplicate_of_id=txn_id if hidden else None,
            )
        )
    await db.commit()


async def _run(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, *argv: str, backup_to: Path | None
) -> tuple[int, list[str]]:
    """Run the script on the test session with this argv: its exit code, and the backups it asked
    for."""
    import app.core.database as db_module

    asked: list[str] = []

    def _backup(_url: str, tag: str) -> Path | None:
        asked.append(tag)
        return backup_to

    class _Ctx:
        async def __aenter__(self) -> AsyncSession:
            return db

        async def __aexit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(db_module, "AsyncSessionLocal", lambda: _Ctx())
    monkeypatch.setattr(tool, "take_repair_backup", _backup)
    monkeypatch.setattr(tool.sys, "argv", ["fix_no_transfer_pot_moves", *argv])
    return await tool.main(), asked


async def _balance(db: AsyncSession, account_id: str) -> float:
    account = await db.get(Account, account_id)
    assert account is not None
    await db.refresh(account)
    return account.balance


async def _moved(db: AsyncSession) -> dict[str, str | None]:
    rows = await db.execute(select(Transaction.id, Transaction.moved_manual_account_id))
    return dict(rows.tuples().all())


async def test_a_dry_run_writes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)
    before = await _moved(db_session)

    code, asked = await _run(db_session, monkeypatch, backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, [])
    assert not db_session.dirty
    assert await _balance(db_session, POT) == pytest.approx(MOVED, abs=MONEY_EPSILON)
    assert await _balance(db_session, CARD) == pytest.approx(CARD_BALANCE, abs=MONEY_EPSILON)
    assert await _moved(db_session) == before


async def test_apply_gives_the_pot_back_once_and_leaves_the_rest(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, ["notransferpot"])
    assert await _balance(db_session, POT) == pytest.approx(RIGHT, abs=MONEY_EPSILON), "it read 1500"
    assert await _balance(db_session, CARD) == pytest.approx(CARD_BALANCE, abs=MONEY_EPSILON)
    moved = await _moved(db_session)
    assert moved["no-transfer"] is None, "the move is given back once, and its record goes"
    assert moved["before-stated"] is None, "the stated balance holds it: only the record goes"
    assert (
        moved["transfer"], moved["hidden"], moved["dollars"], moved["card"], moved["manual_1609"]
    ) == (POT, POT, POT, CARD, POT)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, []), "nothing left to repair, so nothing to back up"
    assert await _balance(db_session, POT) == pytest.approx(RIGHT, abs=MONEY_EPSILON)
    assert await _moved(db_session) == moved
