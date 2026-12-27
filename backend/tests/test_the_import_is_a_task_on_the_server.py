"""The import is a task on the server (#1541): the files go up once, and the server works on.

Since #1454 the import stood on the activity row, but it was still one request per file from the
browser: the dialog stayed locked while the files went in, a reload stopped the import between two
files, and a failed import was known only to the tab that sent it. These pin the server half of the
move: one start answers at once and the files wait in the service's own data directory for the
task; the task goes through them file by file with the phases and the counter the activity row
reads; each file's outcome is logged as before; and a failure is written to the activity log, so it
is listed again after a reload and after a restart.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import activity as activity_endpoint
from app.api.v1.endpoints import transactions as transactions_endpoint
from app.models.activity_event import ActivityEvent
from app.models.transaction import Transaction
from app.schemas.dashboard import SyncStatus
from app.services import task_queue
from tests.test_transactions_import import _seed_account_with_iban

pytestmark = pytest.mark.asyncio

_PREFLIGHT = "/api/v1/transactions/import/bank/preflight"
_START = "/api/v1/transactions/import/bank/start"
_RECENT = "/api/v1/activity/recent"

_FIRST = "Datum\tOmschrijving\tBedrag\n15-09-2026\tBakker\t-4,20\n16-09-2026\tSlager\t-12,80\n"
_SECOND = "Datum\tOmschrijving\tBedrag\n17-09-2026\tGroenteman\t-7,35\n18-09-2026\tVisboer\t-9,10\n"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No sync and no earlier task in the registry: both are module state."""
    task_queue.reset_for_tests()
    monkeypatch.setattr(activity_endpoint, "get_sync_status", lambda: SyncStatus(status="ok"))
    yield
    task_queue.reset_for_tests()


async def _checked(client: AsyncClient, name: str, text: str) -> list[str]:
    """The dialog's first step for one file: the tokens of the rows the check found."""
    response = await client.post(_PREFLIGHT, files={"file": (name, text.encode(), "text/csv")})
    assert response.status_code == 200, response.text
    return [row["import_token"] for row in response.json()["rows"]]


def _start(files: list[tuple[str, str]], plan: list[dict[str, object]]) -> dict[str, object]:
    return {
        "files": [("files", (name, text.encode(), "text/csv")) for name, text in files],
        "data": {"plan_json": json.dumps(plan)},
    }


async def _settled(kind: str = "import") -> task_queue.Task:
    for _ in range(500):
        task = task_queue.current(kind)  # type: ignore[arg-type]  # a kind the test names
        if task is not None and task.status != "running":
            return task
        await asyncio.sleep(0.01)
    raise AssertionError("the import did not finish")


def _waiting_files() -> list[str]:
    from app.services import import_task

    root = import_task.UPLOAD_ROOT
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()) if root.exists() else []


async def test_two_files_go_in_as_one_task_that_answers_before_the_work_is_done(
    client: AsyncClient, db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_task", iban="NL12RABO0123456789", name="Rabo")
    first = await _checked(client, "first.csv", _FIRST)
    second = await _checked(client, "second.csv", _SECOND)

    # The second file is held on its way in, so "the answer came before the work" and "the row
    # says how far it is" are asserted rather than raced for.
    reached = asyncio.Event()
    release = asyncio.Event()
    phases: dict[str, list[str]] = {}
    real = getattr(transactions_endpoint, "_commit_for_task", None)

    async def held(session, raw, upload, phase):  # noqa: ANN001 — the route's own callable, wrapped
        seen = phases.setdefault(upload.name, [])
        if upload.name == "second.csv":
            reached.set()
            await release.wait()

        def recording(name: str) -> None:
            seen.append(name)
            phase(name)

        return await real(session, raw, upload, recording)

    monkeypatch.setattr(transactions_endpoint, "_commit_for_task", held, raising=False)

    plan = [
        {"target_account_id": "acc_task", "selected_tokens": first},
        {"target_account_id": "acc_task", "selected_tokens": second},
    ]
    started = await client.post(_START, **_start([("first.csv", _FIRST), ("second.csv", _SECOND)], plan))
    assert started.status_code == 202, started.text
    assert started.json()["kind"] == "import"

    await asyncio.wait_for(reached.wait(), timeout=5)
    # The bytes wait in the service's own data directory while the task needs them.
    assert _waiting_files() != []
    during = (await client.get(_RECENT)).json()
    assert during["running"] == [
        {"kind": "import", "phase": "read", "done": 2, "total": 4, "file": "second.csv"}
    ]
    assert [o["detail"]["filename"] for o in during["finished"] if o["kind"] == "import"] == ["first.csv"]

    release.set()
    task = await _settled()
    assert task.status == "done", task.error
    assert task.result["imported"] == 4
    assert len(task.runs) == 2
    assert phases == {"first.csv": ["read", "save", "link", "sort"], "second.csv": ["read", "save", "link", "sort"]}

    rows = (await db_session.execute(select(Transaction).where(Transaction.account_id == "acc_task"))).scalars().all()
    assert len(rows) == 4
    after = (await client.get(_RECENT)).json()
    assert after["running"] == []
    assert sorted(o["detail"]["filename"] for o in after["finished"] if o["kind"] == "import") == [
        "first.csv",
        "second.csv",
    ]
    # And nothing of the files is left behind.
    assert _waiting_files() == []


async def test_an_import_that_fails_is_logged_and_listed_after_a_reload_and_a_restart(
    client: AsyncClient, db_session: AsyncSession, own_session: None
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_gone", iban="NL12RABO0123456789", name="Rabo")
    tokens = await _checked(client, "gone.csv", _FIRST)
    # The account goes between the review and the import.
    account = await db_session.get(transactions_endpoint.Account, "acc_gone")
    assert account is not None
    account.is_active = False
    await db_session.commit()

    started = await client.post(
        _START, **_start([("gone.csv", _FIRST)], [{"target_account_id": "acc_gone", "selected_tokens": tokens}])
    )
    assert started.status_code == 202, started.text
    task = await _settled()
    assert task.status == "error"

    logged = (
        await db_session.execute(select(ActivityEvent).where(ActivityEvent.event == "import.failed"))
    ).scalars().all()
    assert len(logged) == 1
    assert logged[0].kind == "import"
    assert logged[0].failed is True
    # The file and the reason — never an amount, never a row.
    assert logged[0].detail_json == {"filename": "gone.csv", "error": "Target account not found."}

    def listed(body: dict) -> list[dict]:
        return [o for o in body["finished"] if o["kind"] == "import"]

    reloaded = listed((await client.get(_RECENT)).json())
    assert [(o["failed"], o["detail"]) for o in reloaded] == [
        (True, {"filename": "gone.csv", "error": "Target account not found."})
    ]
    # A restart empties the task registry; the log row keeps the failure on the list.
    task_queue.reset_for_tests()
    assert listed((await client.get(_RECENT)).json()) == reloaded
    assert _waiting_files() == []


async def test_the_door_refuses_what_it_cannot_start_and_keeps_nothing(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed_account_with_iban(db_session, account_id="acc_door", iban="NL12RABO0123456789", name="Rabo")
    one = [{"target_account_id": "acc_door", "selected_tokens": ["t"]}]

    # A plan that does not name every file.
    mismatch = await client.post(_START, **_start([("a.csv", _FIRST), ("b.csv", _SECOND)], one))
    assert mismatch.status_code == 422
    # An empty file, as the one-file route refuses it.
    empty = await client.post(_START, **_start([("a.csv", "")], one))
    assert empty.status_code == 422
    # A file past the upload cap.
    big = await client.post(_START, **_start([("a.csv", "x" * (5 * 1024 * 1024 + 1))], one))
    assert big.status_code == 413

    # A second import while one runs is refused, not queued behind it.
    gate = asyncio.Event()

    async def held(task: task_queue.Task) -> dict[str, int]:
        await gate.wait()
        return {}

    await task_queue.run("import", held)
    try:
        busy = await client.post(_START, **_start([("a.csv", _FIRST)], one))
        assert busy.status_code == 409
    finally:
        gate.set()
    assert _waiting_files() == []


async def test_an_import_is_not_started_by_name_at_the_task_route(client: AsyncClient) -> None:
    """It carries files, so it has a door of its own; `/tasks/{kind}` stays the three it had."""
    response = await client.post("/api/v1/tasks/import")
    assert response.status_code in (404, 422)
