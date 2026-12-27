"""A statement imported twice: the stored count, the repair and its undo, from the screen (#847).

Owner's decision of 5 September 2026: the app notices a re-imported statement itself and lets the
reader repair it from the duplicates screen — the same repair `scripts/undo_duplicate_import.py`
does from the command line, with the same rules, the same backup first, the same run record and
the same undo. The decision body lives in `services/duplicate_import`; this file and the script
both call it, so the ledger the button leaves is the ledger `--apply` leaves, and `--undo` from
either side restores the other's run.

THE COUNT IS READ, NEVER COMPUTED HERE. The scan is a self-join over the whole ledger; it runs in
a background task (at start, and after every import, merge, unmerge and repair) and this returns
what it stored — or `measured: false` while the first scan is still running, with a nudge to run
it if nothing has.
"""

from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.config import get_settings
from app.schemas.account import LOAN_IN_CREDIT_CODE
from app.schemas.duplicate_import import (
    DoubleImportRepairResult,
    DoubleImportStatus,
    DoubleImportUndoResult,
)
from app.services import duplicate_import
from app.services.activity_log import record_and_commit
from app.services.database_backup import NoRoomForCopy

router = APIRouter()


def _ledger_path() -> Path:
    """The run record, where the command-line tool keeps it — one record, two readers."""
    from scripts._repair_backup import repair_backup_dir

    backup_dir = repair_backup_dir(get_settings().DATABASE_URL)
    return (backup_dir or Path(".")) / duplicate_import.LEDGER_NAME


def _loan_in_credit(exc: duplicate_import.LoanWouldBeInCredit) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={"code": LOAN_IN_CREDIT_CODE, "message": str(exc)},
    )


def _forget_suspects_cache() -> None:
    """The duplicates screen caches its own scan; a repair changes what it would show."""
    from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache

    _invalidate_duplicate_cache()


@router.get(
    "",
    response_model=DoubleImportStatus,
    summary="Rows a re-imported statement left behind (stored count)",
    description=(
        "Returns the background scan's stored figure: how many rows a repair would hide and how "
        "many suspect pairs there are, uncapped. Never runs the scan itself — while no "
        "measurement exists `measured` is false, the counts are zero, and the scan is started so "
        "a second call a few seconds later has the answer."
    ),
)
async def double_import_status() -> DoubleImportStatus:
    count = duplicate_import.current_count()
    if count is None:
        duplicate_import.schedule_warm_count()
        return DoubleImportStatus(
            measured=False,
            hidden_rows=0,
            pairs=0,
            measured_at=None,
            undo_available=_ledger_path().exists(),
        )
    return DoubleImportStatus(
        measured=True,
        hidden_rows=count.hidden_rows,
        pairs=count.pairs,
        measured_at=count.measured_at,
        undo_available=_ledger_path().exists(),
    )


@router.post(
    "/repair",
    response_model=DoubleImportRepairResult,
    summary="Hide the second copies of a statement imported twice",
    description=(
        "Runs the same repair as `scripts/undo_duplicate_import.py --apply`: backs the database up "
        "first, then soft-merges the later copy of every pair whose rows did not arrive together "
        "(one file, or two ids the bank issued) and are not told apart by their source-line keys "
        "into the copy that carries the reader's work (or the earlier one), which takes over a "
        "hidden copy's label, exclusion from the totals and receipts, and gives a survivor named "
        "after the raw statement line the parsed name from the copy it hides. Manual (cash) rows "
        "and pairs whose two copies carry disagreeing hand work are left visible. Nothing is "
        "deleted; `.../undo` puts back exactly what this hid and moved. 409 when the database "
        "cannot be backed up, 507 when the disk does not hold the copy; 422 `loan.in_credit` "
        "(#1952), with nothing hidden, when a copy's "
        "move given back would take a hand-kept loan above zero."
    ),
)
async def repair_double_import(db: AsyncSession = Depends(get_db)) -> DoubleImportRepairResult:
    from scripts._repair_backup import take_repair_backup

    plan = await duplicate_import.plan(db)
    if not plan.hide:
        _forget_suspects_cache()
        duplicate_import.invalidate_count()
        duplicate_import.schedule_warm_count()
        return DoubleImportRepairResult(hidden=0, renamed=0, backup="")
    # Off the event loop (#1596), as in `source_keys`: the copy reads the whole database.
    try:
        backup = await asyncio.to_thread(take_repair_backup, get_settings().DATABASE_URL, "dupimport")
    except NoRoomForCopy as exc:  # the disk does not hold the copy; nothing was written (#2326)
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, str(exc)) from exc
    except sqlite3.DatabaseError as exc:  # busy or unreadable: refused, never copied bare (#1984)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not back up the database — nothing was changed.",
        ) from exc
    if backup is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Could not locate the database file to back up — nothing was changed.",
        )
    try:
        done = await duplicate_import.apply(db, plan, ledger=_ledger_path(), backup=backup)
    except duplicate_import.LoanWouldBeInCredit as exc:
        raise _loan_in_credit(exc) from exc
    _forget_suspects_cache()
    duplicate_import.schedule_warm_count()
    await record_and_commit(
        db,
        kind="import",
        event="import.double_repaired",
        detail={"hidden": done.hidden, "renamed": done.renamed},
    )
    return DoubleImportRepairResult(hidden=done.hidden, renamed=done.renamed, backup=backup.name)


@router.post(
    "/undo",
    response_model=DoubleImportUndoResult,
    summary="Put back what the last repair hid",
    description=(
        "Reverses the last repair from its run record — the same record the command-line tool's "
        "`--undo` reads — making exactly the rows it hid visible again and restoring the names it "
        "changed. A merge made by hand is never touched. 404 when there is no record of a repair; "
        "422 `loan.in_credit` (#1952), with the record kept, when a row's move made again would "
        "take a hand-kept loan above zero."
    ),
)
async def undo_double_import(db: AsyncSession = Depends(get_db)) -> DoubleImportUndoResult:
    try:
        done = await duplicate_import.undo(db, _ledger_path())
    except duplicate_import.LoanWouldBeInCredit as exc:
        raise _loan_in_credit(exc) from exc
    if done is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No record of a repair to undo.",
        )
    _forget_suspects_cache()
    duplicate_import.schedule_warm_count()
    await record_and_commit(
        db,
        kind="import",
        event="import.double_repair_undone",
        detail={"restored": done.restored, "names_back": done.names_back},
    )
    return DoubleImportUndoResult(
        restored=done.restored, hidden_by_run=done.hidden_by_run, names_back=done.names_back
    )
