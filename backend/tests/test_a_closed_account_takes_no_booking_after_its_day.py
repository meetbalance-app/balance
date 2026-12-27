"""A closed account takes no booking dated after its closing day (#2172, item 3; #1078).

`closed_on` is the last day an account was open: a booking after it is shown in the transaction
list and counted in no figure. Neither a statement import nor a row typed by hand read the day, so
both put such bookings on a closed account without a word. Now the form's create is refused with
409, as is a re-type that moves a row there; an import leaves those rows out and names them: the
reviewed import by their statement lines, the one-step route among its row errors. A booking on the
closing day itself is taken, and an open account is untouched.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import task_queue
from tests.test_transactions_import import _CAMT053_SAMPLE, _MT940_SAMPLE

pytestmark = pytest.mark.asyncio

CLOSED_ON = date(2026, 5, 15)
_MANUAL = "/api/v1/transactions/manual"
_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_COMMIT = "/api/v1/transactions/import/bank/commit"
_ONE_STEP = "/api/v1/transactions/import"
# One row on the closing day, one the day after: the CAMT.053 and MT940 samples' two days too.
_CSV = "booking_date,amount,description\n2026-05-15,-12.50,Coffee\n2026-05-16,-7.25,Lunch\n"


async def _account(db: AsyncSession, account_id: str, *, closed_on: date | None = CLOSED_ON) -> None:
    db.add(
        Account(
            id=account_id,
            iban="NL01BANK0123456789" if account_id == "acc_closed" else f"MANUAL-{account_id}",
            name=account_id,
            balance=100.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            is_own_account=True,
            manual_account_kind="checking",
            closed_on=closed_on,
        )
    )
    await db.commit()


async def _days(db: AsyncSession, account_id: str) -> list[date]:
    db.expire_all()
    rows = await db.execute(select(Transaction.booking_date).where(Transaction.account_id == account_id))
    return sorted(rows.scalars().all())


async def _balance(db: AsyncSession, account_id: str) -> float:
    db.expire_all()
    account = await db.get(Account, account_id)
    assert account is not None
    return account.balance


async def _type(client: AsyncClient, account_id: str, day: str) -> object:
    return await client.post(
        _MANUAL,
        json={"account_id": account_id, "booking_date": day, "amount": 25.0, "kind": "expense"},
    )


# ── A row typed by hand ─────────────────────────────────────────────────────────


async def test_a_row_typed_after_the_closing_day_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session, "acc_closed")
    resp = await _type(client, "acc_closed", "2026-05-16")
    assert resp.status_code == 409, resp.text
    assert "closing day" in resp.json()["detail"]
    assert await _days(db_session, "acc_closed") == []
    assert await _balance(db_session, "acc_closed") == pytest.approx(100.0)


async def test_a_row_typed_on_the_closing_day_is_taken(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session, "acc_closed")
    resp = await _type(client, "acc_closed", "2026-05-15")
    assert resp.status_code == 201, resp.text
    assert await _balance(db_session, "acc_closed") == pytest.approx(75.0)


async def test_a_retype_that_moves_a_row_past_the_closing_day_is_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The re-type's date and its move to another account, each checked as the create is."""
    await _account(db_session, "acc_closed")
    await _account(db_session, "acc_open", closed_on=None)
    typed = await _type(client, "acc_closed", "2026-05-14")
    assert typed.status_code == 201, typed.text
    row_id = typed.json()["id"]

    later = await client.patch(f"/api/v1/transactions/{row_id}", json={"booking_date": "2026-05-16"})
    assert later.status_code == 409, later.text
    assert await _days(db_session, "acc_closed") == [date(2026, 5, 14)]

    elsewhere = await _type(client, "acc_open", "2026-05-20")
    assert elsewhere.status_code == 201, elsewhere.text
    moved = await client.patch(
        f"/api/v1/transactions/{elsewhere.json()['id']}", json={"account_id": "acc_closed"}
    )
    assert moved.status_code == 409, moved.text
    assert await _days(db_session, "acc_open") == [date(2026, 5, 20)]
    assert await _balance(db_session, "acc_closed") == pytest.approx(75.0)
    assert await _balance(db_session, "acc_open") == pytest.approx(75.0)


async def test_a_row_already_past_the_closing_day_keeps_its_other_edits(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row typed before the account was closed on an earlier day stays editable: only a change
    of its date or its account is checked, so the form sending the day it already had passes."""
    await _account(db_session, "acc_closed", closed_on=None)
    typed = await _type(client, "acc_closed", "2026-05-16")
    assert typed.status_code == 201, typed.text
    account = await db_session.get(Account, "acc_closed")
    assert account is not None
    account.closed_on = CLOSED_ON
    await db_session.commit()

    resp = await client.patch(
        f"/api/v1/transactions/{typed.json()['id']}",
        json={"booking_date": "2026-05-16", "description": "Market"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["description"] == "Market"


# ── A statement import ──────────────────────────────────────────────────────────


async def test_the_reviewed_import_leaves_out_and_names_the_rows_after_the_closing_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session, "acc_closed")
    files = {"file": ("export.csv", _CSV.encode("utf-8"), "text/csv")}
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_closed"}, files=files)
    assert preflight.status_code == 200, preflight.text
    rows = preflight.json()["rows"]
    late = [row["line_number"] for row in rows if row["booking_date"] == "2026-05-16"]
    assert len(late) == 1
    commit = await client.post(
        _COMMIT,
        data={
            "target_account_id": "acc_closed",
            "selected_tokens_json": json.dumps([row["import_token"] for row in rows]),
        },
        files=files,
    )
    assert commit.status_code == 200, commit.text
    body = commit.json()
    assert body["imported"] == 1
    assert body["after_closing_day"] == 1
    assert body["after_closing_day_lines"] == late
    assert await _days(db_session, "acc_closed") == [CLOSED_ON]


async def test_the_reviewed_import_into_an_open_account_names_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _account(db_session, "acc_closed", closed_on=None)
    files = {"file": ("export.csv", _CSV.encode("utf-8"), "text/csv")}
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_closed"}, files=files)
    tokens = [row["import_token"] for row in preflight.json()["rows"]]
    commit = await client.post(
        _COMMIT,
        data={"target_account_id": "acc_closed", "selected_tokens_json": json.dumps(tokens)},
        files=files,
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == 2
    assert commit.json()["after_closing_day"] == 0
    assert commit.json()["after_closing_day_lines"] == []


async def test_the_import_task_adds_up_the_rows_after_the_closing_day(
    client: AsyncClient, db_session: AsyncSession, own_session: None
) -> None:
    """The dialog's way in, `/import/bank/start`: the task's totals carry the count it shows."""
    task_queue.reset_for_tests()
    await _account(db_session, "acc_closed")
    files = {"file": ("export.csv", _CSV.encode("utf-8"), "text/csv")}
    preflight = await client.post(_PREFLIGHT, data={"target_account_id": "acc_closed"}, files=files)
    tokens = [row["import_token"] for row in preflight.json()["rows"]]
    started = await client.post(
        "/api/v1/transactions/import/bank/start",
        files=[("files", ("export.csv", _CSV.encode("utf-8"), "text/csv"))],
        data={"plan_json": json.dumps([{"target_account_id": "acc_closed", "selected_tokens": tokens}])},
    )
    assert started.status_code == 202, started.text
    for _ in range(500):
        task = task_queue.current("import")
        if task is not None and task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task is not None and task.status == "done", task and task.error
    assert task.result["imported"] == 1
    assert task.result["after_closing_day"] == 1
    task_queue.reset_for_tests()


@pytest.mark.parametrize(
    ("name", "text", "media_type"),
    [
        ("import.csv", _CSV, "text/csv"),
        ("statement.xml", _CAMT053_SAMPLE, "application/xml"),
        ("statement.sta", _MT940_SAMPLE, "application/octet-stream"),
    ],
    ids=["csv", "camt053", "mt940"],
)
async def test_the_one_step_import_names_the_row_after_the_closing_day_among_its_errors(
    client: AsyncClient, db_session: AsyncSession, name: str, text: str, media_type: str
) -> None:
    await _account(db_session, "acc_closed")
    resp = await client.post(
        _ONE_STEP,
        data={"account_id": "acc_closed"},
        files={"file": (name, text.encode("utf-8"), media_type)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["imported"] == 1
    assert body["total_rows"] == 2
    assert len(body["errors"]) == 1
    assert "closing day" in body["errors"][0]["message"]
    assert await _days(db_session, "acc_closed") == [CLOSED_ON]
