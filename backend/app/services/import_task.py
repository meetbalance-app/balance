"""The import as a task on the server (#1541).

WHY THIS EXISTS. Since #1454 the import stood on the activity row, but it was still one request
per file from the browser: the dialog stayed locked while its files went in, a reload stopped the
import between two files, the counter moved per file, and a failed import was known only to the
tab that sent it. The files now go up once, each with the reader's choices; they wait in the
service's own data directory; and one `task_queue` task works through them while the browser is
free to close the dialog, reload or leave.

WHAT RUNS PER FILE is what the commit route runs. The route hands its own function in
(`transactions._commit_for_task`), so the check, the rows the reader ticked, the duplicate marks,
the run stamp an undo reads (#1041) and the `import.committed` row are the ones a single commit
makes. This module names the phases (`read`, `save`, `link`, `sort`) and counts in rows: the
chosen rows of the files saved so far, out of all the rows chosen.

WHERE THE BYTES WAIT: `<data dir>/import-uploads/<batch>/<n>`, in the one directory the sandboxed
unit may write, named by position and never by the uploaded name. A batch goes when its task ends,
done or failed. One import runs at a time, so a batch still there when the next one is parked was
left by a process that stopped mid-import, and goes then.

A FAILURE IS WRITTEN DOWN: `import.failed` in the activity log, with the file's name and the reason
in one redacted sentence — never an amount, never a row. The task registry is memory; the log is
what lists the failure again after a reload or a restart. The file that failed ends the task, as
it ended the browser's loop before: the files before it stay imported, the ones after it are not
read.
"""

from __future__ import annotations

import logging
import os
import shutil
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import data_dir
from app.core.database import AsyncSessionLocal
from app.core.redaction import redact_sensitive_text
from app.core.region import DateOrder
from app.schemas.transaction import BankImportCommitResult
from app.services import task_queue
from app.services.activity_log import record_and_commit
from app.services.task_queue import Task, TaskAlreadyRunning

logger = logging.getLogger(__name__)

UPLOAD_ROOT = data_dir() / "import-uploads"

#: The counts a finished import adds up over its files, by the commit result's own names.
_TOTALS = (
    "imported",
    "duplicates_skipped",
    "skipped_unselected",
    "already_imported",
    "marked_duplicate",
    "matched_earlier_rows",
    "after_closing_day",
)


class ImportRefused(ValueError):
    """A file the commit refused, with the sentence the one-file route answers such a file with."""


@dataclass(frozen=True)
class ImportFile:
    """One file of a batch: where its bytes wait, and what the reader chose for it."""

    name: str | None
    content_type: str | None
    account_id: str
    tokens: frozenset[str]
    path: Path
    #: How the file's dates read where the preview asked (#1831): the order the rows were checked in.
    date_order: DateOrder | None = None


Phase = Callable[[str], None]
CommitFile = Callable[[AsyncSession, bytes, ImportFile, Phase], Awaitable[BankImportCommitResult]]


def park(raws: Sequence[bytes]) -> list[Path]:
    """Write a batch's bytes to a directory of its own, and return where each file waits.

    Refuses while an import runs, because the leftovers it clears first would be that import's.
    """
    if task_queue.is_running("import"):
        raise TaskAlreadyRunning("import")
    if UPLOAD_ROOT.exists():
        for left in UPLOAD_ROOT.iterdir():
            shutil.rmtree(left, ignore_errors=True)
    batch = UPLOAD_ROOT / uuid.uuid4().hex
    batch.mkdir(mode=0o700, parents=True)
    paths: list[Path] = []
    for index, raw in enumerate(raws):
        path = batch / str(index)
        # Readable by the service alone: a statement is the reader's bank data.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
        paths.append(path)
    return paths


def discard(paths: Sequence[Path]) -> None:
    """Remove the batch these files wait in."""
    for batch in {path.parent for path in paths}:
        shutil.rmtree(batch, ignore_errors=True)


async def start(files: list[ImportFile], commit: CommitFile) -> Task:
    """Start the import of `files`, one after another, each through `commit`."""
    try:
        return await task_queue.run("import", _body(files, commit))
    except TaskAlreadyRunning:
        discard([upload.path for upload in files])
        raise


def _body(files: list[ImportFile], commit: CommitFile) -> Callable[[Task], Awaitable[dict[str, int]]]:
    async def body(task: Task) -> dict[str, int]:
        totals = dict.fromkeys(_TOTALS, 0)
        task.total = sum(len(upload.tokens) for upload in files)
        try:
            for upload in files:
                before = task.done
                task.file = upload.name
                task.phase = "read"

                def phase(name: str, *, before: int = before, rows: int = len(upload.tokens)) -> None:
                    task.phase = name
                    # A file's chosen rows count once they are saved: from its link phase on.
                    if name in ("link", "sort"):
                        task.done = before + rows

                try:
                    async with AsyncSessionLocal() as session:
                        out = await commit(session, upload.path.read_bytes(), upload, phase)
                except Exception as exc:
                    await _record_failure(upload, exc)
                    raise
                task.done = before + len(upload.tokens)
                for key in _TOTALS:
                    totals[key] += int(getattr(out, key) or 0)
                if out.import_run_id:
                    task.runs.append(out.import_run_id)
            totals["files"] = len(files)
            return totals
        finally:
            discard([upload.path for upload in files])

    return body


async def _record_failure(upload: ImportFile, exc: Exception) -> None:
    """`import.failed`: the file and why, in its own session — the file's own work rolled back."""
    reason = str(exc) if isinstance(exc, ImportRefused) else task_queue._one_line(exc)
    async with AsyncSessionLocal() as session:
        await record_and_commit(
            session,
            kind="import",
            event="import.failed",
            detail={
                "filename": (upload.name or "")[:120] or None,
                "error": redact_sensitive_text(reason, max_length=200),
            },
            failed=True,
        )
