"""The operator's own backend imports and re-reads with demo mode on; the demo itself does not (#2017).

`DEMO_INSTANCE` is the operator's setting: with it on, the operator's backend spawns the demo and
keeps serving the real ledger. The import routes (`endpoints/transactions.py`, the re-import keys in
`endpoints/source_keys.py`) and the re-read after an account change (`endpoints/accounts.py`) read
that setting alone, so on the operator's own installation every statement import was refused at its
last step and a change of whose account one is never re-read the ledger. The gate is the demo SUBPROCESS,
`deps._is_demo_subprocess()`: the setting and the `BALANCE_DEMO_SUBPROCESS` marker `main.py` gives
the process it spawns, set here in the environment as `main.py` sets it.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.transaction import Transaction
from app.services import account_rematch, task_queue
from tests.test_transactions_import import _seed_account_with_iban

pytestmark = pytest.mark.asyncio

_ACCOUNT = "acc_flag"
_STATEMENT = "Datum\tOmschrijving\tBedrag\n15-09-2026\tBakker\t-4,20\n16-09-2026\tSlager\t-12,80\n"
_REFUSED = (403, "Import is not available in demo mode.")


@contextmanager
def _process(*, marker: bool) -> Iterator[None]:
    """The flag on, with or without the marker `main.py` gives the demo. Settings are cached, so the
    cache is dropped once the environment is set and again once it is back."""
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DEMO_INSTANCE", "true")
            if marker:
                mp.setenv("BALANCE_DEMO_SUBPROCESS", "true")
            else:
                mp.delenv("BALANCE_DEMO_SUBPROCESS", raising=False)
            get_settings.cache_clear()
            yield
    finally:
        get_settings.cache_clear()


@pytest.fixture
def operator_with_the_flag() -> Iterator[None]:
    """The operator's own backend on an installation that runs the demo."""
    with _process(marker=False):
        yield


@pytest.fixture
def demo_subprocess() -> Iterator[None]:
    """The process `main.py` spawns for a demo household."""
    with _process(marker=True):
        yield


@pytest.fixture(autouse=True)
def _no_task_left() -> Iterator[None]:
    task_queue.reset_for_tests()
    yield
    task_queue.reset_for_tests()


def _file() -> dict[str, tuple[str, bytes, str]]:
    return {"file": ("bank.csv", _STATEMENT.encode(), "text/csv")}


async def _rows(db: AsyncSession) -> int:
    result = await db.execute(select(Transaction.id).where(Transaction.account_id == _ACCOUNT))
    return len(result.scalars().all())


async def _tokens(client: AsyncClient) -> list[str]:
    checked = await client.post("/api/v1/transactions/import/bank/preflight", files=_file())
    assert checked.status_code == 200, checked.text
    return [row["import_token"] for row in checked.json()["rows"]]


def _said(response) -> tuple[int, str]:  # noqa: ANN001 — an httpx response
    return response.status_code, response.json().get("detail")


async def test_the_one_step_import_succeeds_on_the_operators_backend(
    client: AsyncClient, db_session: AsyncSession, operator_with_the_flag: None
) -> None:
    """THE ACCEPTANCE LINE: an import on the operator's backend with the flag on succeeds."""
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")

    response = await client.post("/api/v1/transactions/import", files=_file(), data={"account_id": _ACCOUNT})

    assert response.status_code == 200, response.text
    assert response.json()["imported"] == 2
    assert await _rows(db_session) == 2


async def test_the_reviewed_import_commits_on_the_operators_backend(
    client: AsyncClient, db_session: AsyncSession, operator_with_the_flag: None
) -> None:
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")
    tokens = await _tokens(client)

    committed = await client.post(
        "/api/v1/transactions/import/bank/commit",
        files=_file(),
        data={"target_account_id": _ACCOUNT, "selected_tokens_json": json.dumps(tokens)},
    )

    assert committed.status_code == 200, committed.text
    assert await _rows(db_session) == 2


async def test_the_import_task_starts_on_the_operators_backend(
    client: AsyncClient, db_session: AsyncSession, own_session: None, operator_with_the_flag: None
) -> None:
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")
    tokens = await _tokens(client)

    started = await client.post(
        "/api/v1/transactions/import/bank/start",
        files=[("files", ("bank.csv", _STATEMENT.encode(), "text/csv"))],
        data={"plan_json": json.dumps([{"target_account_id": _ACCOUNT, "selected_tokens": tokens}])},
    )

    assert started.status_code == 202, started.text
    for _ in range(500):
        task = task_queue.current("import")
        if task is not None and task.status != "running":
            break
        await asyncio.sleep(0.01)
    assert task is not None and task.status == "done", task and task.error
    assert task.result["imported"] == 2
    assert await _rows(db_session) == 2


async def test_the_re_import_keys_are_planned_on_the_operators_backend(
    client: AsyncClient, db_session: AsyncSession, operator_with_the_flag: None
) -> None:
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")

    planned = await client.post(
        "/api/v1/transactions/import/keys/plan", files=_file(), data={"account_id": _ACCOUNT}
    )

    assert planned.status_code == 200, planned.text
    assert planned.json()["lines"] == 2


async def test_the_demo_itself_still_refuses_every_import(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None
) -> None:
    """What a demo visitor meets is unchanged: each import route answers the same refusal."""
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")
    tokens = await _tokens(client)

    answers = [
        await client.post("/api/v1/transactions/import", files=_file(), data={"account_id": _ACCOUNT}),
        await client.post(
            "/api/v1/transactions/import/bank/commit",
            files=_file(),
            data={"target_account_id": _ACCOUNT, "selected_tokens_json": json.dumps(tokens)},
        ),
        await client.post(
            "/api/v1/transactions/import/bank/start",
            files=[("files", ("bank.csv", _STATEMENT.encode(), "text/csv"))],
            data={"plan_json": json.dumps([{"target_account_id": _ACCOUNT, "selected_tokens": tokens}])},
        ),
        await client.post("/api/v1/transactions/import/keys/plan", files=_file(), data={"account_id": _ACCOUNT}),
        await client.post("/api/v1/transactions/import/keys", files=_file(), data={"account_id": _ACCOUNT}),
    ]

    assert [_said(answer) for answer in answers] == [_REFUSED] * 5
    assert await _rows(db_session) == 0


@pytest.fixture
def rematches(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each re-read the account change asked for, instead of running it."""
    asked: list[str] = []

    async def record() -> bool:
        asked.append("rematch")
        return True

    monkeypatch.setattr(account_rematch, "request_rematch", record)
    return asked


async def test_saying_whose_account_it_is_re_reads_the_ledger_on_the_operators_backend(
    client: AsyncClient, db_session: AsyncSession, operator_with_the_flag: None, rematches: list[str]
) -> None:
    """A new account is the household's own (`is_own_account` defaults to true); this changes it."""
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")

    changed = await client.patch(f"/api/v1/accounts/{_ACCOUNT}", json={"is_own_account": False})

    assert changed.status_code == 200, changed.text
    assert rematches == ["rematch"]


async def test_the_demo_still_does_not_re_read_after_an_account_change(
    client: AsyncClient, db_session: AsyncSession, demo_subprocess: None, rematches: list[str]
) -> None:
    await _seed_account_with_iban(db_session, account_id=_ACCOUNT, iban="NL12RABO0123456789")

    changed = await client.patch(f"/api/v1/accounts/{_ACCOUNT}", json={"is_own_account": False})

    assert changed.status_code == 200, changed.text
    assert rematches == []
