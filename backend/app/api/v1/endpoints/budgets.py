from __future__ import annotations

import logging
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.best_effort_commit import commit_best_effort
from app.core.money import Money, round_money
from app.core.timezone import now_local
from app.models.category import KIND_INCOME, Category
from app.schemas.budget_envelope import (
    AutoAssignOption,
    AutoAssignPreview,
    AutoAssignRequest,
    AutoAssignResult,
    BranchLine,
    BudgetEnvelopeBoard,
    BudgetEnvelopeRead,
    EnvelopeAdjustRequest,
    EnvelopeAllocateRequest,
    EnvelopeCloseMonthRequest,
    EnvelopeCloseMonthResult,
    EnvelopeClosePreview,
    EnvelopeClosePreviewItem,
    EnvelopeMovementRead,
    EnvelopeMoveRequest,
    EnvelopeMoveResult,
    EnvelopeReopenMonthRequest,
    EnvelopeReopenMonthResult,
    EnvelopeTrendMonthRead,
    HiddenEnvelopeRead,
    PlannedChargeRead,
    PlanSuggestion,
    PlanSuggestions,
    UnclosedMonthRead,
)
from app.schemas.currency import refuse_out_of_reach
from app.services import (
    budget_envelopes,
    budget_planned,
    budget_rollover,
    envelope_trend,
    exact_figures,
    fx,
    fx_disclosure,
    fx_health,
    history_health,
    month_catch_up,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/budgets", tags=["budgets"])


def _serialize_item(
    row: budget_envelopes.EnvelopeRow,
    month_key: str,
    derived: budget_rollover.DerivedMonthInBase,
    suggested: Money | None = None,
    parent_name: str | None = None,
    planned: budget_planned.PlannedCharges | None = None,
    refunded: Money | None = None,
    branch: budget_envelopes.BranchLines | None = None,
    *,
    base: str,
) -> BudgetEnvelopeRead:
    """One board row, with every money figure coming from the running balance rather than the row.

    THE STORED ROW STILL DECIDES WHAT EXISTS -- which categories have an envelope this month, what
    the reader assigned, the note, the target -- and it no longer decides what anything is WORTH.
    `opening_balance`, `spent_amount` and `available_amount` are derived (B2): the opening is last
    month's available, the spend is folded fresh from the transactions, and the available is the
    two of them with this month's assignment between. A closed month is refolded like any other,
    which is exactly her ruling that a past month may be corrected and the correction works through.
    `refunded_amount` is the one figure NOT from the running balance: the month's inflows on the
    category, read out of the net spend by `refunds_for_month` (#1236); None where it is withheld.
    Every figure is `Money` in the base (#1849, #1850); the stored assignment is the row's twin.
    """
    envelope = row.envelope
    category = row.category
    zero = Money(Decimal(0), base)
    budgeted = budget_envelopes.assigned_in_base(envelope, base)
    target = budget_envelopes.target_amount_in_base(category, base)
    return BudgetEnvelopeRead(
        base_currency=base,
        envelope_id=envelope.id,
        month_key=month_key,
        category_id=category.id,
        category_name=category.name,
        category_color=category.color,
        category_icon=category.icon,
        parent_id=category.parent_id,
        parent_name=parent_name,
        rollover_enabled=bool(category.rollover_enabled),
        status=envelope.status,
        opening_balance=derived.opening_balance,
        budgeted_amount=budgeted,
        spent_amount=derived.spent_amount,
        available_amount=derived.available,
        # WHAT CAME BACK, read out of the net figure above so the subline can say it (#1236).
        refunded_amount=refunded,
        # WHERE WITHIN THE BRANCH IT WENT (#1255): the card's drawer, gross, with the board's own
        # filters so own + lines - back adds up to the row. nan-ok: every row asked for has one.
        own_spent_gross=branch.own_gross if branch else zero,
        branch_lines=[
            BranchLine(category_id=cid, category_name=name, spent_gross=gross)
            for cid, name, gross in (branch.lines if branch else [])
        ],
        # WHAT THE DETAIL LISTS (#2825, TXN-8): the branch Spent folds, so the list under it asks
        # for every category of it and not for the envelope's own alone.
        branch_category_ids=branch.members if branch else [],
        target_amount=target,
        target_type=category.target_type,
        target_date=category.target_date,
        target_due_day=category.target_due_day,
        target_snoozed_month=category.target_snoozed_month,
        note=category.note,
        # ONE DEFINITION OF THE SIX FORMULAS, AND IT IS NOT HERE: `target_needed` is computed in the
        # service, so the column, the below-target filter and the fourth gauge share it (#942, #943).
        target_needed=budget_envelopes.target_needed_in_base(
            target_type=category.target_type,
            target_amount=target,
            target_date=category.target_date,
            budgeted=budgeted,
            available=derived.available,
            month_key=month_key,
            target_snoozed_month=category.target_snoozed_month,
            base=base,
        ),
        suggested_allocation=suggested or zero,  # nan-ok: a pre-fill; 0 is "none" (the schema)
        # WHAT IS STILL COMING, deliberately NOT folded into the figures above: the money has not
        # left the account, and counting it here would spend it twice. The row shows both (§6).
        planned_amount=planned.total_in_base if planned else zero,  # nan-ok: none is planned
        planned_count=planned.count if planned else 0,
        # A PART IS NOT THE WHOLE (#1781): `planned_amount` leaves out a charge with no price
        # (#1581), and this says so, as `unmeasured` does beside an Insights category's months.
        planned_unmeasured=(
            planned is not None
            and any(amount is None for _on, _name, amount in planned.charges_in_base)
        ),
        planned_next_date=planned.next_date if planned else None,
        # EACH ONE ON ITS OWN (her §7): the row sums what is coming, the detail says WHICH payment.
        planned_charges=[
            PlannedChargeRead(on=on, name=name, amount=amount)
            for on, name, amount in (planned.charges_in_base if planned else ())
        ],
        # THE SUM OF THE TWO, said once, where the terms are (#1044), so the detail draws a figure
        # the server vouches for. None when nothing is planned, as the pace alert (`alerts.py`).
        expected_end_of_month=budget_planned.expected_end_of_month_in_base(
            derived.available, planned
        ),
    )


async def _serialize_one(
    db: AsyncSession, row: budget_envelopes.EnvelopeRow, month_key: str
) -> BudgetEnvelopeRead:
    """One envelope after a write, with its running balance recomputed for the answer.

    An allocate or an adjust moves the available of this month AND of every month after it (B2), so
    the answer carries the new figure, from the board's own walk (#2012): there a subcategory with a
    budget keeps its spend on its own row. A row the board does not draw is walked on its own.
    """
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    derived = await budget_rollover.derived_board(db, month_key=month_key, conversion=conversion)
    if row.category.id not in derived:
        derived = await budget_rollover.derived_for_categories(
            db, [row.category], month_key=month_key, conversion=conversion
        )
    # The same row the board would print, refund segment included — one field, one answer.
    refunds = await budget_envelopes.refunds_for_month(db, month_key, list(derived), conversion)
    branches = await budget_envelopes.branch_lines_for_month(db, month_key, list(derived), conversion)
    walked = derived.get(row.category.id)
    zero = Money(Decimal(0), base)
    return _serialize_item(
        row,
        month_key,
        walked
        if walked is not None
        else budget_rollover.DerivedMonthInBase(
            month_key=month_key,
            category_id=row.category.id,
            opening_balance=zero,
            budgeted_amount=zero,
            spent_amount=zero,
            available=zero,
        ),
        refunded=refunds.get(row.category.id, zero),
        branch=branches.get(row.category.id),
        base=base,
    )


@router.get(
    "/envelopes",
    response_model=BudgetEnvelopeBoard,
    summary="Envelope board by month",
)
async def get_envelopes(
    month_key: str | None = Query(default=None, description="Month in YYYY-MM format."),
    db: AsyncSession = Depends(get_db),
) -> BudgetEnvelopeBoard:
    """Return the budget envelope board for the given month.

    Lists every category envelope with budgeted, spent, available, and
    carry-over amounts, plus aggregate totals and open/closed counts. Defaults
    to the current month when ``month_key`` is omitted.
    """
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    return await _board(db, normalized)


async def _board(db: AsyncSession, normalized: str) -> BudgetEnvelopeBoard:
    # THE RUNNING BALANCE, ONCE, FOR THE WHOLE BOARD (B2). One walk per request: `derived_board`
    # anchors each category on its own first envelope month and folds forward to here, so every
    # figure below reads a balance that never needed a month to be closed. The rows come out of
    # the same call, filtered on the walk's keys (#1257): a row the walk has no figure for is not
    # a row of this board.
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    rows, derived = await budget_envelopes.month_rows_and_walk(db, normalized)
    suggestions = await budget_envelopes.suggested_allocations(
        db,
        normalized,
        [row.category.id for row in rows],
        openings={
            category_id: month.opening_balance for category_id, month in derived.items()
        },
        conversion=conversion,
    )
    # THE GROUP'S NAME, RESOLVED HERE, so the client needs no category tree for a heading. One
    # query for the distinct parents, never one per row.
    parent_ids = {row.category.parent_id for row in rows if row.category.parent_id}
    parent_names: dict[str, str] = {}
    if parent_ids:
        found = await db.execute(
            select(Category.id, Category.name).where(Category.id.in_(parent_ids))
        )
        parent_names = {row.id: row.name for row in found.all()}
    # A ROW THE WALK HAS NO FIGURE FOR IS NOT DRAWN, AND NEVER AS ZERO (#1257; her rule of 20
    # September 2026: a figure the board did not compute is never drawn as 0). `month_rows_and_walk`
    # filters the rows on the walk's keys, so a miss cannot happen by construction. Should one, it
    # is left off and logged; a KeyError would blank the whole money screen for one bad row.
    walked_rows = []
    for row in rows:
        if row.category.id in derived:
            walked_rows.append(row)
            continue
        logger.error(
            "envelope board %s: row for category %s has no walk — withheld, not drawn as zero",
            normalized,
            row.category.id,
        )
    rows = walked_rows

    # WHAT IS STILL COMING, once for the whole board (#942), per row over its branch (#1611).
    planned = await budget_planned.planned_for_month(
        db, month_key=normalized, category_ids=[row.category.id for row in rows]
    )
    # WHAT CAME BACK this month, once for the whole board: a row's refund segment (#1236).
    refunds = await budget_envelopes.refunds_for_month(
        db, normalized, [row.category.id for row in rows], conversion
    )
    branches = await budget_envelopes.branch_lines_for_month(
        db, normalized, [row.category.id for row in rows], conversion
    )
    # WHAT FELL OUTSIDE, for the line under the board (#1079, F29): the categories this month spent
    # in that no row stands for, read off the same rows, so a euro of spend is on a row or there.
    outside = await budget_envelopes.spending_outside_envelopes(
        db, normalized, [row.category.id for row in rows], conversion
    )

    items = [
        _serialize_item(
            row,
            normalized,
            derived[row.category.id],
            suggestions.get(row.category.id),
            parent_names.get(row.category.parent_id or ""),
            planned.get(row.category.id),
            refunds.get(row.category.id, Money(Decimal(0), base)),
            branches.get(row.category.id),
            base=base,
        )
        for row in rows
    ]
    # BEFORE THE COMMIT, FOR THE REASON THE BLOCK BELOW GIVES: `month_cost` reads `row.category`
    # off the ORM rows (`test_write_on_get_survives_a_lock.py`).
    cost_of_the_month = budget_envelopes.month_cost(rows, month_key=normalized, base=base)
    # Persist the spend the reads above refolded onto the month's stored open rows, otherwise it
    # rolls back at request end and is refolded on every read; a read writes no envelope row
    # (#1643). Best-effort: a writer holding the lock must not freeze a board the reader can still
    # be shown (#421).
    #
    # AFTER `items`, AND THAT ORDER IS THE FIX: a ROLLBACK expires every instance whatever
    # `expire_on_commit` says, and a lazy load on an async session raises MissingGreenlet. The
    # answer has to be fully in hand before the write is attempted (#403).
    await commit_best_effort(db, what="envelope board")
    # THE TOTALS OF THE LINES AS PRINTED (#1849), added in minor units; None where a line is
    # withheld.
    total_opening = exact_figures.add((i.opening_balance for i in items), base)
    budgeted = exact_figures.add((i.budgeted_amount for i in items), base)
    # Each line is the stored row's twin (`_serialize_item`), which is never withheld.
    assert budgeted is not None
    # THE SPENT SIDE IS WITHHELD WHEN IT CANNOT BE CONVERTED: the stored `spent_amount` keeps its
    # previous value rather than take a withheld figure, so totals from those rows would quietly
    # report LESS spending than there was. Board-wide rather than per category — see
    # `board_spent_fx_fallback` for why.
    spent_unconvertible = await budget_envelopes.board_spent_fx_fallback(db, normalized, conversion)
    spent = None if spent_unconvertible else exact_figures.add((i.spent_amount for i in items), base)
    available = (
        None
        if spent_unconvertible
        else exact_figures.add((i.available_amount for i in items), base)
    )
    available_trace = budget_envelopes.build_board_available_traced(
        total_opening=total_opening,
        total_budgeted=budgeted,
        total_spent=spent,
        total_available=available,
        envelope_count=len(items),
        computed_at=now_local(),
        base=base,
        unconvertible=spent_unconvertible,
    )
    # THE NUMBER ABOVE THE BOARD, and since B2 it is a STOCK: the money on the accounts on this
    # month's peildatum, minus what is in envelopes. The envelopes term is handed in rather than
    # summed again, which is what makes her R18 -- a euro is in an envelope or in Ready to assign,
    # never in both -- a guarantee instead of an agreement between two sums.
    # WHAT THE ENVELOPES ARE SHORT, off the same rows the totals came from (her ruling of 10
    # September 2026): an envelope in the red is money that has already left the account, so it
    # may not raise what is left to assign; the term is published beside the pool.
    zero = Money(Decimal(0), base)
    overspent = exact_figures.add(
        (
            zero - i.available_amount
            for i in items
            if i.available_amount is not None and i.available_amount.amount < 0
        ),
        base,
    )
    # Figures only; a withheld line may be short too, so the board withholds it with `available`.
    assert overspent is not None
    # WHAT WAS PUT ASIDE, read once: the hidden line prints it and the pool leaves it out (#1955).
    put_aside = await budget_envelopes.hidden_envelopes(db, normalized)
    rta = await budget_envelopes.compute_ready_to_assign(
        db,
        normalized,
        envelopes_total=available,
        overspent_total=overspent,
        envelope_count=len(items),
        put_aside=put_aside,
    )

    # THE GAUGE'S OWN TRACE (#1255): one step per envelope, the figure the dashboard card prints.
    spent_trace = budget_envelopes.build_board_spent_traced(
        entries=[(item.category_id, item.category_name, item.spent_amount) for item in items],
        total=spent,
        computed_at=now_local(),
        base=base,
        unconvertible=spent_unconvertible,
    )
    # D3: disclose a stale FX rate on the (FX-folded) spent side, never one converting nothing.
    fx_disclosure.mark_stale_fx(
        [available_trace, rta.trace, spent_trace],
        await fx.stale_currencies(db) - await fx_health.currencies_valued_without_a_rate(db),
    )
    # WHAT THE SCREEN SAYS (the designer's §3 and §4), HANDED OVER RATHER THAN RE-DERIVED: a second definition in the
    # client would be two surfaces that can disagree about one number.
    #
    # A FOLD OVER THE FIGURE EACH ROW ALREADY CARRIES: `target_needed` is floored at zero per
    # envelope (a surplus may not cover another envelope's gap) and computed THROUGH the target's kind.
    to_target = (
        None if available is None else exact_figures.add((i.target_needed for i in items), base)
    )
    hidden = [
        HiddenEnvelopeRead(
            category_id=row.category_id, category_name=row.category_name, balance=row.balance
        )
        for row in put_aside
    ]
    return BudgetEnvelopeBoard(
        base_currency=base,
        month_key=normalized,
        items=items,
        hidden=hidden,
        outside_category_ids=outside.category_ids,
        outside_spent=outside.spent,
        ready_to_assign=rta.amount,
        ready_to_assign_trace=rta.trace,
        # THE TWO TERMS OF HER SENTENCE, withheld on the same condition as the pool itself.
        accounts_total=rta.accounts_total if rta.amount is not None else None,
        as_of=rta.as_of,
        total_to_target=to_target,
        total_budgeted=budgeted,
        total_spent=spent,
        total_spent_trace=spent_trace,
        total_available=available,
        total_overspent=None if available is None else overspent,
        # HER DECISION 1 OF 10 SEPTEMBER, and both halves are handed over rather than re-derived
        # for the reason the block above gives. The cost is one fold over the SAME rows the gauges
        # came from, read with the envelopes emptied; the income is a three-month average whose
        # window the sentence names out loud, because that is what makes it read as an estimate.
        month_cost=cost_of_the_month,
        expected_income=await budget_envelopes.expected_income(
            db, month_key=normalized, conversion=conversion
        ),
        first_month=await budget_envelopes.first_month_with_data(db),
        open_count=sum(1 for item in items if item.status == "open"),
        closed_count=sum(1 for item in items if item.status == "closed"),
        # WHEN, and not merely whether ("afgesloten op 1 september"): the close is automatic on the
        # 1st, and this is the only thing on the screen that can say when it happened.
        closed_on=await budget_envelopes.month_closed_on(db, normalized),
        total_available_trace=available_trace,
    )


@router.get(
    "/plan-suggestions",
    response_model=PlanSuggestions,
    summary="The envelope board's suggestion for every top-level category",
    description=(
        "What Suggest in the Set budgets dialog fills in, for each top-level category that is not "
        "income: the suggestion its envelope board row carries, or, for a category without a row, "
        "the same rule over its whole branch with nothing carried in. For the running month when "
        "`month_key` is omitted."
    ),
)
async def get_plan_suggestions(
    month_key: str | None = Query(default=None, description="Month in YYYY-MM format."),
    db: AsyncSession = Depends(get_db),
) -> PlanSuggestions:
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    conversion = await exact_figures.conversion(db)
    rows, derived = await budget_envelopes.month_rows_and_walk(db, normalized)
    on_board = {row.category.id for row in rows}
    suggestions = await budget_envelopes.suggested_allocations(
        db,
        normalized,
        [row.category.id for row in rows],
        openings={category_id: month.opening_balance for category_id, month in derived.items()},
        conversion=conversion,
    )
    plan_ids = (
        await db.execute(
            select(Category.id)
            .where(
                Category.parent_id.is_(None),
                Category.is_archived.is_(False),
                Category.kind != KIND_INCOME,
            )
            .order_by(Category.id)
        )
    ).scalars().all()
    suggestions.update(
        await budget_envelopes.suggested_allocations(
            db,
            normalized,
            [cid for cid in plan_ids if cid not in on_board],
            openings={},
            conversion=conversion,
        )
    )
    return PlanSuggestions(
        base_currency=conversion.base,
        month_key=normalized,
        items=[
            PlanSuggestion(category_id=cid, suggested_allocation=suggestions[cid])
            for cid in plan_ids
            if cid in suggestions
        ],
    )


@router.get(
    "/envelopes/movements",
    response_model=list[EnvelopeMovementRead],
    summary="What the reader moved in or out of one envelope this month",
    description=(
        "Every hand-made change to one envelope's balance in one month, oldest first: an "
        "allocation from Ready to assign, an adjustment, or either half of a move between two "
        "envelopes. Spends are NOT here -- they are already in the same column as transactions, "
        "under their own names -- and neither are the engine's own rollover and close legs. There "
        "is no day window: the month the reader is looking at is the bound."
    ),
)
async def envelope_movements(
    month_key: str = Query(description="Month in YYYY-MM format."),
    category_id: str = Query(description="The envelope's category."),
    db: AsyncSession = Depends(get_db),
) -> list[EnvelopeMovementRead]:
    """Her section 7's left-hand column, second kind: money that changed rooms."""
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    moves = await budget_envelopes.envelope_movements(
        db, month_key=normalized, category_id=category_id
    )
    base = await fx.get_base_currency(db)
    return [
        EnvelopeMovementRead(
            base_currency=base,
            on=move.on,
            amount=move.amount,
            counterpart_name=move.counterpart_name,
            counterpart_category_id=move.counterpart_category_id,
            notes=move.notes,
        )
        for move in moves
    ]


@router.get(
    "/envelopes/trend",
    response_model=list[EnvelopeTrendMonthRead],
    summary="What one envelope spent per month, up to the month on screen",
    description=(
        "Oldest first: the twelve months that end with `month_key`, never past the month we are "
        "in and never before the first month the installation holds anything. Each figure is the "
        "Spent the board prints for that month -- net of refunds, the whole branch -- and a month "
        "that could not be converted is null. A read: no envelope row is made, so looking at the "
        "trend moves no running balance."
    ),
)
async def get_envelope_trend(
    month_key: str = Query(description="The month on screen, in YYYY-MM format: the last month."),
    category_id: str = Query(description="The envelope's category."),
    db: AsyncSession = Depends(get_db),
) -> list[EnvelopeTrendMonthRead]:
    """The envelope detail's trend (#1079, F60): the months up to this one, off the board's walk."""
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from exc
    months = await envelope_trend.spent_by_month(db, category_id=category_id, month_key=normalized)
    base = await fx.get_base_currency(db)
    return [
        EnvelopeTrendMonthRead(base_currency=base, month_key=month, spent_amount=spent)
        for month, spent in months
    ]


async def _entered(db: AsyncSession, amount: Decimal) -> Money:
    """An amount the reader typed, in the base: past reach refused (#1850), and put on the base's
    grid once, a half away from zero, as the envelopes store it (#1849)."""
    base = await fx.get_base_currency(db)
    refuse_out_of_reach(amount, base)
    return round_money(amount, base)


async def _refuse_income(db: AsyncSession, category_id: str) -> None:
    """No money goes into an income category (#1955): Spent is net, a salary reads as negative."""
    category = await db.get(Category, category_id)
    if category is not None and category.kind == KIND_INCOME:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"'{category.name}' is income, and an income category is no envelope.",
        )


async def _refuse_off_the_board(db: AsyncSession, month_key: str, *category_ids: str) -> None:
    """Money goes in or out only of an envelope the month's board shows (#2187): one it does not
    draw takes the money out of Ready to assign for a row nobody sees."""
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    board = await budget_rollover.derived_board(db, month_key=normalized)
    for category_id in category_ids:
        category = await db.get(Category, category_id)
        if category is None or category_id in board:
            continue
        parent = await db.get(Category, category.parent_id) if category.parent_id else None
        if category.is_archived:
            code, reason = "archived", "it is archived; bring it back first"
        elif category.is_hidden_from_budgets:
            code, reason = "put_aside", "it is put aside on Budgets; bring it back first"
        elif parent is not None and parent.monthly_budget > 0:
            code = "group_budgeted"
            reason = f"'{parent.name}' carries the budget for its group; assign to '{parent.name}' instead"
        else:
            code = "no_budget"
            reason = f"it has no budget and holds no money in {normalized}; give it a budget first"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": f"budgets.off_board.{code}",
                "message": f"'{category.name}' is not on the board of {normalized}: {reason}.",
            },
        )


def _refused(exc: ValueError) -> HTTPException:
    if isinstance(exc, budget_envelopes.ClosedMonthTakesNoNewRow):
        return HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": "budgets.month_closed", "message": str(exc)},
        )
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc))


@router.post(
    "/envelopes/allocate",
    response_model=BudgetEnvelopeRead,
    summary="Allocate extra budget to an envelope",
)
async def allocate_envelope_budget(
    body: EnvelopeAllocateRequest,
    db: AsyncSession = Depends(get_db),
) -> BudgetEnvelopeRead:
    """Allocate additional budget to a category envelope for the given month.

    Records an ``allocate`` posting and returns the updated envelope.
    """
    await _refuse_income(db, body.category_id)
    await _refuse_off_the_board(db, body.month_key, body.category_id)
    try:
        row = await budget_envelopes.apply_manual_change(
            db,
            month_key=body.month_key,
            category_id=body.category_id,
            amount=await _entered(db, body.amount),
            posting_type="allocate",
            notes=body.notes,
        )
    except ValueError as exc:
        raise _refused(exc) from exc

    await db.commit()
    return await _serialize_one(db, row, budget_envelopes.normalize_month_key(body.month_key))


@router.post(
    "/envelopes/adjust",
    response_model=BudgetEnvelopeRead,
    summary="Adjust an open envelope (signed amount)",
)
async def adjust_envelope_budget(
    body: EnvelopeAdjustRequest,
    db: AsyncSession = Depends(get_db),
) -> BudgetEnvelopeRead:
    """Adjust an open envelope by a signed amount for the given month.

    Records an ``adjust`` posting (positive or negative) and returns the
    updated envelope.
    """
    if body.amount > 0:
        await _refuse_income(db, body.category_id)
    await _refuse_off_the_board(db, body.month_key, body.category_id)
    try:
        row = await budget_envelopes.apply_manual_change(
            db,
            month_key=body.month_key,
            category_id=body.category_id,
            amount=await _entered(db, body.amount),
            posting_type="adjust",
            notes=body.notes,
        )
    except ValueError as exc:
        raise _refused(exc) from exc

    await db.commit()
    return await _serialize_one(db, row, budget_envelopes.normalize_month_key(body.month_key))


@router.post(
    "/envelopes/move",
    response_model=EnvelopeMoveResult,
    summary="Move money from one envelope to another",
    description=(
        "Takes `amount` out of one envelope and puts it in another within the same month, as a "
        "single handling: both postings carry the same source id, so the two sides can never be "
        "read as unrelated adjustments. Ready-to-assign does not move — a transfer between "
        "envelopes is neither income nor an allocation."
    ),
)
async def move_envelope_budget(
    body: EnvelopeMoveRequest,
    db: AsyncSession = Depends(get_db),
) -> EnvelopeMoveResult:
    """Move budget between two envelopes in the same month."""
    await _refuse_income(db, body.to_category_id)
    await _refuse_off_the_board(db, body.month_key, body.from_category_id, body.to_category_id)
    moved = await _entered(db, body.amount)
    try:
        out_row, in_row = await budget_envelopes.move_between_envelopes(
            db,
            month_key=body.month_key,
            from_category_id=body.from_category_id,
            to_category_id=body.to_category_id,
            amount=moved,
            notes=body.notes,
        )
    except ValueError as exc:
        await db.rollback()
        raise _refused(exc) from exc

    await db.commit()
    normalized = budget_envelopes.normalize_month_key(body.month_key)
    return EnvelopeMoveResult(
        base_currency=moved.currency,
        month_key=normalized,
        # WHAT MOVED, as the two envelopes stored it: on the base's grid by the one rule.
        moved=moved,
        from_envelope=await _serialize_one(db, out_row, normalized),
        to_envelope=await _serialize_one(db, in_row, normalized),
    )


@router.get(
    "/envelopes/auto-assign",
    response_model=AutoAssignPreview,
    summary="What each auto-assign would do, without doing it",
    description=(
        "Her `Automatisch toewijzen` menu, with the figure on every line. Each strategy names what "
        "an envelope should BECOME rather than an amount to add, so a line's number is the net "
        "effect of pressing it: an envelope already at last month's figure moves by nothing, and "
        "one above it gives money back. Capped by Ready to assign, so the figure shown is the one "
        "that would actually move -- `wanted` says what it would have been with an unlimited pool, "
        "which is the only way a reader can tell that it did not all fit."
    ),
)
async def envelope_auto_assign_preview(
    month_key: str | None = Query(default=None, description="Month in YYYY-MM format."),
    db: AsyncSession = Depends(get_db),
) -> AutoAssignPreview:
    """Every line of the menu at once."""
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    # ONE READING OF THE MONTH FOR ALL EIGHT LINES (#1597): each line read the board anew.
    try:
        plans = await budget_envelopes.plan_every_auto_assign(db, month_key=normalized)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
    return AutoAssignPreview(
        base_currency=await fx.get_base_currency(db),
        month_key=normalized,
        options=[
            AutoAssignOption(strategy=plan.strategy, applies=plan.applies, wanted=plan.wanted)
            for plan in plans
        ],
    )


@router.post(
    "/envelopes/auto-assign",
    response_model=AutoAssignResult,
    summary="Run one auto-assign, over the month or over a selection",
    description=(
        "Applies one of the five. Every move goes through the same posting path a hand-typed "
        "change uses, so the month's ledger reads the same either way and R14's undo has something "
        "to reverse. Never applies more than there is to distribute: positive moves are capped by "
        "Ready to assign together, and when they do not all fit they are filled in the board's own "
        "order until the pool is gone. `category_ids` restricts it to a selection."
    ),
)
async def envelope_auto_assign(
    body: AutoAssignRequest,
    db: AsyncSession = Depends(get_db),
) -> AutoAssignResult:
    """Run one of her five actions."""
    try:
        plan = await budget_envelopes.apply_auto_assign(
            db,
            month_key=body.month_key,
            strategy=body.strategy,
            category_ids=body.category_ids,
        )
    except ValueError as exc:
        await db.rollback()
        raise _refused(exc) from exc

    await db.commit()
    return AutoAssignResult(
        base_currency=plan.applies.currency,
        month_key=budget_envelopes.normalize_month_key(body.month_key),
        strategy=body.strategy,
        applies=plan.applies,
        wanted=plan.wanted,
        changed_count=len(plan.amounts),
        eligible_count=plan.eligible_count,
        funded_count=plan.funded_count,
        unfunded_dated_category_id=plan.unfunded_dated_category_id,
        unfunded_dated_category_name=plan.unfunded_dated_category_name,
    )


@router.post(
    "/envelopes/reopen-month",
    response_model=EnvelopeReopenMonthResult,
    summary="Take a month close back",
    description=(
        "Undoes a close: every envelope the close closed goes back to open, and ALL it carried "
        "forward comes back out, whether or not the next month has a row (`rollback_total` is the "
        "close's `rolled_over_total`). Where the next month has a row, the carry leaves its opening "
        "balance. The close's own postings are removed by the ids it gave them: the close, and for "
        "a carry the `rollover_out` and the next month's `rollover_in`, or that row's `carry_in` "
        "when the row was written after the close. A TRUE undo rather than a compensating entry -- "
        "the reader is saying the close never happened, and a ledger holding both halves of that "
        "would be a record of something else. Refused while the NEXT month is closed: its opening "
        "balance has already been rolled onward, and reversing this one would change a figure "
        "later months are built on. No screen calls this route; it stays while the close does."
    ),
)
async def envelope_reopen_month(
    body: EnvelopeReopenMonthRequest,
    db: AsyncSession = Depends(get_db),
) -> EnvelopeReopenMonthResult:
    """Reopen a closed month and take its carry-over back out of the next one."""
    async with budget_envelopes.MONTH_CLOSE_LOCK:
        try:
            result = await budget_envelopes.reopen_month(db, month_key=body.month_key)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        await db.commit()
    return EnvelopeReopenMonthResult(
        base_currency=result.rollback_total.currency,
        month_key=result.month_key,
        next_month_key=result.next_month_key,
        reopened_count=result.reopened_count,
        rollback_total=result.rollback_total,
    )


@router.get(
    "/envelopes/unclosed-months",
    response_model=list[UnclosedMonthRead],
    summary="Past months that still hold open envelope rows, oldest first",
)
async def envelope_unclosed_months(db: AsyncSession = Depends(get_db)) -> list[UnclosedMonthRead]:
    """The past months whose envelope rows are still open, oldest first, and why the catch-up
    close stopped at one (#2186).

    The Budgets screen draws one line from this — the oldest month, never a picker, because closing
    out of order loses money quietly (#273). The line renders what it is sent; it computes nothing.
    """
    months = await history_health.unclosed_past_months(db)
    outcome = await month_catch_up.read_outcome(db)
    found = []
    for month in months:
        reason, codes = outcome.why_open(month.month_key) if outcome else (None, [])
        found.append(UnclosedMonthRead(month_key=month.month_key, reason=reason, currencies=codes))
    return found


@router.get(
    "/envelopes/close-preview",
    response_model=EnvelopeClosePreview,
    summary="Preview month close and carry-over effects",
)
async def envelope_close_preview(
    month_key: str | None = Query(default=None, description="Month in YYYY-MM format."),
    carry_deficit: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> EnvelopeClosePreview:
    """Preview the effects of closing a month without persisting any change.

    Returns the per-envelope closing balances and the carry-over amounts that
    would roll into the next month. When ``carry_deficit`` is true, negative
    balances are also carried forward.
    """
    try:
        normalized = budget_envelopes.normalize_month_key(month_key)
        preview = await budget_envelopes.preview_month_close(
            db,
            month_key=normalized,
            carry_deficit=carry_deficit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    # Persist the spend the preview refolded onto the month's stored open rows; it writes no
    # envelope row (#1643). Best-effort for the same reason as the board above (#421).
    await commit_best_effort(db, what="close preview")

    items = [
        EnvelopeClosePreviewItem(
            envelope_id=item.envelope_id,
            category_id=item.category_id,
            category_name=item.category_name,
            status=item.status,
            opening_balance=item.opening_balance,
            budgeted_amount=item.budgeted_amount,
            spent_amount=item.spent_amount,
            pre_close_balance=item.pre_close_balance,
            rollover_out=item.rollover_out,
            closing_balance=item.closing_balance,
            next_opening_balance=item.next_opening_balance,
        )
        for item in preview.items
    ]
    now = now_local()
    base = await fx.get_base_currency(db)
    # The lines are exact stored figures, so never withheld.
    total_rollover_out = exact_figures.add((i.rollover_out for i in preview.items), base)
    total_pre_close_balance = exact_figures.add((i.pre_close_balance for i in preview.items), base)
    assert total_rollover_out is not None and total_pre_close_balance is not None
    return EnvelopeClosePreview(
        base_currency=base,
        month_key=preview.month_key,
        next_month_key=preview.next_month_key,
        carry_deficit=preview.carry_deficit,
        items=items,
        total_rollover_out=total_rollover_out,
        total_pre_close_balance=total_pre_close_balance,
        total_pre_close_balance_trace=budget_envelopes.build_envelope_close_traced(
            figure_id=budget_envelopes.PRE_CLOSE_FIGURE_ID,
            entries=[(i.category_id, i.category_name, i.pre_close_balance) for i in preview.items],
            total=total_pre_close_balance,
            computed_at=now,
            noun="pre-close balance",
            base=base,
        ),
        total_rollover_out_trace=budget_envelopes.build_envelope_close_traced(
            figure_id=budget_envelopes.ROLLOVER_OUT_FIGURE_ID,
            entries=[(i.category_id, i.category_name, i.rollover_out) for i in preview.items],
            total=total_rollover_out,
            computed_at=now,
            noun="rollover",
            base=base,
        ),
    )


@router.post(
    "/envelopes/close-month",
    response_model=EnvelopeCloseMonthResult,
    summary="Close month and create next-month carry-over",
)
async def envelope_close_month(
    body: EnvelopeCloseMonthRequest,
    db: AsyncSession = Depends(get_db),
) -> EnvelopeCloseMonthResult:
    """Close the given month and create carry-over envelopes for the next month.

    Idempotent: already-closed envelopes are counted separately and not
    re-closed. When ``carry_deficit`` is true, negative balances are carried
    forward as well.
    """
    async with budget_envelopes.MONTH_CLOSE_LOCK:
        try:
            result = await budget_envelopes.close_month(
                db,
                month_key=body.month_key,
                carry_deficit=body.carry_deficit,
            )
        except ValueError as exc:
            # A close refused after it wrote (`left_open`, #2186) keeps none of it.
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        await db.commit()
    base = result.rolled_over_total.currency
    return EnvelopeCloseMonthResult(
        base_currency=base,
        month_key=result.month_key,
        next_month_key=result.next_month_key,
        closed_count=result.closed_count,
        already_closed_count=result.already_closed_count,
        rolled_over_total=result.rolled_over_total,
        rolled_over_total_trace=budget_envelopes.build_envelope_close_traced(
            figure_id=budget_envelopes.ROLLED_OVER_FIGURE_ID,
            entries=result.rolled_entries,
            total=result.rolled_over_total,
            computed_at=now_local(),
            noun="rolled over",
            base=base,
        ),
    )
