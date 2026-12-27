"""What a demo visitor leaves on the disk goes at the nightly reset, and is held to a ceiling (#2017).

The demo subprocess lets everyone in (`enforce_auth`), and two of its routes write a file into the
demo's own data folder: a receipt (`POST /transactions/attachments`, up to 10 MB) and a report PDF
(`POST /reports/export`, which archives what it renders). The nightly reset (`scripts/seed_demo_db.py`,
run at 03:00 in the demo's environment) replaced only the database, so the files stayed for good, on
the disk the operator's database lies on, with no limit per visitor. And starting over in Settings
(`POST /tasks/reset_learning`, `reset_all`) copied the demo's database into `backups/manual` beside
it — beside the operator's own database, where nothing clears them.

Measured here:

- a receipt and a report a visitor leaves in the demo are gone after the reset, which runs as the
  scheduler runs it (`python -m scripts.seed_demo_db` in `main.demo_subprocess_env`), and the PDFs the
  seeded archive rows name are there again;
- the same seed run by hand outside the demo touches no receipt and no report;
- in the demo a visitor leaves at most a fixed number of files a day, every visitor together a fixed
  number more, and nothing at all once the demo's data folder holds its ceiling; the operator's
  backend, flag on, has none of these limits;
- starting over in the demo takes no copy of its database; on the operator's backend it still does.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.api import demo as demo_gate
from app.api.v1.endpoints import attachments as attachments_endpoint
from app.core.config import get_settings
from app.models import transaction_attachment as attachment_model
from app.models.auth import AuthUser
from app.services import categorization_reset, task_queue
from app.services.demo_data import DEMO_ARCHIVE_FILES

pytestmark = pytest.mark.asyncio

BACKEND = Path(__file__).resolve().parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
_EXPORT = {
    "report_html": "<div id='report-builder-print-target'>Export content</div>",
    "file_name": "Visitor report",
}


@contextmanager
def _process(monkeypatch: pytest.MonkeyPatch, data: Path, *, marker: bool) -> Iterator[None]:
    """A backend with the flag on, its data folder `data`; with the marker it is the demo. The
    environment is this block's own, and the cached settings and the day's counts are dropped on
    the way in and out."""
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DEMO_INSTANCE", "true")
            if marker:
                mp.setenv("BALANCE_DEMO_SUBPROCESS", "true")
            else:
                mp.delenv("BALANCE_DEMO_SUBPROCESS", raising=False)
            mp.setenv("BALANCE_DATA_DIR", str(data))
            mp.setenv("REPORT_ARCHIVE_DIR", str(data / "report_archives"))
            _routes_write_into(monkeypatch, data)
            demo_gate.reset_for_tests()
            get_settings.cache_clear()
            yield
    finally:
        demo_gate.reset_for_tests()
        get_settings.cache_clear()


def _routes_write_into(monkeypatch: pytest.MonkeyPatch, data: Path) -> None:
    # The receipt folder is a module constant, resolved from the data folder at import: in the demo
    # subprocess that is the demo's folder, here it is pointed there by hand.
    for module in (attachments_endpoint, attachment_model):
        monkeypatch.setattr(module, "ATTACHMENTS_DIR", data / "attachments", raising=False)

    async def _no_ocr(_attachment_id: int) -> None:
        return None

    async def _rendered(*, body: object) -> bytes:
        return b"%PDF-1.4\nvisitor-report"

    monkeypatch.setattr(attachments_endpoint, "process_attachment_ocr", _no_ocr)
    monkeypatch.setattr("app.api.v1.endpoints.reports.generate_report_pdf_bytes", _rendered)


@pytest.fixture
def demo_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The demo subprocess of the Dutch household, with its own data folder."""
    data = tmp_path / "data" / "demo"
    data.mkdir(parents=True)
    with _process(monkeypatch, data, marker=True):
        yield data


@pytest.fixture
def operator_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The operator's own backend on an installation that runs the demo: the flag, no marker."""
    data = tmp_path / "data"
    data.mkdir(parents=True)
    with _process(monkeypatch, data, marker=False):
        yield data


async def _user(db: AsyncSession) -> None:
    """The one user, as the seed makes it: the export files its PDF under a user."""
    db.add(AuthUser(username="demo", password_hash="dummy_hash"))
    await db.commit()


def _files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


async def _upload(client: AsyncClient, visitor: str = "198.51.100.7"):  # noqa: ANN202 — an httpx response
    return await client.post(
        "/api/v1/transactions/attachments",
        files={"file": ("receipt.png", PNG, "image/png")},
        headers={"X-Forwarded-For": visitor},
    )


async def _export(client: AsyncClient, visitor: str = "198.51.100.7"):  # noqa: ANN202 — an httpx response
    return await client.post("/api/v1/reports/export", json=_EXPORT, headers={"X-Forwarded-For": visitor})


def _seed(env: dict[str, str]) -> None:
    """The nightly reset of one household: the command `main.py`'s scheduler runs, in that env."""
    done = subprocess.run(  # noqa: S603 — list-form, this interpreter, a module of this tree
        [sys.executable, "-m", "scripts.seed_demo_db", "--household", "nl"],
        cwd=str(BACKEND),
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]


async def test_an_upload_in_the_demo_is_gone_after_the_reset(
    client: AsyncClient, db_session: AsyncSession, demo_dir: Path
) -> None:
    """THE ACCEPTANCE LINE: a receipt and a report a visitor leaves are gone after the reset."""
    await _user(db_session)
    assert (await _upload(client)).status_code == 201
    assert (await _export(client)).status_code == 200
    left = _files(demo_dir)
    assert any(name.startswith("attachments/") for name in left), left
    assert any(name.startswith("report_archives/visitor-report") for name in left), left

    env = main.demo_subprocess_env(
        get_settings(),
        demo_db_url=f"sqlite+aiosqlite:///{demo_dir.parent}/balance_demo.db",
        demo_dir=demo_dir,
        environ=os.environ,
    )
    _seed(env)

    after = _files(demo_dir)
    assert not any(name.startswith("attachments/") for name in after), after
    assert not any(name.startswith("report_archives/visitor-report") for name in after), after
    # What the seeded archive rows name is written again, and the demo's own env file stays.
    seeded = [name for name in after if name.startswith("report_archives/")]
    assert len(seeded) == len(DEMO_ARCHIVE_FILES), after
    assert all(name.endswith("-demo.pdf") for name in seeded), after
    assert "demo.env" in after


async def test_a_seed_by_hand_outside_the_demo_touches_no_receipt_and_no_report(tmp_path: Path) -> None:
    """`python -m scripts.seed_demo_db` in the operator's environment: these are the operator's files."""
    data = tmp_path / "data"
    receipt = data / "attachments" / "1" / "receipt.png"
    report = data / "report_archives" / "my-report.pdf"
    for path in (receipt, report):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"the operator's")
    (data / "operator.env").write_text("", encoding="utf-8")
    env = {
        **{name: os.environ[name] for name in ("PATH", "HOME", "TMPDIR") if name in os.environ},
        "DEMO_INSTANCE": "true",
        "BALANCE_ENV_FILE": str(data / "operator.env"),
        "BALANCE_DATA_DIR": str(data),
        "DATABASE_URL": f"sqlite+aiosqlite:///{data}/balance.db",
        "SECRET_KEY": secrets.token_hex(32),
        "ENABLE_BANKING_APP_ID": "demo-placeholder",
        "ENVIRONMENT": "development",
    }

    _seed(env)

    assert receipt.read_bytes() == b"the operator's"
    assert report.read_bytes() == b"the operator's"


async def test_a_visitor_leaves_a_fixed_number_of_files_a_day(
    client: AsyncClient, db_session: AsyncSession, demo_dir: Path
) -> None:
    await _user(db_session)
    allowed = demo_gate.FILES_A_VISITOR_A_DAY
    answers = [(await _upload(client)).status_code for _ in range(allowed - 1)]
    answers.append((await _export(client)).status_code)
    assert answers == [201] * (allowed - 1) + [200]

    refused = await _upload(client)
    assert refused.status_code == 429, refused.text
    assert (await _export(client)).status_code == 429
    # Another visitor is not held to the first one's count.
    assert (await _upload(client, visitor="203.0.113.9")).status_code == 201
    assert len(_files(demo_dir / "attachments")) == allowed


async def test_a_visitor_over_ipv6_is_its_64(
    client: AsyncClient, db_session: AsyncSession, demo_dir: Path
) -> None:
    """One machine on IPv6 usually holds a whole /64: a new address per file is the same visitor."""
    await _user(db_session)
    allowed = demo_gate.FILES_A_VISITOR_A_DAY
    answers = [(await _upload(client, visitor=f"2001:db8:9:9::{n + 1:x}")).status_code for n in range(allowed + 1)]

    assert answers == [201] * allowed + [429], answers
    assert (await _upload(client, visitor="2001:db8:9:a::1")).status_code == 201


async def test_every_visitor_together_leaves_a_fixed_number_of_files_a_day(
    client: AsyncClient, db_session: AsyncSession, demo_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(demo_gate, "FILES_A_DAY", 2)

    assert (await _upload(client, visitor="198.51.100.1")).status_code == 201
    assert (await _upload(client, visitor="198.51.100.2")).status_code == 201
    refused = await _upload(client, visitor="198.51.100.3")

    assert refused.status_code == 429, refused.text
    assert len(_files(demo_dir / "attachments")) == 2


async def test_a_full_demo_folder_takes_no_more_files(
    client: AsyncClient, db_session: AsyncSession, demo_dir: Path
) -> None:
    await _user(db_session)
    # The ceiling, held by a log the size of it: sparse, so it takes no real room on this disk.
    held = demo_dir / "logs" / "balance.jsonl"
    held.parent.mkdir()
    with held.open("wb") as log:
        log.truncate(demo_gate.DATA_FOLDER_BYTES)

    upload = await _upload(client)
    export = await _export(client)

    assert (upload.status_code, export.status_code) == (507, 507), upload.text
    assert not (demo_dir / "attachments").exists()
    assert not (demo_dir / "report_archives").exists()


async def test_the_operators_backend_has_no_such_limits(
    client: AsyncClient, db_session: AsyncSession, operator_dir: Path
) -> None:
    await _user(db_session)
    held = operator_dir / "logs" / "balance.jsonl"
    held.parent.mkdir()
    with held.open("wb") as log:
        log.truncate(demo_gate.DATA_FOLDER_BYTES)

    answers = [(await _upload(client)).status_code for _ in range(demo_gate.FILES_A_VISITOR_A_DAY + 1)]

    assert answers == [201] * (demo_gate.FILES_A_VISITOR_A_DAY + 1)
    assert (await _export(client)).status_code == 200


@pytest.fixture
def copies(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Each copy of the database a reset asked for, written nowhere."""
    asked: list[str] = []

    def copy(tag: str, _database_url: str | None = None) -> Path:
        asked.append(tag)
        return tmp_path / f"copy.{tag}.bak"

    monkeypatch.setattr(categorization_reset, "copy_database_aside", copy)
    task_queue.reset_for_tests()
    return asked


async def _start_over(client: AsyncClient, kind: str) -> task_queue.Task:
    started = await client.post(f"/api/v1/tasks/{kind}")
    assert started.status_code == 202, started.text
    for _ in range(500):
        task = task_queue.current(kind)  # type: ignore[arg-type]  # a kind the test names
        if task is not None and task.status != "running":
            return task
        await asyncio.sleep(0.01)
    raise AssertionError(f"{kind} did not finish")


@pytest.mark.parametrize("kind", ["reset_learning", "reset_all"])
async def test_starting_over_in_the_demo_takes_no_copy_of_its_database(
    client: AsyncClient, own_session: None, demo_dir: Path, copies: list[str], kind: str
) -> None:
    task = await _start_over(client, kind)

    assert task.status == "done", task.error
    assert copies == []


async def test_starting_over_on_the_operators_backend_still_takes_its_copy(
    client: AsyncClient, own_session: None, operator_dir: Path, copies: list[str]
) -> None:
    task = await _start_over(client, "reset_learning")

    assert task.status == "done", task.error
    assert copies == ["pre-reset-learning"]
