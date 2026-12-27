"""An old statement's rows keyed from the app, at the duplicates screen (#1546).

WHAT THIS PINS. Rows imported before #849 carry no re-import key, so importing the same statement
again showed its lines as possible duplicates rather than as already imported. The key could only
be written by `scripts.stamp_source_line_hashes`, and the owner's decision of 25 September 2026 is
that nobody runs a script: the app does it, with the script's rules. The issue's "done when", last
line: the screen shows the counts first; after the confirmation those rows carry a key and a
re-import of the file is "already imported"; a group whose counts disagree gets no key.

HOW EACH FAILS WITHOUT THE CHANGE. Both routes are new: every request below answers the framework's
404 "Not Found" where it expects 200, 409, or the route's own "Account not found." (measured on the
base tree: all five red).

The ledger and the statement are `test_stamp_source_line_hashes.py`'s: the state every install was
in before #849, and an ABN AMRO text statement of two lines.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.services.database_backup import NoRoomForCopy
from scripts import _repair_backup
from tests.test_stamp_source_line_hashes import STATEMENT, _ledger_from_before_the_key

pytestmark = pytest.mark.asyncio


def _file() -> dict[str, tuple[str, bytes, str]]:
    return {"file": ("afschrift.txt", STATEMENT.encode(), "text/plain")}


async def _keys(db: AsyncSession, account_id: str) -> list[str | None]:
    result = await db.execute(
        select(Transaction.source_line_hash)
        .where(Transaction.account_id == account_id)
        .order_by(Transaction.id)
        .execution_options(populate_existing=True)
    )
    return list(result.scalars().all())


@pytest.fixture
def _backup_here(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The copy the write takes first, inside the test's own directory."""
    copy = tmp_path / "copy.db"
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: copy)
    return copy


async def test_the_counts_come_first_and_write_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account = await _ledger_from_before_the_key(db_session)

    response = await client.post(
        "/api/v1/transactions/import/keys/plan", files=_file(), data={"account_id": account.id}
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "account_id": account.id,
        "lines": 2,
        "groups": 2,
        "rows_to_key": 2,
        "groups_to_key": 2,
        "groups_refused": 0,
        "groups_already_keyed": 0,
        # No date of this file reads two ways: nothing to ask (#1866).
        "date_reading": None,
    }
    assert await _keys(db_session, account.id) == [None, None]


async def test_after_the_confirmation_a_re_import_is_already_imported(
    client: AsyncClient, db_session: AsyncSession, _backup_here: Path
) -> None:
    """THE ACCEPTANCE LINE. Without the key the same file comes straight back in as new rows;
    `test_stamp_source_line_hashes.py` holds that half."""
    account = await _ledger_from_before_the_key(db_session)

    written = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )

    assert written.status_code == 200, written.text
    assert written.json() == {
        "account_id": account.id,
        "written": 2,
        "groups_refused": 0,
        "groups_already_keyed": 0,
        "backup": _backup_here.name,
    }
    assert None not in await _keys(db_session, account.id)

    again = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files=_file(),
        data={"target_account_id": account.id},
    )
    assert again.status_code == 200, again.text
    assert [row["already_imported"] for row in again.json()["rows"]] == [True, True]

    # A second press finds every group keyed and writes nothing, not even a copy.
    repeat = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )
    assert repeat.json()["written"] == 0
    assert repeat.json()["groups_already_keyed"] == 2
    assert repeat.json()["backup"] == ""


async def test_a_group_whose_counts_disagree_gets_no_key(
    client: AsyncClient, db_session: AsyncSession, _backup_here: Path
) -> None:
    """A row added by hand on the day and amount of one line: two rows against one line is not the
    same history, and there is no honest way to say which of the two the line is."""
    account = await _ledger_from_before_the_key(db_session)
    first = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == account.id).order_by(Transaction.id)
        )
    ).scalars().first()
    assert first is not None
    db_session.add(
        Transaction(
            id="manual_same_day",
            account_id=account.id,
            booking_date=first.booking_date,
            amount=first.amount,
            currency="EUR",
            description="typed by hand",
        )
    )
    await db_session.commit()

    plan = await client.post(
        "/api/v1/transactions/import/keys/plan", files=_file(), data={"account_id": account.id}
    )
    assert (plan.json()["rows_to_key"], plan.json()["groups_refused"]) == (1, 1)

    written = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )
    assert (written.json()["written"], written.json()["groups_refused"]) == (1, 1)
    keyed = dict(
        (
            await db_session.execute(
                select(Transaction.id, Transaction.source_line_hash)
                .where(Transaction.account_id == account.id)
                .execution_options(populate_existing=True)
            )
        ).all()
    )
    assert keyed["manual_same_day"] is None
    assert keyed[first.id] is None, "the refused group's rows keep no key, the imported one included"
    assert sum(1 for key in keyed.values() if key is not None) == 1


async def test_nothing_is_written_without_a_copy_first(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = await _ledger_from_before_the_key(db_session)
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: None)

    refused = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )

    assert refused.status_code == 409
    assert await _keys(db_session, account.id) == [None, None]


async def test_nothing_is_written_without_room_for_the_copy(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2326: a disk without room for the copy is a 507, not a 500, and no key is written."""
    account = await _ledger_from_before_the_key(db_session)

    def _no_room(_url: str, _tag: str) -> None:
        raise NoRoomForCopy("Not enough free disk space to copy the database aside first.")

    monkeypatch.setattr(_repair_backup, "take_repair_backup", _no_room)

    refused = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )

    assert refused.status_code == 507, refused.text
    assert await _keys(db_session, account.id) == [None, None]


async def test_an_account_that_does_not_exist_is_refused(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/transactions/import/keys/plan", files=_file(), data={"account_id": "acc_nowhere"}
    )

    # The route's own refusal, not the framework's "Not Found" for a route that does not exist.
    assert (response.status_code, response.json()["detail"]) == (404, "Account not found.")


async def test_the_copy_is_taken_off_the_event_loop(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1596: the copy reads the whole database, and taken in the handler itself it held every
    other request for as long as that took. It runs in a worker thread now: not the thread this
    test and the app share, which is the one running the event loop."""
    account = await _ledger_from_before_the_key(db_session)
    threads: list[int] = []

    def _copy(_url: str, _tag: str) -> Path:
        threads.append(threading.get_ident())
        return tmp_path / "copy.db"

    monkeypatch.setattr(_repair_backup, "take_repair_backup", _copy)

    written = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )

    assert written.status_code == 200, written.text
    assert len(threads) == 1
    assert threads[0] != threading.get_ident(), "the copy ran on the event loop"


async def test_the_write_refuses_when_the_copy_fails(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1984: a copy the backup cannot take whole is refused, never taken bare; the route answers
    409 and writes no key."""
    account = await _ledger_from_before_the_key(db_session)

    def _refused(_url: str, _tag: str) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(_repair_backup, "take_repair_backup", _refused)

    refused = await client.post(
        "/api/v1/transactions/import/keys", files=_file(), data={"account_id": account.id}
    )

    assert refused.status_code == 409, refused.text
    assert await _keys(db_session, account.id) == [None, None]
