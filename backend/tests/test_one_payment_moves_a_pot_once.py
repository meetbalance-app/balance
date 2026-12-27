"""One payment moves a hand-kept balance once, whichever path hides or deletes its row (#1566).

The transfer pass moves a hand-kept account when a bank row is a transfer to it, and records which
(`moved_manual_account_id`, #1196). Hiding, merging, undoing an import and deleting gave that move
back (#1340). The other paths that take a row away did not, and each counted one payment twice on
the figure the reader is the authority on:

  * A PENDING ROW THE BANK BOOKS UNDER A NEW ID. The sync's check hid it behind its booking (#1455)
    with its move still in the pot, and the pass, which reads pending rows too, moved the pot again
    for the booking: a pot of 1000 and a pending transfer of 500 read 2000 where 1500 is right. The
    booking also took the reader's category but not "don't remember", "left out of totals" or the
    split, so the memory learned the shop from a filing the reader had said not to remember. And a
    booking the bank listed a sync before it dropped the pending row (#1606) had moved the pot
    itself, while the pending row kept its own move behind it.
  * A PENDING ROW THE BANK DROPS, hidden on its own (#1606), kept its move in the pot.
  * THE SAME CHECK, marking that booking as a statement row's copy, hid the move it took over.
  * THE DOUBLE-IMPORT REPAIR hid a copy and left its move in the pot.
  * THE FORCE RESYNC THAT CLEARS AN ACCOUNT deleted rows with their moves in the pot, and the reload
    moved the pot again for the same payments.

Each now takes the one step (`transfer_matcher.reverse_manual_balance`) or hands the move to the
row that replaces it (`transfer_matcher.hand_over_move`), and the pass never moves a pot twice from
one row. Every figure here is made up.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import duplicate_import, sync_service
from app.services.category_memory import bootstrap_from_overrides
from app.services.transfer_matcher import match_internal_transfers
from tests.sync_harness import run_sync, wire_balance

pytestmark = pytest.mark.asyncio

POT = "pot1566"
CHECKING = "chk1566"
POT_IBAN = "NL00POTS0000015660"
CHECKING_IBAN = "NL00CHKS0000015661"
#: The day the reader stated the pot's balance; every row below is dated after it, so each counts.
STATED = date(2026, 5, 1)
CREATED = datetime(2026, 1, 1, 12, 0)
#: The first day the force resync below asks the bank about again.
RELOAD_FROM = date(2026, 5, 10)

#: (booking date, signed amount, counterparty, counterparty IBAN or None)
Line = tuple[str, str, str, str | None]
TO_POT: Line = ("2026-05-20", "-500.00", "Spaarpot", POT_IBAN)
#: Booked a day later and two cents apart: a pending amount may move when it books.
TO_POT_BOOKED: Line = ("2026-05-21", "-500.02", "Spaarpot", POT_IBAN)
#: An earlier transfer, dated before the day the force resync reloads from.
EARLIER_TO_POT: Line = ("2026-05-05", "-200.00", "Spaarpot", POT_IBAN)
SHOP: Line = ("2026-05-20", "-40.00", "Bol.com", None)
SHOP_BOOKED: Line = ("2026-05-21", "-40.00", "Bol.com", None)
SPLIT = [
    {"category_id": "cat_groceries", "amount": -25.0},
    {"category_id": "cat_home", "amount": -15.0},
]


def _pot(balance: float = 1000.0) -> Account:
    return Account(
        id=POT, iban=POT_IBAN, name="Spaarpot", balance=balance, currency="EUR", is_active=True,
        is_manual=True, is_own_account=True, balance_as_of=STATED, created_at=CREATED,
    )


def _checking() -> Account:
    return Account(
        id=CHECKING, iban=CHECKING_IBAN, name="Betaalrekening", balance=0.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, created_at=CREATED,
    )


def _eb(ref: str, line: Line, *, status: str = "BOOK") -> dict:
    """One payment out as Enable Banking sends it."""
    day, amount, name, iban = line
    row: dict = {
        "entry_reference": ref,
        "status": status,
        "booking_date": day,
        "value_date": day,
        "transaction_amount": {"amount": amount.lstrip("-"), "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
        "creditor": {"name": name},
        "remittance_information": [name],
    }
    if iban:
        row["creditor_account"] = {"iban": iban}
    return row


async def _sync(db: AsyncSession, *page: dict) -> None:
    """A real sync of the linked checking account, answered by the page the test wrote."""
    account = {
        "uid": CHECKING, "id": CHECKING, "name": "Betaalrekening", "currency": "EUR",
        "cash_account_type": "CACC", "account_id": {"iban": CHECKING_IBAN},
    }
    await run_sync(db, [account], {CHECKING: wire_balance("100.00")}, pages={CHECKING: [list(page)]})


async def _force(
    db: AsyncSession, page: list[dict], *, clear: bool, from_date: date = STATED
) -> None:
    """A force resync of the checking account, answered by the rows the test wrote."""
    client = AsyncMock()
    client.get_balances.return_value = []
    client.get_transactions.return_value = page
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    sync_service._is_syncing = False
    with (
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        patch("app.services.sync_service.copy_database_aside", return_value=Path("copy.bak")),
    ):
        await sync_service.force_sync_account(
            db, session_id="s-1566", account_uid="uid-1566", from_date=from_date, clear=clear
        )


async def _pot_balance(db: AsyncSession) -> float:
    pot = await db.get(Account, POT)
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


async def _rows(db: AsyncSession) -> dict[str, Transaction]:
    result = await db.execute(select(Transaction).execution_options(populate_existing=True))
    return {row.id: row for row in result.scalars().all()}


async def _two_copies_of_one_transfer(db: AsyncSession, *, second_hidden: bool) -> None:
    """A statement imported twice: two copies of one transfer to the pot, each of which moved it
    (2000 where 1500 is right). The reader filed both under Savings before a lowered flag gave the
    pot back (#1609), so the flag is down and the move kept, and that is what puts them in the
    repair: it reads no transfer."""
    db.add_all([_checking(), _pot(balance=2000.0)])
    await db.flush()
    for txn_id, written in (
        ("imp_1566_a", datetime(2026, 6, 1, 9, 0)),
        ("imp_1566_b", datetime(2026, 6, 2, 9, 0)),
    ):
        db.add(
            Transaction(
                id=txn_id, account_id=CHECKING, booking_date=date(2026, 5, 20), amount=-500.0,
                currency="EUR", counterparty_name="Spaarpot", counterparty_iban=POT_IBAN,
                description="Naar spaarpot", created_at=written, category_id="cat_savings",
                is_manual_override=True, is_locked_by_user=True, moved_manual_account_id=POT,
                duplicate_of_id="imp_1566_a" if second_hidden and txn_id == "imp_1566_b" else None,
            )
        )
    await db.commit()


async def test_a_pending_transfer_booked_under_a_new_id_moves_the_pot_once_and_keeps_the_choices(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Through two real syncs with a pot as the target: pending first, then booked under new ids."""
    db_session.add(_pot())
    await db_session.commit()

    await _sync(db_session, _eb("p-pot", TO_POT, status="PDNG"), _eb("p-shop", SHOP, status="PDNG"))
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)

    # The reader's hand on the pending shop payment: a split, left out of the totals, and filed from
    # the selection bar, which does not remember (#1354).
    response = await client.patch(
        "/api/v1/transactions/p-shop", json={"excluded_from_reports": True, "splits": SPLIT}
    )
    assert response.status_code == 200, response.text
    response = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": ["p-shop"], "category_id": "cat_shopping", "remember": False},
    )
    assert response.status_code == 200, response.text

    await _sync(db_session, _eb("b-pot", TO_POT_BOOKED), _eb("b-shop", SHOP_BOOKED))
    rows = await _rows(db_session)
    assert rows["p-pot"].duplicate_of_id == "b-pot"
    assert rows["p-shop"].duplicate_of_id == "b-shop"
    # One payment, one move, in the booking's amount. Before: 2000.02, the pot moved twice.
    assert await _pot_balance(db_session) == pytest.approx(1500.02, abs=MONEY_EPSILON)
    assert rows["b-pot"].moved_manual_account_id == POT, "the booking carries the move"
    assert rows["p-pot"].moved_manual_account_id is None

    booked = rows["b-shop"]
    assert (booked.category_id, booked.is_manual_override) == ("cat_shopping", True)
    assert booked.memory_declined, "don't remember went with the category"
    assert booked.excluded_from_reports
    assert booked.splits == SPLIT
    learned = await bootstrap_from_overrides(db_session)
    assert learned["transactions_scanned"] == 0, "the memory learned from a filing not to remember"

    # Restoring the hidden pending row puts a row back, not a third move.
    response = await client.post(
        "/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": ["p-pot"]}
    )
    assert response.status_code == 200, response.text
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _pot_balance(db_session) == pytest.approx(1500.02, abs=MONEY_EPSILON)


async def test_a_booking_listed_beside_its_pending_row_keeps_its_own_move(
    db_session: AsyncSession,
) -> None:
    """The bank lists the booking a sync before it drops the pending row (#1606), and the pass moved
    the pot for each while both stood: two listed rows, two moves. When the pending row then goes
    behind its booking, the booking keeps the move it made and the pending row gives its own back.
    It kept it: 2000.02 where 1500.02 is right."""
    db_session.add(_pot())
    await db_session.commit()

    await _sync(db_session, _eb("p-pot", TO_POT, status="PDNG"))
    await _sync(db_session, _eb("b-pot", TO_POT_BOOKED), _eb("p-pot", TO_POT, status="PDNG"))
    assert await _pot_balance(db_session) == pytest.approx(2000.02, abs=MONEY_EPSILON)

    await _sync(db_session, _eb("b-pot", TO_POT_BOOKED))
    rows = await _rows(db_session)
    assert rows["p-pot"].duplicate_of_id == "b-pot", "replaced by the booking an earlier sync brought"
    assert await _pot_balance(db_session) == pytest.approx(1500.02, abs=MONEY_EPSILON)
    assert rows["b-pot"].moved_manual_account_id == POT, "the booking keeps the move it made"
    assert rows["p-pot"].moved_manual_account_id is None, "and the pending row carries none"


async def test_a_pending_transfer_the_bank_drops_gives_its_move_back_until_listed_again(
    db_session: AsyncSession,
) -> None:
    """A pending transfer the bank stops listing, with no booking to replace it, is hidden as its
    own survivor (#1606). It moved no money, and it gives its move back as a hidden row does: 1500
    stayed where 1000 is right. Listed again, it stands again and takes its move again."""
    db_session.add(_pot())
    await db_session.commit()
    pending = _eb("p-pot", TO_POT, status="PDNG")

    await _sync(db_session, pending)
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)

    await _sync(db_session)  # an empty listing: the bank shows it no more
    assert (await _rows(db_session))["p-pot"].duplicate_of_id == "p-pot"
    assert await _pot_balance(db_session) == pytest.approx(1000.0, abs=MONEY_EPSILON)

    await _sync(db_session, pending)
    assert (await _rows(db_session))["p-pot"].duplicate_of_id is None, "listed again: back"
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)


async def test_a_booking_marked_as_a_statement_rows_copy_gives_back_the_move_it_took_over(
    db_session: AsyncSession,
) -> None:
    """The statement's row of the payment moved the pot itself, and the booking that replaced the
    pending row took the pending row's move over. Marked as the statement row's copy, it kept that
    move on a hidden row: 2000.04 where 1500.02 is right. It gives it back, as a merge by hand does."""
    db_session.add(_pot())
    await db_session.commit()
    await _sync(db_session, _eb("p-pot", TO_POT, status="PDNG"))
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)

    # The statement's line of the same payment, two cents off the pending amount (an import's own
    # check takes a row for another only to the cent), which the pass moved the pot for as well.
    day, amount, name, iban = TO_POT_BOOKED
    db_session.add(
        Transaction(
            id="imp_1566_stmt", account_id=CHECKING, booking_date=date.fromisoformat(day),
            amount=float(amount), currency="EUR", counterparty_name=name, counterparty_iban=iban,
            description=name,
        )
    )
    await db_session.commit()
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _pot_balance(db_session) == pytest.approx(2000.02, abs=MONEY_EPSILON)

    await _sync(db_session, _eb("b-pot", TO_POT_BOOKED))
    rows = await _rows(db_session)
    assert rows["p-pot"].duplicate_of_id == "b-pot", "the booking replaced the pending row"
    assert rows["b-pot"].duplicate_of_id == "imp_1566_stmt", "and is the statement row's copy"
    assert await _pot_balance(db_session) == pytest.approx(1500.02, abs=MONEY_EPSILON)


async def test_a_row_that_already_moved_the_pot_never_moves_it_again(
    db_session: AsyncSession,
) -> None:
    """A row the reader un-marked before a lowered flag gave the pot back (#1609) kept its move with
    the flag down, and the next pass read it as a new transfer and moved the pot a second time:
    2000 where 1500 is right. The pass still reads it as a transfer, and moves nothing."""
    db_session.add_all([_checking(), _pot()])
    await db_session.flush()
    db_session.add(
        Transaction(
            id="t-pot", account_id=CHECKING, booking_date=date(2026, 5, 20), amount=-500.0,
            currency="EUR", counterparty_name="Spaarpot", counterparty_iban=POT_IBAN,
        )
    )
    await db_session.commit()
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)

    # What un-marking left before #1609: the flag down, the move still on the row.
    row = (await _rows(db_session))["t-pot"]
    assert row.moved_manual_account_id == POT
    row.is_internal_transfer = False
    await db_session.commit()

    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)
    row = (await _rows(db_session))["t-pot"]
    assert row.is_internal_transfer, "still read as a transfer"
    assert row.moved_manual_account_id == POT


async def test_a_force_resync_that_clears_the_account_moves_the_pot_once(
    db_session: AsyncSession,
) -> None:
    """The clear deleted the pending row with its move in the pot, and the reload's booking moved
    the pot again: 2200 where 1700 is right. A deleted row of the days the reload asks about again
    gives its move back first. A row dated before them keeps its move: the reload does not bring it
    back, and the payment did reach the pot (taking that one back as well read 1500)."""
    db_session.add_all([_checking(), _pot()])
    db_session.add(EnableBankingSession(session_id="s-1566", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-1566", uid="uid-1566", account_id=CHECKING, iban=CHECKING_IBAN
        )
    )
    await db_session.commit()

    await _force(
        db_session,
        [_eb("o-pot", EARLIER_TO_POT), _eb("p-pot", TO_POT, status="PDNG")],
        clear=False,
    )
    assert await _pot_balance(db_session) == pytest.approx(1700.0, abs=MONEY_EPSILON)

    await _force(db_session, [_eb("b-pot", TO_POT)], clear=True, from_date=RELOAD_FROM)
    rows = await _rows(db_session)
    # The clear deletes only the days the reload asks about again (#1706): the older row stays.
    assert "p-pot" not in rows and "o-pot" in rows, "the clear deleted the row of those days"
    assert rows["b-pot"].moved_manual_account_id == POT
    assert await _pot_balance(db_session) == pytest.approx(1700.0, abs=MONEY_EPSILON)


async def test_the_double_import_repair_gives_the_move_back_and_its_undo_puts_it_back(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """The repair hid the later copy with its move still in the pot: 2000 stayed where 1500 is
    right."""
    await _two_copies_of_one_transfer(db_session, second_hidden=False)

    repair = await duplicate_import.plan(db_session)
    assert repair.hide == {"imp_1566_b": "imp_1566_a"}
    ledger = tmp_path / duplicate_import.LEDGER_NAME
    await duplicate_import.apply(db_session, repair, ledger=ledger)
    assert await _pot_balance(db_session) == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert json.loads(ledger.read_text())["moves_taken_back"] is True

    undone = await duplicate_import.undo(db_session, ledger)
    assert undone is not None and undone.restored == 1
    assert await _pot_balance(db_session) == pytest.approx(2000.0, abs=MONEY_EPSILON)


async def test_the_undo_of_a_repair_recorded_before_the_fix_puts_no_move_back(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    """A repair run before #1566 hid its copy with the move still in the pot, so its record carries
    no "moves_taken_back", and undoing it puts nothing back: 2500 where 2000 is right."""
    await _two_copies_of_one_transfer(db_session, second_hidden=True)
    ledger = tmp_path / duplicate_import.LEDGER_NAME
    ledger.write_text(
        json.dumps(
            {"taken_at": "2026-06-03", "hidden": ["imp_1566_b"], "renamed": {}, "backup": None}
        )
    )

    undone = await duplicate_import.undo(db_session, ledger)
    assert undone is not None and undone.restored == 1
    assert await _pot_balance(db_session) == pytest.approx(2000.0, abs=MONEY_EPSILON)
