"""Undoing an import leaves standing what came after it, and bringing it back runs the check (#1577).

WHAT THIS PINS. Two ways a booking left the ledger, or came into it twice, around an undo:
  · imported, then the bank sent the same booking and hid its copy behind the imported row; the
    undo hid that row as well, and the booking was gone with both;
  · undone, then the bank sent the booking and it stood; the same file again put the old row back
    by its id, outside the check, beside the bank's: two rows.
And one the second fix walked into: a row found by its id and again by its key was put back twice
in one session that does not flush, and a hand-kept account the row had moved got its amount twice.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services.import_runs import plan_undo, stamp_import_run
from tests.test_import_no_duplicates import (
    COFFEE,
    Route,
    _csv,
    _dialog,
    _eb,
    _one_step,
    _rows,
    _sync,
    _visible,
)


async def _undo(client: AsyncClient, run_id: str) -> dict:
    response = await client.post(f"/api/v1/transactions/import/runs/{run_id}/undo")
    assert response.status_code == 200, response.text
    return response.json()


async def _balance(db: AsyncSession, account_id: str) -> float:
    db.expire_all()
    account = await db.get(Account, account_id)
    assert account is not None
    return float(account.balance)


def _txn(
    txn_id: str, *, duplicate_of_id: str | None = None, import_run_id: str | None = None
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id="acc_1577_plan",
        booking_date=date(2026, 5, 12),
        value_date=date(2026, 5, 12),
        amount=-12.34,
        currency="EUR",
        counterparty_name="Coffee Shop",
        description="Coffee Shop",
        is_internal_transfer=False,
        is_manual_override=False,
        duplicate_of_id=duplicate_of_id,
        import_run_id=import_run_id,
    )


async def test_an_undo_keeps_the_row_a_later_sync_hid_its_copy_behind(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    uid, iban = "acc-1577-linked", "NL01TEST0015770201"
    await _sync(db_session, uid, iban)  # linked; the bank has sent nothing yet
    imported = await _one_step(client, uid, "may.csv", _csv([COFFEE]), "text/csv")
    await _sync(db_session, uid, iban, [_eb("l-coffee", COFFEE)])
    rows = {row.id: row for row in await _rows(db_session, uid)}
    survivor = rows["l-coffee"].duplicate_of_id
    assert survivor is not None and survivor.startswith("imp_"), "the bank's copy hides behind the import's row"

    body = await _undo(client, imported["import_run_id"])
    assert (body["hidden"], body["kept_edited"], body["kept_linked"]) == (0, 0, 1)
    assert [row.id for row in await _visible(db_session, uid)] == [survivor], "the booking stays, once"


@pytest.mark.parametrize(
    ("route", "uid", "iban"),
    [
        (_one_step, "acc-1577-again-csv", "NL01TEST0015770301"),
        (_dialog, "acc-1577-again-dialog", "NL01TEST0015770302"),
    ],
)
async def test_undo_then_a_sync_then_the_same_file_again_ends_on_one_row(
    route: Route, uid: str, iban: str, client: AsyncClient, db_session: AsyncSession
) -> None:
    await _sync(db_session, uid, iban)  # linked; the bank has sent nothing yet
    first = await route(client, uid, "may.csv", _csv([COFFEE]), "text/csv")
    await _undo(client, first["import_run_id"])
    assert await _visible(db_session, uid) == []
    await _sync(db_session, uid, iban, [_eb("again-coffee", COFFEE)])
    assert [row.id for row in await _visible(db_session, uid)] == ["again-coffee"]

    again = await route(client, uid, "may.csv", _csv([COFFEE]), "text/csv")
    assert again["marked_duplicate"] == 1, "the row that came back went through the check"
    assert [row.id for row in await _visible(db_session, uid)] == ["again-coffee"]
    assert len(await _rows(db_session, uid)) == 2, "put back and marked, never written a third time"


async def test_a_row_found_by_its_id_and_by_its_key_is_put_back_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # The pot was made before the row's day, so the row's move counts and an undo gives it back:
    # nothing reaches back past the day a pot's balance was stated (#1566).
    db_session.add_all(
        [
            Account(
                id="acc_1577_src", iban="NL01TEST0015770401", name="Betaal", balance=0.0,
                currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking",
            ),
            Account(
                id="acc_1577_pot", iban="NL00TEST0001577001", name="Pot", balance=1000.0, currency="EUR",
                is_active=True, is_manual=True, manual_account_kind="savings",
                created_at=datetime(2026, 1, 1, 12, 0),
            ),
        ]
    )
    await db_session.commit()
    statement = _csv([("2026-05-10", "-100.00", "Pot", None)])
    first = await _one_step(client, "acc_1577_src", "pot.csv", statement, "text/csv")
    # The transfer matcher's move as it records one (#1196): the pot took the 100 this row paid.
    (row,) = await _rows(db_session, "acc_1577_src")
    row.moved_manual_account_id = "acc_1577_pot"
    pot = await db_session.get(Account, "acc_1577_pot")
    assert pot is not None
    pot.balance = 1100.0
    await db_session.commit()

    await _undo(client, first["import_run_id"])
    assert abs(await _balance(db_session, "acc_1577_pot") - 1000.0) < 0.005
    await _one_step(client, "acc_1577_src", "pot.csv", statement, "text/csv")
    assert abs(await _balance(db_session, "acc_1577_pot") - 1100.0) < 0.005, "moved once, not twice"


async def test_only_a_row_standing_outside_the_run_holds_a_row_of_it(db_session: AsyncSession) -> None:
    """The service's half. A row of the run a synced row points at is kept and counted; a row of
    the same run merged into another does not hold that one, nor does a row of an import since
    undone."""
    db_session.add(
        Account(
            id="acc_1577_plan", iban="NL01TEST0015770501", name="Betaal", balance=0.0,
            currency="EUR", is_active=True, is_manual=True, manual_account_kind="checking",
        )
    )
    await db_session.commit()
    db_session.add(
        ImportRun(
            id="run_1577_later", created_at=now_utc(), filename="later.csv",
            account_id="acc_1577_plan", source_format="csv", imported=1, undone_at=now_utc(),
        )
    )
    db_session.add_all([_txn("imp_1577_a"), _txn("imp_1577_b")])
    await db_session.commit()
    db_session.add(_txn("imp_1577_c", duplicate_of_id="imp_1577_b"))
    await db_session.commit()
    run_id = await stamp_import_run(
        db_session,
        {"imp_1577_a", "imp_1577_b", "imp_1577_c"},
        filename="may.csv",
        account_id="acc_1577_plan",
        source_format="csv",
    )
    assert run_id is not None
    await db_session.commit()
    db_session.add_all(
        [
            _txn("bank-1577-a", duplicate_of_id="imp_1577_a"),
            _txn("imp_1577_later", duplicate_of_id="imp_1577_b", import_run_id="run_1577_later"),
        ]
    )
    await db_session.commit()

    plan = await plan_undo(db_session, run_id)
    assert (plan.total, plan.kept_edited, plan.kept_linked, plan.already_hidden) == (3, 0, 1, 1)
    assert [row.id for row in plan.hide] == ["imp_1577_b"]
