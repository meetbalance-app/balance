"""A row marked a transfer on an own account's name beside a stranger's IBAN loses the mark (#1654).

Before #1625 the transfer pass read a counterparty name that exactly one own account carries as a
transfer to it, also when the bank sent a counterparty IBAN no own account holds. Since then it
reads the name only without an IBAN, and it does not lower a flag an earlier run raised that way.
`scripts.fix_external_iban_transfers` takes those marks off. What has to hold:

  A DRY RUN WRITES NOTHING, takes no backup and prints counts only.
  WITHOUT A BACKUP IT CHANGES NOTHING.
  --APPLY TAKES THE MARK OFF EXACTLY THOSE ROWS, and not off a row the reader marked, a paired row,
  a row naming or moving an account kept by hand, a row whose IBAN is an own account's (a closed
  one too) or a card's settlement IBAN, a row without an IBAN, a row naming no own account or its
  own account, or a hidden row.
  A SECOND --APPLY CHANGES NOTHING, and --UNDO PUTS BACK EXACTLY WHAT IT TOOK OFF, leaving a row
  the reader has filed by hand since.
  THE RULE AGREES: a matcher run after the repair leaves those rows spending.

Every name and figure here is made up.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers
from scripts import fix_external_iban_transfers as tool

pytestmark = pytest.mark.asyncio

CHECKING = "chk_1654"
SAVINGS = "sav_1654"
POT = "pot_1654"
CLOSED = "old_1654"
CARD = "card_1654"
CHECKING_IBAN = "NL01BANK0000001654"
SAVINGS_IBAN = "NL02BANK0000001654"
CLOSED_IBAN = "NL04BANK0000001654"
SETTLEMENT_IBAN = "NL06ISSU0000001654"
# Nobody in the household holds this IBAN.
STRANGER = "NL99EXTN0000001654"
DAY = date(2026, 5, 10)
PARTNER = "sav-in"
#: id: (counterparty IBAN, counterparty name, marked by the reader, the account it records a move on).
ROWS: dict[str, tuple[str | None, str, bool, str | None]] = {
    # What the repair is for: a stranger's IBAN under an own account's name, the second spelled
    # the way a bank may send it.
    "stranger": (STRANGER, "Vakantiegeld", False, None),
    "stranger-spelled": ("nl99 extn 0000 0016 54", "  VAKANTIEGELD ", False, None),
    # Marked by the reader.
    "marked": (STRANGER, "Vakantiegeld", True, None),
    # Paired with a row on the savings account (linked below).
    "paired": (STRANGER, "Vakantiegeld", False, None),
    # Naming the pot kept by hand, which the pass moved; and a row that records a move on it.
    "to-pot": (STRANGER, "Emma", False, POT),
    "moved": (STRANGER, "Vakantiegeld", False, POT),
    # No stranger's IBAN: an own account's, a closed own account's, a card's settlement IBAN.
    "own-iban": (SAVINGS_IBAN, "Vakantiegeld", False, None),
    "closed-iban": (CLOSED_IBAN, "Vakantiegeld", False, None),
    "settlement": (SETTLEMENT_IBAN, "Vakantiegeld", False, None),
    # No IBAN at all: the rule still reads the name there.
    "no-iban": (None, "Vakantiegeld", False, None),
    # A name no own account carries, and the name of the row's own account.
    "other-name": (STRANGER, "Bakker Jansen", False, None),
    "own-name": (STRANGER, "Betaalrekening", False, None),
    # Hidden as a copy of the first row.
    "hidden": (STRANGER, "Vakantiegeld", False, None),
}
LOWERED = {"stranger", "stranger-spelled"}
BEFORE = dict.fromkeys([*ROWS, PARTNER], (True, CAT_INTERNAL))
AFTER = {**BEFORE, **dict.fromkeys(LOWERED, (False, None))}


async def _ledger(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id=CHECKING, iban=CHECKING_IBAN, name="Betaalrekening", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id=SAVINGS, iban=SAVINGS_IBAN, name="Vakantiegeld", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id=POT, iban="NL03BANK0000001654", name="Emma", balance=500.0, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="savings",
            ),
            Account(
                id=CLOSED, iban=CLOSED_IBAN, name="Oude spaarrekening", balance=0.0,
                currency="EUR", is_active=False, is_manual=False, is_own_account=True,
            ),
            Account(
                id=CARD, iban="NL05CARD0000001654", name="Creditcard", balance=0.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", settlement_iban=SETTLEMENT_IBAN,
            ),
        ]
    )
    await db.flush()
    rows = {
        txn_id: Transaction(
            id=txn_id, account_id=CHECKING, booking_date=DAY, amount=-10.0 * n, currency="EUR",
            counterparty_iban=iban, counterparty_name=name, category_id=CAT_INTERNAL,
            is_internal_transfer=True, is_manual_override=marked, moved_manual_account_id=moved,
        )
        for n, (txn_id, (iban, name, marked, moved)) in enumerate(ROWS.items(), start=1)
    }
    rows[PARTNER] = Transaction(
        id=PARTNER, account_id=SAVINGS, booking_date=DAY, amount=40.0, currency="EUR",
        counterparty_iban=CHECKING_IBAN, counterparty_name="Betaalrekening",
        category_id=CAT_INTERNAL, is_internal_transfer=True,
    )
    db.add_all(rows.values())
    await db.flush()
    # The links, once both ends exist.
    rows["paired"].matched_transfer_id = PARTNER
    rows[PARTNER].matched_transfer_id = "paired"
    rows["hidden"].duplicate_of_id = "stranger"
    await db.commit()


async def _run(
    db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    *argv: str,
    record_dir: Path,
    backup: bool = True,
) -> tuple[int, list[str]]:
    """Run the script on the test session with this argv, its backup and record in `record_dir`:
    its exit code, and the backups it asked for. Without `backup` the copy cannot be taken."""
    import app.core.database as db_module

    asked: list[str] = []

    def _backup(_url: str, tag: str) -> Path | None:
        asked.append(tag)
        return record_dir / "copy.db" if backup else None

    class _Ctx:
        async def __aenter__(self) -> AsyncSession:
            return db

        async def __aexit__(self, *_: object) -> None:
            return None

    monkeypatch.setattr(db_module, "AsyncSessionLocal", lambda: _Ctx())
    monkeypatch.setattr(tool, "take_repair_backup", _backup)
    monkeypatch.setattr(tool, "repair_backup_dir", lambda _url: record_dir)
    monkeypatch.setattr(tool.sys, "argv", ["fix_external_iban_transfers", *argv])
    return await tool.main(), asked


async def _marks(db: AsyncSession) -> dict[str, tuple[bool, str | None]]:
    rows = await db.execute(
        select(Transaction.id, Transaction.is_internal_transfer, Transaction.category_id)
    )
    return {txn_id: (internal, category) for txn_id, internal, category in rows.tuples().all()}


async def test_a_dry_run_writes_nothing_and_prints_counts_only(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _ledger(db_session)

    code, asked = await _run(db_session, monkeypatch, record_dir=tmp_path)

    assert (code, asked) == (0, [])
    assert not db_session.dirty
    assert await _marks(db_session) == BEFORE
    assert not (tmp_path / tool.LEDGER_NAME).exists()
    out = capsys.readouterr().out
    # In all, paired, naming or moving the pot, and the two whose mark comes off.
    assert [int(line.rsplit(":", 1)[1]) for line in out.splitlines() if ":" in line] == [5, 1, 2, 2]
    assert not any(text in out for text in ("Vakantiegeld", "Emma", "NL99", "10.0")), out


async def test_without_a_backup_it_changes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)

    code, asked = await _run(
        db_session, monkeypatch, "--apply", record_dir=tmp_path, backup=False
    )

    assert (code, asked) == (1, ["extibantransfer"])
    assert await _marks(db_session) == BEFORE
    assert not (tmp_path / tool.LEDGER_NAME).exists()


async def test_apply_takes_the_mark_off_exactly_those_rows_and_a_second_run_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", record_dir=tmp_path)

    assert (code, asked) == (0, ["extibantransfer"])
    assert await _marks(db_session) == AFTER

    code, asked = await _run(db_session, monkeypatch, "--apply", record_dir=tmp_path)

    assert (code, asked) == (0, []), "nothing left to take off, so nothing to back up"
    assert await _marks(db_session) == AFTER


async def test_undo_puts_back_exactly_what_it_took_off(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)
    await _run(db_session, monkeypatch, "--apply", record_dir=tmp_path)
    # A second run finds nothing, and must not lose the first run's record.
    await _run(db_session, monkeypatch, "--apply", record_dir=tmp_path)

    code, _asked = await _run(db_session, monkeypatch, "--undo", record_dir=tmp_path)

    assert code == 0
    assert await _marks(db_session) == BEFORE
    assert not (tmp_path / tool.LEDGER_NAME).exists(), "the record is spent"
    code, _asked = await _run(db_session, monkeypatch, "--undo", record_dir=tmp_path)
    assert code == 1, "no record left, so nothing to undo"


async def test_undo_leaves_a_row_the_reader_filed_by_hand_since(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)
    await _run(db_session, monkeypatch, "--apply", record_dir=tmp_path)
    filed = await db_session.get(Transaction, "stranger-spelled")
    assert filed is not None
    filed.is_manual_override = True
    filed.category_id = "cat_uncategorized"
    await db_session.commit()

    code, _asked = await _run(db_session, monkeypatch, "--undo", record_dir=tmp_path)

    assert code == 0
    assert await _marks(db_session) == {
        **BEFORE, "stranger-spelled": (False, "cat_uncategorized")
    }


async def test_the_matcher_leaves_a_row_whose_mark_came_off_spending(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The rule since #1625 agrees with the repair: a run of the pass does not mark them again."""
    await _ledger(db_session)
    await _run(db_session, monkeypatch, "--apply", record_dir=tmp_path)

    await match_internal_transfers(db_session)

    marks = await _marks(db_session)
    assert {txn_id: marks[txn_id] for txn_id in LOWERED} == dict.fromkeys(LOWERED, (False, None))
