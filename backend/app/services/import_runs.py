"""The stamp on an import, and what undoing one comes to (#1041).

Owner's decision of 20 September 2026 (inventory, point 6, form A): every row an import writes
carries the run it came from, and a run can be undone from the app — in ADR-0013's form, so
nothing is deleted. `stamp_import_run` is called by the import routes right before they finalise
(same transaction, so a run row never exists without its transactions or the other way round).
`plan_undo` is the decision the undo route acts on: which of the run's rows are still the
import's alone, and which the reader has worked on since — those are kept and counted, never
silently hidden ("312 of 318; 6 edited since" — never fewer than promised without saying so).
The reader's-hand rule is `duplicate_import.carries_work`, the one the double-import repair uses.
A row a duplicate from outside the run is hidden behind is kept and counted too (#1577): a later
sync or import marked its own copy of the booking so, and hiding this row as well would hide the
booking itself.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.categorization_governance import CategorizationFeedback
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services.duplicate_import import carries_work


async def stamp_import_run(
    db: AsyncSession,
    new_ids: set[str],
    *,
    filename: str | None,
    account_id: str | None,
    source_format: str,
) -> str | None:
    """Write the run and point every new row at it; ``None`` when nothing was imported."""
    if not new_ids:
        return None
    run = ImportRun(
        id=f"run_{secrets.token_hex(8)}",
        created_at=now_utc(),
        filename=(filename or "")[:120] or None,
        account_id=account_id,
        source_format=source_format[:24],
        imported=len(new_ids),
    )
    db.add(run)
    await db.flush()
    ids = sorted(new_ids)
    # Chunked: the bound-variable limit is the driver's (#1025).
    for start in range(0, len(ids), 500):
        await db.execute(
            update(Transaction)
            .where(Transaction.id.in_(ids[start : start + 500]))
            .values(import_run_id=run.id)
        )
    return run.id


@dataclass
class UndoPlan:
    total: int
    hide: list[Transaction] = field(default_factory=list)
    kept_edited: int = 0
    kept_linked: int = 0
    already_hidden: int = 0


async def plan_undo(db: AsyncSession, run_id: str) -> UndoPlan:
    """The run's rows, sorted into hide / keep (the reader's hand, or a row a duplicate is hidden
    behind) / already hidden."""
    rows = list(
        (await db.execute(select(Transaction).where(Transaction.import_run_id == run_id))).scalars().all()
    )
    ids = [row.id for row in rows]
    attached: set[str] = set()
    corrected: set[str] = set()
    stood_on: set[str] = set()
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        attached |= {
            str(r[0])
            for r in (
                await db.execute(
                    select(TransactionAttachment.transaction_id).where(
                        TransactionAttachment.transaction_id.in_(chunk)
                    )
                )
            ).all()
        }
        corrected |= {
            str(r[0])
            for r in (
                await db.execute(
                    select(CategorizationFeedback.transaction_id).where(
                        CategorizationFeedback.transaction_id.in_(chunk)
                    )
                )
            ).all()
        }
        # A ROW A DUPLICATE IS HIDDEN BEHIND (#1577): a later sync or import marked its own copy
        # of the booking as this row's duplicate, or the reader merged one into it. Hidden as
        # well, this row would take the booking with it. A row of this run, or of an import since
        # undone, does not hold it: that one goes, or has gone, with its own import.
        stood_on |= {
            str(r[0])
            for r in (
                await db.execute(
                    select(Transaction.duplicate_of_id)
                    .outerjoin(ImportRun, ImportRun.id == Transaction.import_run_id)
                    .where(
                        Transaction.duplicate_of_id.in_(chunk),
                        Transaction.duplicate_of_id != Transaction.id,
                        or_(
                            Transaction.import_run_id.is_(None),
                            Transaction.import_run_id != run_id,
                        ),
                        ImportRun.undone_at.is_(None),
                    )
                )
            ).all()
        }
    plan = UndoPlan(total=len(rows))
    for row in rows:
        if row.duplicate_of_id is not None:
            plan.already_hidden += 1
        elif carries_work(row, attached, corrected):
            plan.kept_edited += 1
        elif row.id in stood_on:
            plan.kept_linked += 1
        else:
            plan.hide.append(row)
    return plan


async def hidden_counts(db: AsyncSession, run_ids: list[str]) -> dict[str, tuple[int, int]]:
    """Per run: how many of its rows are hidden today (undone, or merged as duplicates), and how
    many of those are hidden behind ANOTHER row as its duplicate (#1546).

    The second is what the import marked as already there from another source, and any row of it
    merged by hand since: the rows "put back all" on the import's head in the Hidden tab restores.
    An undo's rows are not among them (each is its own survivor), and they keep their own head.

    ONE STATEMENT FOR EVERY RUN OF THE LIST (#1597): the list asked two per run, 401 for 200 runs.
    A run with nothing hidden is absent.
    """
    if not run_ids:
        return {}
    rows = (
        await db.execute(
            select(
                Transaction.import_run_id,
                func.count(),
                func.sum(case((Transaction.duplicate_of_id != Transaction.id, 1), else_=0)),
            )
            .where(
                Transaction.import_run_id.in_(run_ids),
                Transaction.duplicate_of_id.is_not(None),
            )
            .group_by(Transaction.import_run_id)
        )
    ).all()
    return {str(run_id): (int(hidden), int(marked or 0)) for run_id, hidden, marked in rows}
