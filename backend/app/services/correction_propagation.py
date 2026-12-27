"""A correction is the rule for its counterparty — at once, and undoable (#1302).

THE OWNER'S RULE OF 22 SEPTEMBER 2026. Filing one row by hand already taught the memory and the
alias table (`record_feedback`), but the counterparty's OTHER rows kept the engine's old answer
until a full re-run — up to a sync interval later, and only for the rows that sync touched. The
reader saw a hairdresser's nine rows, corrected one, and the other eight stayed under Transport
until an inline prompt asked whether to "always" file them so. That extra question is gone: the
correction re-files the counterparty's other rows now, through the memory it just wrote, exactly
as a blanket rule would have. Undo is the row's "back to automatic": the memory forgets, and the
same rows are re-filed without it.

WHAT MOVES AND WHAT DOES NOT. Only rows of the same counterparty — the same memory key: the
name, or the IBAN where it is not a collection account — that the reader did not file by hand,
that are not internal transfers, and whose category differs from the choice. A reader's RULE still
comes before the memory in the engine, so a row a rule decides stays where the rule puts it. And
a counterparty the reader has filed under two categories by hand is a split, not a habit: nothing
propagates there, and the inline prompt keeps asking its question, since the memory holds one
category per key and cannot say "this much here, the rest there".

WHERE IT RUNS. From `record_feedback`, inside its savepoint: a failure here rolls back to the
savepoint and never the category change itself. A bulk answer runs it from `record_feedback_bulk`,
once for each row that moved, with a `PropagationBatch` that reads the ledger once for all of them
(#1531). The undo half runs from the PATCH endpoint's `reset_to_default`, after the forgetting.
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload, noload

from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.models.transaction import Transaction, normalized_counterparty_iban
from app.services.category_memory import (
    _is_shared_iban,
    derive_keys,
    memory_keys,
    normalize_iban,
    preload_memory_index,
    remember_override,
    split_keys,
)
from app.services.merchant_lookup import (
    MerchantMatch,
    distinct_merchants_on_ibans,
    relearn_carried_aliases,
)

if TYPE_CHECKING:
    from app.models.categorization_governance import CategorizationDecision
    from app.services.categorization import EngineTables

logger = logging.getLogger(__name__)

# One counterparty's other rows: hundreds at most on a household ledger. A cap keeps a pathological
# key (an empty name on thousands of rows) from re-filing the world inside one request.
_MAX_ROWS = 2000


class PropagationBatch:
    """What one bulk answer's propagations share, read once for all of its rows (#1531).

    THE LEDGER ONCE. `_is_split` and `_siblings` asked the database for every row filed, and both
    compare the IBAN through `upper(replace(...))`, which no index serves: two full scans of
    `transactions` per row, on top of the row's own shared-IBAN count. The batch reads every row
    with the raw name or the IBAN of a row in the answer once, and the shared-IBAN verdict on every
    IBAN among them in one more read, and answers both questions from those rows. They are the
    session's own objects, so what the answer and its propagations have filed so far is what the
    next row sees, as the queries saw it after each flush. It answers only for the rows it was
    loaded for.

    THE ENGINE'S TABLES ONCE, KEPT TRUE. `apply_categorization` read the whole memory, the category
    ids, the rules and the policy, began an empty merchant cache, and read the latest decision of
    every row it filed, on every call. The batch reads each of them once, at the answer's first run
    of the engine, and hands them to every run: the decisions for every row it was loaded for. An
    answer writes no category and no rule, and the policy is the one the first read settles; the
    batch is told of each of the answer's writes to the memory and the aliases, and the engine keeps
    the decisions true as it records its own.

    NO SECOND RUN THAT CANNOT CHANGE ANYTHING. Rows with the same raw name, IBAN and memory keys
    reach the same rows, and a later one's are the earlier one's less those filed since. With
    nothing learned in between, the engine answers each of them as it did the first time, so running
    it again writes nothing, also where the engine will not put those rows under the answer (a rule
    decides them, or the direction refuses it).
    """

    def __init__(self, shared_iban_cache: dict[str, bool]) -> None:
        self.shared_iban_cache = shared_iban_cache
        self.merchant_cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None] = {}
        self.memory_index: dict[tuple[str, str], str] | None = None
        self.engine_tables: EngineTables | None = None
        self.latest_decisions: dict[str, CategorizationDecision] | None = None
        self.row_ids: list[str] = []
        self._by_name: dict[str, list[Transaction]] = {}
        self._by_iban: dict[str, list[Transaction]] = {}
        self._learned = 0
        self._asked: dict[tuple[object, ...], int] = {}

    @classmethod
    async def load(cls, session: AsyncSession, transactions: Sequence[Transaction]) -> PropagationBatch:
        """Read the rows these transactions' propagations can reach and the verdict on every IBAN
        among them: one read per 500 names, one per 500 IBANs, one per 500 IBANs for the verdicts."""
        column = normalized_counterparty_iban()
        names: set[str] = set()
        ibans: set[str] = set()
        for txn in transactions:
            if txn.counterparty_name:
                names.add(txn.counterparty_name)
            iban = normalize_iban(txn.counterparty_iban)
            if iban:
                ibans.add(iban)
        name_list, iban_list = sorted(names), sorted(ibans)
        wheres = [Transaction.counterparty_name.in_(name_list[i : i + 500]) for i in range(0, len(name_list), 500)]
        wheres += [column.in_(iban_list[i : i + 500]) for i in range(0, len(iban_list), 500)]
        found: dict[str, Transaction] = {}
        for where in wheres:
            rows = (await session.execute(
                select(Transaction)
                .where(where, _NOT_A_DUPLICATE)
                .options(lazyload(Transaction.account), lazyload(Transaction.category), noload(Transaction.attachments))
            )).scalars().all()
            for row in rows:
                found.setdefault(row.id, row)
        batch = cls({})
        batch.row_ids = list(found)
        verdicts: set[str] = set()
        for row in found.values():
            if row.counterparty_name:
                batch._by_name.setdefault(row.counterparty_name, []).append(row)
            # What `normalized_counterparty_iban()` makes of it; an IBAN is ASCII.
            column_iban = row.counterparty_iban.replace(" ", "").upper() if row.counterparty_iban else ""
            if column_iban:
                batch._by_iban.setdefault(column_iban, []).append(row)
            iban = normalize_iban(row.counterparty_iban)
            if iban:
                verdicts.add(iban)
        counts = await distinct_merchants_on_ibans(session, verdicts)
        batch.shared_iban_cache.update({iban: count > 1 for iban, count in counts.items()})
        return batch

    def same_counterparty(self, txn: Transaction) -> list[Transaction]:
        """The rows `_same_counterparty` selects for this row: the same IBAN, or the same raw name."""
        found: dict[str, Transaction] = {}
        iban = normalize_iban(txn.counterparty_iban)
        for row in self._by_iban.get(iban, []) if iban else []:
            found.setdefault(row.id, row)
        for row in self._by_name.get(txn.counterparty_name, []) if txn.counterparty_name else []:
            found.setdefault(row.id, row)
        return list(found.values())

    def learned_memory(self, keys: Sequence[tuple[str, str]], category_id: str) -> None:
        """The answer wrote these memory keys, which hold `category_id` alone from now on."""
        self._learned += 1
        if self.memory_index is not None:
            for key in keys:
                self.memory_index[key] = category_id

    def learned_alias(self) -> None:
        """The answer learned an alias: a dictionary answer from before may differ now."""
        self._learned += 1
        self.merchant_cache.clear()

    def asked_already(self, txn: Transaction) -> bool:
        """Whether a row with this row's raw name, IBAN and keys was propagated with nothing learned
        since, so that a run for this row would write nothing. Notes this row's run otherwise."""
        signature = (
            txn.counterparty_name,
            normalize_iban(txn.counterparty_iban),
            tuple(derive_keys(txn.counterparty_iban, txn.counterparty_name, txn.description)),
        )
        if self._asked.get(signature) == self._learned:
            return True
        self._asked[signature] = self._learned
        return False

# NOT A DUPLICATE, SAID SO THE PLANNER CAN PASS OVER IT (#1530). Nearly every row is not one, but
# to SQLite's planner without statistics `duplicate_of_id IS NULL` looks like a selective lookup:
# it walked every live row through `ix_transactions_duplicate_of_id`, a full scan whose plan says
# "USING INDEX", and never reached the name and IBAN indexes the counterparty's OR can use.
# `likely()` says the test passes for almost every row, and the OR is read through those two.
_NOT_A_DUPLICATE = func.likely(Transaction.duplicate_of_id.is_(None))


def _same_counterparty(txn: Transaction):
    """The WHERE for the counterparty's rows: the same raw name, or the same IBAN."""
    clauses = []
    iban = normalize_iban(txn.counterparty_iban)
    if iban:
        clauses.append(normalized_counterparty_iban() == iban)
    if txn.counterparty_name:
        clauses.append(Transaction.counterparty_name == txn.counterparty_name)
    return or_(*clauses) if clauses else None


async def _siblings(session: AsyncSession, txn: Transaction,
                    shared_iban_cache: dict[str, bool] | None = None,
                    batch: PropagationBatch | None = None) -> list[Transaction]:
    """The counterparty's other rows that share one of this row's memory keys — the name key, or
    the IBAN key where the IBAN is not a collection account — and that the reader did not file by
    hand. Candidates come by raw name or IBAN; the memory answers by key, so only those it will
    answer are kept."""
    keys = derive_keys(txn.counterparty_iban, txn.counterparty_name, txn.description)
    same = _same_counterparty(txn)
    if not keys or same is None:
        return []
    shared = shared_iban_cache if shared_iban_cache is not None else {}
    wanted: set[tuple[str, str]] = set()
    for kind, value in keys:
        if kind == "iban" and await _is_shared_iban(session, txn.counterparty_iban or "", shared):
            continue
        wanted.add((kind, value))
    if not wanted:
        return []
    if batch is not None:
        # The query below, answered from the batch's rows; it read no duplicate to begin with.
        candidates = [
            row for row in batch.same_counterparty(txn)
            if row.id != txn.id and not row.is_manual_override and not row.is_locked_by_user
            and not row.is_internal_transfer
        ][:_MAX_ROWS]
        return [row for row in candidates
                if set(derive_keys(row.counterparty_iban, row.counterparty_name, row.description)) & wanted]
    rows = (await session.execute(
        select(Transaction)
        .where(
            same,
            Transaction.id != txn.id,
            Transaction.is_manual_override.is_(False),
            Transaction.is_locked_by_user.is_(False),
            Transaction.is_internal_transfer.is_(False),
            _NOT_A_DUPLICATE,
        )
        .options(lazyload(Transaction.account), lazyload(Transaction.category), noload(Transaction.attachments))
        .limit(_MAX_ROWS)
    )).scalars().all()
    return [row for row in rows if set(derive_keys(row.counterparty_iban, row.counterparty_name, row.description)) & wanted]


async def _is_split(session: AsyncSession, txn: Transaction, category_id: str,
                    batch: PropagationBatch | None = None) -> bool:
    """Whether the reader has filed this counterparty under another category by hand too."""
    if batch is not None:
        return any(
            row.id != txn.id and row.is_manual_override and row.category_id is not None
            and row.category_id not in (CAT_INTERNAL, CAT_UNCATEGORIZED, category_id)
            for row in batch.same_counterparty(txn)
        )
    same = _same_counterparty(txn)
    if same is None:
        return False
    other = (await session.execute(
        select(Transaction.id).where(
            same,
            Transaction.id != txn.id,
            Transaction.is_manual_override.is_(True),
            Transaction.category_id.is_not(None),
            Transaction.category_id.notin_([CAT_INTERNAL, CAT_UNCATEGORIZED, category_id]),
            _NOT_A_DUPLICATE,
        ).limit(1)
    )).first()
    return other is not None


async def propagate_correction(session: AsyncSession, txn: Transaction, category_id: str, *,
                               shared_iban_cache: dict[str, bool] | None = None,
                               batch: PropagationBatch | None = None) -> int:
    """Re-file the counterparty's other rows now that the memory knows the reader's choice.
    Returns how many rows changed category. Caller commits. ``shared_iban_cache`` carries the
    caller's shared-IBAN verdicts, so an IBAN the caller already counted is not counted again.
    ``batch`` is a bulk answer's shared reads (#1531): with it the ledger is not asked again, and
    a run that could change nothing is not made."""
    from app.services.categorization import apply_categorization, load_engine_tables
    from app.services.categorization_governance import latest_decisions

    if category_id in (CAT_INTERNAL, CAT_UNCATEGORIZED):
        return 0
    if await _is_split(session, txn, category_id, batch):
        return 0
    if batch is not None and batch.asked_already(txn):
        return 0
    siblings = [row for row in await _siblings(session, txn, shared_iban_cache, batch) if row.category_id != category_id]
    if not siblings:
        return 0
    if batch is None:
        changed = await apply_categorization(session, siblings, shared_iban_cache=shared_iban_cache)
    else:
        if batch.memory_index is None:
            batch.memory_index = await preload_memory_index(session)
        if batch.engine_tables is None:
            batch.engine_tables = await load_engine_tables(session)
        if batch.latest_decisions is None:
            batch.latest_decisions = await latest_decisions(session, batch.row_ids)
        changed = await apply_categorization(
            session, siblings, shared_iban_cache=shared_iban_cache,
            memory_index=batch.memory_index, merchant_cache=batch.merchant_cache,
            tables=batch.engine_tables, latest_decisions=batch.latest_decisions,
        )
    if changed:
        logger.info("A correction re-filed %d other row(s) of the same counterparty.", changed)
    return changed


async def propagate_unlearning(session: AsyncSession, txn: Transaction) -> int:
    """The undo half: after the memory forgot this counterparty, rebuild what the reader's OTHER
    hand-filed rows still say about it (the memory, and the learned names the reset forgot that such
    a row still teaches, #1554), then re-file the rows the memory had decided, and this row itself.
    A key those rows carry under two categories is a split and is not rebuilt (R8, #1354). Returns
    how many of the other rows were re-filed (their category may come out the same by another
    stage). Caller commits."""
    from app.services.categorization import apply_categorization

    same = _same_counterparty(txn)
    if same is None:
        return 0
    remaining = (await session.execute(
        select(Transaction).where(
            same,
            Transaction.id != txn.id,
            Transaction.is_manual_override.is_(True),
            Transaction.category_id.is_not(None),
            _NOT_A_DUPLICATE,
            # Not a filing saved with "don't remember" (#1354): rebuilding from it would teach, on
            # the reader's own undo, exactly what the reader declined to have remembered.
            Transaction.memory_declined.is_(False),
        ).options(lazyload(Transaction.account), lazyload(Transaction.category), noload(Transaction.attachments))
    )).scalars().all()
    shared: dict[str, bool] = {}
    # A SPLIT IS REBUILT AS NOTHING (R8, #1354). Written in turn, the rows left whichever came last,
    # and this row is filed through the rebuild below. Such a key stays forgotten and the engine
    # asks, as it does for a split name (`relearn_carried_aliases`).
    split = split_keys(remaining)
    for row in remaining:
        keys = [key for key in await memory_keys(session, row, shared) if key not in split]
        await remember_override(session, row, row.category_id, shared, keys=keys)
    await relearn_carried_aliases(
        session, txn.id, txn.counterparty_iban, txn.counterparty_name, txn.description, shared_iban_cache=shared
    )
    siblings = [row for row in await _siblings(session, txn) if row.categorization_source == "memory"]
    # AND THE ROW ITSELF, NOW THAT THE READER'S OTHER CHOICES ARE BACK (#1354). The caller asked the
    # engine while the memory and the aliases were forgotten, so a counterparty the reader still
    # files by hand elsewhere left the row waiting as a question, and the next re-sort filed it after
    # all. It is not counted: its caller decided it once already.
    await apply_categorization(session, [*siblings, txn])
    return len(siblings)
