"""A hand-kept loan never goes above zero, on the four paths that did not ask yet (#1952).

The owner's decision of 27 September 2026 (#1574): a row taken away gives back the move it made on
a hand-kept account, a row put back makes it again, and a step that would take a loan above zero
is refused. Hiding, merging, putting back, deleting and undoing an import asked. These did not:

  * AN IMPORT BRINGING BACK A ROW AN UNDONE IMPORT HID made its move again unasked. It asks now,
    once the import's own check has said which of those rows stay: a row it hides again behind
    the bank's copy makes no move, so it is no reason to refuse the file.
  * THE DOUBLE-IMPORT REPAIR AND ITS UNDO gave back and made again unasked, from the screen and
    from the command line.
  * SAYING A TRANSFER IS NONE gave the pot its move back unasked. It asks of that half alone: a
    typed row's own move is not the flag's to undo.
  * THE SYNC'S OWN STEPS cannot ask anyone. A row the sync would hide or bring back, or the force
    resync would delete, is left as it stands with its move, as the transfer pass leaves the
    balance, and the log says so.

Each case sets a loan at -100 that a row moved by -150 (or, for a row put back, would move by
+150): taking that move back, or making it again, would leave the loan at +50. Every figure here
is made up.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.schemas.account import LOAN_IN_CREDIT_CODE, LOAN_WOULD_BE_IN_CREDIT
from app.services import duplicate_import, import_task, sync_service, transfer_matcher
from app.services.same_booking import HIDDEN_BY_SYNC_KEY, LAPSED
from app.services.transfer_matcher import match_internal_transfers
from scripts import _repair_backup
from scripts import undo_duplicate_import as tool
from tests.test_import_no_duplicates import _csv, _eb, _rows, _sync, _visible

pytestmark = pytest.mark.asyncio

LOAN = "loan_1952"
LOAN_IBAN = "NL91LOAN0000019520"
UID = "acc-1952-current"
IBAN = "NL01TEST0019520001"
#: The day the reader stated the loan's balance; every row below is dated after it, so each counts.
STATED = date(2026, 5, 1)
CREATED = datetime(2026, 1, 1, 12, 0)
#: A repayment from the current account to the loan, and a payout from the loan into it.
REPAYMENT = ("2026-05-20", "-150.00", "Car loan", LOAN_IBAN)
PAYOUT = ("2026-05-20", "150.00", "Car loan", LOAN_IBAN)
#: The payout booked a day later and two cents apart: a pending amount may move when it books.
PAYOUT_BOOKED = ("2026-05-21", "150.02", "Car loan", LOAN_IBAN)


def _loan(balance: float) -> Account:
    return Account(
        id=LOAN, iban=LOAN_IBAN, name="Car loan", balance=balance, currency="EUR", is_active=True,
        is_manual=True, is_own_account=True, manual_account_kind="debt", balance_as_of=STATED,
        created_at=CREATED,
    )


async def _loan_balance(db: AsyncSession) -> float:
    db.expire_all()
    loan = await db.get(Account, LOAN)
    assert loan is not None
    return float(loan.balance)


async def _set_loan(db: AsyncSession, balance: float) -> None:
    """Repayments the reader typed since bring the loan to `balance`."""
    loan = await db.get(Account, LOAN)
    assert loan is not None
    loan.balance = balance
    await db.commit()


async def _row(db: AsyncSession, txn_id: str) -> Transaction:
    db.expire_all()
    row = await db.get(Transaction, txn_id)
    assert row is not None
    return row


def _assert_refused(response: Response) -> None:
    assert response.status_code == 422, response.text
    assert response.json()["detail"] == {"code": LOAN_IN_CREDIT_CODE, "message": LOAN_WOULD_BE_IN_CREDIT}


def _notices(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The sync's notices, one per step it left: the loan and the row, never an amount."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == transfer_matcher.logger.name and record.levelno == logging.WARNING
    ]


def _notice(txn_id: str) -> str:
    return (
        "Row and its move left as they stand (a hand-kept loan would end in credit): "
        f"account={LOAN} txn={txn_id}"
    )


# ── an import bringing back a row an undone import hid ──────────────────────────────────────────


Route = Callable[[AsyncClient, bytes], Awaitable[Response]]


async def _one_step(client: AsyncClient, payload: bytes) -> Response:
    return await client.post(
        "/api/v1/transactions/import",
        data={"account_id": UID},
        files={"file": ("loan.csv", payload, "text/csv")},
    )


async def _tokens(client: AsyncClient, payload: bytes) -> list[str]:
    preview = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        data={"target_account_id": UID},
        files={"file": ("loan.csv", payload, "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    return [row["import_token"] for row in preview.json()["rows"]]


async def _dialog(client: AsyncClient, payload: bytes) -> Response:
    return await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={"target_account_id": UID, "selected_tokens_json": json.dumps(await _tokens(client, payload))},
        files={"file": ("loan.csv", payload, "text/csv")},
    )


async def _imported_and_undone(client: AsyncClient, db: AsyncSession, route: Route) -> bytes:
    """A repayment imported (the pass books it against the loan, -250 to -100), the import undone
    (the loan gives it back, -250), and a repayment of 150 typed on the loan since (-100)."""
    db.add(_loan(-250.0))
    await db.commit()
    await _sync(db, UID, IBAN)  # linked; the bank has sent nothing yet
    statement = _csv([REPAYMENT])
    first = await route(client, statement)
    assert first.status_code == 200, first.text
    assert await _loan_balance(db) == pytest.approx(-100.0)
    undone = await client.post(f"/api/v1/transactions/import/runs/{first.json()['import_run_id']}/undo")
    assert undone.status_code == 200, undone.text
    assert await _loan_balance(db) == pytest.approx(-250.0)
    typed = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": LOAN, "booking_date": "2026-05-25", "amount": 150.0, "kind": "income"},
    )
    assert typed.status_code == 201, typed.text
    assert await _loan_balance(db) == pytest.approx(-100.0)
    return statement


@pytest.mark.parametrize("route", [_one_step, _dialog])
async def test_an_import_bringing_back_a_row_an_undo_hid_asks_the_loan(
    route: Route, client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same file again puts the repayment back, and its move would take the loan to +50."""
    statement = await _imported_and_undone(client, db_session, route)

    _assert_refused(await route(client, statement))
    await db_session.rollback()  # what the request's own session does with a refusal
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    assert await _visible(db_session, UID) == [], "the row stays hidden"


async def test_the_import_task_says_the_sentence(client: AsyncClient, db_session: AsyncSession) -> None:
    """The import dialog's task reads a refusal as its sentence, not as the code beside it."""
    statement = await _imported_and_undone(client, db_session, _dialog)
    upload = import_task.ImportFile(
        name="loan.csv", content_type="text/csv", account_id=UID,
        tokens=frozenset(await _tokens(client, statement)), path=Path("unused"),
    )
    with pytest.raises(import_task.ImportRefused) as refused:
        await txn_endpoints._commit_for_task(db_session, statement, upload, lambda _phase: None)
    assert str(refused.value) == LOAN_WOULD_BE_IN_CREDIT


async def test_a_row_the_import_hides_again_behind_the_banks_copy_asks_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Undone, then the bank sent the repayment itself, and the pass booked it against the loan
    (-100). The same file again puts the old row back and its check hides it behind the bank's
    copy (#1577): it makes no move, so it refuses nothing, and the loan stays at -100."""
    db_session.add(_loan(-250.0))
    await db_session.commit()
    await _sync(db_session, UID, IBAN)
    statement = _csv([REPAYMENT])
    first = await _one_step(client, statement)
    assert first.status_code == 200, first.text
    undone = await client.post(f"/api/v1/transactions/import/runs/{first.json()['import_run_id']}/undo")
    assert undone.status_code == 200, undone.text
    await _sync(db_session, UID, IBAN, [_eb("b-repay", REPAYMENT)])
    assert await _loan_balance(db_session) == pytest.approx(-100.0)

    again = await _one_step(client, statement)
    assert again.status_code == 200, again.text
    assert again.json()["marked_duplicate"] == 1
    assert [row.id for row in await _visible(db_session, UID)] == ["b-repay"]
    assert await _loan_balance(db_session) == pytest.approx(-100.0)


# ── the double-import repair and its undo ───────────────────────────────────────────────────────


@pytest.fixture
def _ledger_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The run record and the backup inside the test's own directory, for both readers."""
    monkeypatch.setattr(_repair_backup, "repair_backup_dir", lambda _url: tmp_path)
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")
    monkeypatch.setattr(tool, "repair_backup_dir", lambda _url: tmp_path)
    monkeypatch.setattr(tool, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")
    return tmp_path


async def _two_copies(db: AsyncSession, amount: float, *, second_hidden: bool) -> None:
    """A statement imported twice: two copies of one movement with the loan, each of which moved
    it. The reader filed both by hand before a lowered flag gave the move back (#1609), so the flag
    is down and the move kept, and that is what puts them in the repair: it reads no transfer."""
    db.add_all([
        Account(id=UID, iban=IBAN, name="Current", balance=0.0, currency="EUR", is_active=True,
                is_manual=False, is_own_account=True, created_at=CREATED),
        _loan(-100.0),
    ])
    await db.flush()
    for txn_id, written in (
        ("imp_1952_a", datetime(2026, 6, 1, 9, 0)),
        ("imp_1952_b", datetime(2026, 6, 2, 9, 0)),
    ):
        db.add(
            Transaction(
                id=txn_id, account_id=UID, booking_date=date(2026, 5, 20), amount=amount,
                currency="EUR", counterparty_name="Car loan", counterparty_iban=LOAN_IBAN,
                description="Car loan", created_at=written, category_id="cat_income",
                is_manual_override=True, is_locked_by_user=True, moved_manual_account_id=LOAN,
                moved_manual_minor_units=round(amount * 100),
                duplicate_of_id="imp_1952_a" if second_hidden and txn_id == "imp_1952_b" else None,
            )
        )
    await db.commit()


async def test_the_double_import_repair_asks_the_loan(
    client: AsyncClient, db_session: AsyncSession, _ledger_here: Path
) -> None:
    """Two copies of a payout of 150 from the loan: hiding the second gives the loan 150 back."""
    await _two_copies(db_session, 150.0, second_hidden=False)
    assert (await duplicate_import.plan(db_session)).hide == {"imp_1952_b": "imp_1952_a"}

    _assert_refused(await client.post("/api/v1/duplicate-import/repair"))
    await db_session.rollback()
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    assert (await _row(db_session, "imp_1952_b")).duplicate_of_id is None
    assert not (_ledger_here / duplicate_import.LEDGER_NAME).exists(), "no record of a repair"


def _record(ledger: Path) -> None:
    ledger.write_text(
        json.dumps(
            {"taken_at": "2026-06-03", "hidden": ["imp_1952_b"], "renamed": {}, "backup": None,
             "moves_taken_back": True}
        )
    )


async def test_the_undo_of_a_double_import_repair_asks_the_loan(
    client: AsyncClient, db_session: AsyncSession, _ledger_here: Path
) -> None:
    """A repayment of 150 copied twice, the second hidden by a repair that gave its move back:
    putting it back makes the move again."""
    await _two_copies(db_session, -150.0, second_hidden=True)
    ledger = _ledger_here / duplicate_import.LEDGER_NAME
    _record(ledger)

    _assert_refused(await client.post("/api/v1/duplicate-import/undo"))
    await db_session.rollback()
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    assert (await _row(db_session, "imp_1952_b")).duplicate_of_id == "imp_1952_a"
    assert ledger.exists(), "the record stays, so the undo can be asked again"


async def _cli(
    session: AsyncSession, monkeypatch: pytest.MonkeyPatch, *argv: str
) -> int:
    monkeypatch.setattr(tool.sys, "argv", ["undo_duplicate_import", *argv])

    class _Ctx:
        async def __aenter__(self) -> AsyncSession:
            return session

        async def __aexit__(self, *_: object) -> None:
            await session.rollback()  # what closing the command's own session does

    import app.core.database as db_module

    monkeypatch.setattr(db_module, "AsyncSessionLocal", lambda: _Ctx())
    return await tool.main()


@pytest.mark.parametrize(("amount", "argv"), [(150.0, "--apply"), (-150.0, "--undo")])
async def test_the_command_line_repair_and_undo_ask_the_loan(
    amount: float, argv: str, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str], _ledger_here: Path,
) -> None:
    """The command line's face of the same repair says the sentence and changes nothing."""
    await _two_copies(db_session, amount, second_hidden=argv == "--undo")
    if argv == "--undo":
        _record(_ledger_here / duplicate_import.LEDGER_NAME)

    assert await _cli(db_session, monkeypatch, argv) == 1
    assert LOAN_WOULD_BE_IN_CREDIT in capsys.readouterr().out
    assert await _loan_balance(db_session) == pytest.approx(-100.0)


# ── saying a transfer is none ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("body", [{"is_internal_transfer": False}, {"category_id": "cat_groceries"}])
async def test_saying_a_transfer_is_none_asks_the_loan(
    body: dict, client: AsyncClient, db_session: AsyncSession
) -> None:
    """A payout of 150 the pass booked against the loan: lowering the flag, by the field or by a
    real category, gives the loan its 150 back (#1609)."""
    db_session.add_all([
        Account(id=UID, iban=IBAN, name="Current", balance=0.0, currency="EUR", is_active=True,
                is_manual=False, is_own_account=True, created_at=CREATED),
        _loan(-100.0),
    ])
    await db_session.flush()
    db_session.add(
        Transaction(
            id="t_1952_out", account_id=UID, booking_date=date(2026, 5, 20), amount=150.0,
            currency="EUR", counterparty_name="Car loan", counterparty_iban=LOAN_IBAN,
            is_internal_transfer=True, category_id="cat_internal", moved_manual_account_id=LOAN,
            moved_manual_minor_units=15000,
        )
    )
    await db_session.commit()

    _assert_refused(await client.patch("/api/v1/transactions/t_1952_out", json=body))
    await db_session.rollback()
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    row = await _row(db_session, "t_1952_out")
    assert (row.is_internal_transfer, row.moved_manual_account_id) == (True, LOAN)


async def test_a_typed_row_said_to_be_no_transfer_asks_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The flag gives back only the pot's half: a debit of 150 typed on the loan keeps its own move,
    so lowering its flag moves nothing and is not refused."""
    db_session.add(_loan(-100.0))
    await db_session.flush()
    db_session.add(
        Transaction(
            id="manual_1952_debit", account_id=LOAN, booking_date=date(2026, 5, 20), amount=-150.0,
            currency="EUR", counterparty_name="Car loan", is_internal_transfer=True,
            category_id="cat_internal",
        )
    )
    await db_session.commit()

    lowered = await client.patch("/api/v1/transactions/manual_1952_debit", json={"is_internal_transfer": False})
    assert lowered.status_code == 200, lowered.text
    assert await _loan_balance(db_session) == pytest.approx(-100.0)


# ── the sync's own steps ────────────────────────────────────────────────────────────────────────


async def test_a_pending_row_the_bank_drops_stays_while_its_move_back_would_lift_the_loan(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A pending payout the bank stops listing is hidden and gives its move back (#1606, #1566).
    Here that would take the loan from -100 to +50: it stays as it stands, and the log says so."""
    db_session.add(_loan(-250.0))
    await db_session.commit()
    await _sync(db_session, UID, IBAN, [_eb("p-out", PAYOUT, status="PDNG")])
    assert await _loan_balance(db_session) == pytest.approx(-400.0)
    await _set_loan(db_session, -100.0)

    with caplog.at_level(logging.WARNING, logger=transfer_matcher.logger.name):
        await _sync(db_session, UID, IBAN)  # an empty listing: the bank shows it no more
    assert (await _row(db_session, "p-out")).duplicate_of_id is None
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    assert _notices(caplog) == [_notice("p-out")]


async def test_a_row_the_sync_hid_stays_hidden_while_its_move_would_lift_the_loan(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A pending repayment the bank dropped gave its move back (-100 to -250); listed again, it
    would make it again. With 150 typed on the loan since, that takes it to +50: the row stays
    hidden, still as one the sync hid, and the log says so. The next run asks again: with the loan
    at -300 by then, the row stands and makes its move, -150."""
    db_session.add(_loan(-250.0))
    await db_session.commit()
    pending = _eb("p-in", REPAYMENT, status="PDNG")
    await _sync(db_session, UID, IBAN, [pending])
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    await _sync(db_session, UID, IBAN)
    assert (await _row(db_session, "p-in")).duplicate_of_id == "p-in"
    assert await _loan_balance(db_session) == pytest.approx(-250.0)
    await _set_loan(db_session, -100.0)

    with caplog.at_level(logging.WARNING, logger=transfer_matcher.logger.name):
        await _sync(db_session, UID, IBAN, [pending])
    row = await _row(db_session, "p-in")
    assert row.duplicate_of_id == "p-in"
    assert row.raw_payload["_balance_sync_context"][HIDDEN_BY_SYNC_KEY] == LAPSED
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    assert _notices(caplog) == [_notice("p-in")]

    await _set_loan(db_session, -300.0)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=transfer_matcher.logger.name):
        await _sync(db_session, UID, IBAN, [pending])
    row = await _row(db_session, "p-in")
    assert row.duplicate_of_id is None
    assert HIDDEN_BY_SYNC_KEY not in row.raw_payload["_balance_sync_context"]
    assert await _loan_balance(db_session) == pytest.approx(-150.0)
    assert _notices(caplog) == []


async def test_a_booking_stays_beside_the_statement_row_while_its_move_back_would_lift_the_loan(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The booking that replaced a pending payout took its move over, and the check then marks it
    as the statement row's copy, which gives that move back (#1566): +50.02 from -100. It stays
    visible beside the statement row, and the log says so."""
    db_session.add(_loan(-250.0))
    await db_session.commit()
    await _sync(db_session, UID, IBAN, [_eb("p-out", PAYOUT, status="PDNG")])
    day, amount, name, iban = PAYOUT_BOOKED
    db_session.add(
        Transaction(
            id="imp_1952_stmt", account_id=UID, booking_date=date.fromisoformat(day),
            amount=float(amount), currency="EUR", counterparty_name=name, counterparty_iban=iban,
            description=name,
        )
    )
    await db_session.commit()
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _loan_balance(db_session) == pytest.approx(-550.02)
    await _set_loan(db_session, -100.0)

    with caplog.at_level(logging.WARNING, logger=transfer_matcher.logger.name):
        await _sync(db_session, UID, IBAN, [_eb("b-out", PAYOUT_BOOKED)])
    rows = {row.id: row for row in await _rows(db_session, UID)}
    assert rows["p-out"].duplicate_of_id == "b-out", "the booking replaced the pending row"
    assert rows["b-out"].duplicate_of_id is None
    assert await _loan_balance(db_session) == pytest.approx(-100.02)
    assert _notices(caplog) == [_notice("b-out")]


@pytest.mark.parametrize("filed_as_no_transfer", [False, True])
async def test_a_pending_row_stays_beside_its_booking_while_its_move_back_would_lift_the_loan(
    filed_as_no_transfer: bool,
    client: AsyncClient,
    db_session: AsyncSession,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A pending payout replaced by its booking gives its move back when the booking keeps one of
    its own (#1606) or was filed as no transfer (#1742). From -100 that is +50: the pending row
    stays as it stands, and the log says so."""
    db_session.add(_loan(-250.0))
    await db_session.commit()
    pending = _eb("p-out", PAYOUT, status="PDNG")
    await _sync(db_session, UID, IBAN, [pending])
    await _sync(db_session, UID, IBAN, [_eb("b-out", PAYOUT_BOOKED), pending])
    assert await _loan_balance(db_session) == pytest.approx(-550.02)
    if filed_as_no_transfer:
        filed = await client.patch("/api/v1/transactions/b-out", json={"is_internal_transfer": False})
        assert filed.status_code == 200, filed.text
    await _set_loan(db_session, -100.0)

    with caplog.at_level(logging.WARNING, logger=transfer_matcher.logger.name):
        await _sync(db_session, UID, IBAN, [_eb("b-out", PAYOUT_BOOKED)])
    assert (await _row(db_session, "p-out")).duplicate_of_id is None
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    assert _notices(caplog) == [_notice("p-out")]


async def test_a_force_resync_keeps_a_row_whose_move_back_would_lift_the_loan(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The clear deletes the rows of the days it asks the bank about again, each giving its move
    back first (#1566). A pending payout's would take the loan from -100 to +50: the row is kept
    with its move, and the log says so."""
    db_session.add_all([
        Account(id=UID, iban=IBAN, name="Current", balance=0.0, currency="EUR", is_active=True,
                is_manual=False, is_own_account=True, created_at=CREATED),
        _loan(-250.0),
        EnableBankingSession(session_id="s-1952", authorized=True, closed=False),
    ])
    db_session.add(
        EnableBankingSessionAccount(session_id="s-1952", uid="uid-1952", account_id=UID, iban=IBAN)
    )
    await db_session.commit()

    async def force(page: list[dict], *, clear: bool) -> None:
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
                db_session, session_id="s-1952", account_uid="uid-1952", from_date=STATED, clear=clear
            )

    await force([_eb("p-out", PAYOUT, status="PDNG")], clear=False)
    assert await _loan_balance(db_session) == pytest.approx(-400.0)
    await _set_loan(db_session, -100.0)

    with caplog.at_level(logging.WARNING, logger=transfer_matcher.logger.name):
        await force([], clear=True)
    kept = (
        await db_session.execute(select(Transaction).where(Transaction.id == "p-out"))
    ).scalar_one_or_none()
    assert kept is not None and kept.moved_manual_account_id == LOAN
    assert kept.duplicate_of_id is None
    assert await _loan_balance(db_session) == pytest.approx(-100.0)
    # Two steps left it: the clear, and the check after the reload, which would hide the pending
    # row the bank no longer lists.
    assert _notices(caplog) == [_notice("p-out")] * 2
