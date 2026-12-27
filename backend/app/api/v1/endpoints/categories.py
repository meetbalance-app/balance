"""
Categories endpoints.

GET    /api/v1/categories              — all categories
GET    /api/v1/categories/usage        — transactions per category
GET    /api/v1/categories/suggest      — suggested category for a counterparty
POST   /api/v1/categories              — create a new category
PATCH  /api/v1/categories/{id}         — update category
DELETE /api/v1/categories/{id}         — delete (non-system) category
"""
from __future__ import annotations

import math
import re
import uuid
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, inspect, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_overlay_db as get_db
from app.core.money import Money, decimal_from_json, to_float_for_unconverted, to_minor
from app.core.timezone import today_local
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import DUE_DAY_TARGET_TYPES, INCOME_ROOT_ID, KIND_INCOME, Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.category import (
    CategoryCreate,
    CategoryMoneyMoved,
    CategoryMoneyMovedMonth,
    CategoryRead,
    CategoryReadyToAssignChange,
    CategoryReorder,
    CategoryUpdate,
)
from app.schemas.currency import refuse_out_of_reach
from app.schemas.money import AmountNumber, base_context
from app.schemas.rule import nested_repeat
from app.services import budget_envelopes, budget_rollover, exact_figures, fx
from app.services.activity_log import record as record_activity
from app.services.categorization import (
    _category_absent,
    _rule_field_matches,
    _sign_contradicts,
    load_category_ids,
    load_income_category_ids,
)
from app.services.category_memory import lookup_category
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.regional_categories import record_deleted_regional

router = APIRouter()

#: A category's two amounts: `Decimal` in a body, `Float` columns until #1852.
_AMOUNTS = ("monthly_budget", "target_amount")


async def _reads(db: AsyncSession, categories: Iterable[Category]) -> list[CategoryRead]:
    """The categories as the API sends them (#1850): their amounts from their twins, in the base."""
    base = await fx.get_base_currency(db)
    return [
        CategoryRead.model_validate(
            {**{a.key: getattr(c, a.key) for a in inspect(Category).column_attrs}, "base_currency": base},
            context=base_context(base),
        )
        for c in categories
    ]


@router.get(
    "/suggest",
    response_model=dict[str, object],
    summary="Suggest category for counterparty",
    description=(
        "Returns category suggestions for the given counterparty. "
        "Combines CategoryMemory (learned user overrides) with the ML TF-IDF model. "
        "Returns top-3 suggestions with confidence scores."
    ),
)
async def suggest_category(
    counterparty_iban: str | None = Query(default=None),
    counterparty_name: str | None = Query(default=None),
    description: str | None = Query(default=None),
    amount: AmountNumber | None = Query(
        default=None,
        description=(
            "The transaction's amount, so a proposal that contradicts its direction can be "
            "dropped. Optional: a caller that does not know it gets the old behaviour."
        ),
    ),
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    """Combines CategoryMemory + ML for category suggestions."""
    from app.services.categorization_ml import suggest_from_text

    if amount is not None:
        refuse_out_of_reach(amount, await fx.get_base_currency(db))
    income_ids = await load_income_category_ids(db) if amount is not None else frozenset()
    known_ids = await load_category_ids(db)

    # A rule the reader wrote answers before a habit the engine derived — the engine's own order.
    rule_cat = _rule_proposal(
        await _load_active_rules(db),
        counterparty_iban=counterparty_iban,
        counterparty_name=counterparty_name,
        description=description,
        amount=amount,
        known_ids=known_ids,
    )
    # The engine's direction rule reads the sign only: -1, 0 or 1, from the exact amount (#1852).
    signed = None if amount is None else (amount > 0) - (amount < 0)
    if rule_cat and not _sign_contradicts(rule_cat, signed, income_ids):
        return {
            "category_id": rule_cat,
            "suggestions": [{"category_id": rule_cat, "confidence": 0.95, "source": "rule"}],
        }

    # Memory hit next (explicitly set by the user)
    memory_cat = await lookup_category(db, counterparty_iban, counterparty_name)
    if memory_cat and not _sign_contradicts(memory_cat, signed, income_ids) and not _category_absent(
        memory_cat, known_ids
    ):
        return {
            "category_id": memory_cat,
            "suggestions": [{"category_id": memory_cat, "confidence": 1.0, "source": "memory"}],
        }

    # ML suggestions
    suggestions = suggest_from_text(counterparty_name, description, counterparty_iban=counterparty_iban)
    suggestions = [
        s for s in suggestions
        if not _sign_contradicts(s.category_id, signed, income_ids) and not _category_absent(s.category_id, known_ids)
    ]
    if suggestions:
        return {
            "category_id": suggestions[0].category_id,
            "suggestions": [
                {"category_id": s.category_id, "confidence": round(s.confidence, 3), "source": "ml"}
                for s in suggestions
            ],
        }

    return {"category_id": None, "suggestions": []}


async def _load_active_rules(db: AsyncSession) -> list[tuple[Rule, re.Pattern[str]]]:
    """The active rules, in the order the engine reads them: priority DESC, then oldest first."""
    rules = (
        (
            await db.execute(
                select(Rule)
                .where(Rule.is_active.is_(True))
                .order_by(Rule.priority.desc(), Rule.id.asc())
            )
        )
        .scalars()
        .all()
    )
    compiled: list[tuple[Rule, re.Pattern[str]]] = []
    for rule in rules:
        if nested_repeat(rule.pattern):
            continue  # skipped by the engine too (#1970)
        try:
            compiled.append((rule, re.compile(rule.pattern, re.IGNORECASE)))
        except re.error:
            continue  # a pattern that cannot compile is skipped by the engine too
    return compiled


def _rule_proposal(
    compiled: list[tuple[Rule, re.Pattern[str]]],
    *,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None,
    amount: Decimal | None,
    known_ids: frozenset[str] = frozenset(),
) -> str | None:
    """The category the first matching rule would assign, or None.

    WHAT THE APP SUGGESTS HAS TO BE WHAT THE ENGINE WOULD DO. The proposal is advisory — leave it
    alone and the engine files the row itself — so a suggestion that disagrees with the engine's own
    verdict is a screen saying one thing while the ledger does another: an explicit rule outranks a
    derived habit in the engine, and so it does here.

    Field-for-field the same reading as `_evaluate_rule_stage`, through the same helper, so a
    description that the bank wrapped mid-word is repaired here exactly as it is there. A bound is
    read as the digits its float column holds, an infinity stored before #1624 as one, so it orders
    against the amount as the engine's floats do (#1849).
    """
    values = {
        "counterparty_iban": counterparty_iban or "",
        "counterparty_name": counterparty_name or "",
        "description": description or "",
    }
    for rule, pattern in compiled:
        field_value = values.get(rule.match_field, "")
        if not field_value or not _rule_field_matches(pattern, rule.match_field, field_value):
            continue
        if _category_absent(rule.category_id, known_ids):
            continue
        if amount is not None:
            if rule.amount_min is not None and amount < _bound(rule.amount_min):
                continue
            if rule.amount_max is not None and amount > _bound(rule.amount_max):
                continue
        return rule.category_id
    return None


def _bound(stored: object) -> Decimal:
    return Decimal(stored) if isinstance(stored, float) and not math.isfinite(stored) else decimal_from_json(stored)


async def _budget_already_in_this_branch(
    db: AsyncSession, *, category_id: str | None, parent_id: str | None
) -> str | None:
    """The relative that already carries a budget in this branch, or None if the level is free.

    THE INVARIANT IS ONE BUDGET PER BRANCH, not "no budget on a subcategory". Both readings stop
    the same euro being counted twice -- the dashboard rolls a child's spending into its parent's
    ceiling, so a parent AND its child both claiming reads the money once in each. Only the second
    reading also allows what the designer's Budgets screen is built on: a GROUP that carries no
    money of its own, with the envelopes inside it carrying theirs.

    `budget_envelopes._without_budgeted_descendants` keeps a child budgeted on its own under an
    unbudgeted parent too, so the read side and the write side agree on this shape.

    BOTH DIRECTIONS: a child cannot take a budget under a budgeted parent, and a parent cannot take
    one over a budgeted child; without the second half the same collision arrives from above.

    AND ONE PREDICATE ON BOTH SIDES (#1037). A target is a plan for the envelope as much as a budget
    is: a relative "carries" one when either is set, so neither a budgeted child under a target-only
    parent nor a target-only child under a budgeted parent gets through.

    A BUDGET IS ONE WHERE THE BOARD SAYS SO (#1849): the stored figure above zero, on both sides
    and in the routes, because that is how the board picks its envelopes (`ensure_month_envelopes`,
    `board_categories`) before it leaves out a budgeted child under a budgeted parent. Read on the
    base's grid instead, a parent of 0.004 (0.00 on the grid) took a child of 100.00, and the board
    left the child and its 100.00 out of every total. The rule moves to the twin with the board.
    """
    if parent_id is not None:
        parent = await db.get(Category, parent_id)
        if parent is not None and _carries_a_plan(parent):
            return parent.name
    if category_id is not None:
        child = (
            await db.execute(
                select(Category)
                .where(
                    Category.parent_id == category_id,
                    or_(Category.monthly_budget > 0, Category.target_amount.is_not(None)),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if child is not None:
            return child.name
    return None


@dataclass(frozen=True)
class _MoneyToMove:
    """What a category held before it moved under a budgeted group, measured on the board."""

    group: Category
    running_month: str
    #: The group's balance plus the category's in the running month: the group's after the move.
    group_after: Money
    #: What the category held in the running month, as its row on the board showed it.
    held: Money
    #: What was assigned to the category in a later month, month by month, zeros left out.
    later: list[tuple[str, Money]]


def _withheld(category: Category, group: Category) -> HTTPException:
    """Money that cannot move by an amount here is not sent back to the pool either (#2187)."""
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={
            "code": "categories.move_holds_money",
            "name": category.name,
            "group": group.name,
            "message": (
                f"What '{category.name}' holds cannot move with it into '{group.name}' here. Move "
                "the money to another envelope first, then the category."
            ),
        },
    )


async def _money_to_move(
    db: AsyncSession, category: Category, parent_id: str
) -> _MoneyToMove | None:
    """What a category's envelope holds when it moves under a budgeted group (#2187: the money moves
    with the category, Ready to assign unchanged).

    Under a budgeted group a category is no envelope of its own: the group's walk folds its spend
    and nothing of its own rows. Measured BEFORE the move, on the board's own walk: what it held in
    the running month, and what was assigned to it in every later month it has a row in. A closed
    month is always before the running month, so nothing measured here is ever written there.
    None when nothing has to move: the parent folds nothing, or the category was no envelope of its
    own (already folded into a budgeted parent, archived, put aside where it keeps nothing).
    Withheld (422) when the money cannot move by an amount: a balance the walk cannot count, a
    budgeted group off the board (hidden), or a later month the group has no row in (a new row
    would be seeded with the group's whole plan, and every month after it would lose that plan).
    """
    if category.parent_id == parent_id:
        return None
    target = await db.get(Category, parent_id)
    if target is None or target.is_archived or not target.monthly_budget > 0:
        return None
    board = await budget_rollover.board_categories(db)
    group = next((c for c in board if c.id == parent_id), None)
    candidates = await budget_rollover.holding_candidates(db, board)
    walked = [*board, *candidates]
    last = (
        await db.execute(
            select(func.max(BudgetEnvelope.month_key)).where(BudgetEnvelope.category_id == category.id)
        )
    ).scalar_one()
    if all(c.id != category.id for c in walked):
        # PUT ASIDE, it keeps what it holds on the board's `hidden` line, and moves with it too —
        # the same four conditions as `budget_envelopes.hidden_envelopes` keeps one by.
        parent = await db.get(Category, category.parent_id) if category.parent_id else None
        kept = (
            category.is_hidden_from_budgets
            and not category.is_archived
            and last is not None
            and (parent is None or parent.is_archived or not parent.monthly_budget > 0)
        )
        if not kept:
            return None
        walked.append(category)
    running = _now()
    months = [running]
    while last is not None and months[-1] < last:
        months.append(budget_envelopes.shift_month_key(months[-1], 1))
    conversion = await exact_figures.conversion(db)
    derived = await budget_rollover.derived_months_for_categories(
        db, walked, month_keys=months, conversion=conversion
    )
    held = derived[running][category.id].available
    if held is None:
        raise _withheld(category, target)
    later: list[tuple[str, Money]] = []
    for month in months[1:]:
        if derived[month][category.id].from_plan:
            # A month ahead without its row counts the standing plan (#2748), and nothing was
            # assigned there: the plan stops with the move as it does after the last row, and the
            # answer's Ready to assign says what that does (OA-24).
            continue
        assigned = derived[month][category.id].budgeted_amount
        if assigned is None:
            raise _withheld(category, target)
        if to_minor(assigned) != 0:
            later.append((month, assigned))
    if to_minor(held) == 0 and not later:
        # NOTHING TO MOVE, so nothing about the group is read (an unrated booking in its branch
        # would refuse the move for no money at all): `_keep_every_envelope` keeps the rest.
        return None
    if group is None:
        # A budgeted group off the board: its balance is nobody's to count here.
        if to_minor(held) != 0 or later:
            raise _withheld(category, target)
        return None
    group_now = derived[running][group.id].available
    if group_now is None:
        raise _withheld(category, group)
    if later:
        written = set(
            (
                await db.execute(
                    select(BudgetEnvelope.month_key).where(
                        BudgetEnvelope.category_id == group.id,
                        BudgetEnvelope.month_key.in_([month for month, _ in later]),
                    )
                )
            ).scalars()
        )
        if any(month not in written for month, _ in later):
            raise _withheld(category, group)
    return _MoneyToMove(
        group=group,
        running_month=running,
        group_after=group_now + held,
        held=held,
        later=later,
    )


def _now() -> str:
    return budget_envelopes.month_key_for_date(today_local())


async def _post_moves(
    db: AsyncSession,
    category: Category,
    group: Category,
    moves: list[tuple[str, Money]],
    notes: str,
) -> None:
    """Each month's amount through the board's own move (`budget_envelopes.move_between_envelopes`,
    two postings with one source id, the pool where it was): above zero from the category to the
    group, below zero the other way. A refusal rolls the whole request back, the move included."""
    name, group_name = category.name, group.name
    try:
        for month, amount in moves:
            if to_minor(amount) == 0:
                continue
            outgoing, incoming = (
                (category.id, group.id) if amount.amount > 0 else (group.id, category.id)
            )
            await budget_envelopes.move_between_envelopes(
                db,
                month_key=month,
                from_category_id=outgoing,
                to_category_id=incoming,
                amount=amount if amount.amount > 0 else Money(Decimal(0), amount.currency) - amount,
                notes=notes,
            )
    except ValueError as exc:
        # The names were read before: a rollback expires every loaded row.
        await db.rollback()
        detail: object = (
            {"code": "budgets.month_closed", "message": str(exc)}
            if isinstance(exc, budget_envelopes.ClosedMonthTakesNoNewRow)
            else f"'{name}' could not move with its money to '{group_name}': {exc}"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail
        ) from exc


async def _move_the_money(
    db: AsyncSession, category: Category, measured: _MoneyToMove
) -> CategoryMoneyMoved | None:
    """Move what `_money_to_move` measured into the group, after the category hangs there.

    THE RUNNING MONTH by what the walk says now: the group's walk folds the category's spend of
    every month, so the move is what brings the group to its balance before plus what the category
    held, whatever that fold did. A LATER MONTH by what was assigned to the category in it, since
    the fold already carries any spend there; the group has a row there (`_money_to_move`).
    """
    await db.flush()
    group = measured.group
    conversion = await exact_figures.conversion(db)
    board = await budget_rollover.derived_board(
        db, month_key=measured.running_month, conversion=conversion
    )
    group_now = board[group.id].available if group.id in board else None
    if group_now is None:
        refusal = _withheld(category, group)
        await db.rollback()
        raise refusal
    moves = [(measured.running_month, measured.group_after - group_now), *measured.later]
    await _post_moves(db, category, group, moves, f"Moved with '{category.name}' to '{group.name}'")
    held = [(measured.running_month, measured.held), *measured.later]
    months = [
        CategoryMoneyMovedMonth(month_key=month, amount=amount)
        for month, amount in held
        if to_minor(amount) != 0
    ]
    if not months:
        return None
    return CategoryMoneyMoved(
        group_id=group.id,
        group_name=group.name,
        running_month=measured.running_month,
        months=months,
    )


@dataclass(frozen=True)
class _Kept:
    """Every envelope's balance before a category changes groups, month by month (#2187)."""

    months: list[str]
    figures: list[dict[str, Money | None]]
    #: The budgeted group the category was folded into and leaves, when it does.
    left: Category | None
    #: The group the category hung under before the move and every group above it, budgeted or
    #: not: each folds the category's spend into its walk when it is budgeted.
    old_line: set[str]
    #: True when no booking or split names the category: the walks take their spend from those
    #: alone, so its move shifts no spend between them.
    idle: bool
    #: Per month, the categories the board walks on their own: a walk folds every category under
    #: it that is not one of these.
    walked: list[set[str]]


async def _figures(db: AsyncSession, month_key: str) -> tuple[dict[str, Money | None], set[str]]:
    """Each envelope's balance on the month as the board prints it: its rows by the GET's own
    call (`month_rows_and_walk`, the standing plan of an unwritten month included) and the
    put-aside line (`hidden_envelopes`). Both count in Ready to assign, and nothing else does.
    Beside them, the categories the board walks on their own that month."""
    _, derived = await budget_envelopes.month_rows_and_walk(db, month_key)
    figures = {category_id: month.available for category_id, month in derived.items()}
    for aside in await budget_envelopes.hidden_envelopes(db, month_key):
        figures.setdefault(aside.category_id, aside.balance)
    return figures, set(derived)


async def _months_ahead(db: AsyncSession) -> list[str]:
    """The running month, every later month an envelope has a row in, and the month after the
    last of those, where nothing is written and what carries over shows beside the standing plan,
    which a month ahead without its row counts (#2748)."""
    months = [_now()]
    last = (await db.execute(select(func.max(BudgetEnvelope.month_key)))).scalar_one()
    while last is not None and months[-1] < last:
        months.append(budget_envelopes.shift_month_key(months[-1], 1))
    months.append(budget_envelopes.shift_month_key(months[-1], 1))
    return months


def _ready_to_assign_change(
    before: dict[str, Money | None], after: dict[str, Money | None], zero: Money
) -> Money | None:
    """What a move did to Ready to assign in one month (OA-24). Ready to assign is the accounts
    less what every envelope and put-aside line holds above zero (`compute_ready_to_assign`: the
    floor is on the pool, never on the row), and a move leaves the accounts alone; so the change is
    what they held above zero before less what they hold after. An envelope gone from the board
    held 0. None when an envelope's figure could be read on one side only: the change is then not
    known exactly, and nothing is said rather than a guess. One unreadable on both sides is one the
    move did not touch (`_money_to_move` and `_keep_every_envelope` refuse the others)."""
    change = zero
    for category_id in before.keys() | after.keys():
        was, now = before.get(category_id, zero), after.get(category_id, zero)
        if was is None and now is None:
            continue
        if was is None or now is None:
            return None
        if was.amount > 0:
            change = change + was
        if now.amount > 0:
            change = change - now
    return change


async def _ready_to_assign_changes(
    db: AsyncSession, months: list[str], before: list[dict[str, Money | None]]
) -> tuple[list[CategoryReadyToAssignChange], Money | None]:
    """Month by month from the running one, what the move did to Ready to assign, measured on the
    board's own figures before and after it, and how much more it does in each month after the
    list. ``months`` and ``before`` run one month past the list (`_one_month_further`): from the
    month after the last budget row on, every month counts its standing plan (#2748), so a changed
    plan moves Ready to assign by its difference once more in each further month, and the two
    last measured months say by how much. Empty and None when no month moved."""
    await db.flush()
    zero = Money(Decimal(0), (await exact_figures.conversion(db)).base)
    changes = []
    for month, was in zip(months, before, strict=True):
        now, _ = await _figures(db, month)
        changes.append(CategoryReadyToAssignChange(
            month_key=month, amount=_ready_to_assign_change(was, now, zero)
        ))
    if all(c.amount is not None and to_minor(c.amount) == 0 for c in changes):
        return [], None
    last, further = changes[-2].amount, changes[-1].amount
    step = None if last is None or further is None else further - last
    return changes[:-1], step


async def _one_month_further(db: AsyncSession, months: list[str]) -> dict[str, Money | None]:
    """The board's figures of the month after ``months``, read before the move: the second month
    without a row, which is what tells how Ready to assign moves in each month further ahead."""
    return (await _figures(db, budget_envelopes.shift_month_key(months[-1], 1)))[0]


async def _what_stays(db: AsyncSession, category: Category) -> _Kept:
    """Measured while the category still hangs where it was: the running month, every later month
    an envelope has a row in, and the month after the last of those, where nothing can be written
    and the result is only checked."""
    months = await _months_ahead(db)
    running = months[0]
    measured = [await _figures(db, month) for month in months]
    parent = await db.get(Category, category.parent_id) if category.parent_id else None
    # Folded is judged on the board alone: the put-aside list names every hidden category,
    # a folded one too (at 0), so it says nothing about whether the group walks this one.
    _, board = await budget_envelopes.month_rows_and_walk(db, running)
    folded = (
        parent is not None
        and parent.monthly_budget > 0
        and parent.id in board
        and category.id not in board
    )
    # The category moves with everything under it, so the spend it shifts is its subtree's: a
    # booking or a split line naming any of them. The split is read by its decoded `category_id`
    # field (`json_tree` walks the row's own list), so an id with an escaped letter is matched as
    # it is stored and no other id is matched by a wildcard.
    subtree = await _subtree(db, category.id)
    node = func.json_tree(Transaction.splits).table_valued("key", "atom")
    split_names = (
        select(node.c.atom).where(node.c.key == "category_id", node.c.atom.in_(subtree)).exists()
    )
    named = (
        await db.execute(
            select(func.count())
            .select_from(Transaction)
            .where(or_(Transaction.category_id.in_(subtree), split_names))
        )
    ).scalar_one()
    return _Kept(
        months=months,
        figures=[figures for figures, _ in measured],
        left=parent if folded else None,
        old_line=await _line_up(db, category.parent_id),
        idle=named == 0,
        walked=[walked for _, walked in measured],
    )


async def _subtree(db: AsyncSession, category_id: str) -> set[str]:
    """The category and every category below it, at any depth."""
    seen = {category_id}
    frontier = {category_id}
    while frontier:
        below = await db.execute(select(Category.id).where(Category.parent_id.in_(frontier)))
        frontier = set(below.scalars()) - seen
        seen |= frontier
    return seen


async def _line_up(db: AsyncSession, category_id: str | None) -> set[str]:
    """The category and every group above it; a parent loop ends at the first id seen twice."""
    line: set[str] = set()
    while category_id is not None and category_id not in line:
        line.add(category_id)
        above = await db.execute(select(Category.parent_id).where(Category.id == category_id))
        category_id = above.scalar_one_or_none()
    return line


def _not_kept(category: Category, month: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        detail={
            "code": "categories.move_changes_balances",
            "name": category.name,
            "month_key": month,
            "message": (
                f"Moving '{category.name}' would change what the envelopes hold or Ready to "
                f"assign in {month}, and that cannot be evened out there by an amount. Nothing "
                "was changed."
            ),
        },
    )


async def _keep_every_envelope(
    db: AsyncSession, category: Category, kept: _Kept
) -> CategoryMoneyMoved | None:
    """EVERY OTHER MOVE KEEPS EVERY ENVELOPE AND THE POOL (#2187, ruling A: nothing goes back to
    Ready to assign silently). A budgeted group folds its children's spend over every month since
    its first row, so a category leaving one, joining one without money to bring, or changing
    groups shifts that spend between walks: the group gains or loses it, a category out on its
    own again shows its own walk, and the pool pays the difference. After the move, month by month
    from the running one, each envelope whose balance changed gets an adjustment that brings it
    back (one that was not there before, back to 0), two in one month under one source id, and the
    month is measured again. A month that cannot be brought back exactly (a later month where a new row
    would be seeded with a plan, a month past the last row, a balance gone from the board) is
    refused with 422 and the whole request rolled back. A figure the walk cannot count (a
    currency without a rate) is neither read nor written; when it is the walk of the category or of
    any group above it on the side it leaves or the side it joins, the move is refused, because
    what it shifts cannot be measured and would surface silently once a rate exists — unless it
    shifts nothing: nothing names the category or anything under it, or, in that month, the board
    walks the category on its own both before and after the move, so every booking under it lands
    in the same walk (what is walked under it hangs on parents inside it, which the move keeps). Months before the running one are
    not written: what they show after the move is the walk's, as for any change to a group.
    The line, when the category left a budgeted group: what that group gave up, month by month."""
    await db.flush()
    name = category.name
    base = (await exact_figures.conversion(db)).base
    zero = Money(Decimal(0), base)
    notes = f"Kept in place while '{name}' changed groups"
    given: list[tuple[str, Money]] = []
    # The walks the move shifts spend between: the category's own and every group above it, on
    # the side it leaves and on the side it joins.
    touched = {category.id} | kept.old_line | await _line_up(db, category.parent_id)
    try:
        for index, month in enumerate(kept.months):
            before = kept.figures[index]
            for attempt in range(2):
                after, walked = await _figures(db, month)
                # Walked on its own on both sides: each booking under the category is folded into
                # the same walk before and after, so none shifts.
                stays = category.id in kept.walked[index] and category.id in walked
                changes: list[tuple[str, Money]] = []
                for category_id in sorted(before.keys() | after.keys()):
                    target = before.get(category_id, zero)
                    now = after.get(category_id, zero if category_id in before else None)
                    if target is None or now is None:
                        if kept.idle or stays or category_id not in touched:
                            continue
                        raise _not_kept(category, month)
                    if category_id not in after and target.amount <= 0:
                        # Off the board and at or below zero before: it counted 0 and carried 0.
                        continue
                    if to_minor(target - now) == 0:
                        continue
                    if attempt or category_id not in after or index == len(kept.months) - 1:
                        raise _not_kept(category, month)
                    changes.append((category_id, target - now))
                if not changes:
                    break
                # Two envelopes changed in a month: one is the other's counterpart, so they share a
                # source id and each names the other. Any other count has no partner to name, and a
                # shared id would name one from another month or the wrong one of three.
                paired = f"mv_{uuid.uuid4().hex[:16]}" if len(changes) == 2 else None
                for category_id, change in changes:
                    source_id = paired or f"mv_{uuid.uuid4().hex[:16]}"
                    await budget_envelopes.apply_manual_change(
                        db,
                        month_key=month,
                        category_id=category_id,
                        amount=change,
                        posting_type="adjust",
                        notes=notes,
                        source_id=source_id,
                    )
                    if kept.left is not None and category_id == kept.left.id:
                        given.append((month, zero - change))
                await db.flush()
    except HTTPException:
        await db.rollback()
        raise
    except ValueError as exc:
        await db.rollback()
        detail: object = (
            {"code": "budgets.month_closed", "message": str(exc)}
            if isinstance(exc, budget_envelopes.ClosedMonthTakesNoNewRow)
            else f"'{name}' could not change groups: {exc}"
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail
        ) from exc
    if kept.left is None:
        return None
    return CategoryMoneyMoved(
        direction="out_of_group",
        group_id=kept.left.id,
        group_name=kept.left.name,
        running_month=kept.months[0],
        months=[
            CategoryMoneyMovedMonth(month_key=month, amount=amount) for month, amount in given
        ],
    )


def _carries_a_plan(category: Category) -> bool:
    """A budget or a target — the same predicate the create and update routes trigger on."""
    return category.monthly_budget > 0 or category.target_amount is not None


async def _refuse_a_plan_on_income(
    db: AsyncSession, *, category_id: str, parent_id: str | None, name: str
) -> None:
    """An income category takes no budget and no target (#1955), judged where it will hang by the
    rule `Category.kind` follows (#1042): Spent is net, so a salary would read as negative spend."""
    parent = await db.get(Category, parent_id) if parent_id is not None else None
    income_parent = parent is not None and parent.kind == KIND_INCOME
    if INCOME_ROOT_ID in (category_id, parent_id) or income_parent:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"'{name}' is income, and an income category is no envelope: "
                "it takes no budget or target."
            ),
        )


@router.get(
    "",
    response_model=list[CategoryRead],
    summary="List categories",
    description="Returns all (non-archived) categories sorted by name. Use `?include_archived=true` for archived categories.",
)
async def list_categories(
    db: AsyncSession = Depends(get_db),
    include_archived: bool = Query(
        default=False,
        description="Include archived categories.",
    ),
) -> list[CategoryRead]:
    """Return all categories sorted by name."""
    q = select(Category).order_by(Category.name)
    if not include_archived:
        q = q.where(Category.is_archived.is_(False))
    result = await db.execute(q)
    return await _reads(db, result.scalars().all())


@router.get(
    "/income-active",
    response_model=list[CategoryRead],
    summary="List income-active categories",
    description=(
        "Returns the non-archived categories that are genuine recent income — "
        "net-positive over the last `months` months (excluding internal "
        "transfers) AND with at least one incoming transaction. This keeps the "
        "salary-cycle income picker to real income categories instead of every "
        "category (so an expense category that only saw a one-off refund is not "
        "shown)."
    ),
)
async def list_income_active_categories(
    db: AsyncSession = Depends(get_db),
    months: int = Query(
        default=12,
        ge=1,
        le=60,
        description="Look-back window in months (default 12).",
    ),
) -> list[CategoryRead]:
    """Categories of the income kind that are net-positive over the last ``months`` months.

    THE KIND DECIDES WHAT INCOME IS (#1338), as everywhere since #1042: a spending category that is
    net-positive for a while (a reimbursement, a run of refunds) is not offered as a salary.

    THE NET IS EXACT, IN THE BASE (#1849). Each category's amounts are summed per currency in whole
    minor units (the `amount_minor` twins) and weighed in the installation's base
    (`exact_figures.net_above_zero`, a function of its own so the forecast's income detection can
    ask it too), where a float sum added currencies one to one and called 0.1 + 0.2 - 0.3 income."""
    today = today_local()
    total = today.year * 12 + (today.month - 1) - months
    start = date(total // 12, total % 12 + 1, 1)
    minor = Transaction.amount_minor
    rows = (
        await db.execute(
            select(
                Transaction.category_id,
                Transaction.currency,
                func.sum(minor),
                # The rows whose twin is missing: their currency's total cannot be read exactly.
                func.count() - func.count(minor),
                func.max(minor),
            )
            .where(
                Transaction.is_internal_transfer.is_(False),
                Transaction.duplicate_of_id.is_(None),
                Transaction.category_id.is_not(None),
                Transaction.booking_date >= start,
                Transaction.booking_date <= today,
            )
            .group_by(Transaction.category_id, Transaction.currency)
        )
    ).all()
    base = await fx.get_base_currency(db)
    totals: dict[str, dict[str, int | None]] = defaultdict(dict)
    had_income: set[str] = set()
    for category_id, currency, summed, unread, largest in rows:
        code = (currency or base).upper()
        held = totals[category_id].get(code, 0)
        totals[category_id][code] = None if unread or held is None else held + (summed or 0)
        if largest is not None and largest > 0:
            had_income.add(category_id)
    quotes, coin_prices = await fx.load_quotes(db), await fx.load_coin_prices(db)
    ids = {
        cid
        for cid in had_income
        if exact_figures.net_above_zero(totals[cid], base, quotes, coin_prices)
    }
    if not ids:
        return []
    result = await db.execute(
        select(Category)
        .where(Category.id.in_(ids), Category.is_archived.is_(False), Category.kind == KIND_INCOME)
        .order_by(Category.name)
    )
    return await _reads(db, result.scalars().all())


@router.get(
    "/usage",
    response_model=dict[str, int],
    summary="Transactions per category",
    description=(
        "How many transactions each category holds, as `{category_id: count}`. "
        "Categories with no transactions are omitted. Hidden duplicates are not counted."
    ),
)
async def category_usage(db: AsyncSession = Depends(get_db)) -> dict[str, int]:
    """Transactions per category — what puts the one you actually use at the top of the picker.

    The picker's reason for existing is that of sixty-eight categories a person really uses
    twelve. Without a count that list is alphabetical, so the same four rows are scrolled past
    every time; with one, what gets chosen often stands where it is expected.

    ONE CALL, not one per keystroke: the counts do not change while somebody is typing, and a
    lookup per character would put a query behind a control whose whole job is to be instant.

    Hidden duplicates are excluded, the same way every other tally on this data does it — a
    soft-merged row is one transaction the reader can see, not two.
    """
    rows = (
        await db.execute(
            select(Transaction.category_id, func.count())
            .where(
                Transaction.category_id.is_not(None),
                Transaction.duplicate_of_id.is_(None),
            )
            .group_by(Transaction.category_id)
        )
    ).all()
    return {cat_id: count for cat_id, count in rows if cat_id}


@router.post(
    "",
    response_model=CategoryRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create category",
    responses={409: {"description": "Category ID already exists"}},
)
async def create_category(
    body: CategoryCreate,
    db: AsyncSession = Depends(get_db),
) -> CategoryRead:
    """Create a new (non-system) category."""
    existing = await db.get(Category, body.id)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Category {body.id} already exists.",
        )
    if body.parent_id is not None:
        parent = await db.get(Category, body.parent_id)
        if parent is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"Parent category {body.parent_id} not found.")
        if parent.parent_id is not None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Maximum one level deep — the parent already has a parent.")
    # A BUDGET PAST REACH IS REFUSED (#1850): the board sends its totals as exact numbers, and one
    # it could not send back would fail the whole board (`schemas.currency.in_reach`).
    base = await fx.get_base_currency(db)
    refuse_out_of_reach(body.monthly_budget, base)
    refuse_out_of_reach(body.target_amount, base)
    # ONE BUDGET PER BRANCH, checked wherever the new row would sit. A group carries no money of
    # its own and its envelopes carry theirs; what cannot stand is a parent and a child both
    # claiming, because the dashboard rolls the child's spending into the parent's ceiling.
    if body.monthly_budget > 0 or body.target_amount is not None:
        await _refuse_a_plan_on_income(
            db, category_id=body.id, parent_id=body.parent_id, name=body.name
        )
        held_by = await _budget_already_in_this_branch(
            db, category_id=None, parent_id=body.parent_id
        )
        if held_by is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"'{held_by}' already carries the budget for this group. A budget sits at one "
                    "level of a branch, never at two."
                ),
            )
    cat = Category(**_as_columns(dict(body)), is_system=False)
    db.add(cat)
    # The activity log (19 September 2026): the name is the reader's own word, never an amount.
    record_activity(db, kind="category", event="category.created", detail={"name": cat.name})
    await db.commit()
    await db.refresh(cat)
    return (await _reads(db, [cat]))[0]


def _as_columns(data: dict[str, object]) -> dict[str, object]:
    return {
        key: to_float_for_unconverted(value) if key in _AMOUNTS and isinstance(value, Decimal) else value
        for key, value in data.items()
    }


@router.post(
    "/reorder",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Set the order categories sit in on the budget board",
    description=(
        "Writes `sort_order` as the position of each id in the list given, 0 upward. Ids left out "
        "keep whatever they had. The board sorts (sort_order, name) with NULLs last, so a "
        "never-reordered board reads exactly as it always did.\n\n"
        "THE WHOLE LIST IS SENT, not one move: auto-assign fills in board order until Ready to "
        "assign is gone, so this column is the priority when the pot is short, and a half-written "
        "order would be a priority nobody chose. One request, one order, applied together."
    ),
    responses={404: {"description": "One of the ids is not a category"}},
)
async def reorder_categories(
    body: CategoryReorder,
    db: AsyncSession = Depends(get_db),
) -> None:
    """Renumber the board. Every id is checked before anything is written."""
    found = (
        await db.execute(select(Category).where(Category.id.in_(body.category_ids)))
    ).scalars().all()
    by_id = {category.id: category for category in found}
    missing = [cid for cid in body.category_ids if cid not in by_id]
    if missing:
        # BEFORE ANYTHING IS WRITTEN. A partial renumber is an order the reader did not choose, and
        # it is the kind that looks deliberate afterwards.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Not a category: {', '.join(missing)}",
        )
    for position, cid in enumerate(body.category_ids):
        by_id[cid].sort_order = position
    await db.commit()


@router.patch(
    "/{category_id}",
    response_model=CategoryRead,
    summary="Update category",
    description="Updates name, colour, icon, monthly budget or archived flag. System categories (cat_internal, cat_uncategorized) cannot be archived.",
    responses={400: {"description": "System category cannot be archived"}, 404: {"description": "Category not found"}},
)
async def update_category(
    category_id: str,
    body: CategoryUpdate,
    db: AsyncSession = Depends(get_db),
) -> CategoryRead:
    """Update a category's name, colour, icon, budget, parent or archived flag."""
    cat = await db.get(Category, category_id)
    if cat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")

    updates = {key: value for key, value in body if value is not None}
    # Special case: allow explicitly clearing parent_id to None
    if "parent_id" in body.model_fields_set and body.parent_id is None:
        updates["parent_id"] = None
    # THE SAME SPECIAL CASE, FOR THE THREE TARGET COLUMNS A READER HAS TO BE ABLE TO EMPTY. Null
    # means "unchanged" on every field here, so without this a due day could be set and never
    # removed and a snooze could be switched on and never off. `model_fields_set` is what tells a
    # null that was TYPED apart from a null that was merely absent.
    for column in ("target_date", "target_due_day", "target_snoozed_month"):
        if column in body.model_fields_set and getattr(body, column) is None:
            updates[column] = None
    # `clear_target` IS NOT A COLUMN: left in, `setattr(cat, "clear_target", False)` would put a
    # plain Python attribute on the ORM object that nothing reads, and the target would stay.
    clearing_target = updates.pop("clear_target", False)
    if clearing_target:
        updates.update(
            target_type=None,
            target_amount=None,
            target_date=None,
            target_due_day=None,
            target_snoozed_month=None,
        )
    # A DATE THAT NO LONGER MEANS ANYTHING GOES WITH THE KIND THAT GAVE IT MEANING, which is what
    # the field's own description has promised since it was written. Moving a `byDate` target to
    # `monthly` leaves a December date sitting on a row nothing reads it from, and moving it back
    # would silently restore a deadline the reader never re-chose. Same for the due day one kind
    # up: it belongs to the monthly cadence and to nothing else.
    elif "target_type" in updates:
        if updates["target_type"] not in {"byDate", "yearly"}:
            updates.setdefault("target_date", None)
        if updates["target_type"] not in DUE_DAY_TARGET_TYPES:
            updates.setdefault("target_due_day", None)
    if cat.is_system and updates.get("is_archived") is True:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="System categories cannot be archived.",
        )
    if "parent_id" in updates and updates["parent_id"] is not None:
        parent = await db.get(Category, updates["parent_id"])
        if parent is None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=f"Parent category '{updates['parent_id']}' not found")
        if parent.parent_id is not None:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Maximum one level deep.")
        if updates["parent_id"] == category_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="A category cannot be its own parent.")
        # A category that already has children cannot become a child itself
        from sqlalchemy import func as _func
        child_count_result = await db.execute(
            select(_func.count()).select_from(Category).where(Category.parent_id == category_id)
        )
        if (child_count_result.scalar() or 0) > 0:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="A category with subcategories cannot become a subcategory.")

    # A BUDGET PAST REACH IS REFUSED (#1850), as on a create.
    base = await fx.get_base_currency(db)
    refuse_out_of_reach(updates.get("monthly_budget"), base)
    refuse_out_of_reach(updates.get("target_amount"), base)
    # ONE BUDGET PER BRANCH, judged on where this row will END UP: the parent it is moving to (or
    # keeps) and the budget it will have (or keeps). Both halves matter, because a collision can
    # arrive by moving under a budgeted parent OR by giving a budget to a parent that already has a
    # budgeted envelope under it.
    target_parent_id = updates.get("parent_id", cat.parent_id)
    to_move: _MoneyToMove | None = None
    resulting_budget = updates.get("monthly_budget", cat.monthly_budget)
    resulting_target = updates.get("target_amount", cat.target_amount)
    if (resulting_budget is not None and resulting_budget > 0) or resulting_target is not None:
        # Only what this request adds: a budget an older install left on income can still go.
        if (
            ("monthly_budget" in updates and updates["monthly_budget"] > 0)
            or updates.get("target_amount") is not None
            or "parent_id" in updates
        ):
            await _refuse_a_plan_on_income(
                db, category_id=category_id, parent_id=target_parent_id, name=cat.name
            )
        held_by = await _budget_already_in_this_branch(
            db, category_id=category_id, parent_id=target_parent_id
        )
        if held_by is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"'{held_by}' already carries the budget for this group. A budget sits at one "
                    "level of a branch, never at two."
                ),
            )
    elif updates.get("parent_id") is not None:
        # THE MONEY MOVES WITH THE CATEGORY (#2187, ruling A): measured here, moved once it hangs
        # there. Archived in the same request it would go back to the pool unsaid: one at a time.
        to_move = await _money_to_move(db, cat, updates["parent_id"])
        if updates.get("is_archived") and to_move is not None and (
            to_minor(to_move.held) != 0 or to_move.later
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"'{cat.name}' holds money: move it or archive it, not both at once.",
            )
        if updates.get("is_archived"):
            to_move = None
    # EVERY OTHER CHANGE OF GROUP KEEPS EVERY ENVELOPE AND THE POOL (#2187): measured once the rest
    # of the request is in, so only the move itself is evened out (`_keep_every_envelope`).
    keep = (
        "parent_id" in updates and updates["parent_id"] != cat.parent_id and to_move is None
    )
    # REPARENTING KEEPS THE BUDGET (#408): moving an envelope into a group is an ordinary move,
    # and the checks above refuse it if the group is carrying money of its own.

    # THE OLD DEFAULT, read before it is overwritten. It is what tells an envelope apart from one
    # a reader has moved by hand: equal to the old figure means nobody touched it. The column as it
    # is: `resync_default_budget` reads both figures onto the base's grid itself (#1849).
    previous_budget = cat.monthly_budget
    previous_name = cat.name

    # WHAT READY TO ASSIGN DOES (OA-24): the board before the request, month by month; read again
    # once the money has moved (`_ready_to_assign_changes`).
    months: list[str] = []
    before: list[dict[str, Money | None]] = []
    if to_move is not None:
        months = await _months_ahead(db)
        before = [(await _figures(db, month))[0] for month in months]
        before.append(await _one_month_further(db, months))

    columns = _as_columns(updates)
    if keep or to_move is not None:  # hung there below, once the board has been read before it
        del columns["parent_id"]
    for field, value in columns.items():
        setattr(cat, field, value)

    # The activity log: a rename says both names; anything else says which fields moved. An
    # archive through this route (`is_archived`) is the delete route's word, so it keeps that one.
    if "is_archived" in updates and updates["is_archived"] is True:
        record_activity(db, kind="category", event="category.archived", detail={"name": cat.name})
    elif "is_archived" in updates and updates["is_archived"] is False:
        record_activity(db, kind="category", event="category.restored", detail={"name": cat.name})
        # A SUBCATEGORY BROUGHT BACK UNDER A DELETED GROUP BRINGS ITS GROUP BACK TOO (TXN-12): the
        # delete route archives no group while a live category hangs under it, and a category
        # under a group no list shows would sit nowhere — the merged undo of "delete the subcategory, then
        # its group" may bring the subcategory back first. One plan per branch already held: the
        # check above reads an archived group's plan as well.
        group_id = updates.get("parent_id", cat.parent_id)
        group = await db.get(Category, group_id) if group_id else None
        if group is not None and group.is_archived:
            group.is_archived = False
            record_activity(db, kind="category", event="category.restored", detail={"name": group.name})
    elif "name" in updates and cat.name != previous_name:
        record_activity(
            db,
            kind="category",
            event="category.renamed",
            detail={"name": cat.name, "previous": previous_name},
        )
    elif updates:
        record_activity(
            db,
            kind="category",
            event="category.changed",
            detail={"name": cat.name, "fields": ", ".join(sorted(updates))},
        )

    # THE BRIDGE (#908). A month's envelope row is seeded from `monthly_budget` once, when it is
    # written, so a changed budget is carried into the months that are still following the old
    # default: open, this month or later, and still holding exactly the old default. A closed month
    # is history; a hand-allocated envelope is the reader's, and neither is rewritten.
    if "monthly_budget" in updates:
        await budget_envelopes.resync_default_budget(db, cat.id, previous_budget, cat.monthly_budget)

    moved = None
    if to_move is not None:
        cat.parent_id = updates["parent_id"]
        moved = await _move_the_money(db, cat, to_move)
    if keep:
        kept = await _what_stays(db, cat)
        months, before = kept.months, [*kept.figures, await _one_month_further(db, kept.months)]
        cat.parent_id = updates["parent_id"]
        moved = await _keep_every_envelope(db, cat, kept)
    if moved is not None:
        further = budget_envelopes.shift_month_key(months[-1], 1)
        moved.ready_to_assign, moved.ready_to_assign_each_month_after = (
            await _ready_to_assign_changes(db, [*months, further], before)
        )

    await db.commit()
    # A category's flags decide what the recurring detector reads (#1714: an excluded category's
    # bills are none). Its answer is kept until the next write where the database is watched and for
    # ten minutes where it is not (#2827, F2), so an edit clears it, as an account's hide does
    # (#2826, APP-1).
    invalidate_recurring_cache()
    await db.refresh(cat)
    read = (await _reads(db, [cat]))[0]
    read.money_moved = moved
    return read


@router.delete(
    "/{category_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete category",
    description="Deletes a non-system category. Use `?hard=true` for hard-delete; fails if transactions are still linked.",
    responses={400: {"description": "System category cannot be deleted"}, 404: {"description": "Category not found"}, 409: {"description": "Category still has transactions"}},
)
async def delete_category(
    category_id: str,
    db: AsyncSession = Depends(get_db),
    hard: bool = Query(
        default=False,
        description=(
            "Hard-delete instead of soft-delete. Fails if transactions are still "
            "linked to this category."
        ),
    ),
) -> None:
    """Delete a non-system category (soft-delete by default, hard-delete with `?hard=true`)."""
    cat = await db.get(Category, category_id)
    if cat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found")
    if cat.is_system:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="System categories cannot be deleted.",
        )
    from sqlalchemy import func as _func
    # A SUBCATEGORY ALREADY DELETED (archived) NO LONGER HOLDS ITS GROUP (#2825, TXN-12): the reader
    # deleted it and no picker shows it, so only a live one refuses the archive. A hard delete still
    # counts every one, since an archived child keeps its `parent_id` to this row.
    children = select(_func.count()).select_from(Category).where(Category.parent_id == category_id)
    if not hard:
        children = children.where(Category.is_archived.is_(False))
    if ((await db.execute(children)).scalar() or 0) > 0:
        live = (await db.execute(children.where(Category.is_archived.is_(False)))).scalar() or 0
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Category has subcategories; move or delete them first."
                if live
                else "Category has deleted subcategories; delete them for good first."
            ),
        )
    settings_changed = False
    if hard:
        # Every holder of a category id is on one list, which says which must move first (#1357).
        from app.services.category_holders import first_blocking_holder, release_category

        blocking = await first_blocking_holder(db, category_id)
        if blocking is not None:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=blocking)
        await db.delete(cat)
        record_activity(db, kind="category", event="category.deleted", detail={"name": cat.name})
        # The places that keep the id as text let go of it in the same transaction (#1587).
        settings_changed = await release_category(db, category_id)
        await record_deleted_regional(db, category_id)
    else:
        cat.is_archived = True
        record_activity(db, kind="category", event="category.archived", detail={"name": cat.name})
    await db.commit()
    if hard:
        # Outside the transaction, once the delete stands (#1587): the settings layer in memory
        # re-reads the income list, and the model's answers beside the database stop naming the id.
        from app.services import model_answers
        from app.services.settings_store import load_settings_overrides

        if settings_changed:
            await load_settings_overrides(db)
        model_answers.forget_category(category_id)
