"""
Rules endpoints.

GET    /api/v1/rules       — all rules
POST   /api/v1/rules       — create a new rule
PATCH  /api/v1/rules/{id}  — update rule
DELETE /api/v1/rules/{id}  — delete rule
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections.abc import Set as AbstractSet
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.money import to_float_for_unconverted
from app.core.timezone import today_local
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.currency import refuse_out_of_reach, twin_code
from app.schemas.rule import (
    RuleCreate,
    RuleDeleteResult,
    RuleRead,
    RuleTestRequest,
    RuleTestResult,
    RuleTestSample,
    RuleUpdate,
    RuleWriteResult,
    nested_repeat,
    plain_iban,
)
from app.services import exact_figures, fx, shipped_rules
from app.services.activity_log import record_and_commit
from app.services.categorization import (
    RULE_FIELD_MAX_LEN,
    _rule_field_match_span,
    _sign_contradicts,
    load_income_category_ids,
    owe_full_refile,
    recategorize_all,
)

logger = logging.getLogger(__name__)

router = APIRouter()


async def _as_columns(db: AsyncSession, data: dict[str, Any]) -> dict[str, Any]:
    """A body's bounds as the float columns the engine compares hold them (ADR-0003 until #1852),
    each refused past reach first (`in_reach`, in the base): a float holds no such amount."""
    base = await fx.get_base_currency(db)
    for key in ("amount_min", "amount_max"):
        refuse_out_of_reach(data.get(key), base)
    return {
        key: to_float_for_unconverted(value) if isinstance(value, Decimal) else value
        for key, value in data.items()
    }


async def _refuse_unfileable(db: AsyncSession, category_id: str | None) -> None:
    """No category, or one a row can be filed under: the picker's list (#1968), as for a shop name (#1948)."""
    if category_id is None:
        return
    if category_id == CAT_INTERNAL:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                "cat_internal is the transfer matcher's conclusion, not a destination; "
                "a rule cannot file rows there."
            ),
        )
    category = await db.get(Category, category_id)
    if category is None or category.is_archived or category_id in (CAT_INTERNAL, CAT_UNCATEGORIZED):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Category {category_id!r} does not exist or is not one a rule can file a row under.",
        )


def _refuse_nested_repeat(pattern: str) -> None:
    if nested_repeat(pattern):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "rules.nested_repeat",
                "message": (
                    "The pattern repeats a part that itself repeats, such as (a+)+, and matching it "
                    "can take minutes on one description. Repeat the inner part only."
                ),
            },
        )


@router.get(
    "",
    response_model=list[RuleRead],
    summary="List categorisation rules",
    description="Returns all rules sorted by priority (high → low). Rules are evaluated in priority order.",
)
async def list_rules(db: AsyncSession = Depends(get_db)) -> list[RuleRead]:
    """Return all categorisation rules sorted by priority (high to low).

    An IBAN rule comes with the party behind the number — the designer's 2a of 18 September
    2026: one lookup per rule, the most recent transaction carrying that IBAN, served by
    `ix_transactions_counterparty_iban`. Only when the pattern IS one number (`plain_iban`);
    a pattern that names two accounts or a whole bank gets no lookup and no name.
    """
    result = await db.execute(select(Rule).order_by(Rule.priority.desc(), Rule.id.asc()))
    rows: list[RuleRead] = []
    for rule in result.scalars().all():
        read = _read(rule)
        if rule.match_field == "counterparty_iban":
            iban = plain_iban(rule.pattern)
            if iban is not None:
                name = await db.scalar(
                    select(Transaction.counterparty_name)
                    .where(Transaction.counterparty_iban == iban)
                    .order_by(Transaction.booking_date.desc(), Transaction.id.desc())
                    .limit(1)
                )
                read = read.model_copy(update={"single_iban": True, "counterparty_name": name})
        rows.append(read)
    return rows


def _read(rule: Rule) -> RuleRead:
    return RuleRead.model_validate(rule).model_copy(update={"shipped": shipped_rules.as_shipped(rule) is not None})


def _fold_iban_pattern(rule: Rule) -> None:
    """Store an IBAN rule the way the transaction column is stored — no spaces, upper case.

    Hers, 19 September 2026: otherwise the row shows the spaced form while the engine matches the
    folded one, and what stands there is not what happens. Only a pattern that is one plain
    number is folded; anything with regex in it is the reader's and stays as typed.
    """
    if rule.match_field != "counterparty_iban":
        return
    iban = plain_iban(rule.pattern)
    if iban is not None and iban != rule.pattern:
        rule.pattern = iban


# The preview runs a typed pattern over every transaction: each field bounded as the engine bounds
# it, the scan in a worker thread under a time limit. A repeat inside a repeat is refused before
# both (#1970): `re` holds the GIL through one match, and no time limit cuts that short.
#
# NO ROW CAP (#1391): the scan reaches the whole table, as saving the rule does. The time limit is
# the protection; a timeout says so (`rules.test_timed_out`) instead of returning a partial count.
_RULE_TEST_TIMEOUT_SECONDS = 2.0
_RULE_TEST_MAX_FIELD_LEN = RULE_FIELD_MAX_LEN


# How many field values to keep back for a pattern that matched nothing. Enough to show the shape
# of what is being searched, few enough that the answer stays a hint rather than a dump.
_RULE_TEST_MISS_SAMPLES = 3


# The twelve months the histogram draws. Anchored to the server's local today rather than to
# UTC, because a booking date is a local calendar date and a run just after midnight in
# Amsterdam would otherwise put "this month" one month back for two hours.
_RULE_TEST_MONTHS = 12


def _month_window(today: date) -> list[tuple[int, int]]:
    """The twelve calendar months ending with ``today``'s, oldest first."""
    months: list[tuple[int, int]] = []
    year, month = today.year, today.month
    for _ in range(_RULE_TEST_MONTHS):
        months.append((year, month))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    months.reverse()
    return months


def _scan_rule_matches(
    pattern: re.Pattern[str],
    rows: list[tuple],
    limit: int,
    match_field: str,
    month_index: dict[tuple[int, int], int],
    amount_min: float | None = None,
    amount_max: float | None = None,
    category_id: str | None = None,
    income_ids: AbstractSet[str] = frozenset(),
    stop: threading.Event | None = None,
) -> tuple[int, list[RuleTestSample], list[str], list[int], int, date | None, int]:
    """CPU-bound regex scan, run in a worker thread so a slow pattern cannot block the event
    loop. ``rows`` are plain tuples snapshotted from the ORM before the thread — no async ORM
    access happens off the event loop.

    IT READS A DESCRIPTION THE WAY THE ENGINE DOES, through the shared
    `categorization._rule_field_matches`. That agreement is the entire value of this endpoint: it
    exists to predict what the engine will do, so a second reading added there and not here would
    turn the button that predicts the engine into one that contradicts it.

    AND THE DIRECTION, IN THE ENGINE'S ORDER (#1018): field match, amount range, then the sign
    guard — `categorization._sign_contradicts`, the same function, so a rule aimed at an income
    category does not count the payments out it will never file. Those rows are counted apart as
    the last element, so the screen can say why the number is smaller than the pattern alone
    suggests. Without a `category_id` (or without income ids) the guard refuses nothing, which is
    its own rule for a caller that did not look the tree up.

    AND IT KEEPS A FEW MISSES. Samples are built from hits, so a pattern that matched nothing used
    to return an empty list and a count — no example, no field value, no way to see that the bank
    wrapped the text mid-word. The misses are only collected while nothing has matched, so a
    successful pattern pays nothing for them.

    AND IT STOPS WITH THE REQUEST (#1597). The time limit answers with a 422, but a thread cannot be
    cancelled from outside, so the endpoint sets ``stop`` when it stops waiting, and the scan reads
    it before every row. One row's own match is not interrupted: the bound on a field's length
    bounds that.
    """
    match_count = 0
    samples: list[RuleTestSample] = []
    misses: list[str] = []
    months = [0] * _RULE_TEST_MONTHS
    already_categorized = 0
    oldest_match: date | None = None
    refused_by_direction = 0
    for (
        tx_id,
        booking_date,
        amount,
        minor,
        currency,
        counterparty_name,
        description,
        field_value,
        is_manual_override,
        is_locked_by_user,
    ) in rows:
        if stop is not None and stop.is_set():
            break
        bounded = field_value[:_RULE_TEST_MAX_FIELD_LEN]
        matched_span = _rule_field_match_span(pattern, match_field, bounded)
        # THE AMOUNT RANGE, IN THE ENGINE'S ORDER AND WITH THE ENGINE'S COMPARISON. `categorization`
        # applies these two immediately after the field match, on `tx.amount` as it is stored —
        # signed, so money out is negative. Same order, same signs, so the count this button prints
        # is the count the engine will reach. A row outside the range is not a match and is not a
        # near miss either: the misses exist to show a pattern that read the text wrongly.
        if matched_span is not None and (
            (amount_min is not None and amount < amount_min)
            or (amount_max is not None and amount > amount_max)
        ):
            continue
        if matched_span is not None and _sign_contradicts(category_id, amount, income_ids):
            refused_by_direction += 1
            continue
        if matched_span is not None:
            match_count += 1
            slot = month_index.get((booking_date.year, booking_date.month))
            if slot is not None:
                months[slot] += 1
            if is_manual_override or is_locked_by_user:
                already_categorized += 1
            if oldest_match is None or booking_date < oldest_match:
                oldest_match = booking_date
            if len(samples) < limit:
                samples.append(
                    RuleTestSample(
                        id=tx_id,
                        booking_date=booking_date,
                        amount=exact_figures.stored(minor, amount, twin_code(currency)),
                        counterparty_name=counterparty_name,
                        description=description,
                        matched_value=matched_span,
                    )
                )
        elif not match_count and bounded and len(misses) < _RULE_TEST_MISS_SAMPLES:
            misses.append(bounded)
    return (
        match_count,
        samples,
        (misses if not match_count else []),
        months,
        already_categorized,
        oldest_match,
        refused_by_direction,
    )


@router.post(
    "/test",
    response_model=RuleTestResult,
    summary="Test a regex pattern",
    description="Tests a regex pattern against existing transactions without saving anything. Returns the match count and sample transactions.",
    responses={
        422: {
            "description": (
                "Invalid regex pattern, a pattern that repeats a repeat (`detail.code` is "
                "`rules.nested_repeat`), or one too slow to check against every transaction "
                "(`rules.test_timed_out`)"
            )
        }
    },
)
async def test_rule(
    body: RuleTestRequest,
    db: AsyncSession = Depends(get_db),
) -> RuleTestResult:
    """Test a regex pattern against existing transactions without saving anything.

    Counts how many transactions would match and returns a few examples,
    so the user can refine a rule before saving it.
    """
    _refuse_nested_repeat(body.pattern)
    pattern = re.compile(body.pattern, re.IGNORECASE)
    bounds = await _as_columns(db, {"amount_min": body.amount_min, "amount_max": body.amount_max})

    # Eight columns, not the entity: a Transaction loads its account and category joined, its
    # attachments in a second query and its raw_payload as JSON — per row, before the thread and so
    # outside the time limit that is now the scan's only bound (#1391). The sample is still the
    # newest match, hence the order.
    field = body.match_field
    result = await db.execute(
        select(
            Transaction.id,
            Transaction.booking_date,
            Transaction.amount,
            Transaction.amount_minor,
            Transaction.currency,
            Transaction.counterparty_name,
            Transaction.description,
            getattr(Transaction, field).label("match_value"),
            Transaction.is_manual_override,
            Transaction.is_locked_by_user,
        )
        .where(Transaction.duplicate_of_id.is_(None))
        .order_by(Transaction.booking_date.desc())
    )
    # Plain tuples BEFORE the thread, so the worker never touches the async session. A sample's
    # amount is its twin, read for a kept sample only (#1850); the range compares the engine's floats.
    rows: list[tuple] = [
        (tx_id, booked, amount, minor, currency, name, description, value or "", manual, locked)
        for tx_id, booked, amount, minor, currency, name, description, value, manual, locked in result.all()
    ]
    total_scanned = len(rows)
    window = _month_window(today_local())
    month_index = {month: i for i, month in enumerate(window)}
    # Only looked up when the rule names its category: the guard refuses nothing on an empty set,
    # so a preview without a category counts pattern and range exactly as before.
    income_ids = await load_income_category_ids(db) if body.category_id else frozenset()

    # The scan ends with the request (#1597): `wait_for` only stops waiting for the thread.
    stop = threading.Event()
    try:
        (
            match_count,
            samples,
            unmatched,
            months,
            already_categorized,
            oldest_match,
            refused_by_direction,
        ) = await asyncio.wait_for(
            asyncio.to_thread(
                _scan_rule_matches,
                pattern,
                rows,
                body.limit,
                field,
                month_index,
                bounds["amount_min"],
                bounds["amount_max"],
                body.category_id,
                income_ids,
                stop,
            ),
            timeout=_RULE_TEST_TIMEOUT_SECONDS,
        )
    except TimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            # A code beside the sentence: an invalid pattern is a 422 as well (the request schema
            # refuses it), and the form has to tell "took too long" from "does not parse" (#1391).
            detail={
                "code": "rules.test_timed_out",
                "message": (
                    "Pattern took too long to evaluate against every transaction (possible "
                    "catastrophic backtracking). Simplify the regex and try again."
                ),
            },
        ) from exc
    finally:
        stop.set()

    return RuleTestResult(
        match_count=match_count,
        total_scanned=total_scanned,
        samples=samples,
        unmatched_samples=unmatched,
        months=months,
        months_start=date(window[0][0], window[0][1], 1),
        already_categorized=already_categorized,
        oldest_match=oldest_match,
        refused_by_direction=refused_by_direction,
    )


# A rule write re-files the history it matches at once, as the copilot's `create_rule` does.
# SCOPED, because the full pass is not affordable inline: over the whole table `recategorize_all()`
# takes tens of seconds on a real ledger, restricted to the rows a rule matches well under one.
_REAPPLY_SCAN_TIMEOUT_SECONDS = 5.0


def _ids_matching(
    pattern: re.Pattern[str],
    match_field: str,
    rows: list[tuple[str, str]],
    stop: threading.Event | None = None,
) -> set[str]:
    """CPU-bound regex scan, run in a worker thread — same shape as `_scan_rule_matches`, reading a
    field as the engine does (#2025), and it stops with its time limit the same way (#1597)."""
    matched: set[str] = set()
    for tx_id, value in rows:
        if stop is not None and stop.is_set():
            break
        if _rule_field_match_span(pattern, match_field, value) is not None:
            matched.add(tx_id)
    return matched


async def _reapply_rule_change(
    db: AsyncSession,
    candidates: list[tuple[str, str]],
) -> tuple[int, int] | None:
    """Re-file the transactions a changed rule reaches, and report what moved.

    ``candidates`` are the ``(match_field, pattern)`` pairs the change touches — for an edit that
    is BOTH the old and the new pair, because a rule that stops matching a row has to release it
    just as much as a rule that starts matching one has to claim it.

    Nothing the reader decided by hand can be overwritten: ``recategorize_all`` filters
    ``is_manual_override=False, is_locked_by_user=False`` in its own query and
    ``apply_categorization`` skips the same rows again per row. No new guard is added here, on
    purpose — a second copy of that rule is a second place for it to drift.

    Returns ``(matched, recategorized)``: how many transactions the rule reaches, and how many
    changed category. ``matched > 0`` with ``recategorized == 0`` is a real and common outcome — the
    rows were already filed there, or the internal-transfer check owns them. ``None`` when the scan
    ran out of time (#2025): nothing was counted, and the next sync re-files the whole table.
    """
    matched: set[str] = set()
    for match_field, pattern_text in candidates:
        if nested_repeat(pattern_text):
            continue  # a pattern stored before #1970 that the engine skips as well
        try:
            pattern = re.compile(pattern_text, re.IGNORECASE)
        except re.error:
            # A stored pattern that no longer compiles cannot reach a row anyway; the write
            # schemas validate on the way in, so this is belt only.
            continue
        column = getattr(Transaction, match_field)
        rows = [
            (str(tx_id), value)
            for tx_id, value in (
                await db.execute(
                    select(Transaction.id, column).where(
                        Transaction.is_manual_override.is_(False),
                        Transaction.is_locked_by_user.is_(False),
                        column.is_not(None),
                    )
                )
            ).all()
        ]
        # The scan ends with the wait, as the preview's does (#1597).
        stop = threading.Event()
        try:
            matched |= await asyncio.wait_for(
                asyncio.to_thread(_ids_matching, pattern, match_field, rows, stop),
                timeout=_REAPPLY_SCAN_TIMEOUT_SECONDS,
            )
        except TimeoutError:
            # The rule is already stored; only the immediate re-file is skipped, and the next sync
            # owes the whole table a pass (#2025).
            logger.warning(
                "Rule re-apply scan timed out on field %s; skipping the immediate re-file.",
                match_field,
            )
            await owe_full_refile(db)
            return None
        finally:
            stop.set()

    if not matched:
        return 0, 0

    changed = await recategorize_all(
        db, transaction_ids=matched, refresh_subscriptions=False
    )
    await db.commit()
    return len(matched), changed


def _written(rule: Rule, moved: tuple[int, int] | None) -> RuleWriteResult:
    matched, recategorized = moved or (0, 0)
    return RuleWriteResult(rule=_read(rule), matched=matched, recategorized=recategorized, timed_out=moved is None)


@router.post(
    "",
    response_model=RuleWriteResult,
    status_code=status.HTTP_201_CREATED,
    summary="Create categorisation rule",
    description=(
        "Creates a new regex-based categorisation rule. The pattern is validated on creation. "
        "The rule is applied to the transactions it matches straight away — never to rows the "
        "reader categorised by hand or locked — and the response reports how many it reached "
        "and how many actually changed category."
    ),
    responses={
        422: {
            "description": (
                "Invalid regex pattern, a pattern that repeats a repeat (`detail.code` is "
                "`rules.nested_repeat`), or a category no row can be filed under"
            )
        }
    },
)
async def create_rule(
    body: RuleCreate,
    db: AsyncSession = Depends(get_db),
) -> RuleWriteResult:
    """Create a new regex-based categorisation rule and apply it to existing transactions."""
    _refuse_nested_repeat(body.pattern)
    await _refuse_unfileable(db, body.category_id)
    rule = Rule(**await _as_columns(db, dict(body)))
    _fold_iban_pattern(rule)
    db.add(rule)
    await db.commit()
    moved = await _reapply_rule_change(db, [(rule.match_field, rule.pattern)])
    # AFTER the re-apply, never before: `recategorize_all` ends in `session.expire_all()`, which
    # expires this instance too, and serialising an expired attribute would raise.
    await db.refresh(rule)
    # The log keeps the reader's own pattern and what the save moved: no counterparty, no amount.
    await record_and_commit(
        db,
        kind="rule",
        event="rule.created",
        detail={"pattern": rule.pattern, "field": rule.match_field, "moved": None if moved is None else moved[1]},
    )
    return _written(rule, moved)


@router.patch(
    "/{rule_id}",
    response_model=RuleWriteResult,
    summary="Update categorisation rule",
    description=(
        "Updates a categorisation rule and re-files the transactions the change reaches — both "
        "the rows the OLD pattern claimed and the rows the NEW one claims. Rows the reader "
        "categorised by hand or locked are never touched."
    ),
    responses={404: {"description": "Rule not found"}},
)
async def update_rule(
    rule_id: int,
    body: RuleUpdate,
    db: AsyncSession = Depends(get_db),
) -> RuleWriteResult:
    """Update an existing categorisation rule and re-apply it to existing transactions."""
    rule = await db.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    if body.pattern is not None:
        _refuse_nested_repeat(body.pattern)
    if "category_id" in body.model_fields_set:
        await _refuse_unfileable(db, body.category_id)

    # Read BEFORE the edit: a rule that stops matching a row has to release it, and after the
    # attributes are overwritten there is nothing left that knows which rows those were.
    previous = (rule.match_field, rule.pattern)

    # A SHIPPED RULE THE READER CHANGES IS THEIRS FROM NOW ON (#1889): written down for good, so no
    # restore and no reset puts the original back. Only a value that really differs counts — the
    # edit form sends all six fields on every save.
    sent = await _as_columns(db, {key: value for key, value in body if key in body.model_fields_set})
    if any(getattr(rule, f) != v for f, v in sent.items()):
        await shipped_rules.note_reader_change(db, rule, "changed")

    # `exclude_unset`, NOT `exclude_none` — a PATCH has to be able to take something away: every
    # one of `RuleUpdate`'s six fields is `X | None = None`, and the edit form sends all six on
    # every save with an emptied amount box as `null`. A body naming only `is_active` (the inline
    # switch) still touches only `is_active`.
    for field, value in sent.items():
        setattr(rule, field, value)
    _fold_iban_pattern(rule)

    await db.commit()
    candidates = [previous]
    current = (rule.match_field, rule.pattern)
    if current != previous:
        candidates.append(current)
    moved = await _reapply_rule_change(db, candidates)
    await db.refresh(rule)
    changed = sorted(body.model_fields_set)
    await record_and_commit(
        db,
        kind="rule",
        event=(
            "rule.switched" if changed == ["is_active"] else "rule.updated"
        ),
        detail={
            "pattern": rule.pattern,
            "field": rule.match_field,
            "moved": None if moved is None else moved[1],
            "active": rule.is_active,
            "fields": ", ".join(changed),
        },
    )
    return _written(rule, moved)


@router.delete(
    "/{rule_id}",
    response_model=RuleDeleteResult,
    summary="Delete categorisation rule",
    description=(
        "Deletes a categorisation rule and re-files the transactions it had claimed, so a "
        "category cannot outlive the rule that assigned it. Rows the reader categorised by hand "
        "or locked are never touched. The response reports how many transactions the rule had "
        "reached and how many changed category."
    ),
    responses={404: {"description": "Rule not found"}},
)
async def delete_rule(
    rule_id: int,
    db: AsyncSession = Depends(get_db),
) -> RuleDeleteResult:
    """Delete a categorisation rule and re-file the transactions it had claimed."""
    rule = await db.get(Rule, rule_id)
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rule not found")
    claimed = (rule.match_field, rule.pattern)
    # A shipped rule the reader deletes stays deleted (#1889): no restore and no reset brings it back.
    await shipped_rules.note_reader_change(db, rule, "deleted")
    await db.delete(rule)
    await db.commit()
    moved = await _reapply_rule_change(db, [claimed])
    await record_and_commit(
        db,
        kind="rule",
        event="rule.deleted",
        detail={"pattern": claimed[1], "field": claimed[0], "moved": None if moved is None else moved[1]},
    )
    matched, recategorized = moved or (0, 0)
    return RuleDeleteResult(matched=matched, recategorized=recategorized, timed_out=moved is None)
