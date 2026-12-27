from __future__ import annotations

import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.timezone import now_utc
from app.models.categorization_governance import (
    CategorizationDecision,
    CategorizationFeedback,
    CategorizationPolicyVersion,
    ModelTrainingRun,
)
from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction
from app.services.activity_log import record as record_activity
from app.services.category_memory import memory_keys, remember_override
from app.services.merchant_lookup import LEARNED_ALIAS, is_payment_channel, learn_merchant_alias
from app.services.shipped_rules import as_shipped, note_correction

STAGE_INTERNAL_TRANSFER = "internal_transfer"
STAGE_MEMORY = "memory"
STAGE_RULE = "rule"
STAGE_DICTIONARY = "dictionary"
STAGE_DESCRIPTION = "description"
STAGE_ML = "ml"
STAGE_TXN_CODE = "txn_code"
STAGE_FALLBACK = "fallback"

ALLOWED_STAGES = {
    STAGE_INTERNAL_TRANSFER,
    STAGE_MEMORY,
    STAGE_RULE,
    STAGE_DICTIONARY,
    STAGE_DESCRIPTION,
    STAGE_ML,
    STAGE_TXN_CODE,
    STAGE_FALLBACK,
}

# NO `mcc` OR `ob_hint` STAGE: neither the merchant category code nor the ISO 20022 purpose code is
# present on a synced row. `normalize_stage_order` drops a stage this set does not name, so a stored
# order that still lists them cleans itself on the next read — no migration.
#
# `txn_code` STAYS, and is inert: it reads `bank_transaction_code.subfamily`, a key no payload has,
# while the same object carries `code`, `sub_code` and `description` on nearly every row. Repairing
# it is a change of behaviour and belongs with a measurement, not here.
#
# `rule` BEFORE `memory` — see the note beside `_DETERMINISTIC_STAGES` in `categorization.py`.
# Changing the ORDER of this list only reaches a FRESH install: the active order lives per install in
# `categorization_policy_versions.stage_order_json` and `ensure_active_policy` never reorders it, so
# an existing database is moved by a migration instead. A stage ADDED here does reach every install:
# `normalize_stage_order` puts a stage the stored order lacks in its default place.
DEFAULT_STAGE_ORDER = [
    STAGE_INTERNAL_TRANSFER,
    STAGE_RULE,
    STAGE_MEMORY,
    STAGE_DICTIONARY,
    STAGE_DESCRIPTION,
    STAGE_ML,
    STAGE_TXN_CODE,
    STAGE_FALLBACK,
]
DEFAULT_THRESHOLDS = {
    "ml_confidence_threshold": 0.65,
}
DEFAULT_POLICY_ID = "catpol_v1_default"
DEFAULT_POLICY_LABEL = "v1-default"

FEEDBACK_STATUS_PENDING = "pending"
FEEDBACK_STATUS_APPROVED = "approved"
FEEDBACK_STATUS_REJECTED = "rejected"
ALLOWED_FEEDBACK_STATUSES = {
    FEEDBACK_STATUS_PENDING,
    FEEDBACK_STATUS_APPROVED,
    FEEDBACK_STATUS_REJECTED,
}

_TIMING_REGRESSION_MIN_DELTA_MS = 5.0
_TIMING_REGRESSION_MIN_RELATIVE_PCT = 20.0


def normalize_stage_order(raw: list[str] | None) -> list[str]:
    """Validate and normalize policy stage order while preserving safety invariants.

    A STAGE THE STORED ORDER LACKS IS PUT IN ITS DEFAULT PLACE. The active order is data per
    install, and a stored order can predate a stage: one that names no `description` stage would
    never run the type-of-business words (R3). The order a reader chose is kept as it stands; what
    it does not name is added where the default puts it, right after the default's predecessor that
    is present. A stage that is missing is a gap, not a preference — no screen has let anyone leave
    one out since #1291.
    """
    ordered_middle: list[str] = []
    seen: set[str] = set()

    for stage in raw or []:
        normalized = str(stage).strip().lower()
        if normalized not in ALLOWED_STAGES:
            continue
        if normalized in {STAGE_INTERNAL_TRANSFER, STAGE_FALLBACK}:
            continue
        if normalized in seen:
            continue
        seen.add(normalized)
        ordered_middle.append(normalized)

    default_middle = [s for s in DEFAULT_STAGE_ORDER if s not in {STAGE_INTERNAL_TRANSFER, STAGE_FALLBACK}]
    for i, stage in enumerate(default_middle):
        if stage in seen:
            continue
        predecessors = [p for p in default_middle[:i] if p in seen]
        at = ordered_middle.index(predecessors[-1]) + 1 if predecessors else 0
        ordered_middle.insert(at, stage)
        seen.add(stage)

    return [STAGE_INTERNAL_TRANSFER, *ordered_middle, STAGE_FALLBACK]


def promote_rule_above_memory(order: list[str]) -> list[str]:
    """Swap `rule` in front of `memory`, leaving every other stage exactly where it was.

    WHY A FUNCTION AND NOT A LINE OF SQL. The active stage order is DATA: `ensure_active_policy`
    writes `DEFAULT_STAGE_ORDER` into `categorization_policy_versions.stage_order_json` the first
    time an install has no active policy, and never reconciles it afterwards. Flipping the constant
    therefore moves a fresh install and nobody else. A migration carries this to a database that has
    been running for months — and it lives here, callable, because the test suite builds its schema
    from the models and never executes a migration (#666), so logic inside `upgrade()` is logic
    nothing measures.

    A MOVE, NOT A SWAP, and the shipped default settles which. `memory, mcc, rule` has to come out
    as `rule, memory, mcc` — the list `DEFAULT_STAGE_ORDER` now holds — where a swap would have
    produced `rule, mcc, memory` and quietly demoted MCC as well. Everything the reader arranged
    around these two keeps its relative order; somebody who put `dictionary` first meant it. An
    order holding just one of the pair is returned untouched: moving a stage that is not there would
    be inventing one.
    """
    if STAGE_RULE not in order or STAGE_MEMORY not in order:
        return list(order)
    if order.index(STAGE_RULE) < order.index(STAGE_MEMORY):
        return list(order)
    without_rule = [stage for stage in order if stage != STAGE_RULE]
    at = without_rule.index(STAGE_MEMORY)
    return [*without_rule[:at], STAGE_RULE, *without_rule[at:]]


def normalize_thresholds(raw: dict[str, Any] | None) -> dict[str, float]:
    """Normalize thresholds payload into a stable validated dict."""
    merged: dict[str, Any] = {**DEFAULT_THRESHOLDS, **(raw or {})}

    try:
        ml_threshold = float(merged.get("ml_confidence_threshold", DEFAULT_THRESHOLDS["ml_confidence_threshold"]))
    except (TypeError, ValueError):
        ml_threshold = DEFAULT_THRESHOLDS["ml_confidence_threshold"]

    # nan-ok: a confidence threshold clamped to [0, 1]; a setting, never money
    ml_threshold = max(0.0, min(1.0, ml_threshold))
    return {"ml_confidence_threshold": ml_threshold}


async def ensure_active_policy(session: AsyncSession) -> CategorizationPolicyVersion:
    """Return active policy and lazily bootstrap default policy when absent."""
    active = await session.scalar(
        select(CategorizationPolicyVersion)
        .where(CategorizationPolicyVersion.is_active.is_(True))
        .order_by(CategorizationPolicyVersion.activated_at.desc(), CategorizationPolicyVersion.created_at.desc())
        .limit(1)
    )
    if active is not None:
        return active

    existing_default = await session.get(CategorizationPolicyVersion, DEFAULT_POLICY_ID)
    if existing_default is not None:
        existing_default.is_active = True
        existing_default.activated_at = now_utc()
        await session.flush()
        return existing_default

    fallback = CategorizationPolicyVersion(
        id=DEFAULT_POLICY_ID,
        version_label=DEFAULT_POLICY_LABEL,
        stage_order_json=list(DEFAULT_STAGE_ORDER),
        thresholds_json=dict(DEFAULT_THRESHOLDS),
        is_active=True,
        activated_at=now_utc(),
    )
    session.add(fallback)
    await session.flush()
    return fallback


def _chunks(seq: list[str], size: int = 900) -> list[list[str]]:
    return [seq[i : i + size] for i in range(0, len(seq), size)]


async def latest_decisions(
    session: AsyncSession, transaction_ids: Sequence[str]
) -> dict[str, CategorizationDecision]:
    """The latest decision of each of these transactions that has one, by `decided_at` and then
    `id`: one read per 900 ids."""
    latest: dict[str, CategorizationDecision] = {}
    for chunk in _chunks(list(transaction_ids)):
        for row in (
            await session.execute(
                select(CategorizationDecision).where(
                    CategorizationDecision.transaction_id.in_(chunk)
                )
            )
        ).scalars().all():
            current = latest.get(row.transaction_id)
            if current is None or (row.decided_at, row.id) > (current.decided_at, current.id):
                latest[row.transaction_id] = row
    return latest


async def record_decisions_batch(
    session: AsyncSession,
    decisions: list[dict[str, Any]],
    latest: dict[str, CategorizationDecision] | None = None,
) -> None:
    """Persist categorization decision trace rows, one per transaction: one SELECT + one bulk
    DELETE + one bulk INSERT for the whole set instead of three statements per transaction.

    Each item is a dict with keys ``transaction_id``, ``policy_version_id``, ``stage_name``,
    ``chosen_category_id``, ``confidence`` and ``explanation_json``. transaction_ids are unique
    within a batch (one decision per transaction). A decision that is still current (same policy
    version, stage, chosen category, confidence and reason it waits) is left untouched, so a full
    recategorize pass rewrites only the rows whose outcome changed; timing noise in
    ``explanation_json`` does not count. The reason it waits (``explanation_json.held``) does
    (#1914): a new cut files an answer the decision said was held, and the tester's labels file and
    the start's one-off filing read that reason. IN-clauses are chunked so an arbitrarily large
    caller batch never exceeds SQLite's bind-parameter limit.

    ``latest`` is :func:`latest_decisions` read beforehand for every transaction these decisions can
    name, by a caller that records many batches over the same rows (a bulk answer, #1531). Nothing
    is read then, only a row it holds a decision for is cleared, and it is kept true: each decision
    recorded here replaces its row's entry.
    """
    if not decisions:
        return
    kept = latest is not None
    if latest is None:
        latest = await latest_decisions(session, [d["transaction_id"] for d in decisions])

    changed: list[dict[str, Any]] = []
    for d in decisions:
        ex = latest.get(d["transaction_id"])
        if (
            ex is not None
            and ex.policy_version_id == d["policy_version_id"]
            and ex.stage_name == d["stage_name"]
            and ex.chosen_category_id == d["chosen_category_id"]
            and ex.confidence == d["confidence"]
            and (ex.explanation_json or {}).get("held") == (d["explanation_json"] or {}).get("held")
        ):
            continue
        changed.append(d)
    if not changed:
        return

    # A kept map holds every decision these rows have: a row it holds none for has none to clear.
    cleared = [d["transaction_id"] for d in changed if not kept or d["transaction_id"] in latest]
    for chunk in _chunks(cleared):
        await session.execute(
            delete(CategorizationDecision).where(
                CategorizationDecision.transaction_id.in_(chunk)
            )
        )
    added = [
        CategorizationDecision(
            id=f"catdec_{uuid.uuid4().hex[:16]}",
            transaction_id=d["transaction_id"],
            policy_version_id=d["policy_version_id"],
            stage_name=d["stage_name"],
            chosen_category_id=d["chosen_category_id"],
            confidence=d["confidence"],
            explanation_json=d["explanation_json"],
        )
        for d in changed
    ]
    session.add_all(added)
    if kept:
        latest.update((row.transaction_id, row) for row in added)


async def record_feedback(
    session: AsyncSession,
    *,
    transaction_id: str,
    previous_category_id: str | None,
    corrected_category_id: str | None,
    feedback_source: str,
) -> None:
    """Persist correction feedback row when category changed by user/admin tooling.

    Direct USER actions are authoritative and must never enter the quarantine review queue:
    both a single override (feedback_source='user_override') and a deliberate bulk categorize
    (feedback_source='bulk_action') are the user's own intent, so they are stored directly as
    APPROVED and their learning signals (CategoryMemory / merchant alias) are promoted
    immediately — the user shouldn't have to re-approve a category they just chose. Only an
    'admin_review' source (a review workflow, not a direct user edit) lands in PENDING.
    """
    if not corrected_category_id:
        return
    if previous_category_id == corrected_category_id:
        return

    # A direct user action (single edit OR a deliberate bulk categorize) is authoritative →
    # immediately approved + learned; never needs quarantine review.
    is_user_action = feedback_source in ("user_override", "bulk_action")
    status = FEEDBACK_STATUS_APPROVED if is_user_action else FEEDBACK_STATUS_PENDING
    reviewed_at = now_utc() if is_user_action else None
    if is_user_action and (txn := await session.get(Transaction, transaction_id)) is not None:
        await note_correction(session, txn, previous_category_id)

    # Wrap the entire feedback + learning-signal block in a savepoint so that any
    # constraint violation (e.g. FK on an unknown category_id, or UNIQUE on
    # CategoryMemory) only rolls back to the savepoint and never invalidates the
    # outer transaction that persists the category change itself.
    try:
        async with session.begin_nested():
            session.add(
                CategorizationFeedback(
                    id=f"catfb_{uuid.uuid4().hex[:16]}",
                    transaction_id=transaction_id,
                    previous_category_id=previous_category_id,
                    corrected_category_id=corrected_category_id,
                    feedback_source=feedback_source,
                    status=status,
                    reviewed_at=reviewed_at,
                )
            )

            # Immediately promote learning signals for any direct user action.
            if is_user_action:
                txn = await session.get(Transaction, transaction_id)
                if txn is not None:
                    # ONE COUNT PER IBAN FOR THE WHOLE ANSWER (#1378): the memory, the alias and the propagation
                    # each ask whether it is a collection account, and nothing here changes a name or an IBAN.
                    shared_iban_cache: dict[str, bool] = {}
                    await remember_override(session, txn, corrected_category_id, shared_iban_cache)
                    await learn_merchant_alias(
                        session,
                        txn.counterparty_name,
                        txn.counterparty_iban,
                        corrected_category_id,
                        description=txn.description,
                        shared_iban_cache=shared_iban_cache,
                    )
                    # THE CORRECTION IS THE RULE FOR ITS COUNTERPARTY (R8, 22 September 2026): the
                    # other rows of the same counterparty follow now, through the memory just written,
                    # rather than at the next full run. Imported here: the propagation needs the
                    # engine, and the engine imports this module.
                    from app.services.correction_propagation import propagate_correction

                    await propagate_correction(
                        session, txn, corrected_category_id, shared_iban_cache=shared_iban_cache
                    )
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "record_feedback savepoint rolled back for transaction %s (non-fatal; category change is still saved)",
            transaction_id,
            exc_info=True,
        )
        _record_not_remembered(session, 1)


def _record_not_remembered(session: AsyncSession, rows: int) -> None:
    """A correction saved while what it teaches rolled back is said in the activity log (#1971)."""
    record_activity(session, kind="category", event="category.not_remembered", detail={"rows": rows}, failed=True)


async def record_feedback_bulk(
    session: AsyncSession,
    transactions: Sequence[Transaction],
    corrected_category_id: str,
    *,
    remember: bool,
) -> list[str | None]:
    """File many rows under one category by hand (the selection bar, and each answer on the
    question screen) and, when ``remember``, learn from every row that moved. Returns each row's
    category from before, in order. The caller commits.

    THE END STATE OF ONE ``record_feedback`` PER ROW, IN THE SAME ORDER (#1531). Every row is locked
    as the reader's own filing, and every row that moved gets its ``bulk_action`` feedback row, the
    memory, the alias and the propagation, in a savepoint of its own. The order is kept because it
    shows in the result: a row that an earlier row's propagation already re-filed under this
    category did not move, so it gets no feedback row and teaches nothing, as before.

    READ ONCE PER ANSWER, NOT PER ROW (a 130-row answer took 34-42 s when it was). The rows a
    propagation can reach, every IBAN's verdict and what the engine reads before its first row are
    read once (`correction_propagation.PropagationBatch`); a memory key is written by the first row
    that brings it, and the later rows' hits on it go into one update at the end, also when such a
    row brings a new key beside it (from that first row on the key holds only this category, so the
    engine reads it the same whatever its count); an alias is learned once per name and IBAN, and
    each search string it holds is read once per answer, since a second call finds it filed here
    and writes nothing; and a counterparty's propagation runs again only when something was learned since its last one.

    A ROW THAT FAILS rolls back to its own savepoint and the rest carry on, as before. The batch
    goes with it, since the rollback may have expired its rows, and the rows after it read the
    ledger the way ``record_feedback`` does.
    """
    import logging

    from app.services.correction_propagation import PropagationBatch, propagate_correction

    learns = remember and corrected_category_id not in (CAT_INTERNAL, CAT_UNCATEGORIZED)
    batch = await PropagationBatch.load(session, transactions) if learns else None
    shared_iban_cache: dict[str, bool] = batch.shared_iban_cache if batch is not None else {}
    written: set[tuple[str, str]] = set()
    later_hits: Counter[tuple[str, str]] = Counter()
    learned_aliases: set[tuple[str | None, str | None, str | None]] = set()
    known_aliases: set[tuple[str, str]] = set()
    previous: list[str | None] = []
    not_remembered = 0

    for txn in transactions:
        previous_category_id = txn.category_id
        previous.append(previous_category_id)
        # Preserve the engine's verdict as the reversible default before the first override.
        if txn.default_category_id is None and not txn.is_manual_override:
            txn.default_category_id = previous_category_id
        txn.is_manual_override = True
        txn.is_locked_by_user = True
        txn.category_id = corrected_category_id
        await note_correction(session, txn, previous_category_id)
        # THE CHOICE IS KEPT (#1354): the memory's bootstrap passes re-learn from hand-filed rows,
        # and learned from these too while the choice lived only in the request.
        txn.memory_declined = not remember
        if not remember or previous_category_id == corrected_category_id:
            continue

        hits: list[tuple[str, str]] = []
        try:
            async with session.begin_nested():
                session.add(
                    CategorizationFeedback(
                        id=f"catfb_{uuid.uuid4().hex[:16]}",
                        transaction_id=txn.id,
                        previous_category_id=previous_category_id,
                        corrected_category_id=corrected_category_id,
                        feedback_source="bulk_action",
                        status=FEEDBACK_STATUS_APPROVED,
                        reviewed_at=now_utc(),
                    )
                )
                if learns:
                    keys = await memory_keys(session, txn, shared_iban_cache)
                    # A key an earlier row of this answer wrote holds only this category since: its
                    # hit is all that is left to add, and it waits for the end. Only the keys this
                    # row is the first to bring are written now.
                    hits = [key for key in keys if key in written]
                    fresh = [key for key in keys if key not in written]
                    if fresh:
                        await remember_override(session, txn, corrected_category_id, shared_iban_cache, keys=fresh)
                        written.update(fresh)
                        if batch is not None:
                            batch.learned_memory(fresh, corrected_category_id)
                    # The description decides what is learned only for a payment channel.
                    alias = (
                        txn.counterparty_name,
                        txn.counterparty_iban,
                        txn.description if is_payment_channel(txn.counterparty_name) else None,
                    )
                    if alias not in learned_aliases:
                        await learn_merchant_alias(
                            session,
                            txn.counterparty_name,
                            txn.counterparty_iban,
                            corrected_category_id,
                            description=txn.description,
                            shared_iban_cache=shared_iban_cache,
                            known=known_aliases,
                        )
                        learned_aliases.add(alias)
                        if batch is not None:
                            batch.learned_alias()
                    await propagate_correction(
                        session, txn, corrected_category_id, shared_iban_cache=shared_iban_cache, batch=batch
                    )
        except Exception:
            logging.getLogger(__name__).warning(
                "record_feedback_bulk savepoint rolled back for transaction %s (non-fatal; category change is still saved)",
                txn.id,
                exc_info=True,
            )
            batch = None
            written.clear()
            learned_aliases.clear()
            known_aliases.clear()
            not_remembered += 1
            continue
        later_hits.update(hits)

    if later_hits:
        now = now_utc()
        try:
            async with session.begin_nested():
                for (kind, value), extra in later_hits.items():
                    await session.execute(
                        update(CategoryMemory)
                        .where(
                            CategoryMemory.key_kind == kind,
                            CategoryMemory.key_value == value,
                            CategoryMemory.category_id == corrected_category_id,
                        )
                        .values(hit_count=CategoryMemory.hit_count + extra, last_seen=now)
                    )
        except Exception:
            logging.getLogger(__name__).warning(
                "record_feedback_bulk: the memory's later hits were rolled back (non-fatal)", exc_info=True
            )
    if not_remembered:
        _record_not_remembered(session, not_remembered)
    return previous


async def latest_decision_for_transaction(
    session: AsyncSession,
    transaction_id: str,
) -> CategorizationDecision | None:
    return await session.scalar(
        select(CategorizationDecision)
        .where(CategorizationDecision.transaction_id == transaction_id)
        .order_by(CategorizationDecision.decided_at.desc(), CategorizationDecision.id.desc())
        .limit(1)
    )


def _safe_non_negative_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0.0:
        return None
    return parsed


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]

    rank = (len(ordered) - 1) * quantile
    lower = int(rank)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = rank - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _collect_stage_duration_samples(explanations: list[dict[str, Any]]) -> dict[str, list[float]]:
    samples: dict[str, list[float]] = {}

    for explanation in explanations:
        stage_trace = explanation.get("stage_trace")
        if not isinstance(stage_trace, list):
            continue

        for step in stage_trace:
            if not isinstance(step, dict):
                continue
            stage_name = step.get("stage")
            if not isinstance(stage_name, str) or not stage_name:
                continue

            detail = step.get("detail")
            if not isinstance(detail, dict):
                continue

            duration_ms = _safe_non_negative_float(detail.get("duration_ms"))
            if duration_ms is None:
                continue

            samples.setdefault(stage_name, []).append(duration_ms)

    return samples


def _regression_severity(delta_avg_ms: float, relative_increase_pct: float) -> str:
    if delta_avg_ms >= 20.0 or relative_increase_pct >= 75.0:
        return "high"
    if delta_avg_ms >= 10.0 or relative_increase_pct >= 40.0:
        return "medium"
    return "low"


async def summarize_metrics(session: AsyncSession, *, window_days: int) -> dict[str, Any]:
    """Compute governance metrics for dashboarding and policy tuning."""
    since = now_utc() - timedelta(days=window_days)
    previous_since = since - timedelta(days=window_days)

    total_decisions = int(
        await session.scalar(
            select(func.count(CategorizationDecision.id)).where(CategorizationDecision.decided_at >= since)
        )
        or 0
    )

    feedback_count = int(
        await session.scalar(
            select(func.count(CategorizationFeedback.id)).where(CategorizationFeedback.created_at >= since)
        )
        or 0
    )

    stage_rows = (
        await session.execute(
            select(CategorizationDecision.stage_name, func.count(CategorizationDecision.id))
            .where(CategorizationDecision.decided_at >= since)
            .group_by(CategorizationDecision.stage_name)
        )
    ).all()
    previous_stage_rows = (
        await session.execute(
            select(CategorizationDecision.stage_name, func.count(CategorizationDecision.id))
            .where(
                CategorizationDecision.decided_at >= previous_since,
                CategorizationDecision.decided_at < since,
            )
            .group_by(CategorizationDecision.stage_name)
        )
    ).all()

    stage_counts = {str(stage): int(count or 0) for stage, count in stage_rows}
    previous_stage_counts = {
        str(stage): int(count or 0) for stage, count in previous_stage_rows
    }
    previous_total_decisions = sum(previous_stage_counts.values())

    non_fallback = sum(
        count for stage, count in stage_counts.items() if stage != STAGE_FALLBACK
    )

    if total_decisions > 0:
        # nan-ok: a ratio of two integer COUNTs, with `total_decisions > 0` by the branch above
        precision_proxy = max(0.0, min(1.0, 1.0 - (feedback_count / total_decisions)))
        # nan-ok: a ratio of two integer COUNTs, with `total_decisions > 0` by the branch above
        recall_proxy = max(0.0, min(1.0, non_fallback / total_decisions))
    else:
        precision_proxy = 1.0
        recall_proxy = 0.0

    stage_coverage = [
        {
            "stage": stage,
            "decisions": count,
            "coverage": round((count / total_decisions) if total_decisions else 0.0, 4),
        }
        for stage, count in sorted(stage_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    stage_drift: list[dict[str, object]] = []
    for stage in sorted(set(stage_counts) | set(previous_stage_counts)):
        current_coverage = (stage_counts.get(stage, 0) / total_decisions) if total_decisions else 0.0
        previous_coverage = (
            (previous_stage_counts.get(stage, 0) / previous_total_decisions)
            if previous_total_decisions
            else 0.0
        )
        stage_drift.append(
            {
                "stage": stage,
                "current_coverage": round(current_coverage, 4),
                "previous_coverage": round(previous_coverage, 4),
                "delta": round(current_coverage - previous_coverage, 4),
            }
        )
    stage_drift.sort(key=lambda item: (-abs(float(item["delta"])), str(item["stage"])))
    drift_values: list[float] = [abs(float(item["delta"])) for item in stage_drift]
    drift_score = round(sum(drift_values), 4)

    # Cap the explanation_json fetch to a representative sample to avoid loading
    # hundreds of thousands of JSON blobs into Python memory. 5000 rows is more
    # than enough for statistically stable timing percentiles.
    _TIMING_SAMPLE_LIMIT = 5_000

    explanation_rows = (
        await session.execute(
            select(CategorizationDecision.explanation_json)
            .where(CategorizationDecision.decided_at >= since)
            .order_by(CategorizationDecision.decided_at.desc())
            .limit(_TIMING_SAMPLE_LIMIT)
        )
    ).scalars().all()
    previous_explanation_rows = (
        await session.execute(
            select(CategorizationDecision.explanation_json)
            .where(
                CategorizationDecision.decided_at >= previous_since,
                CategorizationDecision.decided_at < since,
            )
            .order_by(CategorizationDecision.decided_at.desc())
            .limit(_TIMING_SAMPLE_LIMIT)
        )
    ).scalars().all()

    explanations = [row for row in explanation_rows if isinstance(row, dict)]
    previous_explanations = [row for row in previous_explanation_rows if isinstance(row, dict)]

    timing_samples = _collect_stage_duration_samples(explanations)
    previous_timing_samples = _collect_stage_duration_samples(previous_explanations)

    stage_timing: list[dict[str, object]] = []
    regressions: list[dict[str, object]] = []
    for stage in sorted(set(timing_samples) | set(previous_timing_samples)):
        current_samples = timing_samples.get(stage, [])
        previous_samples = previous_timing_samples.get(stage, [])

        current_avg = _mean(current_samples)
        previous_avg = _mean(previous_samples)
        delta_avg = current_avg - previous_avg if previous_samples else current_avg
        relative_delta_pct = (
            ((delta_avg / previous_avg) * 100.0)
            if previous_samples and previous_avg > 0.0
            else 0.0
        )
        regression = (
            bool(previous_samples)
            and delta_avg >= _TIMING_REGRESSION_MIN_DELTA_MS
            and relative_delta_pct >= _TIMING_REGRESSION_MIN_RELATIVE_PCT
        )

        stage_timing.append(
            {
                "stage": stage,
                "samples": len(current_samples),
                "avg_ms": round(current_avg, 3),
                "p95_ms": round(_percentile(current_samples, 0.95), 3),
                "max_ms": round(max(current_samples), 3) if current_samples else 0.0,
                "previous_avg_ms": round(previous_avg, 3),
                "delta_avg_ms": round(delta_avg, 3),
                "relative_delta_pct": round(relative_delta_pct, 2),
                "regression": regression,
            }
        )

        if regression:
            regressions.append(
                {
                    "stage": stage,
                    "severity": _regression_severity(delta_avg, relative_delta_pct),
                    "delta_avg_ms": round(delta_avg, 3),
                    "current_avg_ms": round(current_avg, 3),
                    "previous_avg_ms": round(previous_avg, 3),
                    "relative_increase_pct": round(relative_delta_pct, 2),
                }
            )

    stage_timing.sort(
        key=lambda item: (
            not bool(item["regression"]),
            -float(item["avg_ms"]),
            str(item["stage"]),
        )
    )
    severity_rank = {"high": 0, "medium": 1, "low": 2}
    regressions.sort(
        key=lambda item: (
            severity_rank.get(str(item["severity"]), 99),
            -float(item["delta_avg_ms"]),
            str(item["stage"]),
        )
    )
    regression_score_total = 0.0
    for item in regressions:
        delta_avg = _safe_non_negative_float(item.get("delta_avg_ms"))
        if delta_avg is None:
            continue
        regression_score_total += delta_avg
    regression_score = round(regression_score_total, 3)

    active_policy = await ensure_active_policy(session)
    last_training = await session.scalar(
        select(ModelTrainingRun)
        .where(ModelTrainingRun.status == "completed")
        .order_by(ModelTrainingRun.finished_at.desc(), ModelTrainingRun.created_at.desc())
        .limit(1)
    )

    return {
        "window_days": window_days,
        "total_decisions": total_decisions,
        "precision_proxy": round(precision_proxy, 4),
        "recall_proxy": round(recall_proxy, 4),
        "active_policy_version": active_policy.id,
        "active_policy_label": active_policy.version_label,
        "last_retrain_at": last_training.finished_at if last_training else None,
        "stage_coverage": stage_coverage,
        "stage_drift": stage_drift,
        "drift_score": drift_score,
        "stage_timing": stage_timing,
        "regressions": regressions,
        "regression_count": len(regressions),
        "regression_score": regression_score,
        "overview": await sorting_overview(session),
    }


async def sorting_overview(session: AsyncSession) -> dict[str, int | bool]:
    """The designer's sentence (21 September 2026, her answer on #1291): *Balance sorted {n} of
    your {total} transactions by itself.* Counts of transactions, never a percentage — a
    percentage is a figure about the engine, two counts are a figure about the reader's rows.

    THE DENOMINATOR IS WHAT BALANCE WAS ASKED ABOUT. A row the reader filed by hand is not
    Balance's to sort, so it is outside both numbers and reported on its own (`hand_filed`) —
    the dialog that clears everything names it, because that is the reader's own work. `waiting`
    is the rows behind the open questions and `sorted_by_balance` the rows Balance filed itself;
    a row whose question was closed with "I don't know" is neither (#1586). `engine_ran` tells
    zero from nothing-to-measure: with no decision ever recorded, 0 % is a statement about an
    engine that has not run.
    """
    from app.models.category_memory import CategoryMemory
    from app.models.merchant import MerchantAlias
    from app.models.rule import Rule

    async def count(stmt) -> int:  # noqa: ANN001 — a Select
        return int((await session.execute(stmt)).scalar_one())

    rows = select(func.count()).select_from(Transaction).where(Transaction.duplicate_of_id.is_(None))
    hand_filed = await count(rows.where(Transaction.is_manual_override.is_(True)))
    # THE TALLY THE PILL AND THE BELL READ (#1586, after #1358's one predicate): what Balance was
    # asked about, what it filed, and the rows behind the open questions.
    from app.services.questions import open_tally

    counts = await open_tally(session)
    decisions = await count(select(func.count()).select_from(CategorizationDecision))
    # The reader's own (#2025): a rule exactly as Balance ships it is Balance's answer.
    active = (await session.execute(select(Rule).where(Rule.is_active.is_(True)))).scalars()
    rules = sum(1 for rule in active if as_shipped(rule) is None)
    learned = await count(
        select(func.count()).select_from(MerchantAlias).where(LEARNED_ALIAS)
    ) + await count(select(func.count()).select_from(CategoryMemory))
    return {
        "transactions": counts["transactions"],
        "sorted_by_balance": counts["sorted_by_balance"],
        "waiting": counts["waiting"],
        "hand_filed": hand_filed,
        "engine_ran": decisions > 0,
        "rules": rules,
        "learned": learned,
    }
