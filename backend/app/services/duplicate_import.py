"""A statement imported twice: the count, the plan and the repair, shared by the CLI and the app (#847).

The app notices a re-imported statement itself and lets the reader repair it from the screen, with
the composite index a large ledger asks for. `scripts/undo_duplicate_import.py` calls this module,
so the two cannot drift. The rules:

  · every pair of `duplicate_pairs.same_movement`, the exact rule the duplicates screen has always
    offered, UNCAPPED: a bound on the pair scan counts fewer pairs than there are;
  · rows that ARRIVED TOGETHER (`duplicate_suspects.arrived_together`: two bank ids, one import
    run, one unstamped moment) are the source saying it happened twice, left alone unless the
    caller says `same_moment_too`; and so are two rows their source-line keys tell apart, a copy
    hidden behind either answering for it (#1964). Both are counted;
  · manual (cash) rows are never hidden here — hiding one moves an account balance and the
    endpoint does that atomically; they are counted and named;
  · a hidden copy that moved a hand-kept balance gives the move back and `undo` puts it back
    (#1566); a record written before that took none back, and its `undo` puts none back;
  · the survivor is the row carrying the reader's work; with no work the earlier row; with work on
    both and the categories disagreeing, the cluster is left visible and named. A hidden copy's
    label, exclusion from the totals and receipts go to the survivor, and `undo` takes them back;
  · when the hidden row's counterparty name is a strict prefix of the survivor's, the survivor
    takes the shorter, parsed name; the old name is recorded so `undo` can put it back.

THE COUNT IS CACHED, NEVER SCANNED ON A REQUEST PATH: the predicate takes seconds on a large
ledger. `warm_count` runs once per process start in a background task and again after every
import, merge and unmerge, and the dashboard reads the stored figure.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_local, today_local
from app.models.transaction import Transaction
from app.schemas.account import LOAN_WOULD_BE_IN_CREDIT
from app.services.duplicate_pairs import same_movement_halves
from app.services.soft_hide import mark_hidden
from app.services.transfer_matcher import reverse_manual_balance, would_lift_a_loan_into_credit

logger = logging.getLogger(__name__)

LEDGER_NAME = "undo_duplicate_import.json"


class LoanWouldBeInCredit(ValueError):
    """A row's move given back or made again would take a hand-kept loan above zero (#1952)."""


@dataclass(frozen=True)
class RepairPlan:
    """What a repair would do, computed and not yet done."""

    pairs: int
    hide: dict[str, str]  # hidden row id -> surviving row id
    rename: dict[str, str]  # surviving row id -> the parsed name it takes
    same_moment: int  # rows that arrived together with their survivor (left alone by default)
    manual_skipped: int
    kept_for_work: int
    told_apart: int = 0  # rows a source-line key of their own tells apart from their survivor
    disagreeing: list[list[str]] = field(default_factory=list)  # clusters left for a person
    rows: dict[str, Any] = field(default_factory=dict, repr=False)


@dataclass(frozen=True)
class Applied:
    hidden: int
    renamed: int
    ledger: Path | None


@dataclass(frozen=True)
class Undone:
    restored: int
    hidden_by_run: int
    names_back: int


def carries_work(row: Any, attached: set[str], corrected: set[str]) -> bool:
    """The reader's own hand on a row: the survivor is the one that has it."""
    return bool(
        row.is_manual_override
        or row.is_locked_by_user
        or (row.notes or "").strip()
        or row.splits
        or row.tags
        or row.is_recurring_override is not None
        or row.excluded_from_reports
        or (row.counterparty_label or "").strip()
        or row.id in attached
        or row.id in corrected
    )


def parsed_name_of(survivor: Any, hidden: Any) -> str | None:
    """The shorter name when the hidden row's name is a strict prefix of the survivor's."""
    long = (survivor.counterparty_name or "").strip()
    short = (hidden.counterparty_name or "").strip()
    if short and long != short and long.startswith(short):
        return short
    return None


async def suspect_pairs(db: AsyncSession) -> list[tuple[str, str]]:
    """Every pair of the exact rule the duplicates screen offers, uncapped, each once (`id < id`).

    `duplicate_pairs.same_movement` as its two `OR`-free halves, unioned: the same rows in 0.33 s
    on 50k where one `OR` took 53 s (#847). `id < id` is the caller's question, not the rule's.
    """
    t1 = Transaction.__table__.alias("t1")
    t2 = Transaction.__table__.alias("t2")
    found: set[tuple[str, str]] = set()
    for half in same_movement_halves(t1, t2):
        stmt = select(t1.c.id, t2.c.id).where(t1.c.id < t2.c.id, half)
        found.update((str(a), str(b)) for a, b in (await db.execute(stmt)).all())
    return sorted(found)


async def plan(db: AsyncSession, *, same_moment_too: bool = False) -> RepairPlan:
    """The decision, without doing it."""
    from app.models.categorization_governance import CategorizationFeedback
    from app.models.transaction_attachment import TransactionAttachment
    from app.services.duplicate_suspects import Candidate, arrived_together

    pairs = await suspect_pairs(db)
    if not pairs:
        return RepairPlan(pairs=0, hide={}, rename={}, same_moment=0, manual_skipped=0, kept_for_work=0)
    ids = {i for pair in pairs for i in pair}
    id_list = list(ids)
    rows = {
        str(t.id): t
        for t in (await db.execute(select(Transaction).where(Transaction.id.in_(id_list)))).scalars().all()
    }
    attached = {
        str(r[0])
        for r in (
            await db.execute(
                select(TransactionAttachment.transaction_id).where(
                    TransactionAttachment.transaction_id.in_(id_list)
                )
            )
        ).all()
    }
    corrected = {
        str(r[0])
        for r in (
            await db.execute(
                select(CategorizationFeedback.transaction_id).where(
                    CategorizationFeedback.transaction_id.in_(id_list)
                )
            )
        ).all()
    }

    def rank(txn_id: str) -> tuple[Any, str]:
        return (rows[txn_id].created_at, txn_id)

    parent: dict[str, str] = {i: i for i in rows}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in pairs:
        if a in parent and b in parent:
            parent[find(a)] = find(b)
    clusters: dict[str, list[str]] = defaultdict(list)
    for txn_id in rows:
        clusters[find(txn_id)].append(txn_id)

    arrivals = {txn_id: Candidate.of(row) for txn_id, row in rows.items()}
    keys: dict[str, set[str]] = {
        i: {t.source_line_hash} if t.source_line_hash else set() for i, t in rows.items()
    }
    # A copy hidden before (by the import, a merge by hand, a past repair) lends its key to its row.
    under = {i: i for i in rows}
    level = id_list
    while level:
        stmt = select(Transaction.id, Transaction.duplicate_of_id, Transaction.source_line_hash)
        stmt = stmt.where(
            Transaction.duplicate_of_id.in_(level), Transaction.duplicate_of_id != Transaction.id
        )
        found = [r for r in (await db.execute(stmt)).all() if str(r[0]) not in under]
        for hidden_id, behind, key in found:
            under[str(hidden_id)] = under[str(behind)]
            if key:
                keys[under[str(hidden_id)]].add(key)
        level = [str(r[0]) for r in found]
    survivor_of: dict[str, str] = {}
    same_moment = told_apart = 0
    manual_skipped: set[str] = set()
    kept_for_work = 0
    disagreeing: list[list[str]] = []
    for members in clusters.values():
        if len(members) < 2:
            continue
        ordered = sorted(members, key=rank)
        worked = [m for m in ordered if carries_work(rows[m], attached, corrected)]
        if not worked:
            keep = ordered[0]
        elif len({rows[m].category_id for m in worked}) > 1:
            disagreeing.append(ordered)
            continue
        else:
            keep = worked[0]
            kept_for_work += 1
        kept = set(keys[keep])
        for drop in (m for m in ordered if m != keep):
            own = keys[drop]
            if arrived_together(arrivals[drop], arrivals[keep]):
                same_moment += 1
                if not same_moment_too:
                    continue
            # Two keys are two lines: the later import read the earlier row's key (#1964). A copy
            # hidden behind either row answers for it, so what it tells apart stays visible too.
            elif own and kept and len(own | kept) > 1:
                told_apart += 1
                continue
            if drop.startswith("manual_"):
                manual_skipped.add(drop)
                continue
            survivor_of[drop] = keep
            kept |= own

    rename: dict[str, str] = {}
    for drop, keep in survivor_of.items():
        if keep in rename:
            continue
        clean = parsed_name_of(rows[keep], rows[drop])
        if clean is not None:
            rename[keep] = clean
    return RepairPlan(
        pairs=len(pairs),
        hide=survivor_of,
        rename=rename,
        same_moment=same_moment,
        manual_skipped=len(manual_skipped),
        kept_for_work=kept_for_work,
        told_apart=told_apart,
        disagreeing=disagreeing,
        rows=rows,
    )


async def apply(
    db: AsyncSession, repair: RepairPlan, *, ledger: Path | None, backup: Path | None = None
) -> Applied:
    """Do what the plan says — the soft-merge the screen's own button uses — and record it.

    The caller takes the backup and invalidates the suspects cache; this writes the rows and the
    record `undo` reads. Nothing is deleted. A copy's label, exclusion and receipts go to the row
    that stays (#1964), whose own values stand, and a row filed by hand keeps its totals (#1742)."""
    from app.models.transaction_attachment import TransactionAttachment

    renamed_from: dict[str, str | None] = {}
    labels: dict[str, str | None] = {}
    excluded: list[str] = []
    for txn_id, keep in repair.hide.items():
        copy, survivor = repair.rows[txn_id], repair.rows[keep]
        # A copy that moved a hand-kept balance gives the move back, asked first, as a merge (#1566).
        if await would_lift_a_loan_into_credit(db, copy, sign=-1):
            raise LoanWouldBeInCredit(LOAN_WOULD_BE_IN_CREDIT)
        copy.duplicate_of_id = keep
        await reverse_manual_balance(db, copy, sign=-1)
        if copy.counterparty_label and not survivor.counterparty_label:
            labels[keep] = survivor.counterparty_label
            survivor.counterparty_label = copy.counterparty_label
        if copy.excluded_from_reports and not (
            survivor.excluded_from_reports or survivor.is_manual_override
        ):
            excluded.append(keep)
            survivor.excluded_from_reports = True
    receipts: dict[str, str] = {}
    if repair.hide:
        held = select(TransactionAttachment).where(
            TransactionAttachment.transaction_id.in_(list(repair.hide))
        )
        for receipt in (await db.execute(held)).scalars().all():
            receipts[str(receipt.id)] = str(receipt.transaction_id)
            receipt.transaction = repair.rows[repair.hide[str(receipt.transaction_id)]]
    for txn_id, clean in repair.rename.items():
        renamed_from[txn_id] = repair.rows[txn_id].counterparty_name
        repair.rows[txn_id].counterparty_name = clean
    await db.commit()
    if ledger is not None:
        ledger.parent.mkdir(parents=True, exist_ok=True)
        ledger.write_text(
            json.dumps(
                {
                    "taken_at": today_local().isoformat(),
                    "hidden": sorted(repair.hide),
                    "renamed": renamed_from,
                    "backup": str(backup) if backup is not None else None,
                    # The moves taken back above, which `undo` puts back (#1566).
                    "moves_taken_back": True,
                    "handed_over": {"labels": labels, "excluded": excluded, "receipts": receipts},
                },
                indent=2,
            )
        )
    invalidate_count()
    return Applied(hidden=len(repair.hide), renamed=len(repair.rename), ledger=ledger)


async def undo(db: AsyncSession, ledger: Path) -> Undone | None:
    """Put back exactly the rows a run hid, and the names and work it moved; None with no record."""
    from app.models.transaction_attachment import TransactionAttachment

    if not ledger.exists():
        return None
    record = json.loads(ledger.read_text())
    hidden: list[str] = record["hidden"]
    # An older record lacks the key of a step its run did not take yet (names, #1566, #1964).
    renamed: dict[str, str | None] = record.get("renamed", {})
    moves_taken_back = bool(record.get("moves_taken_back"))
    handed: dict[str, Any] = record.get("handed_over", {})
    labels: dict[str, str | None] = handed.get("labels", {})
    excluded = set(handed.get("excluded", []))
    receipts: dict[str, str] = handed.get("receipts", {})
    rows = (await db.execute(select(Transaction).where(Transaction.id.in_(hidden)))).scalars().all()
    restored = 0
    for row in rows:
        if row.duplicate_of_id is not None:
            # And its move with it, asked first, as unmerge does (#1566, #1952); one request puts it back (#1994).
            if moves_taken_back and await would_lift_a_loan_into_credit(db, row, sign=1):
                raise LoanWouldBeInCredit(LOAN_WOULD_BE_IN_CREDIT)
            if not await mark_hidden(db, row, None):
                continue
            if moves_taken_back:
                await reverse_manual_balance(db, row, sign=1)
            restored += 1
    names_back = 0
    stayed = set(renamed) | set(labels) | excluded
    if stayed:
        survivors = (
            await db.execute(select(Transaction).where(Transaction.id.in_(list(stayed))))
        ).scalars().all()
        for row in survivors:
            if row.id in renamed:
                row.counterparty_name = renamed[row.id]
                names_back += 1
            if row.id in labels:
                row.counterparty_label = labels[row.id]
            if row.id in excluded:
                row.excluded_from_reports = False
    copies = {row.id: row for row in rows}
    if receipts:
        held = select(TransactionAttachment).where(
            TransactionAttachment.id.in_([int(i) for i in receipts])
        )
        for receipt in (await db.execute(held)).scalars().all():
            if receipts[str(receipt.id)] in copies:
                receipt.transaction = copies[receipts[str(receipt.id)]]
    await db.commit()
    # The record is spent: a second undo would have nothing to put back, and the screen's Undo
    # button reads the record's existence as "there is a repair to reverse".
    ledger.unlink(missing_ok=True)
    invalidate_count()
    return Undone(restored=restored, hidden_by_run=len(hidden), names_back=names_back)



@dataclass(frozen=True)
class DoubleImportCount:
    """What the notice says: rows a repair would hide, and when that was measured."""

    hidden_rows: int
    pairs: int
    measured_at: datetime


_count: DoubleImportCount | None = None
_warming: asyncio.Task[None] | None = None


def invalidate_count() -> None:
    """Forget the stored count; the next `warm_count` measures again. Called after every import,
    merge, unmerge and repair — the moments a re-imported pair can appear or vanish."""
    global _count
    _count = None


def current_count() -> DoubleImportCount | None:
    """The stored figure, or None when it has not been measured since the last change."""
    return _count


async def measure_count(db: AsyncSession) -> DoubleImportCount:
    """Run the scan and store the figure. The scan, not the request path, pays for the self-join."""
    global _count
    repair = await plan(db)
    _count = DoubleImportCount(hidden_rows=len(repair.hide), pairs=repair.pairs, measured_at=now_local())
    return _count


#: How long a scheduled measurement waits before it reads. The invalidation runs INSIDE the
#: request that changed the ledger, a line or two before that request's own commit; a task that
#: read at once would open its session on the old state and store a stale figure. Two seconds also
#: fold a burst — an import, then the matcher, then the cache — into one scan.
WARM_DELAY_S = 2.0


async def warm_count(*, delay: float = WARM_DELAY_S) -> None:
    """Measure in the background with a session of its own; failures are logged, never raised."""
    from app.core.database import AsyncSessionLocal

    try:
        if delay:
            await asyncio.sleep(delay)
        async with AsyncSessionLocal() as db:
            await measure_count(db)
    except Exception:  # noqa: BLE001 — a background measurement must not take the process down; it is logged
        logger.warning("Double-import count could not be measured.", exc_info=True)


def schedule_warm_count() -> None:
    """Kick the background measurement off, once at a time."""
    global _warming
    if _warming is not None and not _warming.done():
        return
    try:
        _warming = asyncio.get_running_loop().create_task(warm_count())
    except RuntimeError:
        logger.debug("No running loop; the double-import count is measured on the next request.")
