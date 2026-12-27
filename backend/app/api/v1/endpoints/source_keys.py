"""Old imports recognised from the app: the re-import key written from the original file (#1546).

Rows imported before #849 carry no `source_line_hash`, so a new import of the same statement cannot
see them: it lands on "possible duplicate" instead of "already imported". The duplicates screen keys
them as `scripts.stamp_source_line_hashes` does.

THE RULES ARE THE SCRIPT'S BECAUSE THE CODE IS. The file is read the way the import dialog reads it
(`build_bank_import_preflight`), `source_line.plan_stamp` decides over the rows the account holds
(`ledger_rows_for_stamp`), and `source_line.write_stamp` writes the matched keys and nothing else:
never a row inserted, never a key overwritten, no other column touched, and a (date, amount) group
whose counts disagree refused. TWO CALLS, because the reader sees the counts before anything is
written: `.../plan` writes nothing; the write takes a database copy first, as the script's
`--apply` does, and refuses (409) when it cannot.

Outside `endpoints/transactions.py` on purpose: that file holds the balance-moving writers the
guard watches, and this one fills one nullable column that moves no balance and no figure.
"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import _is_demo_subprocess, get_db
from app.api.upload_content import STATEMENT_UPLOAD_RESPONSES, refuse_unless_statement
from app.core.config import get_settings
from app.core.region import DateOrder
from app.models.account import Account
from app.schemas.source_keys import SourceKeyPlan, SourceKeysWritten
from app.services.bank_importers import DateReading
from app.services.bank_statement_import import TooManyStatementRows, build_bank_import_preflight
from app.services.database_backup import NoRoomForCopy
from app.services.source_line import (
    STAMP_ALREADY_KEYED,
    STAMP_COUNT_DIFFERS,
    STAMP_MATCHED,
    StampVerdict,
    ledger_rows_for_stamp,
    plan_stamp,
    write_stamp,
)

router = APIRouter()

#: The import routes' own cap: a statement larger than this is not one the dialog would take.
_MAX_BYTES = 5 * 1024 * 1024
# The reviewed import's row cap (#2832): the same file, refused while it is read.
_MAX_ROWS = 10_000


async def _verdicts(
    db: AsyncSession, file: UploadFile, account_id: str, date_order: DateOrder | None = None
) -> tuple[int, list[StampVerdict], DateReading | None]:
    """(lines read from the file, what the rule decided per group, how a CSV's dates were read), or
    the refusal a person reads."""
    if _is_demo_subprocess():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Import is not available in demo mode.")
    if await db.get(Account, account_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Account not found.")
    raw = await file.read()
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "File is empty.")
    if len(raw) > _MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, f"File larger than {_MAX_BYTES} bytes.")
    refuse_unless_statement(raw, file.filename, file.content_type)
    try:
        preflight = await build_bank_import_preflight(
            db,
            raw,
            target_account_id=account_id,
            content_type=file.content_type,
            filename=file.filename,
            # The reader's answer to how a CSV's dates read (#1864), as the import dialog passes it.
            date_order=date_order,
            max_rows=_MAX_ROWS,
        )
    except TooManyStatementRows as exc:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    parsed: list[tuple[date, Decimal, str]] = [
        (item.source.key_date or item.source.booking_date, item.source.amount, item.source.raw_line)
        for item in preflight.transactions
    ]
    existing = await ledger_rows_for_stamp(db, account_id)
    verdicts = plan_stamp(account_id=account_id, parsed=parsed, existing=existing)
    return len(parsed), verdicts, preflight.parsed_statement.date_reading


def _count(verdicts: list[StampVerdict], outcome: str) -> int:
    return sum(1 for verdict in verdicts if verdict.outcome == outcome)


@router.post(
    "/import/keys/plan",
    response_model=SourceKeyPlan,
    summary="What keying an old statement's rows would do",
    description=(
        "Reads the statement file the way the import dialog does and matches its lines to the rows "
        "the account already holds by booking date, amount and order within that pair, exactly as "
        "`scripts/stamp_source_line_hashes.py` does (#1546). Answers how many rows would take the "
        "re-import key of their line, and how many (date, amount) groups are left alone because the "
        "counts disagree or a row already carries a key, and how a CSV's dates were read "
        "(`date_reading`), so the screen asks the date question as the import preview does "
        "(#1866). Writes nothing."
    ),
    responses={404: {"description": "Account not found"}, **STATEMENT_UPLOAD_RESPONSES},
)
async def plan_source_keys(
    file: UploadFile = File(..., description="The original statement file, as it was imported."),
    account_id: str = Form(..., description="The account whose rows the file's lines belong to."),
    date_order: Literal["dmy", "mdy"] | None = Form(
        default=None,
        description=(
            "How a CSV's dates such as 09/10/2026 read: day first (dmy) or month first (mdy), as the "
            "import dialog asks it (#1831, #1864); omitted, the file or the country decides."
        ),
    ),
    db: AsyncSession = Depends(get_db),
) -> SourceKeyPlan:
    lines, verdicts, date_reading = await _verdicts(db, file, account_id, date_order)
    matched = [verdict for verdict in verdicts if verdict.outcome == STAMP_MATCHED]
    return SourceKeyPlan(
        account_id=account_id,
        lines=lines,
        groups=len(verdicts),
        rows_to_key=sum(len(verdict.pairs) for verdict in matched),
        groups_to_key=len(matched),
        groups_refused=_count(verdicts, STAMP_COUNT_DIFFERS),
        groups_already_keyed=_count(verdicts, STAMP_ALREADY_KEYED),
        # The preview's own answer (#1866): where nothing decided, the screen asks the reader.
        date_reading=date_reading,
    )


@router.post(
    "/import/keys",
    response_model=SourceKeysWritten,
    summary="Key an old statement's rows from its file",
    description=(
        "Writes the re-import key onto the rows `.../keys/plan` names, deciding again at the "
        "moment of writing (#1546). Takes a database copy first, as the script's `--apply` does, "
        "and refuses with 409 when it cannot, 507 when the disk does not hold it. Never inserts a "
        "row, never overwrites a key, changes no other column and leaves every group whose counts disagree alone. Afterwards "
        "importing the same file again finds those rows already imported."
    ),
    responses={
        404: {"description": "Account not found"},
        409: {"description": "The database could not be copied first; nothing was written"},
        507: {"description": "The disk does not hold the copy taken first; nothing was written"},
        **STATEMENT_UPLOAD_RESPONSES,
    },
)
async def write_source_keys(
    file: UploadFile = File(..., description="The original statement file, as it was imported."),
    account_id: str = Form(..., description="The account whose rows the file's lines belong to."),
    date_order: Literal["dmy", "mdy"] | None = Form(
        default=None,
        description=(
            "How a CSV's dates such as 09/10/2026 read: day first (dmy) or month first (mdy), as the "
            "import dialog asks it (#1831, #1864); omitted, the file or the country decides, and "
            "where neither does, the route answers 422 and asks for it (#1869)."
        ),
    ),
    db: AsyncSession = Depends(get_db),
) -> SourceKeysWritten:
    from scripts._repair_backup import take_repair_backup

    _lines, verdicts, reading = await _verdicts(db, file, account_id, date_order)
    # WHERE NOTHING DECIDES (#1869) — the file does not say, no answer came, and the country writes
    # the year first — the one-step route's question (#1866), before a copy is taken or a key is
    # written: the screen offers no write then, and the route itself no longer reads day first.
    if reading is not None and reading.decided_by == "none":
        such_as = f", such as {reading.example}," if reading.example else ""
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"The file's dates{such_as} do not say whether the day or the month comes first, "
                "and the installation's country writes the year first. Send date_order: dmy for "
                "day first or mdy for month first."
            ),
        )
    refused = _count(verdicts, STAMP_COUNT_DIFFERS)
    keyed = _count(verdicts, STAMP_ALREADY_KEYED)
    if not any(verdict.pairs for verdict in verdicts):
        return SourceKeysWritten(
            account_id=account_id, written=0, groups_refused=refused, groups_already_keyed=keyed, backup=""
        )
    # Off the event loop (#1596): the copy reads the whole database, and taken in the handler
    # itself it held every other request for as long as that took.
    try:
        backup = await asyncio.to_thread(take_repair_backup, get_settings().DATABASE_URL, "stamphash")
    except NoRoomForCopy as exc:  # the disk does not hold the copy; nothing was written (#2326)
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, str(exc)) from exc
    except sqlite3.DatabaseError as exc:  # busy or unreadable: refused, never copied bare (#1984)
        raise HTTPException(
            status.HTTP_409_CONFLICT, "Could not back up the database — nothing was changed."
        ) from exc
    if backup is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Could not locate the database file to back up — nothing was changed.",
        )
    written = await write_stamp(db, verdicts)
    await db.commit()
    return SourceKeysWritten(
        account_id=account_id,
        written=written,
        groups_refused=refused,
        groups_already_keyed=keyed,
        backup=backup.name,
    )
