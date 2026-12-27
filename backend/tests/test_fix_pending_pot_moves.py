"""A pending transfer the sync hid before #1566 gives its hand-kept pot the move back, once.

Before #1566 the sync hid a pending row behind the booking that replaced it (#1455) with its move
still in a hand-kept pot, and the transfer pass moved the pot again for the booking: a pot of 1000
and a transfer of 500 read 2000. A pending row the reader had marked no transfer before #1609 kept
its move there too, while its booking took the mark over. `scripts.fix_pending_pot_moves` gives
the pending row's move back. What has to hold:

  A DRY RUN WRITES NOTHING and takes no backup, and lists the rows the clock places with the sync.
  IT REPAIRS ONLY THE ROWS THE READER NAMES, AND ONLY AMONG THOSE (#1978). A pending row the reader
  merged into its booking by hand looks the same in every column, but the merge gave its move back
  (#1340). The clock rules some out: merged half a minute after the sync, it changed after the pass
  moved the booking; merged an hour later, it changed long after the booking was written. It cannot
  rule out one merged within minutes of the sync whose booking changed after it (a note, say), and
  repaired on the clock alone that row gave its move back twice. A pending row still marked a
  transfer whose booking moved nothing moved the pot once. None of them is repaired unless named,
  and a row the clock rules out is not repaired even when named.
  A SECOND RUN CHANGES NOTHING.
  A MOVE INSIDE A BALANCE STATED SINCE STAYS: only the record goes.
  WITHOUT A BACKUP IT CHANGES NOTHING.

Every figure here is made up.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.transaction import Transaction
from scripts import fix_pending_pot_moves as tool

pytestmark = pytest.mark.asyncio

POT = "pot_fix1566"
POT_IBAN = "NL00POTF0000015660"
CHECKING = "chk_fix1566"
STATED = date(2026, 9, 1)
#: When the sync wrote the first booking; each case is a day after the one before.
WRITTEN = datetime(2026, 9, 25, 7, 0, 0)
#: case: (amount, the pending row still marked a transfer, the pass moved the pot for the booking
#: too, how long after the booking was written the pending row last changed, and the booking).
CASES: dict[str, tuple[float, bool, bool, timedelta, timedelta]] = {
    # The sync hid it in the write that stored the booking, and the pass then moved the pot again.
    "doubled": (-500.0, True, True, timedelta(seconds=4), timedelta(seconds=9)),
    # Merged by hand half a minute after the sync, after the pass had moved the booking.
    "merged-soon": (-300.0, True, True, timedelta(seconds=30), timedelta(seconds=9)),
    # Merged by hand an hour later; the booking changed after that (a note, say).
    "merged-later": (-100.0, True, True, timedelta(hours=1), timedelta(hours=2)),
    # Merged by hand two minutes after the sync, the booking changed after that: the clock places
    # it with the sync's hides, and only the reader can tell it apart.
    "merged-close": (-250.0, True, True, timedelta(minutes=2), timedelta(hours=1)),
    # The booking was filed by hand, so the pass moved nothing for it: the pot moved once.
    "booked-by-hand": (-200.0, True, False, timedelta(seconds=4), timedelta(seconds=9)),
    # Marked no transfer while pending, before #1609; the booking took the mark over, and the sync
    # hid the pending row with its move still in the pot.
    "no-transfer": (-150.0, False, False, timedelta(seconds=4), timedelta(seconds=9)),
}
#: Stated 1000, then 500 twice and one move for each of the other five.
BEFORE = 3000.0
RIGHT = 2350.0
#: The rows the sync hid, as the reader names them after the dry run.
NAMED = ("p-doubled", "p-no-transfer")


async def _ledger(db: AsyncSession, *, stated: date = STATED) -> None:
    db.add_all(
        [
            Account(
                id=CHECKING, iban="NL00CHKF0000015661", name="Checking", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
            Account(
                id=POT, iban=POT_IBAN, name="Pot", balance=BEFORE, currency="EUR",
                is_active=True, is_manual=True, is_own_account=True, balance_as_of=stated,
            ),
        ]
    )
    await db.flush()
    for n, (case, row) in enumerate(CASES.items()):
        amount, pending_transfer, booking_moved, pending_changed, booking_changed = row
        written = WRITTEN + timedelta(days=n)
        day = date(2026, 9, 20) + timedelta(days=n)
        common = {
            "account_id": CHECKING, "amount": amount, "currency": "EUR",
            "counterparty_name": "Pot", "counterparty_iban": POT_IBAN,
        }
        db.add(
            Transaction(
                id=f"b-{case}", booking_date=day + timedelta(days=1),
                raw_payload={"status": "BOOK"}, is_internal_transfer=booking_moved,
                is_manual_override=not booking_moved,
                moved_manual_account_id=POT if booking_moved else None,
                created_at=written, updated_at=written + booking_changed, **common,
            )
        )
        await db.flush()  # the pending row points at it
        db.add(
            Transaction(
                id=f"p-{case}", booking_date=day, raw_payload={"status": "PDNG"},
                is_internal_transfer=pending_transfer, is_manual_override=not pending_transfer,
                moved_manual_account_id=POT, duplicate_of_id=f"b-{case}",
                created_at=written - timedelta(days=1), updated_at=written + pending_changed,
                **common,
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
    monkeypatch.setattr(tool.sys, "argv", ["fix_pending_pot_moves", *argv])
    return await tool.main(), asked


async def _pot(db: AsyncSession) -> float:
    pot = await db.get(Account, POT)
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


async def _moved(db: AsyncSession) -> dict[str, str | None]:
    rows = await db.execute(select(Transaction.id, Transaction.moved_manual_account_id))
    return dict(rows.tuples().all())


async def test_a_dry_run_writes_nothing_and_lists_what_the_clock_places(
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await _ledger(db_session)
    before = await _moved(db_session)

    code, asked = await _run(db_session, monkeypatch, backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, [])
    assert not db_session.dirty
    assert await _pot(db_session) == pytest.approx(BEFORE, abs=MONEY_EPSILON)
    assert await _moved(db_session) == before
    listed = {line.split()[0] for line in capsys.readouterr().out.splitlines() if line.startswith("  p-")}
    assert listed == {"p-doubled", "p-no-transfer", "p-merged-close"}


async def test_apply_gives_back_the_move_of_the_rows_named_once_and_nothing_else(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    await _ledger(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", *NAMED, backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, ["pendingpot"])
    assert await _pot(db_session) == pytest.approx(RIGHT, abs=MONEY_EPSILON), "650 still in the pot"
    moved = await _moved(db_session)
    assert (moved["p-doubled"], moved["p-no-transfer"]) == (None, None), "their moves are back"
    assert moved["b-doubled"] == POT, "the booking keeps the one move"
    for case in ("merged-soon", "merged-later", "merged-close", "booked-by-hand"):
        assert moved[f"p-{case}"] == POT, case

    code, asked = await _run(db_session, monkeypatch, "--apply", *NAMED, backup_to=tmp_path / "copy.db")

    assert (code, asked) == (0, []), "nothing named is left to repair, so nothing to back up"
    assert await _pot(db_session) == pytest.approx(RIGHT, abs=MONEY_EPSILON)
    assert await _moved(db_session) == moved


async def test_a_hand_merge_is_never_repaired_on_the_clock_alone(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`--apply` without names repairs nothing, and a row the clock rules out is left alone even
    when the reader names it: merged by hand, its move is already back in the pot."""
    await _ledger(db_session)
    before = await _moved(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", backup_to=tmp_path / "copy.db")

    assert (code, asked) == (2, [])
    assert await _pot(db_session) == pytest.approx(BEFORE, abs=MONEY_EPSILON)
    assert await _moved(db_session) == before

    code, asked = await _run(
        db_session, monkeypatch, "--apply", "p-merged-soon", "p-booked-by-hand",
        backup_to=tmp_path / "copy.db",
    )

    assert (code, asked) == (0, [])
    assert await _pot(db_session) == pytest.approx(BEFORE, abs=MONEY_EPSILON)
    assert await _moved(db_session) == before


async def test_a_move_inside_a_balance_stated_since_only_loses_its_record(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The reader restated the pot after every one of these transfers: the figure they typed holds
    the truth, so the pot stays and only the pending row's record goes, as the hand-over leaves it."""
    await _ledger(db_session, stated=date(2026, 9, 30))

    code, _asked = await _run(db_session, monkeypatch, "--apply", *NAMED, backup_to=tmp_path / "copy.db")

    assert code == 0
    assert await _pot(db_session) == pytest.approx(BEFORE, abs=MONEY_EPSILON)
    moved = await _moved(db_session)
    assert (moved["p-doubled"], moved["p-no-transfer"]) == (None, None)
    assert moved["p-merged-close"] == POT


async def test_without_a_backup_it_changes_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session)

    code, asked = await _run(db_session, monkeypatch, "--apply", *NAMED, backup_to=None)

    assert (code, asked) == (1, ["pendingpot"])
    assert not db_session.dirty
    assert await _pot(db_session) == pytest.approx(BEFORE, abs=MONEY_EPSILON)
    assert (await _moved(db_session))["p-doubled"] == POT
