"""Three-layer categorization engine.

Architecture:
  1. Hard constraints
    - skip locked/manual overrides
    - internal transfers always become ``cat_internal``
  2. Deterministic evidence layer
    - collects evidence from memory, rules, the merchant dictionary,
      the description and transaction-code hints
    - selects the highest-priority deterministic hit based on the active
      governance policy order
  3. Statistical fallback
    - runs ML only when deterministic evidence produced no category
    - final fallback assigns income/uncategorized default categories
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from statistics import median
from time import perf_counter
from typing import Any, cast

from sqlalchemy import Table, bindparam, delete, func, inspect, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload, noload
from sqlalchemy.orm.attributes import set_committed_value

# Global lock: recategorize_all must never run concurrently.
# Concurrent runs multiply memory usage (each holds a full batch in RAM)
# and produce conflicting writes.
_recategorize_lock = asyncio.Lock()
# Every caller inside `recategorize_all`: the one holding the lock and each one waiting for it.
# A caller that finds it above zero commits before it waits (#1456; the function says why).
_recategorize_callers = 0

from app.models.app_setting import AppSetting
from app.models.categorization_governance import (
    CategorizationDecision,
    CategorizationPolicyVersion,
)
from app.models.merchant import MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.rule import nested_repeat
from app.services.automatic_filing import (
    CUT_ALLOWLIST,
    filed_by_the_reader,
    held_reason,
    reader_taught,
    shipped_rule_at_the_line,
    transaction_code,
    waiting_for_the_labels,
)
from app.services.business_lexicon import is_refund as lexicon_is_refund
from app.services.business_lexicon import lookup as lexicon_lookup
from app.services.categorization_governance import (
    STAGE_DESCRIPTION,
    STAGE_DICTIONARY,
    STAGE_FALLBACK,
    STAGE_INTERNAL_TRANSFER,
    STAGE_MEMORY,
    STAGE_ML,
    STAGE_RULE,
    STAGE_TXN_CODE,
    ensure_active_policy,
    normalize_stage_order,
    normalize_thresholds,
    record_decisions_batch,
)
from app.services.categorization_ml import (
    CategorySuggestion,
    suggest_from_text,
    suggest_many_from_text,
)
from app.services.categorization_ml import auto_threshold as ml_auto_threshold
from app.services.category_memory import lookup_category, preload_memory_index, question_key
from app.services.merchant_lookup import (
    CAT_CASH,
    MerchantMatch,
    cash_taken_out,
    channel_party,
    is_payment_channel,
    lookup_merchant_match,
)
from app.services.merchant_seed import is_mortgage_lender
from app.services.model_answers import answers_for_veto
from app.services.places_model import PlacesSuggestion
from app.services.places_model import auto_threshold as places_auto_threshold
from app.services.places_model import suggest as places_suggest
from app.services.places_model import suggest_many as places_suggest_many
from app.services.sepa_remittance import rejoin_wrapped
from app.services.shipped_rules import SHIPPED_RULES, as_shipped, off_the_line
from app.services.transaction_code import lookup_by_transaction_code

logger = logging.getLogger(__name__)

from app.core.constants import CAT_INTERNAL as _CAT_INTERNAL
from app.core.constants import CAT_SALARY
from app.core.timezone import now_utc
from app.models.category import INCOME_ROOT_ID as _INCOME_ROOT_ID
from app.models.category import KIND_INCOME, Category

_CAT_UNCATEGORIZED = "cat_uncategorized"
_CAT_INCOME_OTHER = "cat_income_other"
CAT_INSURANCE = "cat_insurance"
CAT_HEALTH = "cat_health"
CAT_LOANS = "cat_loans"
CAT_HOUSING = "cat_housing"
CAT_BOUWDEPOT = "cat_construction_deposit"

# Per-stage confidence. Only the ML stage produced a numeric score before; giving every stage a
# nominal confidence turns "how sure was the engine" into a signal the SourceHint and the decision
# drawer show beside a filing. The review workbench that sorted by it went in #1313; what is filed
# on its own is decided by the 98 % cut in `automatic_filing.py` (ADR-0026), not by this number.
# Selection order is unchanged — confidence is an annotation, not a tiebreak.
_CONF_INTERNAL = 1.0
_CONF_MEMORY = 0.98
_CONF_RULE = 0.95
_CONF_TXN_CODE = 0.90
_CONF_SALARY = 0.90
# The type-of-business word: its precision is measured by the gate, not asserted here; the value
# orders it under a dictionary hit.
_CONF_DESCRIPTION = 0.70
_CONF_FALLBACK = 0.0

# Dictionary-stage confidence by source trust + specificity. Ambiguous common-word tokens
# (e.g. "total") are pruned from the curated data itself, so a single-token hit is a real brand
# (Jumbo, Netflix, …) — trusted, just less specific than a multi-word phrase.
_CONF_DICT_USER = 0.97       # a learned user alias
_CONF_DICT_SPECIFIC = 0.90   # multi-word phrase or exact IBAN match
_CONF_DICT_SINGLE = 0.80     # a single-token brand match — trusted, less specific


def _dictionary_confidence(match: MerchantMatch) -> float:
    """Score a dictionary hit: user aliases and specific (multi-word / IBAN) matches are the most
    trustworthy; a single-token brand match is slightly less specific but still trusted."""
    if match.source == "user":
        return _CONF_DICT_USER
    if match.alias_type == "iban" or match.token_count >= 2:
        return _CONF_DICT_SPECIFIC
    return _CONF_DICT_SINGLE


# A RULE THE READER WROTE GOES BEFORE A HABIT THE ENGINE DERIVED. The memory is keyed on the
# counterparty and holds exactly one category per key, so with it in front a payee who bills for
# several different things could never be told apart: hand-file one payment and every rule written
# afterwards was unreachable, because the first stage to answer wins. A rule is an explicit standing
# instruction; a memory row is something derived from what happened once. Where no rule matches, the
# memory answers exactly as it did.
#
# THIS TUPLE IS THE FALLBACK ORDER, not the live one — `_deterministic_priority` returns it only
# when the stored policy names no deterministic stage at all. It is listed here as well because a
# copy that disagrees with `DEFAULT_STAGE_ORDER` makes the edge case behave the opposite way.
_DETERMINISTIC_STAGES = (
    STAGE_RULE,
    STAGE_MEMORY,
    STAGE_DICTIONARY,
    STAGE_DESCRIPTION,
    STAGE_TXN_CODE,
)

def _lookup_description_hint(
    counterparty_name: str | None,
    description: str | None,
    amount: float | None = None,
) -> str | None:
    """The category the type-of-business words in name + description say, or None."""
    hit = lexicon_lookup(counterparty_name, description, amount)
    return hit.category_id if hit else None


@dataclass
class _StageEvaluation:
    stage_name: str
    matched: bool
    category_id: str | None = None
    source: str | None = None
    confidence: float | None = None
    detail: dict[str, Any] | None = None


def _with_duration(
    evaluation: _StageEvaluation,
    *,
    duration_ms: float,
) -> _StageEvaluation:
    detail = dict(evaluation.detail or {})
    detail["duration_ms"] = round(max(duration_ms, 0.0), 3)
    evaluation.detail = detail
    return evaluation


def _trace_step(evaluation: _StageEvaluation, *, layer: str) -> dict[str, Any]:
    step: dict[str, Any] = {
        "stage": evaluation.stage_name,
        "matched": evaluation.matched,
    }
    if evaluation.category_id is not None:
        step["category_id"] = evaluation.category_id
    if evaluation.source is not None:
        step["source"] = evaluation.source
    if evaluation.confidence is not None:
        step["confidence"] = round(float(evaluation.confidence), 4)

    detail = dict(evaluation.detail or {})
    detail.setdefault("layer", layer)
    if detail:
        step["detail"] = detail
    return step


def _deterministic_priority(stage_order: list[str]) -> list[str]:
    ordered = [stage for stage in stage_order if stage in _DETERMINISTIC_STAGES]
    return ordered or list(_DETERMINISTIC_STAGES)


# How much text either side of a match to keep when reporting WHAT matched. A bare fragment reads
# worse than a windowed one: on a `|`-joined remittance the label before the value is often the
# thing that tells a reader which field they actually caught.
_RULE_MATCH_CONTEXT_CHARS = 40
RULE_FIELD_MAX_LEN = 2_000  # the most of a field a rule reads, so a slow pattern's time has a bound


def _rule_field_match_span(
    pattern: re.Pattern[str], match_field: str, field_value: str
) -> str | None:
    """Return the matched fragment with a little context, or ``None`` when nothing matched.

    THE ANSWER AND THE VERDICT COME FROM ONE PLACE. `_rule_field_matches` is this function asking
    whether it found anything, so the rule tester cannot report a fragment from a different reading
    than the one the engine matched on — and when the repaired reading is what matched, the fragment
    is taken from THAT text, which is the reading the reader can actually see on screen.
    """
    field_value = field_value[:RULE_FIELD_MAX_LEN]
    match = pattern.search(field_value)
    if match is None and match_field == "description" and "|" in field_value:
        rejoined = rejoin_wrapped(field_value)
        match = pattern.search(rejoined)
        if match is not None:
            field_value = rejoined
    if match is None:
        return None
    start = max(0, match.start() - _RULE_MATCH_CONTEXT_CHARS)
    end = min(len(field_value), match.end() + _RULE_MATCH_CONTEXT_CHARS)
    return field_value[start:end]


def _rule_field_matches(pattern: re.Pattern[str], match_field: str, field_value: str) -> bool:
    """Search the stored value, and — for a description — the reader's repaired reading of it.

    A READER WRITES A PATTERN AGAINST WHAT THEY CAN SEE. Dutch banks cut the SEPA remittance at a
    fixed column, mid-word, and `Transaction.description` keeps that form: the screen shows
    "Netflix Monthly Subscription" because the interface glues the continuation lines back before
    drawing them, while the column holds "Netflix Monthly Su | bscription". A pattern copied off the
    screen therefore matched nothing, and the rule tester agreed with the engine — it reads the same
    column — so the one place that could have explained it confirmed the miss instead.

    ADDITIVE. The stored value is searched first and unchanged, so every rule that matches today
    still matches; the repaired reading is a second chance, never a replacement.

    DESCRIPTION ONLY. `counterparty_iban` is normalised on write and `counterparty_name` is rebuilt
    from this same remittance before it is stored, so re-gluing either would be inventing a value
    nobody ever held. The description is the one field that keeps the bank's wrapped form.
    """
    return _rule_field_match_span(pattern, match_field, field_value) is not None


def _evaluate_rule_stage(
    tx: Transaction,
    compiled_rules: list[tuple[Rule, re.Pattern[str]]],
    corrected: AbstractSet[tuple[str, str]] = frozenset(),
    known_ids: frozenset[str] = frozenset(),
) -> _StageEvaluation:
    """The first rule that matches to a fileable category (#2115), the reader's before Balance's (`shipped`, #1925)."""
    balance: _StageEvaluation | None = None
    for rule, pattern in compiled_rules:
        field_value: str = getattr(tx, rule.match_field, "") or ""
        if not _rule_field_matches(pattern, rule.match_field, field_value) or _category_absent(
            rule.category_id, known_ids, tx.category_id
        ):
            continue
        # Amount filter: rule only matches if transaction amount is within bounds.
        if rule.amount_min is not None and tx.amount < rule.amount_min:
            continue
        if rule.amount_max is not None and tx.amount > rule.amount_max:
            continue
        shipped = as_shipped(rule)
        evaluation = _StageEvaluation(
            stage_name=STAGE_RULE,
            matched=True,
            category_id=rule.category_id,
            source="rule",
            confidence=_CONF_RULE,
            detail={"rule_id": rule.id, "match_field": rule.match_field}
            | ({"shipped": shipped.pattern} if shipped is not None else {})
            | ({"corrected": True} if shipped is not None and shipped.key in corrected else {}),
        )
        if shipped is None:
            return evaluation
        balance = balance or evaluation
    return balance or _StageEvaluation(
        stage_name=STAGE_RULE,
        matched=False,
        detail={"reason": "no_rule_match"},
    )


_SHIPPED_PATTERNS = {p: re.compile(p, re.IGNORECASE) for s in SHIPPED_RULES for p in s.patterns}


def _kept_filing(tx: Transaction, compiled_rules: list[tuple[Rule, re.Pattern[str]]]) -> _StageEvaluation | None:
    """A rule's filing in the category of a rule exactly as shipped that matches it on this or an earlier
    release's pattern: what a shipped rule filed stays on every walk, only a new answer meets the cut (#1925)."""
    if tx.categorization_source != STAGE_RULE:
        return None
    for rule, _pattern in compiled_rules:
        shipped = as_shipped(rule)
        value = getattr(tx, rule.match_field, "") or ""
        if shipped is not None and shipped.category_id == tx.category_id and any(
            _rule_field_matches(_SHIPPED_PATTERNS[p], rule.match_field, value) for p in shipped.patterns
        ):
            return _StageEvaluation(
                stage_name=STAGE_RULE,
                matched=True,
                category_id=rule.category_id,
                source="rule",
                confidence=_CONF_RULE,
                detail={"rule_id": rule.id, "match_field": rule.match_field, "shipped": shipped.pattern, "kept": True},
            )
    return None


INCOME_ROOT_ID = _INCOME_ROOT_ID


def _sign_contradicts(category_id: str | None, amount: float | None, income_ids: AbstractSet[str]) -> bool:
    """A payment OUT filed under an income category — the one direction the engine refuses.

    The one kind of wrong answer that is mechanical: money going out is never income, whatever a
    rule, the memory or the model believes. The memory answers at certainty 1.0 and has no sign
    test, so one POSITIVE payment from a party filed as income would teach it to answer income for
    every later payment to that party; the model reaches the same place from its own text features.

    ONE DIRECTION ONLY (#1018). A positive amount may land wherever the winning stage puts it: a
    refund from Albert Heijn belongs inside Boodschappen, where reports and envelopes expect it, not
    in the default that books every positive amount as Overige inkomsten. Only the mirror image is
    refused.

    Empty `income_ids` means the caller did not look them up, and then nothing is refused — a
    check that cannot see the tree may not silently reject on it.
    """
    if not income_ids or category_id is None or amount is None or amount == 0:
        return False
    return amount < 0 and category_id in income_ids


async def load_income_category_ids(session: AsyncSession) -> frozenset[str]:
    """Every category whose `kind` is income — `cat_income` and what hangs under it — read once per run."""
    rows = await session.execute(select(Category.id).where(Category.kind == KIND_INCOME))
    return frozenset(rows.scalars().all())


async def load_category_ids(session: AsyncSession) -> frozenset[str]:
    """Every category id a row can still be filed under, read once per run: not deleted, not archived.

    WHY A RUN NEEDS THIS AT ALL (#1219). The static maps below name category ids by hand — the merchant
    map points at `cat_shopping` alone in dozens of places — and nothing ever
    made those names true. The seeded spend categories carry `is_system = 0`, so a reader may
    hard-delete one the moment no transaction and no rule still reference it, and SQLite runs with
    `PRAGMA foreign_keys = ON`: filing under an id that is gone raised `IntegrityError` and took the
    whole re-run down. A delete without `hard` archives (#1968): no picker offers it, and no new row.
    """
    rows = await session.execute(select(Category.id).where(Category.is_archived.is_(False)))
    return frozenset(rows.scalars().all())


def _category_absent(category_id: str | None, known_ids: frozenset[str], carried: str | None = None) -> bool:
    """The answer names a category no row may be filed under — unless the row `carried` it already.

    Empty `known_ids` means the caller did not look them up, and then nothing is refused — the
    stance `_sign_contradicts` already takes one screen up, for the same reason: a check that
    cannot see the tree may not silently reject on it. An archived category keeps its rows (#1968).
    """
    if not known_ids or category_id is None or category_id == carried:
        return False
    return category_id not in known_ids


@dataclass(frozen=True)
class EngineTables:
    """What `apply_categorization` reads before its first row: the income and the known category
    ids, the active rules compiled, the active policy, and the shipped rules off the line here.

    READ ONCE BY A CALLER THAT RUNS THE ENGINE MANY TIMES (#1531). A bulk answer runs it once for
    every row that moved, over that counterparty's other rows, and each run read these again
    (`scripts.bench_bulk_answer`). An answer writes no category and no rule, and the policy is the
    one the first read settles, so the first run's reads are every later run's.
    """

    income_ids: frozenset[str]
    known_ids: frozenset[str]
    compiled_rules: list[tuple[Rule, re.Pattern[str]]]
    policy: CategorizationPolicyVersion
    off_the_line: frozenset[tuple[str, str]] = frozenset()


async def load_engine_tables(session: AsyncSession) -> EngineTables:
    """Read what `apply_categorization` reads before its first row; see `EngineTables`."""
    # ONE QUERY FOR THE RUN. Every stage is checked against it, so it is read once rather than per
    # transaction; an empty set (no income subtree, a fresh schema) refuses nothing.
    income_ids = await load_income_category_ids(session)
    # THE SAME SHAPE, ONE ROW OVER: read once, checked by every stage. See `load_category_ids`.
    known_ids = await load_category_ids(session)

    compiled = await compiled_rules(session)
    policy = await ensure_active_policy(session)
    return EngineTables(income_ids, known_ids, compiled, policy, await off_the_line(session))


async def compiled_rules(session: AsyncSession) -> list[tuple[Rule, re.Pattern[str]]]:
    """The active rules in the order the rule stage tries them, compiled; an invalid one skipped."""
    rules_result = await session.execute(
        select(Rule)
        .where(Rule.is_active.is_(True))
        .order_by(Rule.priority.desc(), Rule.id.asc())
    )
    return compile_rules(rules_result.scalars().all())


def compile_rules(rules: Iterable[Rule]) -> list[tuple[Rule, re.Pattern[str]]]:
    compiled: list[tuple[Rule, re.Pattern[str]]] = []
    for rule in rules:
        if nested_repeat(rule.pattern):  # saved before #1970 refused it; the Rules page marks it
            logger.warning("Rule id=%d repeats a repeat; skipped.", rule.id)
            continue
        try:
            compiled.append((rule, re.compile(rule.pattern, re.IGNORECASE)))
        except re.error:
            logger.warning(
                "Invalid regex in rule id=%d pattern=%r — skipped.",
                rule.id,
                rule.pattern,
            )
    return compiled


async def _collect_deterministic_evidence(
    *,
    session: AsyncSession,
    tx: Transaction,
    compiled_rules: list[tuple[Rule, re.Pattern[str]]],
    deterministic_priority: list[str],
    memory_index: dict[tuple[str, str], str] | None = None,
    shared_iban_cache: dict[str, bool] | None = None,
    merchant_cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None]
    | None = None,
    income_ids: frozenset[str] = frozenset(),
    known_ids: frozenset[str] = frozenset(),
    corrected: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[_StageEvaluation | None, list[dict[str, Any]]]:
    evidence_by_stage: dict[str, _StageEvaluation] = {}

    if STAGE_MEMORY in deterministic_priority:
        stage_started = perf_counter()
        memory_category = await lookup_category(
            session,
            tx.counterparty_iban,
            tx.counterparty_name,
            description=tx.description,
            memory_index=memory_index,
            shared_iban_cache=shared_iban_cache,
        )
        evidence_by_stage[STAGE_MEMORY] = _with_duration(
            _StageEvaluation(
                stage_name=STAGE_MEMORY,
                matched=bool(memory_category),
                category_id=memory_category,
                source="memory" if memory_category else None,
                confidence=_CONF_MEMORY if memory_category else None,
                detail=None if memory_category else {"reason": "no_counterparty_memory"},
            ),
            duration_ms=(perf_counter() - stage_started) * 1000.0,
        )


    if STAGE_RULE in deterministic_priority:
        stage_started = perf_counter()
        rule_answer = _evaluate_rule_stage(tx, compiled_rules, corrected, known_ids)
        if not rule_answer.matched or not reader_taught(STAGE_RULE, rule_answer.detail):
            rule_answer = _kept_filing(tx, compiled_rules) or rule_answer
        evidence_by_stage[STAGE_RULE] = _with_duration(
            rule_answer,
            duration_ms=(perf_counter() - stage_started) * 1000.0,
        )


    if STAGE_DICTIONARY in deterministic_priority:
        stage_started = perf_counter()
        dictionary_match = await lookup_merchant_match(
            session,
            tx.counterparty_iban,
            tx.counterparty_name,
            tx.description,
            cache=merchant_cache,
        )
        # CASH IS MONEY TAKEN OUT (#2268): a deposit at the machine or its fee is no withdrawal, unless
        # the reader taught the name so. Read here, not in the lookup, whose cache key leaves the
        # amount and most descriptions out.
        if (dictionary_match is not None and dictionary_match.category_id == CAT_CASH
                and dictionary_match.source != "user"
                and not cash_taken_out(tx.counterparty_name, tx.description, tx.amount)):
            dictionary_match = None
        dictionary_category = dictionary_match.category_id if dictionary_match else None
        fallback: str | None = None
        # THE OWNER'S RULE 4 (22 September 2026): an insurer's premium is Verzekeringen, an insurer's
        # payment IN — a reimbursement, a declaratie, a vergoeding — is Gezondheid. One party, two
        # directions; the list can hold one category per name, so the direction decides the other.
        if dictionary_category == CAT_INSURANCE and tx.amount is not None and tx.amount > 0:
            dictionary_category = CAT_HEALTH
        # The same shape for a lender: money OUT to DUO is the study loan being repaid, money IN
        # from DUO is the grant — Overige inkomsten, the fallback's own answer for money in from
        # anyone it does not know.
        elif dictionary_category == CAT_LOANS and tx.amount is not None and tx.amount > 0:
            dictionary_category = _CAT_INCOME_OTHER
        # Rule 3, the half the word does not carry: the mortgage lender's payment IN is the
        # bouwdepot being paid out, and its line says only "SEPA Overboeking" (production sample,
        # 22 September 2026: eight rows). A TREE WITHOUT BOUWDEPOT KEEPS WONEN (the owner, same
        # day): the money did come from the mortgage, and the reader's own answer for a leaf he
        # does not have yet is the parent, not the income bucket the fallback would reach for. A
        # fallback is asked, never filed in silence (#1984): Wonen is the question's answer.
        elif (dictionary_category == CAT_HOUSING and tx.amount is not None and tx.amount > 0
              and is_mortgage_lender(tx.counterparty_name)):
            if _category_absent(CAT_BOUWDEPOT, known_ids, tx.category_id):
                fallback = "bouwdepot_absent"
            else:
                dictionary_category = CAT_BOUWDEPOT
        evidence_by_stage[STAGE_DICTIONARY] = _with_duration(
            _StageEvaluation(
                stage_name=STAGE_DICTIONARY,
                matched=bool(dictionary_category),
                category_id=dictionary_category,
                source="dictionary" if dictionary_category else None,
                confidence=_dictionary_confidence(dictionary_match) if dictionary_match else None,
                detail=(
                    {"alias_source": dictionary_match.source, "tokens": dictionary_match.token_count}
                    | ({"fallback": fallback} if fallback else {})
                    | ({"person": True} if dictionary_match.person else {})
                    if dictionary_match
                    else {"reason": "no_dictionary_match"}
                ),
            ),
            duration_ms=(perf_counter() - stage_started) * 1000.0,
        )

    if STAGE_DESCRIPTION in deterministic_priority:
        stage_started = perf_counter()
        desc_category = _lookup_description_hint(tx.counterparty_name, tx.description, tx.amount)
        evidence_by_stage[STAGE_DESCRIPTION] = _with_duration(
            _StageEvaluation(
                stage_name=STAGE_DESCRIPTION,
                matched=bool(desc_category),
                category_id=desc_category,
                source="description" if desc_category else None,
                confidence=_CONF_DESCRIPTION if desc_category else None,
                detail=None if desc_category else {"reason": "no_description_hint"},
            ),
            duration_ms=(perf_counter() - stage_started) * 1000.0,
        )

    if STAGE_TXN_CODE in deterministic_priority:
        stage_started = perf_counter()
        txn_code_category = lookup_by_transaction_code(tx.raw_payload)
        evidence_by_stage[STAGE_TXN_CODE] = _with_duration(
            _StageEvaluation(
                stage_name=STAGE_TXN_CODE,
                matched=bool(txn_code_category),
                category_id=txn_code_category,
                source="txn_code" if txn_code_category else None,
                confidence=_CONF_TXN_CODE if txn_code_category else None,
                detail=None if txn_code_category else {"reason": "no_txn_code_hint"},
            ),
            duration_ms=(perf_counter() - stage_started) * 1000.0,
        )

    stage_trace: list[dict[str, Any]] = []
    chosen: _StageEvaluation | None = None
    # A RULE BALANCE SHIPS WAITS (#1925): for what the reader taught, and under the line for a new answer.
    balance_rule: _StageEvaluation | None = None
    for stage in deterministic_priority:
        evidence = evidence_by_stage.get(
            stage,
            _with_duration(
                _StageEvaluation(
                    stage_name=stage,
                    matched=False,
                    detail={"reason": "stage_not_evaluated"},
                ),
                duration_ms=0.0,
            ),
        )
        stage_trace.append(_trace_step(evidence, layer="deterministic_evidence"))
        if chosen is None and evidence.matched and evidence.category_id is not None:
            # THE DIRECTION OVERRULES EVERY STAGE. A payment OUT is not income, whatever the
            # memory or the model believes.
            #
            # Refusing it HERE rather than in each stage is the point. The memory answers at
            # certainty 1.0 and has no sign test, so one positive payment filed as income teaches
            # it to answer income for every later payment to that party; the model reaches the
            # same place from its own text features. Two sources, one contradiction, and a check
            # per source is two checks that can drift apart. The stage still records what it
            # believed — the trace keeps its evidence — it just does not get to be the answer.
            # THE MIRROR IS DELIBERATELY NOT ENFORCED (#1018): money coming IN may land under a
            # spending category, because that is what a refund is, and a rule that names
            # Boodschappen for Albert Heijn means the refund too.
            # A TARGET THAT IS GONE OR ARCHIVED IS NOT EVIDENCE. Refusing it here rather than at the
            # assignment is what makes the rest of the chain worth having: a dictionary hit pointing
            # at a deleted `cat_shopping` steps aside and the description keyword behind it — which
            # names a category that does exist — gets to answer.
            if _category_absent(evidence.category_id, known_ids, tx.category_id):
                stage_trace.append(
                    _trace_step(evidence, layer="rejected_category_missing"),
                )
                continue
            if _sign_contradicts(evidence.category_id, tx.amount, income_ids):
                stage_trace.append(
                    _trace_step(evidence, layer="rejected_sign_contradiction"),
                )
                continue
            if stage == STAGE_RULE and not reader_taught(stage, evidence.detail) and not (evidence.detail or {}).get("kept"):
                balance_rule = evidence
                continue
            measured = balance_rule is not None and shipped_rule_at_the_line(balance_rule.detail)
            chosen = balance_rule if measured and not reader_taught(stage, evidence.detail) else evidence

    return chosen or balance_rule, stage_trace


@dataclass
class _Predicted:
    """What the two models said about one row, asked a hundred rows at a time (#1533, #1597)."""

    own: list[CategorySuggestion]
    places: PlacesSuggestion | None
    places_threshold: float | None


def _ml_stage_skipped(tx: Transaction, *, ml_enabled: bool) -> _StageEvaluation | None:
    """The ML stage's verdict on a row the models are never asked about, or None when they are.

    One place for it, because the engine picks the rows to ask for a whole batch before it
    evaluates any row's ML stage (#1533), and the two must agree on which rows those are.
    """
    if not ml_enabled:
        return _StageEvaluation(
            stage_name=STAGE_ML,
            matched=False,
            detail={"reason": "stage_disabled"},
        )
    # A PAYMENT CHANNEL WITHOUT A PARTY IS A QUESTION, NOT A GUESS (R6). The model sees "aab retail
    # inz tikkie sepa ideal" on every Tikkie and, trained on the reader's corrections, answers
    # whatever most Tikkies were — at 0.99, since the text is identical. When the description names
    # no party there is nothing to learn from and nothing to predict on: the row falls through to
    # the fallback.
    if is_payment_channel(tx.counterparty_name) and channel_party(tx.counterparty_name, tx.description) is None:
        return _StageEvaluation(
            stage_name=STAGE_ML,
            matched=False,
            detail={"reason": "payment_channel_without_party"},
        )
    return None


def _predict_batch(rows: list[Transaction]) -> list[_Predicted]:
    """ONE `predict_proba` PER MODEL FOR A BATCH (#1533), over the rows that reach the ML stage.

    Asked row by row, the reader's model is the largest single cost of a full re-sort, because the
    pipeline's fixed work — the input checks, the column split, stacking the features — is paid per
    call. Both models read each row on its own, so a row's answer is the one it got when it was
    asked alone. The places model is asked about every such row whenever it may answer at all; its
    answer is read only for a row the reader's model leaves.
    """
    if not rows:
        return []
    own = suggest_many_from_text(
        [
            (tx.counterparty_name, tx.description, tx.amount, tx.booking_date, tx.counterparty_iban)
            for tx in rows
        ]
    )
    places_threshold = places_auto_threshold()
    places: list[PlacesSuggestion | None] = (
        places_suggest_many([(tx.counterparty_name, tx.description) for tx in rows])
        if places_threshold is not None
        else [None] * len(rows)
    )
    return [
        _Predicted(own=answer, places=place, places_threshold=places_threshold)
        for answer, place in zip(own, places, strict=True)
    ]


def _evaluate_ml_fallback(
    tx: Transaction,
    *,
    ml_enabled: bool,
    ml_confidence_threshold: float,
    predicted: _Predicted | None = None,
) -> _StageEvaluation:
    skipped = _ml_stage_skipped(tx, ml_enabled=ml_enabled)
    if skipped is not None:
        return skipped

    # From the batch's answers when `apply_categorization` asked (#1533); alone, a row asks.
    suggestions = predicted.own if predicted is not None else suggest_from_text(
        tx.counterparty_name,
        tx.description,
        amount=tx.amount,
        booking_date=tx.booking_date,
        counterparty_iban=tx.counterparty_iban,
    )
    if not suggestions:
        places = _places_model_answer(tx, predicted)
        if places is not None:
            return places
        return _StageEvaluation(
            stage_name=STAGE_ML,
            matched=False,
            detail={"reason": "no_ml_suggestions"},
        )

    top = suggestions[0]
    candidates = [
        {
            "category_id": suggestion.category_id,
            "confidence": round(float(suggestion.confidence), 4),
        }
        for suggestion in suggestions
    ]
    # THE MODEL'S OWN THRESHOLD, NEVER BELOW THE POLICY'S (R5, 22 September 2026). The model was
    # calibrated at its retrain — the lowest confidence at which it was 98 % right on counterparties
    # it had not seen — and that figure moves with the reader's corrections; the policy's 0.65 is the
    # floor under it. An older pickle without a calibration answers at the policy's threshold alone.
    calibrated = ml_auto_threshold()
    if calibrated is not None:
        ml_confidence_threshold = max(ml_confidence_threshold, calibrated)
    if top.confidence >= ml_confidence_threshold:
        return _StageEvaluation(
            stage_name=STAGE_ML,
            matched=True,
            category_id=top.category_id,
            source="ml",
            confidence=float(top.confidence),
            detail={"candidates": candidates},
        )

    places = _places_model_answer(tx, predicted)
    if places is not None:
        places.detail = {**(places.detail or {}), "own_model": {"below_threshold": round(ml_confidence_threshold, 4), "candidates": candidates}}
        return places

    return _StageEvaluation(
        stage_name=STAGE_ML,
        matched=False,
        confidence=float(top.confidence),
        detail={
            "reason": "below_threshold",
            "threshold": round(ml_confidence_threshold, 4),
            "candidates": candidates,
        },
    )


def _places_model_answer(tx: Transaction, predicted: _Predicted | None = None) -> _StageEvaluation | None:
    """The shipped places model's verdict, when it may file (R9, 22 September 2026) — or None.

    BEHIND THE READER'S OWN MODEL, AND ONLY ABOVE ITS OWN CALIBRATED LINE. The places model has read
    the long tail of 31 countries' place names and answers on a business nobody here has seen; it
    files without asking only above the threshold `places_model.calibrate` measured on THIS
    install's dictionary-decided rows (98 % right over at least fifty of them), and never when the
    file is absent or the install was never calibrated — then it is a suggestion in the trace.
    """
    threshold = predicted.places_threshold if predicted is not None else places_auto_threshold()
    if threshold is None:
        return None
    suggestion = (
        predicted.places if predicted is not None else places_suggest(tx.counterparty_name, tx.description)
    )
    if suggestion is None or suggestion.confidence < threshold:
        return None
    return _StageEvaluation(
        stage_name=STAGE_ML,
        matched=True,
        category_id=suggestion.category_id,
        source="ml",
        confidence=float(suggestion.confidence),
        detail={"model": "places", "threshold": round(threshold, 4)},
    )


def _evaluate_default_fallback(tx: Transaction) -> _StageEvaluation:
    # MONEY BACK IS NOT INCOME (the owner's rule 16, 22 September 2026): a retour or a terugstorting
    # that no stage could place waits for the reader like any unknown payment out, instead of being
    # parked under Overige inkomsten with the salary and the benefits.
    if tx.amount > 0 and lexicon_is_refund(tx.counterparty_name, tx.description, tx.amount):
        category_id = _CAT_UNCATEGORIZED
    else:
        category_id = _CAT_INCOME_OTHER if tx.amount > 0 else _CAT_UNCATEGORIZED
    return _StageEvaluation(
        stage_name=STAGE_FALLBACK,
        matched=True,
        category_id=category_id,
        source="fallback",
        confidence=_CONF_FALLBACK,
    )


# Rows a step of `apply_categorization` works through between two turns of the event loop (#1597).
# With a re-sort's caches warm, nothing a batch of 1,000 awaited suspended, and the models were
# asked about the whole batch in one synchronous call: every other request of the app waited for
# the whole batch. A turn every hundred rows of each step bounds that wait by a tenth of a batch.
_YIELD_EVERY = 100


async def apply_categorization(
    session: AsyncSession,
    transactions: list[Transaction],
    *,
    shared_iban_cache: dict[str, bool] | None = None,
    memory_index: dict[tuple[str, str], str] | None = None,
    merchant_cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None] | None = None,
    tables: EngineTables | None = None,
    latest_decisions: dict[str, CategorizationDecision] | None = None,
) -> int:
    """
    Assign categories to the given transactions based on the active rules
    in the database.

    Parameters
    ----------
    session:
        Active async database session.
    transactions:
        List of transactions to categorize.  The objects are mutated in
        place (category updated).  The caller is responsible for the commit.
    shared_iban_cache:
        Shared-IBAN verdicts for a caller that categorises one ledger in several calls and wants
        each IBAN counted once for all of them. Omitted, the call keeps its own.
    memory_index, merchant_cache:
        The memory as `preload_memory_index` reads it and the dictionary stage's answers, for the
        same caller and the same reason (#1533). Omitted, the call reads its own. A bulk answer
        passes them too (#1531) and keeps them true: it empties the cache after every alias it
        learns and writes every memory key it learns into the index.
    tables, latest_decisions:
        What `load_engine_tables` reads, and the latest decision of every row the caller may send
        (`categorization_governance.latest_decisions`), for a bulk answer that runs the engine once
        per row it files (#1531). An answer writes no category, rule or policy, and this call keeps
        the decisions true as it records its own. Omitted, the call reads its own.
    Returns
    -------
    int
        Number of transactions whose category was changed.
    """
    if not transactions:
        return 0
    if tables is None:
        tables = await load_engine_tables(session)
    income_ids, known_ids, compiled = tables.income_ids, tables.known_ids, tables.compiled_rules
    active_policy = tables.policy
    stage_order = normalize_stage_order(active_policy.stage_order_json)
    thresholds = normalize_thresholds(active_policy.thresholds_json)
    deterministic_priority = _deterministic_priority(stage_order)
    ml_enabled = STAGE_ML in stage_order
    effective_ml_threshold = thresholds["ml_confidence_threshold"]
    # The external model's answers, read once per run — and only when the reader switched it on.
    from app.core.config import get_settings

    model_answers = answers_for_veto(get_settings().CATEGORY_PROPOSALS_ENABLED)
    # Where a held answer waits: in "Uncategorized", or with no category at all on a tree that
    # somehow lost it (a seeded category can be hard-deleted once nothing references it).
    waiting_cat = None if _category_absent(_CAT_UNCATEGORIZED, known_ids) else _CAT_UNCATEGORIZED
    by_the_allowlist = await waiting_for_the_labels(session, transactions, latest_decisions)

    # Bulk-load the data the per-row deterministic lookups need so the batch loop
    # does not issue a CategoryMemory SELECT, a shared-IBAN count, and a merchant
    # IN-query for every transaction. apply_categorization only reads (never
    # writes) these tables, so a single up-front snapshot is result-equivalent.
    if memory_index is None and STAGE_MEMORY in deterministic_priority:
        memory_index = await preload_memory_index(session)
    if shared_iban_cache is None:
        shared_iban_cache = {}
    if merchant_cache is None:
        merchant_cache = {}

    changed = 0
    unplaceable = 0
    missing_targets: set[str] = set()
    decision_batch: list[dict[str, Any]] = []

    # LAYERS 1 AND 2 FOR EVERY ROW FIRST, then the models for all the rows that reach them, then
    # the filing (#1533). Which rows reach the models is known only once the deterministic
    # evidence is in. No stage reads what another row of the batch was filed as, so the order
    # changes no answer; each row keeps its own clock across the loops. Each of the three steps
    # lets the event loop run every hundred rows (#1597).
    pending: list[tuple[Transaction, str | None, _StageEvaluation | None, list[dict[str, Any]], float]] = []
    for index, tx in enumerate(transactions):
        if index % _YIELD_EVERY == 0:
            await asyncio.sleep(0)
        # Manual overrides or explicit user locks remain inviolable.
        if tx.is_manual_override or tx.is_locked_by_user:
            continue

        tx_started = perf_counter()
        previous_category_id = tx.category_id
        chosen: _StageEvaluation | None = None
        stage_trace: list[dict[str, Any]] = []

        # Layer 1: hard constraints
        internal_stage_started = perf_counter()
        if tx.is_internal_transfer:
            chosen = _with_duration(
                _StageEvaluation(
                    stage_name=STAGE_INTERNAL_TRANSFER,
                    matched=True,
                    category_id=_CAT_INTERNAL,
                    source="manual",
                    confidence=_CONF_INTERNAL,
                    detail={"reason": "is_internal_transfer"},
                ),
                duration_ms=(perf_counter() - internal_stage_started) * 1000.0,
            )
            stage_trace.append(_trace_step(chosen, layer="hard_constraints"))
        else:
            not_internal_eval = _with_duration(
                _StageEvaluation(
                    stage_name=STAGE_INTERNAL_TRANSFER,
                    matched=False,
                    detail={"reason": "not_internal_transfer"},
                ),
                duration_ms=(perf_counter() - internal_stage_started) * 1000.0,
            )
            stage_trace.append(
                _trace_step(
                    not_internal_eval,
                    layer="hard_constraints",
                )
            )

            # Layer 2: deterministic evidence
            deterministic_choice, deterministic_trace = await _collect_deterministic_evidence(
                session=session,
                tx=tx,
                compiled_rules=compiled,
                deterministic_priority=deterministic_priority,
                memory_index=memory_index,
                shared_iban_cache=shared_iban_cache,
                merchant_cache=merchant_cache,
                income_ids=income_ids,
                known_ids=known_ids,
                corrected=tables.off_the_line,
            )

            stage_trace.extend(deterministic_trace)
            chosen = deterministic_choice

        pending.append((tx, previous_category_id, chosen, stage_trace, perf_counter() - tx_started))

    asked = [
        i
        for i, (tx, _previous, chosen, _trace, _elapsed) in enumerate(pending)
        if chosen is None and _ml_stage_skipped(tx, ml_enabled=ml_enabled) is None
    ]
    # The models are asked a hundred rows at a time; a row's answer is the one it gets asked alone.
    predicted: dict[int, _Predicted] = {}
    predict_seconds = 0.0
    for start in range(0, len(asked), _YIELD_EVERY):
        await asyncio.sleep(0)
        part = asked[start : start + _YIELD_EVERY]
        predict_started = perf_counter()
        predicted.update(zip(part, _predict_batch([pending[i][0] for i in part]), strict=True))
        predict_seconds += perf_counter() - predict_started
    # Each asked row carries an equal share of the batch's prediction in its durations.
    predict_share = predict_seconds / len(asked) if asked else 0.0

    for i, (tx, previous_category_id, chosen, stage_trace, elapsed) in enumerate(pending):
        if i % _YIELD_EVERY == 0:
            await asyncio.sleep(0)
        share = predict_share if i in predicted else 0.0
        tx_started = perf_counter() - elapsed - share

        # Layer 3: statistical fallback (ML) + hard fallback
        if chosen is None:
            ml_started = perf_counter() - share
            ml_eval = _evaluate_ml_fallback(
                tx,
                ml_enabled=ml_enabled,
                ml_confidence_threshold=effective_ml_threshold,
                predicted=predicted.get(i),
            )
            stage_trace.append(
                _trace_step(
                    _with_duration(
                        ml_eval,
                        duration_ms=(perf_counter() - ml_started) * 1000.0,
                    ),
                    layer="statistical_fallback",
                )
            )
            if (
                ml_eval.matched
                and ml_eval.category_id is not None
                and not _sign_contradicts(ml_eval.category_id, tx.amount, income_ids)
                and not _category_absent(ml_eval.category_id, known_ids)
            ):
                chosen = ml_eval
            else:
                # THE MODEL TOO: when its guess contradicts the direction it does not get to be
                # the answer, and the row falls through to the default rather than being told
                # something impossible.
                fallback_started = perf_counter()
                chosen = _with_duration(
                    _evaluate_default_fallback(tx),
                    duration_ms=(perf_counter() - fallback_started) * 1000.0,
                )
                stage_trace.append(_trace_step(chosen, layer="statistical_fallback"))

        if chosen is None or chosen.category_id is None:
            # Safety net: should be unreachable because default fallback always returns a category.
            fallback_started = perf_counter()
            chosen = _with_duration(
                _evaluate_default_fallback(tx),
                duration_ms=(perf_counter() - fallback_started) * 1000.0,
            )
            stage_trace.append(_trace_step(chosen, layer="statistical_fallback"))

        if _category_absent(chosen.category_id, known_ids, tx.category_id):
            # NOWHERE LEFT TO PUT IT. Every stage fell through and even the hard fallback names a
            # category this database does not have — `cat_income_other` and `cat_internal` are as
            # deletable as the rest. The row is left exactly as the reader last saw it, which is
            # the only honest answer: untouched beats both a wrong category and an exception that
            # abandons every other row in the run.
            missing_targets.add(str(chosen.category_id))
            unplaceable += 1
            continue

        new_cat = chosen.category_id
        chosen_stage = chosen.stage_name
        chosen_source = chosen.source
        chosen_confidence = chosen.confidence

        # THE AUTOMATIC PART (#1310). The answer is always computed and recorded in the decision row
        # below; it is FILED unless the pair that decided it measured under 98 % right (a bank code
        # never measured counts as none, #1914) or a certain model answer names something else
        # (`automatic_filing.py`). Otherwise the row waits in Uncategorized, the answer stays in its
        # decision row, and the question screen offers it as the proposal.
        # The row then carries no source at all: nothing automatic was applied to it, so neither the
        # source badge nor the places calibration may read it as the dictionary's filing.
        held = None
        if new_cat is not None and new_cat != _CAT_UNCATEGORIZED and chosen_stage != STAGE_INTERNAL_TRANSFER:
            key = question_key(tx.counterparty_iban, tx.counterparty_name, tx.description) if model_answers else None
            held = held_reason(
                chosen_stage,
                chosen.detail,
                transaction_code(tx.raw_payload),
                new_cat,
                model_answers.get(key) if key else None,
                cut=CUT_ALLOWLIST if tx.id in by_the_allowlist else None,
                known_ids=known_ids,
            )
        filed_cat = waiting_cat if held else new_cat

        if tx.category_id != filed_cat:
            tx.category_id = filed_cat
            changed += 1
        # The engine's verdict, its source and its confidence: the "default" to reset an override
        # back to, and the per-row indicator. Only non-manual rows reach here (the manual skip
        # above), so these stay frozen once the user overrides. The source follows the stage that
        # decided THIS run even when the category came out the same: after an undo the row the
        # memory had filed is the lexicon's now, and the indicator should say so.
        # A held row's default is "waiting" too: resetting an override must not file the guess.
        tx.categorization_source = None if held else chosen_source
        tx.default_category_id = filed_cat
        tx.categorization_confidence = chosen_confidence

        decision_batch.append(
            {
                "transaction_id": tx.id,
                "policy_version_id": active_policy.id,
                "stage_name": chosen_stage,
                "chosen_category_id": new_cat,
                "confidence": chosen_confidence,
                "explanation_json": {
                    "stage_trace": stage_trace,
                    "source": chosen_source,
                    "policy_version": active_policy.version_label,
                    "previous_category_id": previous_category_id,
                    "result_changed": previous_category_id != filed_cat,
                    "held": held,
                    "total_duration_ms": round((perf_counter() - tx_started) * 1000.0, 3),
                },
            }
        )

    # One SELECT + bulk DELETE + bulk INSERT for the whole batch instead of three
    # statements per transaction.
    await record_decisions_batch(session, decision_batch, latest_decisions)

    if unplaceable:
        # Ids, never amounts or counterparties: a category id is schema, and the redaction filter
        # should never have to think about this line.
        logger.warning(
            "apply_categorization: %d transaction(s) left as they were — the engine's answer named "
            "%d category id(s) this database does not have (%s). A seeded category can be "
            "hard-deleted once nothing references it, and the built-in maps still point at it.",
            unplaceable,
            len(missing_targets),
            ", ".join(sorted(missing_targets)),
        )

    logger.info(
        "apply_categorization: %d/%d transactions categorized.",
        changed,
        len(transactions),
    )
    return changed


def salary_employer(tx: Transaction) -> str:
    """Whose payment a row is to the salary pass: the counterparty's IBAN, or its name without one."""
    return (tx.counterparty_iban or "").strip() or (tx.counterparty_name or "").strip()


def salary_candidates(incoming: Iterable[Transaction]) -> list[Transaction]:
    """The rows the salary pass relabels as salary, out of every incoming row: its decision without
    the session (#1647).

    An employer is confirmed by one row already filed as Salary and is a real recurring source with
    at least three incoming payments; its payments of at least half its median incoming are salary,
    except a row filed by hand or locked. It reads the rows' fields and nothing else, so the
    categorisation gate (`scripts/measure_categorisation.py`) imports it and runs this decision over
    rows of its own instead of a copy. What the cut and the reader's own filings leave of these is
    the caller's to ask (`salary_held`, `filed_by_the_reader`).
    """
    by_employer: dict[str, list[Transaction]] = defaultdict(list)
    for tx in incoming:
        key = salary_employer(tx)
        if key:
            by_employer[key].append(tx)

    candidates: list[Transaction] = []
    for txns in by_employer.values():
        if len(txns) < 3:
            continue
        if not any(t.category_id == CAT_SALARY for t in txns):
            continue  # not a confirmed employer (no keyword-identified salary payment)
        threshold = 0.5 * median([abs(float(t.amount)) for t in txns])
        for t in txns:
            if (
                t.category_id != CAT_SALARY
                and not t.is_manual_override
                and not t.is_locked_by_user
                and abs(float(t.amount)) >= threshold
            ):
                candidates.append(t)
    return candidates


def salary_held(
    tx: Transaction, model_answer: Mapping[str, Any] | None, cut: str | None = None,
    known_ids: AbstractSet[str] = frozenset(),
) -> str | None:
    """Why the salary pass leaves a candidate as it is, or None to file it: the cut, asked about the
    description stage the pass files under, with the external model's answer for the row (#1354).
    Apart from the session for the gate, like `salary_candidates` (#1647)."""
    return held_reason(
        STAGE_DESCRIPTION, None, transaction_code(tx.raw_payload), CAT_SALARY, model_answer, cut=cut,
        known_ids=known_ids,
    )


_FILED_COLUMNS = ("category_id", "categorization_source", "default_category_id", "categorization_confidence")


async def _file_unless_the_readers(session: AsyncSession, rows: Iterable[Transaction]) -> int:
    """Write what a re-sort filed on `rows` only where the row is still the engine's, and return how
    many new categories that refused (#1982): the flags were read with the rows, and a flush would
    overwrite a category the reader set since, so the changed columns go out with the flags in the WHERE."""
    table = cast(Table, Transaction.__table__)
    writes: defaultdict[tuple[str, ...], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        attrs = inspect(row).attrs
        moved = tuple(key for key in _FILED_COLUMNS if attrs[key].history.has_changes())
        for key in moved:
            set_committed_value(row, key, getattr(row, key))
        if moved:
            writes[moved].append({"row_id": row.id, **{f"new_{key}": getattr(row, key) for key in moved}})
    refused = 0
    for moved, params in writes.items():
        filed = await session.execute(
            update(table)
            .where(
                table.c.id == bindparam("row_id"),
                table.c.is_manual_override.is_(False),
                table.c.is_locked_by_user.is_(False),
            )
            .values({key: bindparam(f"new_{key}") for key in moved}),
            params,
        )
        if "category_id" in moved:
            refused += len(params) - filed.rowcount
    return refused


async def _propagate_employer_salary(session: AsyncSession) -> int:
    """Treat salary as a property of the EMPLOYER, not of the per-payment description.

    Banks include "Salaris" in the remittance only some months; the rest read just "SEPA
    Overboeking", so a keyword-only rule splits one paycheck stream across two categories (the
    keyword months land in Salary, the others in a generic income bucket). Once a counterparty is
    confirmed as a salary source — at least one keyword-identified salary payment — and is a real
    recurring income source (>= 3 incoming payments), its substantial recurring payments are
    relabelled as salary: the monthly paycheck plus extras like holiday pay / 13th month (amount
    >= half the employer's median incoming), while small one-off declarations stay other income.

    Runs as a second pass after per-transaction categorization because "confirmed employer" and
    the median paycheck are properties across a counterparty's whole history. Returns rows changed.
    """
    known_ids = await load_category_ids(session)
    if CAT_SALARY not in known_ids:
        return 0

    rows = (await session.execute(
        select(Transaction)
        .where(
            Transaction.amount > 0,
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
        )
        # Skip the account/category JOINs + attachment selectin for this bulk scan;
        # raw_payload is kept because categorization reads the transaction code from it.
        .options(
            lazyload(Transaction.account),
            lazyload(Transaction.category),
            noload(Transaction.attachments),
        )
    )).scalars().all()

    # The external model's answers, read once for the pass as the engine reads them once per run.
    from app.core.config import get_settings
    from app.services.categorization_governance import latest_decisions

    model_answers = answers_for_veto(get_settings().CATEGORY_PROPOSALS_ENABLED)
    candidates = salary_candidates(rows)
    # NEVER OVER WHAT THE READER TAUGHT (#1354): with the rules "salaris" to Salary and "vakantiegeld"
    # to other income, the holiday pay stood under Salary after every re-sort. What a rule, the memory
    # or the reader's own alias filed keeps its row; a dictionary filing's latest decision says whose
    # alias it was. One whose decision the retention prune dropped is left as it is until a full re-sort
    # decides it again: guessing it the engine's re-filed the reader's alias at every sync after 90 days.
    decisions = await latest_decisions(
        session, [t.id for t in candidates if t.categorization_source == STAGE_DICTIONARY]
    )
    by_the_allowlist = await waiting_for_the_labels(session, candidates)
    changed = 0
    for t in candidates:
        decision = decisions.get(t.id)
        if (
            not filed_by_the_reader(t.categorization_source, t.category_id, decision)
            and not (t.categorization_source == STAGE_DICTIONARY and decision is None)
            # THROUGH THE CUT, LIKE EVERY OTHER AUTOMATIC FILING (#1354): the description stage beside this
            # row's code, the model's veto, and the allowlist for a row waiting for the labels (#1926).
            and salary_held(
                t,
                model_answers.get(question_key(t.counterparty_iban, t.counterparty_name, t.description) or ""),
                CUT_ALLOWLIST if t.id in by_the_allowlist else None,
                known_ids,
            ) is None
        ):
            t.category_id = CAT_SALARY
            t.categorization_source = STAGE_DESCRIPTION
            t.categorization_confidence = _CONF_SALARY
            changed += 1
    if changed:
        changed -= await _file_unless_the_readers(session, candidates)
    return changed


async def prune_categorization_decisions(
    session: AsyncSession, *, older_than_days: int = 90
) -> int:
    """Keep `categorization_decisions` bounded: delete every row that is NOT the latest decision
    for its transaction, then drop survivors older than `older_than_days`. A full recategorize
    writes one decision per transaction each run, so without this the table grows ~N rows every
    sync (a bulk run on prod once left 296 MB / 202k rows = 8x per txn). Idempotent and cheap once
    deduped (the `transaction_id` index makes the correlated check fast). Commits. Returns rows
    deleted."""
    from datetime import timedelta

    from sqlalchemy import text

    # Keep the genuinely LATEST decision per transaction. The id is a random `catdec_<uuid>`
    # (NOT time-ordered), so order by `decided_at` with `id` only as a deterministic tiebreak —
    # not by MAX(id), which the old prune used and which kept an arbitrary row per transaction.
    deduped = await session.execute(
        text(
            "DELETE FROM categorization_decisions "
            "WHERE EXISTS (SELECT 1 FROM categorization_decisions c2 "
            "WHERE c2.transaction_id = categorization_decisions.transaction_id "
            "AND (c2.decided_at > categorization_decisions.decided_at "
            "OR (c2.decided_at = categorization_decisions.decided_at "
            "AND c2.id > categorization_decisions.id)))"
        )
    )
    # THE STORED SPELLING, NOT ISO'S: the stamps read "YYYY-MM-DD HH:MM:SS[.ffffff]" and this is a
    # text comparison, so an ISO cutoff with its "T" sorted above every stamp of its own day.
    cutoff = (now_utc() - timedelta(days=older_than_days)).strftime("%Y-%m-%d %H:%M:%S")
    aged = await session.execute(
        text("DELETE FROM categorization_decisions WHERE decided_at < :cutoff"),
        {"cutoff": cutoff},
    )
    await session.commit()
    return (deduped.rowcount or 0) + (aged.rowcount or 0)


# Rows per batch of a re-sort: each batch is read, filed and committed on its own.
_RECATEGORIZE_BATCH_SIZE = 1_000

# A RULE SAVE WHOSE RE-FILE RAN OUT OF TIME OWES THE WHOLE TABLE A PASS (#2025): a sync re-files only
# the rows it touched, so the next one runs that pass, and any pass over the whole table settles it.
REFILE_OWED_KEY = "rules.refile_owed"


async def owe_full_refile(session: AsyncSession) -> None:
    """Record that the rows a saved rule reaches still wait for it. Commits."""
    owed = sqlite_insert(AppSetting).values(key=REFILE_OWED_KEY, value=uuid.uuid4().hex)
    await session.execute(owed.on_conflict_do_update(index_elements=["key"], set_={"value": owed.excluded.value}))
    await session.commit()


async def rows_to_refile(session: AsyncSession, touched: set[str]) -> set[str] | None:
    """What a sync re-files: the rows it touched, or the whole table (`None`) while a pass is owed."""
    return None if await _owed(session) is not None else touched


async def _owed(session: AsyncSession) -> str | None:
    return await session.scalar(select(AppSetting.value).where(AppSetting.key == REFILE_OWED_KEY))


async def recategorize_all(
    session: AsyncSession,
    *,
    refresh_subscriptions: bool = True,
    transaction_ids: set[str] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> int:
    """
    Recategorize transactions that have no manual override.

    When ``transaction_ids`` is provided only those rows are processed —
    useful after an import to avoid scanning the entire table.  When
    omitted (the default) the full table is processed, which is the
    behaviour used by the sync flow and the manual recategorize endpoint.

    Processes transactions in batches of 1000 to limit peak memory usage
    and reduce write-lock duration per commit.

    One run at a time, behind a module lock; a caller that finds one in progress
    commits its session and waits its turn, never skips (#1456).

    ``on_progress`` is called after every batch with (rows seen, rows to see). It is how the
    settings screen draws "1,240 of 26,000" instead of a shimmer: this walk is minutes long on a
    real ledger and it was the only thing that knew how far along it was. Counting the work costs
    one extra `COUNT(*)` over the same predicate, once, and only when somebody is listening —
    without a callback nothing changes, which is what keeps every existing caller identical.

    Returns
    -------
    int
        Number of transactions whose category was changed.
    """
    # A SECOND CALLER WAITS ITS TURN; IT NEVER SKIPS (#1456). Every caller that passes
    # `transaction_ids` (the import, a rule save, the model's proposals, a sync) asks about
    # rows the running walk does not reliably reach: it goes up `Transaction.id` and never
    # comes back for a row that lands behind its position, and an import id is a hash, so
    # which rows land behind it is chance. A whole-table caller is no different: the run it
    # found started before whatever made it ask.
    #
    # COMMIT BEFORE WAITING. A caller usually arrives with writes it has only flushed (the
    # import's rows, the matcher's pairs), and on SQLite a flushed write holds the database's
    # write lock until its transaction ends. The run being waited for commits after every
    # batch, so waiting with that lock held would stall it for the busy timeout and then fail
    # it. Every batch below commits this session anyway; this only does it sooner, and only
    # when there is a run to wait for.
    #
    # COUNTED, NOT READ OFF THE LOCK. `Lock.locked()` is False in the tick between a release
    # and the next waiter waking up, and a caller arriving in that tick still queues behind
    # that waiter without having committed. The count holds every caller from entry to exit,
    # the one running and each one waiting, so it cannot miss one.
    global _recategorize_callers
    if _recategorize_callers:
        logger.info("recategorize_all: another run is in progress; waiting for it to finish.")
        await session.commit()
    _recategorize_callers += 1
    try:
        async with _recategorize_lock:
            # Settled at the end only as read here: a debt that arrives mid-walk waits for the next pass.
            owed = await _owed(session) if transaction_ids is None else None
            # ONE SHARED-IBAN VERDICT PER RUN, NOT PER BATCH (#1378): each costs a full scan. It rests
            # on the names seen on an IBAN, which this run does not write. The accepted edge: a sync
            # that lands a new name on an IBAN mid-run is read at the next run.
            shared_iban_cache: dict[str, bool] = {}
            # THE DICTIONARY'S ANSWERS AND THE MEMORY, ONCE PER RUN TOO (#1533): this run writes neither.
            # Each batch reads the memory and the learned names again and renews what changed since: a
            # correction, "back to automatic", a name refiled (#1971: a count of feedback saw only the first).
            merchant_cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None] = {}
            memory_index: dict[tuple[str, str], str] | None = None
            names_read: tuple[Any, ...] | None = None

            changed = 0
            seen = 0
            last_id: str | None = None

            total = 0
            if on_progress is not None:
                count_stmt = select(func.count()).select_from(Transaction).where(
                    Transaction.is_manual_override.is_(False),
                    Transaction.is_locked_by_user.is_(False),
                )
                if transaction_ids is not None:
                    count_stmt = count_stmt.where(Transaction.id.in_(transaction_ids))
                total = int((await session.execute(count_stmt)).scalar_one())
                on_progress(0, total)

            # Keyset pagination prevents all transaction IDs from being held in memory.
            while True:
                stmt = (
                    select(Transaction)
                    .where(
                        Transaction.is_manual_override.is_(False),
                        Transaction.is_locked_by_user.is_(False),
                    )
                    # Skip the account/category JOINs + attachment selectin per batch;
                    # raw_payload is kept because categorization reads the transaction code from it.
                    .options(
                        lazyload(Transaction.account),
                        lazyload(Transaction.category),
                        noload(Transaction.attachments),
                    )
                    .order_by(Transaction.id)
                    .limit(_RECATEGORIZE_BATCH_SIZE)
                )
                if transaction_ids is not None:
                    stmt = stmt.where(Transaction.id.in_(transaction_ids))
                if last_id is not None:
                    stmt = stmt.where(Transaction.id > last_id)

                batch_result = await session.execute(stmt)
                transactions: list[Transaction] = batch_result.scalars().all()
                if not transactions:
                    break

                memory_now = await preload_memory_index(session)
                if memory_now != memory_index:
                    memory_index = memory_now
                names_now = (
                    *(await session.execute(select(func.count(), func.max(MerchantAlias.id)))).one(),
                    *(
                        await session.execute(
                            select(MerchantAlias.id, MerchantAlias.category_id, MerchantAlias.search_string)
                            .where(MerchantAlias.source == "user")
                            .order_by(MerchantAlias.id)
                        )
                    ).all(),
                )
                if names_now != names_read:
                    merchant_cache = {}
                    names_read = names_now
                changed += await apply_categorization(
                    session,
                    transactions,
                    shared_iban_cache=shared_iban_cache,
                    memory_index=memory_index,
                    merchant_cache=merchant_cache,
                )
                changed -= await _file_unless_the_readers(session, transactions)
                last_id = transactions[-1].id
                await session.commit()
                if on_progress is not None:
                    seen += len(transactions)
                    on_progress(seen, total)
                # Expire all loaded objects so the identity map doesn't hold
                # all processed Transaction rows in RAM across batches.
                session.expire_all()

            # Second pass: salary is an employer-level property, not per-payment text. Propagate it
            # across each confirmed employer's recurring paychecks (keyword-less "SEPA Overboeking"
            # months included), so one paycheck stream isn't split between Salary and other income.
            salary_changed = await _propagate_employer_salary(session)
            if salary_changed:
                changed += salary_changed
                await session.commit()

            if refresh_subscriptions:
                from app.services.recurring_expenses import _refresh_flags

                flag_stats = await _refresh_flags(session)
                if (
                    flag_stats["subscription_transactions_updated"] > 0
                    or flag_stats["fixed_cost_transactions_updated"] > 0
                ):
                    await session.commit()

            # Bound the decision log at the SOURCE: this run just wrote one decision per transaction,
            # so dedupe to keep-latest-per-txn now instead of letting it bloat until the weekly prune.
            await prune_categorization_decisions(session)
            if owed is not None:
                await session.execute(
                    delete(AppSetting).where(AppSetting.key == REFILE_OWED_KEY, AppSetting.value == owed)
                )
                await session.commit()

            return changed
    finally:
        _recategorize_callers -= 1
