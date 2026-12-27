from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Literal, cast

from sqlalchemy import ColumnElement, CursorResult, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlalchemy.orm.attributes import instance_state

from app.core.money import (
    Money,
    allocate,
    decimal_from_json,
    divide,
    from_minor,
    to_float_for_unconverted,
    to_minor,
)
from app.core.month_bounds import month_bounds_exclusive
from app.core.timezone import local_date_of, now_local, today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import DUE_DAY_TARGET_TYPES, Category
from app.models.transaction import Transaction
from app.schemas.figure_trace import (
    CalcStep,
    FigureTrace,
    withheld_for_fx,
)
from app.services import exact_figures, fx
from app.services.account_balances import converts_to_base
from app.services.exact_figures import Conversion, trace_value
from app.services.observed_months import first_whole_month
from app.services.own_account_ibans import own_iban_select

if TYPE_CHECKING:
    # `budget_rollover` imports this module; the walk's row type is named here for the reader only.
    # `budget_planned` imports it too, and what is still coming is named the same way.
    from app.services.budget_planned import PlannedCharges
    from app.services.budget_rollover import DerivedMonthInBase

logger = logging.getLogger(__name__)

AVAILABLE_FIGURE_ID = "budget.total_available"
BOARD_SPEC_VERSION = "budget_board.v1"

BOARD_SPENT_FIGURE_ID = "budget.total_spent"
BOARD_SPENT_SPEC_VERSION = "budget_spent.v1"

READY_TO_ASSIGN_FIGURE_ID = "budget.ready_to_assign"
#: v3 SINCE 10 SEPTEMBER 2026: the pool reads past an envelope in the red (`sum(max(available,0))`)
#: and the trace carries the shortfall as its own step. A version is what the explanation panel
#: keys on, so a computation that gained a term takes a new one -- the old sentence explained a sum
#: this no longer is.
READY_TO_ASSIGN_SPEC_VERSION = "ready_to_assign.v3"

PRE_CLOSE_FIGURE_ID = "budget.total_pre_close_balance"
ROLLOVER_OUT_FIGURE_ID = "budget.total_rollover_out"
ROLLED_OVER_FIGURE_ID = "budget.rolled_over_total"
#: ONE SPEC VERSION PER QUANTITY (#892). The three close figures shared `budget_close.v1`, and
#: `figureDefinition` keys the explanation panel on the version — so the rollover figure could only
#: borrow the pre-close entry, which describes the balance on the EVE of the close. That is a
#: different quantity from what rolls over, and a panel naming the wrong one is worse than no panel,
#: which is why the rollover figure was left plain. Same computation, three statements.
CLOSE_SPEC_VERSIONS = {
    PRE_CLOSE_FIGURE_ID: "budget_close.v1",
    ROLLOVER_OUT_FIGURE_ID: "budget_rollover.v1",
    ROLLED_OVER_FIGURE_ID: "budget_close.v1",
}


def _refuse_a_difference(
    total: Money | None, terms: list[Money | None], *, base: str, figure_id: str
) -> None:
    """Raise when a trace's steps do not add up to its figure in whole minor units (#1720, #1849).

    Every term and every total is exact on the base's grid since #1849 -- each figure rounded once
    where it was made, a sum never -- so the steps add up to the figure with nothing left and the
    trace has no rounding step. A difference is the figure and its terms summed differently (a row
    that is wrong, #1257), and a step absorbing it would make the trace reconcile to a sum it does
    not describe: refused here, where the trace is built. A withheld term (None) is no amount and
    decides nothing. No amount in the message: it reaches the log.
    """
    parts = _total(terms, base)
    if total is not None and parts is not None and to_minor(total) != to_minor(parts):
        raise ValueError(f"{figure_id}: the steps miss the figure, and no term is rounded on its own")


def build_envelope_close_traced(
    *,
    figure_id: str,
    entries: list[tuple[str, str, Money]],
    total: Money,
    computed_at: datetime,
    noun: str,
    base: str,
) -> FigureTrace:
    """Additive reconciling trace for a month-close rollup (Σ per-envelope amount).

    Backend-only auditability for the close-flow totals — the reconciliation is the auditability (no
    popover; the close modal already renders the full per-envelope table). One signed step per
    envelope (``noun`` names the amount, e.g. "pre-close balance"). Amounts are signed: a surplus is
    positive, a carried deficit negative — the totals are net signed sums. Exact in the base
    (#1849): the steps add up to the total in whole minor units, so there is no rounding step, and
    a difference is refused (`_refuse_a_difference`).
    """
    steps: list[CalcStep] = [
        CalcStep(
            op=f"env_{category_id}",
            label=f"{category_name} {noun}",
            detail={"category_name": category_name, "noun": noun},
            result=trace_value(amount),
            count=1,
            currency=base,
        )
        for category_id, category_name, amount in entries
    ]
    _refuse_a_difference(
        total, [amount for _, _, amount in entries], base=base, figure_id=figure_id
    )
    return FigureTrace(
        figure_id=figure_id,
        result=trace_value(total),
        currency=base,
        computed_at=computed_at,
        spec_version=CLOSE_SPEC_VERSIONS[figure_id],
        side="server",
        steps=steps,
        flags=[],
    )

_MONTH_KEY_RE = re.compile(r"^(\d{4})-(\d{2})$")
# THE YEARS A BUDGET MONTH MAY CARRY (#1624). `0000-01` matched the pattern, was stored, and broke
# every board read after it, because `date(0, 1, 1)` does not exist. 1900 is the floor the report
# planner's month parser already keeps; 2100 the ceiling every year query has.
_MONTH_KEY_FIRST_YEAR = 1900
_MONTH_KEY_LAST_YEAR = 2100


@dataclass(frozen=True)
class EnvelopeRow:
    envelope: BudgetEnvelope
    category: Category


@dataclass(frozen=True)
class ClosePreviewItem:
    envelope_id: str
    category_id: str
    category_name: str
    status: str
    opening_balance: Money
    budgeted_amount: Money
    spent_amount: Money
    pre_close_balance: Money
    rollover_out: Money
    closing_balance: Money
    next_opening_balance: Money
    #: The board folds its spend; False for a row the close takes as it stands.
    folded: bool = True


@dataclass(frozen=True)
class ClosePreview:
    month_key: str
    next_month_key: str
    carry_deficit: bool
    items: list[ClosePreviewItem]


@dataclass(frozen=True)
class CloseMonthResult:
    month_key: str
    next_month_key: str
    closed_count: int
    already_closed_count: int
    rolled_over_total: Money
    # (category_id, category_name, rollover_out) for each envelope that actually rolled — backs the
    # rolled_over_total reconciliation trace.
    rolled_entries: list[tuple[str, str, Money]] = field(default_factory=list)


MonthCloseReason = Literal["not_ended", "older_open", "no_rate", "left_open"]


class MonthCloseRefused(ValueError):
    """Why a month did not close (#2186), and what it names: the blocking ``month``, the
    ``currencies`` without a rate, or the ``count`` of rows left open. Codes and counts only."""

    def __init__(
        self,
        message: str,
        *,
        reason: MonthCloseReason,
        month: str | None = None,
        currencies: tuple[str, ...] = (),
        count: int = 0,
    ) -> None:
        super().__init__(message)
        self.reason: MonthCloseReason = reason
        self.month = month
        self.currencies = currencies
        self.count = count


class ClosedMonthTakesNoNewRow(ValueError):
    """A change that would write a new open row into a closed month (#2187); the type is the code."""


#: Taken around every close and reopen in this process (#2186): two closes would both post.
MONTH_CLOSE_LOCK = asyncio.Lock()


def normalize_month_key(month_key: str | None) -> str:
    """Validate and normalize a month key in YYYY-MM format, in the years a budget month may carry."""
    normalized = _well_formed_month_key(month_key)
    if not _MONTH_KEY_FIRST_YEAR <= int(normalized[:4]) <= _MONTH_KEY_LAST_YEAR:
        msg = f"month_key year must be between {_MONTH_KEY_FIRST_YEAR} and {_MONTH_KEY_LAST_YEAR}"
        raise ValueError(msg)
    return normalized


def _well_formed_month_key(month_key: str | None) -> str:
    """A month key in YYYY-MM format, whatever its year.

    THE ARITHMETIC READS THIS AND NOT THE BOUND (#1624). The bound is on the month a caller names;
    the months around it may lie outside it. The board of January 1900 sums the three months before
    it for a suggestion, auto-assign averages a year of them, and the month after December 2100 is
    still a month to name.
    """
    if month_key is None or not month_key.strip():
        return month_key_for_date(today_local())
    match = _MONTH_KEY_RE.match(month_key.strip())
    if match is None:
        msg = "month_key must be in YYYY-MM format"
        raise ValueError(msg)

    year = int(match.group(1))
    month = int(match.group(2))
    if month < 1 or month > 12:
        msg = "month_key month must be between 01 and 12"
        raise ValueError(msg)
    return f"{year:04d}-{month:02d}"


def month_key_for_date(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def shift_month_key(month_key: str, delta_months: int) -> str:
    normalized = _well_formed_month_key(month_key)
    year = int(normalized[:4])
    month = int(normalized[5:7])
    absolute = year * 12 + (month - 1) + delta_months
    shifted_year = absolute // 12
    shifted_month = (absolute % 12) + 1
    return f"{shifted_year:04d}-{shifted_month:02d}"


def month_bounds(month_key: str) -> tuple[date, date]:
    # Exclusive end convention (start <= d < next). Single source: core.month_bounds.
    normalized = _well_formed_month_key(month_key)
    ref = date(int(normalized[:4]), int(normalized[5:7]), 1)
    return month_bounds_exclusive(ref)


async def cashflow_excluded_category_ids(db: AsyncSession) -> list[str]:
    """The categories switched off with Exclude from totals — for a split-aware sum that leaves
    them out PER PART (`money_agg.category_totals_in_base(excluded_category_ids=...)`, #1342)."""
    rows = await db.execute(select(Category.id).where(Category.is_excluded_from_cashflow.is_(True)))
    return [str(cid) for cid in rows.scalars().all()]


def _cashflow_spend_filters(*, categories_per_part: bool = False) -> list[ColumnElement[bool]]:
    """Predicates that exclude non-spend noise from budget spend — the SAME exclusions the
    dashboard category total applies (``_external_cashflow_filter``), MINUS the EnableBanking-
    account restriction: budgeted spend on a manual account is legitimate and must still count.
    Without these an internal transfer, an own-account transfer, or a category the user excluded
    from cashflow inflates an envelope's Spent and can fire a false overspend alert. Envelope and
    alert spend both call this so they define "spend" identically (and agree with the dashboard for
    EnableBanking-account spend).

    AND NOTHING DATED AFTER TODAY (#1578, the owner's decision of 27 September 2026). The category
    figures end the running month today (the dashboard's period, the trend card's
    `min(month_end, today)`); the board and the alert read the whole calendar month until then, so
    a debit the bank booked ahead, or a row typed in advance on a hand-kept account, was spent on
    the board before the category figures had it. The bound sits here, in the one definition every
    board sum, the alert and the copilot's board spend read, so none of them can part from the
    others on it: a row spends its envelope from its own day. A month that has ended is untouched;
    a month still to come spends nothing yet."""
    # The same own-IBAN list as `_dashboard_helpers._own_ibans`. This filter and the dashboard's
    # must agree — that is the whole point of the docstring above — so they CALL the same
    # definition instead of each restating it; the restatement is what let #416's kind guard reach
    # the matcher and neither of these two. A card's settlement IBAN left that list with #1553
    # (ADR-0037): the monthly payment to the issuer is kept out of an envelope by the pair's flag
    # below, and only when the card holds its own row of the payment.
    own_iban_subq = own_iban_select()
    excluded_cat_subq = select(Category.id).where(Category.is_excluded_from_cashflow.is_(True))
    filters: list[ColumnElement[bool]] = [
        Transaction.is_internal_transfer.is_(False),
        Transaction.duplicate_of_id.is_(None),
        # A booking left out of the totals on its own spends no envelope (#604, F13).
        Transaction.excluded_from_reports.is_(False),
        # Nor does one on an account the reader hid (#1621): it counts nowhere, the owner ruled.
        Account.booking_counts_in_totals(),
        # Not before its own day (#1578): the running month ends today, see the docstring.
        Transaction.booking_date <= today_local(),
        or_(
            Transaction.counterparty_iban.is_(None),
            Transaction.counterparty_iban.notin_(own_iban_subq),
        ),
    ]
    # PER PART WHERE THE SUM SPLITS (#1342). This clause judges a whole row by its PARENT's category,
    # so a split under an excluded parent dropped its parts in other categories, and a part in an
    # excluded category counted under a counted parent. A split-aware sum asks for
    # `categories_per_part` and hands the excluded ids to `category_totals_in_base` instead.
    if not categories_per_part:
        filters.append(
            or_(
                Transaction.category_id.is_(None),
                Transaction.category_id.notin_(excluded_cat_subq),
            )
        )
    return filters


def _put_aside_envelope() -> ColumnElement[bool]:
    """A put-aside category that is still an envelope (#1955): hidden, not archived, holding a row,
    and not under a budgeted parent, which wins here as it does on the board."""
    parent = aliased(Category)
    return and_(
        Category.is_hidden_from_budgets.is_(True),
        Category.is_archived.is_(False),
        Category.id.in_(select(BudgetEnvelope.category_id)),
        or_(
            Category.parent_id.is_(None),
            Category.parent_id.notin_(
                select(parent.id).where(parent.monthly_budget > 0, parent.is_archived.is_(False))
            ),
        ),
    )


async def board_subtrees(db: AsyncSession, category_ids: list[str]) -> dict[str, list[str]]:
    """Every descendant of each board category — the branch its envelope stands for.

    THE ENVELOPE IS THE BRANCH (her ruling of 20 September 2026, #1255). A budget sits at one level of
    a branch (#1037), and under a budgeted category no descendant has an envelope of its own — the
    parent wins (`_without_budgeted_descendants`), budgeted or not. So a booking on *Supermarkt*
    under a budgeted *Boodschappen* was in NO envelope: it left the account and came out of Ready
    to assign, money to divide that was already gone. The fold below puts them in the envelope of
    the category that carries the budget, a category hung there later from that moment on.

    NOTHING COUNTS TWICE, and that is a rule of this walk and not only of the list it is handed. A
    descendant that is itself in `category_ids`, or an envelope put aside (#1955), has an envelope
    of its own, so the walk stops there: its spend is its own and nothing of it reaches the
    ancestor. A parent whose budget moved DOWN to its child mid-month still has the month's row,
    and without the stop the child's bookings were in both stored rows. A budgeted grandchild under
    an unbudgeted child under a budgeted root (a depth older data has) keeps its row and its spend.
    A `parent_id` cycle (never buildable through the API either) ends the walk instead of the
    event loop.
    """
    if not category_ids:
        return {}
    rows = (
        await db.execute(select(Category.id, Category.parent_id, _put_aside_envelope()))
    ).all()
    children: dict[str, list[str]] = {}
    own_envelope = set(category_ids)
    for cid, parent, put_aside in rows:
        if parent:
            children.setdefault(parent, []).append(cid)
        if put_aside:
            own_envelope.add(cid)
    out: dict[str, list[str]] = {}
    for cid in category_ids:
        stack, members, seen = [cid], [], {cid}
        while stack:
            for child in children.get(stack.pop(), []):
                if child in seen or child in own_envelope:
                    continue
                seen.add(child)
                members.append(child)
                stack.append(child)
        out[cid] = members
    return out


def stored_amount(figure: Money) -> float:
    """An exact figure as an envelope's or a posting's `Float` column stores it (ADR-0003 on the
    columns until #1852); the twin follows by trigger. A `Money` is on the grid already, so nothing
    rounds here: an entered amount goes onto the base's grid once where it comes in, a computed one
    where it is made (#1849)."""
    return to_float_for_unconverted(figure.amount)


def _read(value: object, base: str) -> Money | None:
    """A figure of the base as `Money` (`exact_figures.read`): a float from an unconverted
    provider read once onto the grid by the one rule, a `Money` as it is; None where withheld."""
    return exact_figures.read(value, base)


def _floor_at_zero(figure: Money | None) -> Money | None:
    """`floor_money` on an exact figure: below zero is zero; a withheld figure stays withheld."""
    if figure is None or figure.amount >= 0:
        return figure
    return Money(Decimal(0), figure.currency)


def _total(parts: list[Money | None], base: str) -> Money | None:
    """The exact sum of `parts` in the base; None when one of them is withheld."""
    total: Money | None = Money(Decimal(0), base)
    for part in parts:
        total = None if total is None or part is None else total + part
    return total


def _negated(total: Money | None) -> Money | None:
    """Minus `total`, exactly; None stays None."""
    return None if total is None else Money(Decimal(0), total.currency) - total


async def _sum_spending_for_month_in_base(
    db: AsyncSession,
    month_key: str,
    category_ids: list[str],
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    subtrees: Mapping[str, list[str]] | None = None,
) -> dict[str, Money | None]:
    """Net spend per envelope for one month, the whole branch (see `board_subtrees`), exact and in
    the base (#1849): each currency's total over the branch converted once (#1999,
    `money_agg.category_totals_in_base` with `branches`) and negated exactly. None where a
    currency in the branch has no quote. `subtrees` lets a caller asking for many months read the
    category tree once."""
    if not category_ids:
        return {}

    from app.services import money_agg

    period_from, period_to_exclusive = month_bounds(month_key)
    # FX-converted and split-aware: a split part into a budgeted category counts toward
    # that envelope even when the parent transaction's own category is different. We
    # compute all categories for the month (bounded) then pick the requested ones —
    # filtering by parent category_id in SQL would drop those cross-category splits.
    # Cashflow filters keep internal transfers / own-account transfers / excluded categories out.
    #
    # NET, WITH THE SIGN (her ruling of 20 September 2026, #1236): spent is minus the sum of EVERY
    # amount on the envelope, not minus the sum of the outflows. Since #1231 a refund lands under
    # the category of the shop that paid it back; read as outflows only, that +12,50 left the
    # envelope that paid and reached Ready to assign instead — the euro was in one place (R18) but
    # the wrong one. A refund is a spend undone, not new money to divide. Nothing else moves:
    # `available = opening + budgeted - spent` stands as written, so a refund raises it.
    #
    # THE BRANCH, NOT THE EXACT CATEGORY (20 September 2026, #1255): the envelope of a budgeted
    # category folds its whole subtree — see `board_subtrees`.
    if subtrees is None:
        subtrees = await board_subtrees(db, category_ids)
    folded = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            *_cashflow_spend_filters(categories_per_part=True),
        ],
        base,
        quotes,
        coin_prices,
        excluded_category_ids=await cashflow_excluded_category_ids(db),
        branches=subtrees,
    )
    return {str(cid): _negated(total) for cid, total in folded.items()}


async def _sum_spending_by_month_in_base(
    db: AsyncSession,
    first_month: str,
    last_month: str,
    category_ids: list[str],
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    subtrees: Mapping[str, list[str]],
) -> dict[str, dict[str, Money | None]]:
    """`_sum_spending_for_month_in_base` for every month from ``first_month`` through
    ``last_month`` at once: month → envelope → net spend (#1532), exact and in the base (#1849):
    each currency's month total over the branch converted once and negated exactly. Its one
    caller, the running-balance walk, is converted; there is no float view.

    THE WALK ASKED ONE MONTH AT A TIME, three statements a month (the categories left out, then the
    two of the split-aware sum), so two years of history cost over seventy statements per walk, and
    the dashboard walked once for every month of its period. Here the booking month is a column of
    the same two statements (`money_agg.category_totals_in_base_by_month`), with the same filters,
    the same exclusion per part and the same fold as `_sum_spending_for_month_in_base`.

    A MONTH IS A KEY WHEN THE SPAN HOLDS A COUNTED ROW IN IT, whatever its category, so its fold
    may be empty; a month without one is absent, since it is worth zero.
    `test_the_walk_spends_what_the_month_by_month_sum_says` holds the two to one answer.
    """
    if not category_ids:
        return {}

    from app.services import money_agg

    period_from, _ = month_bounds(first_month)
    _, period_to_exclusive = month_bounds(last_month)
    by_month = await money_agg.category_totals_in_base_by_month(
        db,
        [
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            *_cashflow_spend_filters(categories_per_part=True),
        ],
        base,
        quotes,
        coin_prices,
        excluded_category_ids=await cashflow_excluded_category_ids(db),
        branches=subtrees,
    )
    return {
        month: {str(cid): _negated(total) for cid, total in folded.items()}
        for month, folded in by_month.items()
    }


async def refunds_for_month(
    db: AsyncSession,
    month_key: str,
    category_ids: list[str],
    conversion: Conversion | None = None,
) -> dict[str, Money | None]:
    """What came BACK into each envelope this month: the sum of its inflows, split-aware.

    The board row prints it as the last segment of the subline — "EUR 12,50 terug" — only in a
    month that has one (her ruling of 20 September 2026). It is a sum, not a count, and it is
    already inside `_sum_spending_for_month_in_base`'s net figure; this reads it out on its own so
    the screen can say why Spent is lower than the outflows, without a row of its own per envelope.
    """
    if not category_ids:
        return {}

    from app.services import money_agg

    period_from, period_to_exclusive = month_bounds(month_key)
    if conversion is None:
        conversion = await exact_figures.conversion(db)
    # The branch, like the spend: a refund on a child came back into the parent's envelope, and
    # the row's "back" segment says so — always on that line, whichever category was refunded.
    # One figure, as the spend (#1999); a withheld branch is None, never left out as zero (#1957).
    exact = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            Transaction.amount > 0,
            *_cashflow_spend_filters(categories_per_part=True),
        ],
        *conversion,
        excluded_category_ids=await cashflow_excluded_category_ids(db),
        branches=await board_subtrees(db, category_ids),
    )
    return {str(cid): total for cid, total in exact.items() if total is None or total.amount > 0}


@dataclass(frozen=True)
class OutsideEnvelopes:
    """What one month spent in categories no envelope stands for (#1079, F29)."""

    #: The categories, by id, sorted: each spent net this month and reaches no row of the board.
    category_ids: list[str]
    #: What they spent together, as a positive figure; None when one of them could not be converted.
    spent: Money | None


async def spending_outside_envelopes(
    db: AsyncSession,
    month_key: str,
    board_category_ids: list[str],
    conversion: Conversion,
) -> OutsideEnvelopes:
    """The categories whose spend this month reached no envelope, and what they spent together.

    THE LINE UNDER THE BOARD (#1079, F29, the designer's answer of 20 September 2026): one line that
    counts what falls outside the envelopes and routes to it, instead of a block on a board that is
    about envelopes.

    THE SPEND OF THE BOARD ITSELF, READ FROM THE OTHER SIDE. The same month, the same filters and
    the same exclusion per part as `_sum_spending_for_month_in_base`. A category is outside when it has no
    row on the board and lies in no row's branch (`board_subtrees`, the branch each row stands
    for), so a euro of spend is on a row or on this line and never on both.

    NET, LIKE SPENT. A category counts when more left it this month than came back; one a refund
    brought back to zero or above spent nothing. What is no category to budget stays out: a
    booking without one (NULL, or the uncategorized category, which the app reads the same way)
    and the internal-transfer category, which moves money between the household's own accounts.
    A category put aside on the board counts, because hiding stops the envelope and not the
    spending.

    A CATEGORY WHOSE TOTAL COULD NOT BE CONVERTED IS KEPT, since it holds bookings no envelope sees,
    and it withholds the sum (None).
    """
    from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
    from app.services import money_agg

    period_from, period_to_exclusive = month_bounds(month_key)
    totals = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            *_cashflow_spend_filters(categories_per_part=True),
        ],
        *conversion,
        excluded_category_ids=await cashflow_excluded_category_ids(db),
    )
    subtrees = await board_subtrees(db, board_category_ids)
    reached = set(board_category_ids).union(*subtrees.values())
    # Exact, in the base (#1849): "spent net" is below zero in whole minor units; None withholds.
    outside = {
        category_id: total
        for category_id, total in totals.items()
        if category_id is not None
        and category_id not in reached
        and category_id not in (CAT_UNCATEGORIZED, CAT_INTERNAL)
        and (total is None or total.amount < 0)
    }
    return OutsideEnvelopes(
        category_ids=sorted(outside),
        spent=_total([_negated(total) for total in outside.values()], conversion.base),
    )


@dataclass(frozen=True)
class BranchLines:
    """Where within one envelope's branch the month's outflows went — the drawer under a card row."""

    #: None where a currency in it could not be converted.
    own_gross: Money | None
    lines: list[tuple[str, str, Money]]  # (category_id, category_name, spent_gross), largest first
    #: Every category of the branch below the envelope whose bookings its Spent counts, sorted, spent
    #: or not: not one left out of the totals (#2825, TXN-8).
    members: list[str] = field(default_factory=list)


async def branch_lines_for_month(
    db: AsyncSession,
    month_key: str,
    category_ids: list[str],
    conversion: Conversion | None = None,
) -> dict[str, BranchLines]:
    """Per board category: its own outflows and one line per subcategory that spent, GROSS.

    THE DRAWER HAS TO ADD UP TO THE ROW (owner, 20 September 2026), so these lines are read with
    the board's own filters and not from the dashboard breakdown, which counts synced accounts
    only. own + Σ lines − refunded_amount = spent_amount by construction: the three read the same
    rows with the same filters, the first two as outflow magnitudes, the third as inflows, and the
    row as the signed sum. Exact in the base (#1849) where every booking is in the base; where a
    booking needed a rate, each category's gross is rounded once and the branch's inflows and net
    once each (#1999), so the identity can miss by up to a cent for every converted currency of
    every category in the branch. The drawer prints whole euros (R12).
    """
    if not category_ids:
        return {}

    from app.services import money_agg

    period_from, period_to_exclusive = month_bounds(month_key)
    if conversion is None:
        conversion = await exact_figures.conversion(db)
    excluded = await cashflow_excluded_category_ids(db)
    gross = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            Transaction.amount < 0,
            *_cashflow_spend_filters(categories_per_part=True),
        ],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded,
    )
    subtrees = await board_subtrees(db, category_ids)
    member_ids = {m for members in subtrees.values() for m in members}
    names: dict[str, str] = {}
    if member_ids:
        found = await db.execute(select(Category.id, Category.name).where(Category.id.in_(member_ids)))
        names = {str(cid): str(name) for cid, name in found.all()}
    out: dict[str, BranchLines] = {}
    zero = Money(Decimal(0), conversion.base)
    for cid, members in subtrees.items():
        # A line is a subcategory that spent above zero in minor units (#1849); None draws none.
        spent = [
            (m, names.get(m, m), total)
            for m in members
            if (total := gross.get(m)) is not None and total.amount > 0
        ]
        # LARGEST FIRST, the id as the tiebreak (#514): an order nobody wrote down is not an order.
        spent.sort(key=lambda line: (-to_minor(line[2]), line[0]))
        # What the list under the row asks for: not a category left out of the totals, which its
        # Spent leaves out too (#2825, TXN-8).
        listed = sorted(set(members).difference(excluded))
        out[cid] = BranchLines(own_gross=gross.get(cid, zero), lines=spent, members=listed)
    return out


async def _observed_month_keys(db: AsyncSession, month_keys: list[str]) -> list[str]:
    """The keys among ``month_keys`` whose month the ledger saw whole, in the order given (#1622).

    AN AVERAGE DIVIDES BY THE MONTHS THAT WERE MEASURED. A month before the first booking is not a
    month in which nothing was spent, and the month the first booking falls in holds only its last
    days; counted, either drags an average on the board down on every young ledger -- three months
    of 400 divided by twelve proposed 100. Read on the board's own spend filters, so the months an
    average counts are those of the rows it averages (`observed_months`).
    """
    first = await first_whole_month(db, _cashflow_spend_filters())
    if first is None:
        return []
    floor = month_key_for_date(first)
    # `YYYY-MM` sorts the same as text and as a date (`first_month_with_data`).
    return [key for key in month_keys if key >= floor]


async def suggested_allocations(
    db: AsyncSession,
    month_key: str,
    category_ids: list[str],
    *,
    openings: Mapping[str, Money | None],
    months: int = 3,
    conversion: Conversion | None = None,
) -> dict[str, Money]:
    """Trailing median of monthly spend per category over the `months` calendar
    months before `month_key` that the ledger saw whole (#1622) — a one-click
    "suggested allocation" (A5).

    Only returned when a category has real recent history (spend in ≥2 of the
    trailing months), so an empty/new envelope gets a sensible pre-fill instead
    of starting from zero, and noise-free categories get no suggestion.
    """
    if not category_ids:
        return {}
    # A month before the ledger began entered the median as a zero (#1622): 300 and 500 beside a
    # March that had not happened suggested 300, where the two months the ledger saw say 400.
    prior_keys = await _observed_month_keys(
        db, [shift_month_key(month_key, -delta) for delta in range(1, months + 1)]
    )
    # Exact, in the base (#1849): the median month, or the two middle ones' mean rounded once; a
    # month whose spend is withheld withholds the suggestion.
    if conversion is None:
        conversion = await exact_figures.conversion(db)
    zero = Money(Decimal(0), conversion.base)
    per_category: dict[str, list[Money | None]] = {cid: [] for cid in category_ids}
    for prior_key in prior_keys:
        sums = await _sum_spending_for_month_in_base(db, prior_key, category_ids, *conversion)
        for cid in category_ids:
            per_category[cid].append(sums.get(cid, zero))
    suggestions: dict[str, Money] = {}
    for cid, monthly in per_category.items():
        measured = [value for value in monthly if value is not None]
        if len(measured) < len(monthly):
            continue
        if sum(1 for value in measured if value.amount > 0) >= 2:
            suggestions[cid] = _median(measured)

    # A TARGET OVERRIDES THE MEDIAN, because it answers a different question (#408). The median
    # says "this is what you have been spending"; a target says "this is what should be in here by
    # month end". Where a reader has stated the second, the suggestion tops the envelope UP to it
    # rather than adding a historical average on top of whatever carried in — which is the whole
    # distinction between `target_amount` and `monthly_budget`.
    #
    # THE OPENING IS HANDED IN SINCE B2, and it is derived rather than read off the row: what an
    # envelope holds at the start of a month is the previous month's available, which no column
    # stores any more. `openings` missing a category means "no balance carried", which is the
    # honest reading for a category whose series has not started yet.
    #
    # Floored at zero: `target_amount` is nullable and skipped when NULL, and a negative suggestion
    # would mean "take money out", which this one-click action deliberately does not do. A withheld
    # opening (an unconvertible currency earlier in the series) makes the suggestion for that
    # category not appear — which is the withholding, not an absorbed zero.
    targets = (
        await db.execute(
            select(Category.id, Category.target_amount_minor, Category.target_amount).where(
                Category.id.in_(category_ids),
                Category.target_amount.is_not(None),
            )
        )
    ).all()
    for cid, target_minor, target in targets:
        opening = openings.get(str(cid), zero)
        wanted = exact_figures.stored(target_minor, target, conversion.base)
        if opening is None or wanted is None:
            suggestions.pop(str(cid), None)
            continue
        suggestions[str(cid)] = _floor_at_zero(wanted - opening) or zero

    return suggestions


def _median(values: list[Money]) -> Money:
    """The middle of `values` (one or more, one currency); between two middle ones their mean,
    the one division rounded once (#1849)."""
    ordered = sorted(values, key=to_minor)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return divide(ordered[middle - 1] + ordered[middle], 2)


def _settle_closing(envelope: BudgetEnvelope, base: str) -> None:
    """The stored closing balance: opening + budgeted - spent, exactly (#1849)."""
    _set(
        envelope,
        "closing_balance",
        _column(envelope, "opening_balance", base)
        + _column(envelope, "budgeted_amount", base)
        - _column(envelope, "spent_amount", base),
    )


def effective_budget(envelope: BudgetEnvelope, base: str) -> Money:
    """The budget available this month: carry-over + this month's allocation (pre-spend), the
    exact sum of the two stored figures (#1849)."""
    return _column(envelope, "opening_balance", base) + _column(envelope, "budgeted_amount", base)


#: A month is 4.35 weeks — the designer's figure for the `weekly` target, and deliberately not
#: 52/12 (4.3333) or a count of the actual weeks in the month. One constant means a weekly target
#: asks the same amount of January as of February.
WEEKS_PER_MONTH = 4.35

#: A month is a twelfth of a year — the same idea one cadence up, for `yearlySetAside`. It is a
#: FLAT RATE rather than a countdown to a date, and that is the whole reason the kind can exist
#: without one: a set-aside target has no memory of what it already set aside (that is what reading
#: the balance is for, and reading the balance is what the OTHER half of the pair does), so a rate
#: that divided by "months left" would ask for a twelfth in January and the whole amount in
#: December. Twelve equal months is the only rate a memoryless yearly target can ask for.
MONTHS_PER_YEAR = 12


def months_to_target(month_key: str, target_date: date, *, recurring: bool) -> int:
    """How many months are left to save, counting THIS one and not the target's own.

    September to December is **three** — September, October, November. The month the money is
    needed in is not a saving month (designer, 8 September 2026; our own reading of four was
    wrong, and her drawing already divided by three).

    Never below one, so a target whose date is this month or already past asks for the whole
    remainder now rather than dividing by zero or by a negative.

    ``recurring`` is the `yearly` kind: its date is a DAY of the year rather than a deadline, so a
    date that has gone by rolls forward whole years until it is ahead again. Without that roll a
    yearly target would sit permanently at "needed now" from the day after it was met.
    """
    year, month = (int(month_key[:4]), int(month_key[5:7]))
    target_year, target_month = target_date.year, target_date.month
    if recurring:
        while (target_year, target_month) <= (year, month):
            target_year += 1
    return max(1, (target_year - year) * 12 + (target_month - month))


def target_amount_in_base(category: Category, base: str) -> Money | None:
    """A category's target amount (`_column`); None where no target is set."""
    return None if category.target_amount is None else _column(category, "target_amount", base)


def _readable(row: BudgetEnvelope | Category, name: str, base: str) -> Money | None:
    """An envelope's stored figure or a category's target: its twin, or the float where the twin
    lags (unwritten, or set since the flush); None for no amount (an infinity from before #1624)."""
    unflushed = instance_state(row).attrs[name].history.has_changes()
    twin = None if unflushed else getattr(row, f"{name}_minor")
    return exact_figures.stored(twin, getattr(row, name), base)


def _column(row: BudgetEnvelope | Category, name: str, base: str) -> Money:
    """`_readable`, where a value that is no amount is refused."""
    figure = _readable(row, name, base)
    if figure is None:
        raise ValueError(f"{row.id}: the stored {name} is not a finite amount")
    return figure


def _set(envelope: BudgetEnvelope, name: str, figure: Money) -> None:
    """Write an exact figure into one of the envelope's columns (`stored_amount`)."""
    setattr(envelope, name, stored_amount(figure))


def assigned_in_base(envelope: BudgetEnvelope, base: str) -> Money:
    """What an envelope was assigned this month."""
    return _column(envelope, "budgeted_amount", base)


def _target_month(target_type: str, amount: Money, month_key: str) -> Money:
    """One month of a target's cadence, as one figure (#1849, plan #1811 point 4): X; 4.35 weeks of
    X, rounded once; or, for `yearlySetAside`, this calendar month's part of X spread over the
    twelve by `allocate`, so the year's twelve asks add up to X exactly (the cents left over go to
    the earliest months)."""
    if target_type in {"weekly", "weeklyRefill"}:
        return (amount * decimal_from_json(WEEKS_PER_MONTH)).round()
    if target_type == "yearlySetAside":
        return allocate(amount, [1] * MONTHS_PER_YEAR)[int(month_key[5:7]) - 1]
    return amount


def target_needed_in_base(
    *,
    target_type: str | None,
    target_amount: Money | None,
    target_date: date | None,
    budgeted: Money | None,
    available: Money | None,
    month_key: str,
    target_snoozed_month: str | None,
    base: str,
) -> Money | None:
    """What this envelope still needs THIS month to be on course for its target.

    ONE COLUMN, EIGHT MEANINGS, AND THE MEANING DECIDES THE SUM (`TARGET_TYPES`). `target_amount` is
    the X in a formula that `target_type` chooses, so a caller that subtracts it from the balance
    is answering the `refill` question for all eight kinds:

        monthly         X - budgeted        assign X every month
        refill          X - available       top the balance up TO X
        weekly       4.35*X - budgeted      X a week, and a month is 4.35 weeks
        weeklyRefill 4.35*X - available     the same week, topped up rather than added to
        yearlySetAside X/12 - budgeted      X a year, and a month is a twelfth of one
        yearly    (X - available) / n       build a balance of X by a recurring day, n months to go
        byDate    (X - available) / n       the same, once, against a deadline
        balance   0                         build X with no date; its status is a percentage

    THREE CADENCES READ TWICE, THEN THE TWO BALANCES. Each cadence carries both behaviours — set
    aside X again, or top the balance up TO X — and the difference between the halves is exactly
    which figure the formula subtracts. `budgeted` is what went in THIS month, so a set-aside target
    asks the same amount every month whatever the envelope is holding; `available` is what the
    envelope holds, so a top-up target asks for less as the balance climbs.

    HERE RATHER THAN IN THE SCREEN, for the reason #942 gives: two surfaces that disagree about one
    number are two definitions rather than one bug. The row's target column, the "below target"
    filter, the fourth gauge and the envelope detail all read one figure computed once.

    AN INCOMPLETE TARGET ASKS FOR NOTHING. No type, no amount, or a `byDate`/`yearly` with no date:
    each is a target that has not been finished being set, and the designer's ruling for the first
    of them — *the column shows an em-dash, `needed` is 0* — is the same answer for all three.
    Guessing a formula for a kind the reader has not chosen would put an invented figure in the
    gauge that folds these up.

    NEVER BELOW ZERO, THROUGH `floor_money` RATHER THAN `max`. `max(0.0, nan)` is `0.0` and
    `max(nan, 0.0)` is `nan`, so the bare form makes the answer depend on which operand was typed
    first — and a withheld balance floored to zero reaches the reader as "on course" rather than as
    an em-dash. An envelope past its target lacks nothing; a negative would let that surplus quietly
    cover another envelope's real gap in the fold.

    A SNOOZED MONTH ASKS FOR NOTHING, and this is the one place that decides it (designer,
    10 September 2026). `target_snoozed_month` holds a month key rather than a flag, so the skip is
    spent when the month turns and nobody has to remember to switch it back on. Returning 0 here
    takes the envelope out of the row's target column, the fourth gauge, the "below target" filter
    and auto-assign at once — four surfaces, one decision, which is the same argument the rest of
    this function is built on.

    EXACT, IN THE BASE (#1849). The month of a target is one figure (`_target_month`), and what the
    envelope already has comes off it exactly, so each answer is rounded at most once. The dated
    kinds spread what is left over the saving months with `allocate` and ask this month's part,
    the first, which takes the cents left over: paid as asked, the target is met to the cent by its
    date, where a quotient rounded every month could leave it a cent short.
    """
    zero = Money(Decimal(0), base)
    if target_type is None or target_amount is None:
        return zero
    month = normalize_month_key(month_key)
    if target_snoozed_month is not None and target_snoozed_month == month:
        return zero
    if target_type in {"monthly", "weekly", "yearlySetAside"}:
        # THE YEARLY HALF THAT WAS MISSING, and the pair it completes is why it reads `budgeted`.
        # `yearly` builds a BALANCE of X by a recurring day, so what is already in the envelope
        # counts and a leftover from last year shortens this year's saving. `yearlySetAside` sets X
        # aside AGAIN each year whatever is left over -- "set aside another X" rather than "have a
        # balance of X" -- so the balance is none of its business and only this month's assignment
        # is. A flat twelfth rather than a countdown, for the reason `MONTHS_PER_YEAR` gives.
        if budgeted is None:
            return None
        return _floor_at_zero(_target_month(target_type, target_amount, month) - budgeted)
    if target_type in {"refill", "weeklyRefill"}:
        # THE WEEKLY HALF THAT WAS MISSING. `weekly` sets aside X every week whatever is left over,
        # so the envelope compounds; `weeklyRefill` tops the BALANCE up to the month's weekly
        # total, which is what a grocery envelope wants: a fixed amount for groceries every week,
        # with whatever is left over counting towards the next weeks. It is `refill` on a weekly
        # amount, so it reads `available` for the same reason `refill` does.
        if available is None:
            return None
        return _floor_at_zero(_target_month(target_type, target_amount, month) - available)
    if target_type in {"byDate", "yearly"}:
        if target_date is None:
            return zero
        if available is None:
            return None
        months = months_to_target(month, target_date, recurring=target_type == "yearly")
        return _floor_at_zero(allocate(target_amount - available, [1] * months)[0])
    # `balance` builds up with no deadline, so no month is behind: the detail reports how far along
    # it is as a percentage instead. A ninth kind would land here too, asking for nothing rather
    # than being given a formula nobody chose for it.
    return zero


#: How many months back the expected-income estimate reads — the designer's figure, and she put it
#: in the sentence itself ("op basis van de laatste drie maanden") precisely so the reader can see
#: that it IS an estimate. Somebody who has just changed jobs then knows why the number is wrong,
#: and knows it will right itself, which is what an input field could never tell them.
INCOME_MONTHS_AVERAGED = 3


def month_cost(rows: list[EnvelopeRow], *, month_key: str, base: str) -> Money:
    """What a month of this household's targets asks for, before a euro of it is assigned.

    HER DECISION 1 OF 10 SEPTEMBER, and it is the cost of an ordinary month -- the question is not
    *how am I doing* but *what kind of month is this*. That is why it is a sentence under the four gauges
    rather than a fifth cell in them: put it in the row and it reads as a standing you keep an eye
    on, she wrote, and it is not one -- you look at it once and then you begin.

    ONE DEFINITION, READ WITH THE ENVELOPES EMPTIED. This is `target_needed` asked of a month in
    which nothing has been assigned and nothing carried over, which is exactly what "what it costs"
    means: `monthly` and `refill` both answer X, `weekly` answers 4.35 of them, `yearlySetAside` a
    twelfth, the two dated kinds their monthly rate, and `balance` nothing, because a balance target
    with no deadline does not cost a particular month anything. A second formula here would be a
    second reading of the same eight kinds, which is the class of defect this module keeps finding.

    A SNOOZED TARGET COSTS NOTHING THIS MONTH, for free: `target_needed` already answers 0 for it,
    so the sentence agrees with the gauge above it without being told to.

    The exact sum of each target's month (#1849): every part is rounded once, in
    `target_needed_in_base`, and the sum adds them without rounding again.
    """
    zero = Money(Decimal(0), base)
    cost = _total(
        [
            target_needed_in_base(
                target_type=row.category.target_type,
                target_amount=target_amount_in_base(row.category, base),
                target_date=row.category.target_date,
                budgeted=zero,
                available=zero,
                month_key=month_key,
                target_snoozed_month=row.category.target_snoozed_month,
                base=base,
            )
            for row in rows
        ],
        base,
    )
    # Nothing assigned and nothing held is withheld by no currency: every part answers.
    assert cost is not None
    return cost


async def expected_income(
    db: AsyncSession, *, month_key: str, conversion: Conversion | None = None
) -> Money | None:
    """What is likely to come in this month, averaged over the three months before it.

    THE OTHER HALF OF HER SENTENCE, and it is DERIVED RATHER THAN TYPED. We put the case for an
    input field to her and she refused it: an input moves the work of repairing an estimate onto a
    reader who cannot check it -- and the sentence answers the real objection, which is that a
    derived figure is stiller when it is wrong. Naming the window in the sentence makes the number
    visibly an estimate instead of a fact.

    MONEY THAT CAME IN FROM OUTSIDE, not "the income categories". The tree's income branch is one
    of five conventions in this repo for what income is, and it disagrees with the others; a
    positive amount that survives the board's own spend filters -- no internal transfer, no
    duplicate, no own-account counterparty, no category the reader excluded from cashflow -- is the
    same definition the envelope spend uses, read the other way round. EXCEPT A REFUND: since
    #1231 a shop's refund is filed under the shop's expense category, and since her ruling of
    20 September 2026 (#1236) it nets that envelope's Spent -- so it is a spend undone, not income,
    and an inflow under a category outside the income branch is left out of this average. An
    inflow with no category still counts, as it always did.

    NONE MEANS NO GROUND TO STAND ON, and it is not the same as zero. Three months holding no
    transaction at all is a fresh install or a gap in the sync; three months holding transactions
    but no inflow is a household that earned nothing, which is a fact and belongs on the screen.
    The first drops the second half of her sentence; the second prints it.

    A WINDOW THE LEDGER HAS NOT SEEN WHOLE IS NO GROUND EITHER (#1622). A month before the first
    booking, or the part-month the ledger began in, is not a month in which nothing came in, and
    divided by three anyway a ledger two months old promised a third less than it earns. Her
    sentence names three months, so it waits for three rather than dividing by fewer under a
    window it does not name -- the gauges' own rule: the cost alone while there is less to go on.

    AND NONE ALSO MEANS "COULD NOT BE CONVERTED", which is the third of the three: an inflow in a
    currency without a quote makes the whole average unanswerable. The owner's ruling of 14 August
    is the rule — a figure that is calculable and withheld anyway is as untrue as one that is
    estimated and looks certain — so what CAN be converted is not averaged and shipped as the
    household's income.
    """
    from app.services import money_agg

    if conversion is None:
        conversion = await exact_figures.conversion(db)
    months = [
        shift_month_key(month_key, -delta) for delta in range(1, INCOME_MONTHS_AVERAGED + 1)
    ]
    if len(await _observed_month_keys(db, months)) < INCOME_MONTHS_AVERAGED:
        return None
    first, _ = month_bounds(months[-1])
    _, last = month_bounds(months[0])
    window = [Transaction.booking_date >= first, Transaction.booking_date < last]
    any_row = await db.execute(
        select(Transaction.id).where(*window, *_cashflow_spend_filters()).limit(1)
    )
    if any_row.scalar_one_or_none() is None:
        return None
    from app.core.constants import CAT_UNCATEGORIZED
    from app.models.category import KIND_INCOME

    # THE INCOME BRANCH IS THE DEFINITION, as it is for the sign guard (#1018): the categories whose
    # `kind` is income — `cat_income` and its children (#1042). A reader-made category outside it is an expense category, and an inflow under one
    # is a refund to this average. "No category" is both NULL and the app's own `cat_uncategorized`
    # (a manual entry without a category is stored under the latter), and both keep counting.
    income_branch = select(Category.id).where(Category.kind == KIND_INCOME)
    # Exact, in the base (#1849): each currency's total converted once, the average one division.
    total = await money_agg.sum_amount_in_base(
        db,
        [
            *window,
            Transaction.amount > 0,
            or_(
                Transaction.category_id.is_(None),
                Transaction.category_id == CAT_UNCATEGORIZED,
                Transaction.category_id.in_(income_branch),
            ),
            *_cashflow_spend_filters(),
        ],
        *conversion,
    )
    if total is None:
        return None
    return divide(total, INCOME_MONTHS_AVERAGED)


def _overfunded_by(row: EnvelopeRow, *, available: Money | None, base: str) -> Money | None:
    """How much this envelope holds ABOVE what its target asked for, as a positive figure.

    THE MIRROR OF `target_needed`, and it has to read the same column the same way: a target's
    amount is the X in a formula its KIND chooses, so "above the target" means two different
    things depending on which kind it is.

        monthly / weekly / yearlySetAside   what was ASSIGNED beyond the period's amount
        refill / weeklyRefill / byDate /
        yearly / balance                    what the BALANCE holds beyond X

    The first group says "put this much aside each period", so putting more aside is the
    overfunding. The second says "the envelope should hold this much", so holding more is.

    THE PERIOD'S AMOUNT IS NOT ALWAYS X, and reading it as X was this function's own version of the
    defect `target_needed` exists for: a weekly target's month is 4.35 of them and a yearly one's is
    a twelfth, so a `yearlySetAside` of 600 asks 50 a month and an envelope holding 50 was reported
    550 over. The two functions now scale the amount the same way, because they are one rule read
    from two sides.

    NO TARGET MEANS NO OVERFUNDING, never "everything". An envelope nobody set a target on has not
    asked for an amount, so there is no line to be above -- and returning its whole balance would
    be a reset in the clothes of a correction.

    A SNOOZED MONTH IS NOT OVERFUNDED EITHER. Her ruling puts a snoozed envelope outside auto-assign
    altogether, and `target_needed` returning 0 only does half of that: with the target still
    scoring an overfunding, `reduceOverfunding` would empty exactly the envelope the reader has just
    said to leave alone this month. A target that is not asking is not complaining.

    THROUGH `floor_money` RATHER THAN `max`, for the reason the whole module gives: `max(0.0, nan)`
    is `0.0` while `max(nan, 0.0)` is `nan`, so the bare form makes the answer depend on which
    operand was typed first, and a withheld balance floored to zero would read as "nothing to
    return".

    EXACT, IN THE BASE (#1849): the period's amount is `_target_month`, the one figure
    `target_needed_in_base` reads, and the surplus is an exact difference. None where the balance
    it reads is withheld.
    """
    zero = Money(Decimal(0), base)
    kind = row.category.target_type
    amount = target_amount_in_base(row.category, base)
    if kind is None or amount is None:
        return zero
    month = normalize_month_key(row.envelope.month_key)
    snoozed = row.category.target_snoozed_month
    if snoozed is not None and snoozed == month:
        return zero
    wanted = _target_month(kind, amount, month)
    held = assigned_in_base(row.envelope, base) if kind in {"monthly", "weekly", "yearlySetAside"} else available
    return _floor_at_zero(None if held is None else held - wanted)


async def board_spent_fx_fallback(
    db: AsyncSession, month_key: str, conversion: Conversion | None = None
) -> bool:
    """Whether the board's spend window holds a currency that does not convert into the base, which
    withholds the board's spent side (its totals are then None).

    Uses the SAME window + spend filters as :func:`_sum_spending_for_month_in_base`, so it reflects
    exactly the spend that feeds each envelope's ``spent_amount``, and the conversion that sum
    makes (#1849): a code is judged by whether it has a figure in the base, never by being EUR.

    BOARD-WIDE, and that is a stated limit rather than an oversight: the spend of a category outside
    every envelope can hold the currency too, and the month's spent side is withheld together.
    """
    period_from, period_to_exclusive = month_bounds(month_key)
    if conversion is None:
        conversion = await exact_figures.conversion(db)
    codes = await db.execute(
        select(Transaction.currency)
        .where(
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            *_cashflow_spend_filters(),
        )
        .group_by(Transaction.currency)
    )
    return any(
        not converts_to_base((code or conversion.base).upper(), *conversion)
        for (code,) in codes.all()
    )


def build_board_available_traced(
    *,
    total_opening: Money | None,
    total_budgeted: Money,
    total_spent: Money | None,
    total_available: Money | None,
    envelope_count: int,
    computed_at: datetime,
    base: str,
    unconvertible: bool = False,
) -> FigureTrace:
    """Reconciling trace for the envelope board's ``total_available`` ("left this month").

    At the aggregate level ``total_available == total_opening + total_budgeted - total_spent``
    (each envelope's ``available`` is ``opening + budgeted - spent``). The three signed macro
    steps use the board's own totals so they equal the tiles the user sees. Exact in the base since
    #1849: each envelope's figures are exact on the base's grid and the totals their sums, so the
    steps reconcile to the emitted ``total_available`` with no rounding step, and a difference in
    whole minor units is refused (`_refuse_a_difference`).

    ``opening`` and ``budgeted`` are in the base by design; ``spent`` is folded per currency
    upstream, each currency's total converted once (`money_agg`). When that fold hit a
    currency with no rate, ``unconvertible`` is true and the figure is WITHHELD rather than
    self-declared: the trace carries the refusal and no number. An all-EUR install never trips it.
    """
    if unconvertible or total_opening is None or total_spent is None or total_available is None:
        return withheld_for_fx(
            AVAILABLE_FIGURE_ID, BOARD_SPEC_VERSION, (), base=base, count=envelope_count
        )

    spent_off = _negated(total_spent)
    steps: list[CalcStep] = [
        CalcStep(
            op="opening",
            label=f"Carried in across {envelope_count} envelope(s)",
            result=trace_value(total_opening),
            count=envelope_count,
            currency=base,
        ),
        CalcStep(
            op="budgeted",
            label=f"Budgeted across {envelope_count} envelope(s)",
            result=trace_value(total_budgeted),
            count=envelope_count,
            currency=base,
        ),
        CalcStep(
            op="spent",
            label=f"Spent so far across {envelope_count} envelope(s)",
            result=trace_value(spent_off),
            count=envelope_count,
            currency=base,
            detail={"basis": "cashflow_spend"},
        ),
    ]
    _refuse_a_difference(
        total_available,
        [total_opening, total_budgeted, spent_off],
        base=base,
        figure_id=AVAILABLE_FIGURE_ID,
    )

    return FigureTrace(
        figure_id=AVAILABLE_FIGURE_ID,
        result=trace_value(total_available),
        currency=base,
        computed_at=computed_at,
        spec_version=BOARD_SPEC_VERSION,
        side="server",
        steps=steps,
        flags=[],
    )


def build_board_spent_traced(
    *,
    entries: list[tuple[str, str, Money | None]],
    total: Money | None,
    computed_at: datetime,
    base: str,
    unconvertible: bool = False,
) -> FigureTrace:
    """Reconciling trace for the board's ``total_spent``: one signed step per envelope.

    ``entries`` are ``(category_id, category_name, spent_amount)`` — the row's NET figure, the whole
    branch, which is what the gauge adds and the dashboard card prints since 20 September 2026.
    Exact in the base (#1849): the rows add up to the total with no rounding step.
    Withheld, like the total, when a currency in the month's spend has no rate.
    """
    if unconvertible or total is None:
        return withheld_for_fx(
            BOARD_SPENT_FIGURE_ID, BOARD_SPENT_SPEC_VERSION, (), base=base, count=len(entries)
        )
    steps: list[CalcStep] = [
        CalcStep(
            op=f"env_{category_id}",
            label=category_name,
            detail={"category_name": category_name},
            result=trace_value(spent),
            count=1,
            currency=base,
        )
        for category_id, category_name, spent in entries
    ]
    _refuse_a_difference(
        total, [spent for _, _, spent in entries], base=base, figure_id=BOARD_SPENT_FIGURE_ID
    )
    return FigureTrace(
        figure_id=BOARD_SPENT_FIGURE_ID,
        result=trace_value(total),
        currency=base,
        computed_at=computed_at,
        spec_version=BOARD_SPENT_SPEC_VERSION,
        side="server",
        steps=steps,
    )


def _new_envelope_id(month_key: str, category_id: str) -> str:
    deterministic = uuid.uuid5(uuid.NAMESPACE_URL, f"balance:envelope:{month_key}:{category_id}")
    return f"env_{deterministic.hex}"


def _add_posting(
    db: AsyncSession,
    *,
    envelope_id: str,
    posting_type: str,
    amount: Money,
    source_type: str,
    source_id: str | None = None,
    notes: str | None = None,
) -> None:
    posting = BudgetEnvelopePosting(
        id=f"envp_{uuid.uuid4().hex}",
        envelope_id=envelope_id,
        posting_type=posting_type,
        amount=stored_amount(amount),
        source_type=source_type,
        source_id=source_id,
        notes=notes,
    )
    db.add(posting)


def _plan(category: Category, base: str) -> Money:
    """A category's standing monthly budget in the base by the walk's rule, the float read once
    (`_read`), never the twin; zero, which this app reads as "unbudgeted", where none is set."""
    if category.monthly_budget is None:
        return Money(Decimal(0), base)
    plan = _read(category.monthly_budget, base)
    if plan is None:
        raise ValueError(f"{category.id}: the monthly budget is not a finite amount")
    return plan


def _new_envelope(normalized: str, category: Category, rollover_in: Money, budgeted: Money) -> BudgetEnvelope:
    """A month's envelope as the plan seeds it: what carried in, the plan assigned, nothing spent."""
    zero = stored_amount(Money(Decimal(0), budgeted.currency))
    return BudgetEnvelope(
        id=_new_envelope_id(normalized, category.id),
        month_key=normalized,
        category_id=category.id,
        opening_balance=stored_amount(rollover_in),
        budgeted_amount=stored_amount(budgeted),
        spent_amount=zero,
        rollover_in=stored_amount(rollover_in),
        rollover_out=zero,
        closing_balance=stored_amount(rollover_in + budgeted),
        status="open",
    )


def _seed_postings(
    db: AsyncSession, envelope: BudgetEnvelope, category: Category, budgeted: Money, rollover_in: Money
) -> None:
    """The postings a seeded envelope carries: the plan's allocation and the carry, where not zero."""
    if to_minor(budgeted):
        _add_posting(
            db,
            envelope_id=envelope.id,
            posting_type="allocate",
            amount=budgeted,
            source_type="system",
            source_id=f"{envelope.month_key}:{category.id}:base_allocation",
            notes="Base monthly budget allocation.",
        )
    if to_minor(rollover_in):
        _add_posting(
            db,
            envelope_id=envelope.id,
            posting_type="rollover_in",
            amount=rollover_in,
            source_type="system",
            source_id=f"{envelope.month_key}:{category.id}:carry_in",
            notes="Auto carry from previous closed month.",
        )


async def _get_or_create_envelope_for_category(
    db: AsyncSession,
    *,
    month_key: str,
    category: Category,
    apply_prev_rollover: bool,
) -> BudgetEnvelope:
    normalized = normalize_month_key(month_key)
    existing = await db.execute(
        select(BudgetEnvelope).where(
            BudgetEnvelope.month_key == normalized,
            BudgetEnvelope.category_id == category.id,
        )
    )
    envelope = existing.scalar_one_or_none()
    if envelope is not None:
        return envelope

    base = await fx.get_base_currency(db)
    rollover_in = Money(Decimal(0), base)
    if apply_prev_rollover:
        previous_key = shift_month_key(normalized, -1)
        prev_env_result = await db.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.month_key == previous_key,
                BudgetEnvelope.category_id == category.id,
            )
        )
        prev_env = prev_env_result.scalar_one_or_none()
        if prev_env is not None and prev_env.status == "closed":
            carried = _readable(prev_env, "rollover_out", base)
            if carried is None:
                msg = (
                    f"{previous_key} carried no readable amount into {normalized} for "
                    f"'{category.name}' (a figure stored before infinite amounts were refused). "
                    f"Reopen {previous_key} and close it again to restate the carry."
                )
                raise ValueError(msg)
            rollover_in = carried

    # nan-ok: a flag picks this zero, never a figure: a recorded past month assigns nothing (#2260).
    budgeted = _plan(category, base) if await plan_stands_in(db, normalized) else Money(Decimal(0), base)
    envelope = _new_envelope(normalized, category, rollover_in, budgeted)
    db.add(envelope)
    await db.flush()
    _seed_postings(db, envelope, category, budgeted, rollover_in)
    return envelope


async def _ensure_envelopes_for_categories(
    db: AsyncSession,
    normalized: str,
    categories: list[Category],
    *,
    write: bool = False,
) -> list[EnvelopeRow]:
    """Batched sibling of `_get_or_create_envelope_for_category` for a whole month:
    two `IN (...)` lookups (this month's rows, previous month's rollover candidates)
    instead of up to two SELECTs per category.

    A READ WRITES NO ROW (#1607, #1643); a missing row comes back unsaved instead, for the board to
    draw with the standing plan. The running balance starts at a category's first row
    (`budget_rollover.first_envelope_months`) and counts nothing assigned in a past month without
    one, so a row a READ wrote moved every month after it: before the first row it moved that
    start back (#1607), and in a gap after it, it put the plan into that month (#1643) -- one look
    raised the months after it and left less to assign, for good. A missing row is written by the
    reader's own change (`apply_manual_change`) and, with ``write``, by the month's recording once
    it has ended (`record_month_plan`).
    """
    category_ids = [c.id for c in categories]
    existing_result = await db.execute(
        select(BudgetEnvelope.category_id).where(
            BudgetEnvelope.month_key == normalized,
            BudgetEnvelope.category_id.in_(category_ids),
        )
    )
    existing_category_ids = set(existing_result.scalars().all())
    missing = [c for c in categories if c.id not in existing_category_ids]
    if not missing:
        return []

    previous_key = shift_month_key(normalized, -1)
    base = await fx.get_base_currency(db)
    # Every category takes its carry, as on the board: unused budget always rolls over (#1774).
    # The closed rows' twins (#1847), NOT NULL, so never withheld.
    prev_result = await db.execute(
        select(
            BudgetEnvelope.category_id,
            BudgetEnvelope.rollover_out_minor,
            BudgetEnvelope.rollover_out,
        ).where(
            BudgetEnvelope.month_key == previous_key,
            BudgetEnvelope.category_id.in_([c.id for c in missing]),
            BudgetEnvelope.status == "closed",
        )
    )
    carried: dict[str, Money | None] = {
        cat_id: exact_figures.stored(minor, out, base) for cat_id, minor, out in prev_result.all()
    }

    zero = Money(Decimal(0), base)
    # A RECORDED PAST MONTH STARTS FROM NOTHING ASSIGNED (#2260, `months_the_plan_stands_in`) on a
    # read; the recording (``write``) is what writes the plan, so it always seeds it.
    plan_stands = write or await plan_stands_in(db, normalized)
    unwritten: list[EnvelopeRow] = []
    for category in missing:
        rollover_in = carried.get(category.id, zero)
        if rollover_in is None:
            # A CLOSED MONTH'S CARRY THAT IS NO AMOUNT (an infinity from before #1624) IS NOT
            # TAKEN (#3020). The row opens with the plan and no carry, as a row without a closed
            # month before it does, and holds no carry posting: the walk reads no stored carry, so
            # every figure on the board stays the walk's, and the plan is recorded where skipping
            # the row would drop it for good (#2260) and refusing would hold back every category
            # and month after it. `reopen_month` sees that the row took nothing (`_took_a_carry`),
            # so reopening the closed month and closing it again carries a real amount into it.
            if write:
                logger.warning(
                    "Recording %s: category %s opens without the carry closed in %s, which is not "
                    "an amount; reopen %s and close it again to carry it.",
                    normalized,
                    category.id,
                    previous_key,
                    previous_key,
                )
            rollover_in = zero
        # nan-ok: a flag picks this zero, never a figure: a recorded past month assigns nothing (#2260).
        budgeted = _plan(category, base) if plan_stands else zero
        envelope = _new_envelope(normalized, category, rollover_in, budgeted)
        if not write:
            # The row the month's recording would write -- and the one a change there starts from.
            unwritten.append(EnvelopeRow(envelope=envelope, category=category))
            continue
        db.add(envelope)
        await db.flush()
        _seed_postings(db, envelope, category, budgeted, rollover_in)
    return unwritten


def _without_budgeted_descendants(categories: list[Category]) -> list[Category]:
    """Drop a category whose parent is budgeted too — the same euro, counted twice.

    THE API FORBIDS THIS STATE AND OLDER INSTALLS STILL HOLD IT. `POST` and `PATCH /categories`
    both refuse a budget on a subcategory under a budgeted parent, but the rule arrived after the
    rows did, and nothing migrated them. On a live install, 7 September 2026, two of ten budgeted
    categories sat under a budgeted parent: "Begroot" read € 6.740 where € 6.290 was planned. Their
    rows still close (#2186): the month close takes them in place and carries nothing.

    A CHILD BUDGETED ON ITS OWN IS FINE and is kept: "Huis & Tuin € 250" under an unbudgeted
    "Wonen" is one plan for one bucket. What cannot stand is a parent and its child both claiming,
    because the parent's ceiling is what the dashboard card already rolls the children's spending
    into (`budget-overview.tsx`). One level per branch, and the parent wins because that is the
    level the budget dialog writes.

    The guard lives here rather than in the query so the reason travels with it, and so a repair
    script can call the same function and agree with the board about which rows are surplus.
    """
    budgeted_ids = {c.id for c in categories}
    return [c for c in categories if c.parent_id not in budgeted_ids]


async def resync_default_budget(
    db: AsyncSession,
    category_id: str,
    previous: object,
    current: object,
) -> list[str]:
    """Carry a changed monthly budget into the months that are still following it.

    THE BRIDGE USED TO RUN ONCE. `_ensure_envelopes_for_categories` creates what is MISSING, so
    the first time a month was opened it took `monthly_budget` and after that the two never spoke
    again: the dialog showed the new figure, the board kept the old one, and no screen said they
    disagreed. This is the other direction, and it is deliberately narrow.

    THREE CLAUSES, and the third is the one that matters most:

      * a CLOSED month is history and is never rewritten;
      * a month BEFORE this one is left alone too — a plan changed today is not a statement about
        a month the reader has already lived through, even if they never closed it;
      * an envelope whose ``budgeted_amount`` no longer equals the OLD default has been moved by
        hand on the board, and it is theirs. A reader who allocated there must never have it
        replaced by a number typed on the dashboard.

    Returns the month keys it changed, so the caller can say so rather than guess. The two budgets
    come as the category route hands them on (a float, or `Money` of the base), each read once.
    """
    base = await fx.get_base_currency(db)
    zero = Money(Decimal(0), base)
    # Compared as Money on the base's grid, in whole minor units (#1849).
    was, becomes = (_read(value, base) or zero for value in (previous, current))
    if was == becomes:
        return []

    from_key = month_key_for_date(today_local())
    result = await db.execute(
        select(BudgetEnvelope).where(
            BudgetEnvelope.category_id == category_id,
            BudgetEnvelope.status == "open",
            BudgetEnvelope.month_key >= from_key,
        )
    )
    changed: list[str] = []
    for envelope in result.scalars().all():
        # The whole guard: equal to the OLD default means untouched; no amount equals none (#3017).
        held = _readable(envelope, "budgeted_amount", base)
        if held is None or held != was:
            continue
        _set(envelope, "budgeted_amount", becomes)
        _settle_closing(envelope, base)
        changed.append(envelope.month_key)
    if changed:
        await db.flush()
    return changed


#: WHERE THE RECORDED PLANS END (#1643): the last month whose plan `record_the_month_that_ended`
#: wrote, as a row of `app_settings`. Never a setting -- `settings_store` loads only its own keys.
PLANS_RECORDED_KEY = "budget.plans_recorded_through"

#: HOW FAR BACK THE RECORDING CATCHES UP (#1655), in months before this one. A marker left further
#: behind -- a box off for over a year -- records the last year and leaves the months before it as
#: they stand; the walk counts no further back either (`unrecorded_months`), so the two agree.
PLAN_CATCH_UP_MONTHS = 12


async def plans_recorded_through(db: AsyncSession) -> str:
    """The last month whose plan is recorded (#1643).

    On a database the recording has never run on, the month before this one: every month before
    the one we are in stands as it is, so nothing counts a plan there that nobody wrote.
    """
    marker = await db.get(AppSetting, PLANS_RECORDED_KEY)
    if marker is not None:
        return marker.value
    return shift_month_key(month_key_for_date(today_local()), -1)


async def unrecorded_months(db: AsyncSession) -> list[str]:
    """The months whose plan is not recorded yet, oldest first (#1643): the month we are in, and
    every month after the marker before it -- the one that just ended until its recording has run,
    and any month the recording missed (#1655). Never more than `PLAN_CATCH_UP_MONTHS` back.

    The walk counts their standing plan (`budget_rollover.derived_months_for_categories`), so a
    plan nobody changed reaches the months after it while its month runs, and recording it once
    the month has ended moves no figure. A missed month stays counted until the recording catches
    it up: it used to drop out once a newer month had ended, and a figure the reader had seen moved.
    """
    this_month = month_key_for_date(today_local())
    through = await plans_recorded_through(db)
    window = (shift_month_key(this_month, -back) for back in range(PLAN_CATCH_UP_MONTHS, -1, -1))
    return [month for month in window if month > through]


async def months_the_plan_stands_in(db: AsyncSession, month_keys: Iterable[str]) -> set[str]:
    """The months of ``month_keys`` where a category without a row is drawn at its standing plan:
    the month we are in, a month ahead, and a past month whose plan is not recorded yet
    (`unrecorded_months`).

    A RECORDED PAST MONTH WITHOUT ITS ROW ASSIGNS NOTHING (#2260, the owner's decision of 9 November
    2026: the plan may be shown beside it, never used as its realised value). The walk counts 0
    there, and the board drew the plan: February read 300 assigned and 500 available while March
    opened at 200. So the board, the readers that share its month and a change made there all start
    from 0, and the month after opens at the board's own figure. The marker is read only when a
    past month is asked about.
    """
    this_month = month_key_for_date(today_local())
    keys = {normalize_month_key(month) for month in month_keys}
    if all(month >= this_month for month in keys):
        return keys
    unrecorded = set(await unrecorded_months(db))
    return {month for month in keys if month >= this_month or month in unrecorded}


async def plan_stands_in(db: AsyncSession, month_key: str) -> bool:
    """`months_the_plan_stands_in` for one month."""
    return bool(await months_the_plan_stands_in(db, [month_key]))


async def record_month_plan(db: AsyncSession, month_key: str) -> None:
    """Write a month's plan (#1643): a row from `Category.monthly_budget` for every board category
    without one in it, seeded as `_ensure_envelopes_for_categories` always seeded one. Caller
    commits."""
    from app.services import budget_rollover

    categories = await budget_rollover.board_categories(db)
    if categories:
        await _ensure_envelopes_for_categories(
            db, normalize_month_key(month_key), categories, write=True
        )


async def record_the_month_that_ended(db: AsyncSession) -> list[str]:
    """Record the plan of every month that has ended since the last recording, once, apart from
    its close (#1643, #1655).

    A READ WRITES NO ROW, so this is what writes the plan of a month nobody changed.
    `_scheduled_envelope_close` runs it before the close and commits it on its own, so a close
    that refuses -- an older month still open, a spend it cannot convert -- keeps no month's plan
    out of the months after it.

    ONCE. `PLANS_RECORDED_KEY` says how far it has come, and a month at or before it is never
    written again: the job runs at every start, and a budget set after a month ended would
    otherwise start there and carry that month's plan less its spend into every month after it.

    THE FIRST RUN RECORDS NOTHING. On a database it has never run on it marks the month that just
    ended as it stands: a reader's first budgets are set in the month they are in, and written
    into the month before they would open this month lower and leave less to assign.

    EVERY MONTH IT MISSED (#1655), up to the one that just ended and never more than
    `PLAN_CATCH_UP_MONTHS` back. It recorded the latest only, so a recording that failed on the
    1st with no restart that month, or a box off for a whole month, left the month between out of
    the walk's window with no row, and a figure the reader had already seen dropped. The walk
    counts the same months at the same plan until this runs (`unrecorded_months`), so catching up
    moves no figure either.

    Returns the months it recorded, oldest first -- the last is where the marker now stands, and
    `_scheduled_envelope_close` closes them (#1658) -- or an empty list. Caller commits.
    """
    ended = shift_month_key(month_key_for_date(today_local()), -1)
    marker = await db.get(AppSetting, PLANS_RECORDED_KEY)
    if marker is None:
        db.add(AppSetting(key=PLANS_RECORDED_KEY, value=ended))
        await db.flush()
        return []
    missed = [month for month in await unrecorded_months(db) if month <= ended]
    if not missed:
        return []
    for month in missed:
        await record_month_plan(db, month)
    marker.value = missed[-1]
    await db.flush()
    return missed


async def ensure_month_envelopes(db: AsyncSession, month_key: str) -> list[EnvelopeRow]:
    """Every board category's envelope row for the selected month.

    A month without a stored row gets one drawn from the standing plan and left unsaved: a read
    writes no row (#1643, see `_ensure_envelopes_for_categories`).

    The rows are the ones the walk knows — see `month_rows_and_walk`, which this is the row half
    of. A caller that also needs the walk takes the tuple instead of walking twice.
    """
    rows, _ = await month_rows_and_walk(db, month_key)
    return rows


async def month_rows_and_walk(
    db: AsyncSession, month_key: str
) -> tuple[list[EnvelopeRow], dict[str, DerivedMonthInBase]]:
    """The month's board rows and the running balance they are drawn from, from ONE walk.

    THE WALK DECIDES THE ROWS (#1257, the designer's rule of 20 September 2026). Measured on the
    review ledger after #1256: the row *Test* — an archived category with `monthly_budget` 1000 —
    printed `budgeted 1000` from its stored row and `opening 0 · spent 0 · available 0` from a
    fallback month, so the board's own identity (available = opening + budgeted − spent) failed on
    that row, and the dashboard card said "€ 0 / € 1.000" after it. Two filters that should have
    said the same thing said different things: the categories came through four conditions, the
    rows through two. Now the rows are filtered on the walk's keys, which are the four conditions
    plus every unbudgeted category that still holds money (`budget_rollover.derived_board`), so a
    row is on the board if and only if the walk has a figure for it.
    """
    from app.services import budget_rollover

    normalized = normalize_month_key(month_key)

    categories_result = await db.execute(
        select(Category)
        # A HIDDEN ENVELOPE GETS NO ROW, which is the whole of what hiding does (designer's V5).
        # No row means it is outside budgeted, spent, available, what it still needs, the four
        # gauges, the foot and all four filters -- while the category stays choosable everywhere
        # else in the product, which is what tells this apart from `is_archived` beside it.
        .where(
            Category.monthly_budget > 0,
            Category.is_archived.is_(False),
            Category.is_hidden_from_budgets.is_(False),
        )
        .order_by(Category.sort_order.asc().nulls_last(), Category.name.asc())
    )
    categories = _without_budgeted_descendants(list(categories_result.scalars().all()))

    unwritten: list[EnvelopeRow] = []
    if categories:
        # The stored rows, and one drawn from the plan for every budgeted category without one: a
        # read writes none (#1643).
        unwritten = await _ensure_envelopes_for_categories(db, normalized, categories)

    conversion = await exact_figures.conversion(db)
    base = conversion.base
    derived = await budget_rollover.derived_board(db, month_key=normalized, conversion=conversion)
    # A ROW LEFT UNWRITTEN IS DRAWN WITH THE PLAN (#1607, #1643). In a month whose plan is not
    # recorded yet -- the month we are in -- and in a month ahead (#2748) the walk counts it already
    # (`from_plan`) and carries it into the months after. Anywhere else the walk counts nothing
    # assigned in a month without a row, which is what keeps every later month where it was; a month
    # further ahead than the walk counts (`budget_rollover.PLAN_AHEAD_MONTHS`) on the screen still
    # reads the standing budget, as `board_with_standing_budgets` reads such a month for the
    # dashboard's card and the copilot. A recorded past month's unwritten row assigns 0 (#2260,
    # `months_the_plan_stands_in`), so there the board reads what the walk counts and the month
    # after opens at it.
    for row in unwritten:
        walked = derived.get(row.category.id)
        if walked is not None and not walked.from_plan:
            plan = assigned_in_base(row.envelope, base)
            derived[row.category.id] = replace(
                walked,
                budgeted_amount=plan,
                available=None if walked.available is None else walked.available + plan,
            )
    budgeted_ids = {c.id for c in categories}
    # AN ENVELOPE WITHOUT A BUDGET THAT STILL HOLDS MONEY IS AN ENVELOPE (her rule): it gets this
    # month's row so the reader can move what it holds. Empty, it gets none and is not on the board.
    holding_ids = [category_id for category_id in derived if category_id not in budgeted_ids]
    if holding_ids:
        holding_result = await db.execute(select(Category).where(Category.id.in_(holding_ids)))
        unwritten += await _ensure_envelopes_for_categories(
            db, normalized, list(holding_result.scalars().all())
        )

    rows_result = await db.execute(
        select(BudgetEnvelope, Category)
        .join(Category, Category.id == BudgetEnvelope.category_id)
        .where(BudgetEnvelope.month_key == normalized)
        .order_by(Category.sort_order.asc().nulls_last(), Category.name.asc())
    )
    all_rows = [EnvelopeRow(envelope=envelope, category=category) for envelope, category in rows_result.all()]
    if unwritten:
        # Beside the stored rows, in the statement's order: `sort_order`, NULLs last, then the name.
        all_rows = sorted(
            [*all_rows, *unwritten],
            key=lambda row: (
                row.category.sort_order is None,
                row.category.sort_order or 0,
                row.category.name,
            ),
        )

    # AND THE ROWS THAT ALREADY EXIST. Filtering only what is CREATED would leave every envelope an
    # older install already wrote — thirty of them on the install this was measured on — still in
    # the board's list and still in its total. The rule is about what the board SHOWS, so it is
    # applied to what it loads, not only to what it makes. One filter, the walk's keys: it covers
    # the hidden envelope (no row for the month, her V5), the archived one and the one whose budget
    # went to 0 and holds nothing (#1257) — every row the walk did not compute a figure for.
    rows = [r for r in all_rows if r.category.id in derived]

    spend_map = await _sum_spending_for_month_in_base(
        db, normalized, [row.envelope.category_id for row in rows], *conversion
    )
    zero = Money(Decimal(0), base)
    for row in rows:
        if row.envelope.status != "open":
            continue
        spend = spend_map.get(row.envelope.category_id, zero)
        if spend is None:
            # A SPEND THAT COULD NOT BE CONVERTED IS NOT WRITTEN: a zero would be worse than none,
            # an envelope reporting nothing spent is the one wrong answer nobody would question.
            # The row keeps what it had; the board's total is withheld above it.
            continue
        _set(row.envelope, "spent_amount", spend)
        _settle_closing(row.envelope, base)

    await db.flush()
    return rows, derived


async def get_month_envelopes(db: AsyncSession, month_key: str) -> list[EnvelopeRow]:
    """Load envelope rows for a month; a missing one is drawn from the plan, unsaved (#1643)."""
    return await ensure_month_envelopes(db, month_key)


@dataclass(frozen=True)
class HiddenEnvelope:
    category_id: str
    category_name: str
    """What the category holds on the board's month, walked on from its last row; None withheld."""
    balance: Money | None


async def hidden_envelopes(db: AsyncSession, month_key: str) -> list[HiddenEnvelope]:
    """The envelopes put aside on the Budgets screen, and the balance each kept on ``month_key``.

    THE BALANCE IS KEPT, AND KEPT OUT OF READY TO ASSIGN (her V5; her answer of 20 September 2026:
    R18 runs over every envelope, the hidden ones too). Hiding writes nothing; it only stops new
    rows being made, so the walk carries what the last row left into the months after it with no
    new money, and a late invoice filed on it comes off that balance rather than the pool (#1955).
    One put aside under a budgeted parent was never an envelope (`_put_aside_envelope`): it keeps
    nothing, and its bookings stay the parent's.

    AN ARCHIVED CATEGORY IS NOT HERE AT ALL: archiving is a different fact with its own place.
    """
    rows = (
        await db.execute(
            select(Category, _put_aside_envelope())
            .where(
                Category.is_hidden_from_budgets.is_(True),
                Category.is_archived.is_(False),
            )
            .order_by(Category.sort_order.asc().nulls_last(), Category.name.asc())
        )
    ).all()
    if not rows:
        return []

    # WHAT IT HOLDS IS DERIVED, NOT READ (B2): the running balance has a figure for every month
    # whether or not anyone pressed anything. No plan is passed: a put-aside envelope gets no money.
    # ONE BOOKING, ONE ENVELOPE: walked beside the board's envelopes, so each branch stops at the
    # others' as the board's stops at these (`board_subtrees`).
    from app.services import budget_rollover

    normalized = normalize_month_key(month_key)
    base, quotes, coin_prices = await exact_figures.conversion(db)
    kept_ids = [category.id for category, envelope in rows if envelope]
    anchors = await budget_rollover.first_envelope_months(db, kept_ids)
    latest: dict[str, Money | None] = {}
    if anchors:
        board = await budget_rollover.board_categories(db)
        board += await budget_rollover.holding_candidates(db, board)
        series = await budget_rollover.derive_available_series_in_base(
            db,
            category_ids=[*kept_ids, *(category.id for category in board)],
            first_month=min(anchors.values()),
            last_month=normalized,
            base=base,
            quotes=quotes,
            coin_prices=coin_prices,
            anchors=anchors,
        )
        for category_id in kept_ids:
            for derived in series.get(category_id, []):
                if derived.month_key == normalized:
                    latest[category_id] = derived.available

    zero = Money(Decimal(0), base)
    # The walk's exact figure (#1849); one not walked, or with no row by this month, holds nothing.
    return [
        HiddenEnvelope(category_id=c.id, category_name=c.name, balance=latest.get(c.id, zero))
        for c, _ in rows
    ]


async def read_month_envelopes(
    db: AsyncSession, month_key: str, *, through: str | None = None
) -> list[EnvelopeRow]:
    """The envelopes a month ALREADY has. Creates nothing, writes nothing, flushes nothing.

    `get_month_envelopes` is `ensure_month_envelopes`, which draws a row for every budgeted
    category and refolds the spend of the stored ones. That is right for the budget board — the
    reader is looking at the month and about to act on it — and wrong for a read that merely needs
    a number: the dashboard breakdown now covers every month in the reader's period, so the
    ensuring version would walk twelve months of envelopes on a GET and rewrite their stored spend,
    future months included, for a card nobody asked to budget with.

    A month with no row is not an empty month here; it is a month the caller should read from
    `Category.monthly_budget` instead, which is exactly what the ensuring version draws it with.

    ``through`` reads every month from ``month_key`` through it in the one statement, month by
    month and each month in the board's order (#1532): the dashboard's period asked once a month.
    """
    first = normalize_month_key(month_key)
    last = first if through is None else normalize_month_key(through)
    rows_result = await db.execute(
        select(BudgetEnvelope, Category)
        .join(Category, Category.id == BudgetEnvelope.category_id)
        .where(BudgetEnvelope.month_key >= first, BudgetEnvelope.month_key <= last)
        .order_by(
            BudgetEnvelope.month_key.asc(),
            Category.sort_order.asc().nulls_last(),
            Category.name.asc(),
        )
    )
    return [EnvelopeRow(envelope=envelope, category=category) for envelope, category in rows_result.all()]


async def apply_manual_change(
    db: AsyncSession,
    *,
    month_key: str,
    category_id: str,
    amount: Money,
    posting_type: str,
    notes: str | None,
    source_id: str | None = None,
) -> EnvelopeRow:
    """Apply an allocation/adjustment posting to an open month envelope. ``amount`` is in the base
    and on its grid (#1849); another currency is refused (`CurrencyMismatchError`)."""
    normalized = normalize_month_key(month_key)
    if posting_type not in {"allocate", "adjust"}:
        msg = "posting_type must be 'allocate' or 'adjust'"
        raise ValueError(msg)

    category = await db.get(Category, category_id)
    if category is None:
        msg = f"Category '{category_id}' not found"
        raise ValueError(msg)

    # A PAST MONTH TAKES A CHANGE (the designer's ruling of 9 September 2026): the running balance
    # works it through into every month after it, and a closed row stays closed. A NEW row in a
    # closed month would be an open one and open the month again (#2187), so that is refused.
    held = (
        await db.execute(
            select(BudgetEnvelope.category_id, BudgetEnvelope.status).where(
                BudgetEnvelope.month_key == normalized
            )
        )
    ).tuples().all()
    if held and category_id not in {cid for cid, _ in held} and {s for _, s in held} == {"closed"}:
        msg = (
            f"{normalized} is closed and '{category.name}' has no envelope in it: a change would "
            f"add an open one and open the month again. Change it in an open month, or reopen "
            f"{normalized} first."
        )
        raise ClosedMonthTakesNoNewRow(msg)
    envelope = await _get_or_create_envelope_for_category(
        db,
        month_key=normalized,
        category=category,
        apply_prev_rollover=True,
    )
    base = await fx.get_base_currency(db)
    _set(envelope, "budgeted_amount", _column(envelope, "budgeted_amount", base) + amount)
    _settle_closing(envelope, base)

    _add_posting(
        db,
        envelope_id=envelope.id,
        posting_type=posting_type,
        amount=amount,
        source_type="manual",
        # A CALLER MAY NAME THE HANDLING THIS POSTING BELONGS TO. A move between envelopes is two
        # postings that are one thing, and the shared id is the only place that is written down.
        source_id=source_id or f"manual:{uuid.uuid4().hex}",
        notes=notes,
    )

    await db.flush()
    return EnvelopeRow(envelope=envelope, category=category)


async def move_between_envelopes(
    db: AsyncSession,
    *,
    month_key: str,
    from_category_id: str,
    to_category_id: str,
    amount: Money,
    notes: str | None = None,
) -> tuple[EnvelopeRow, EnvelopeRow]:
    """Take money out of one envelope and put it in another, as ONE handling.

    THE STEP THE LOOP WAS MISSING. Assigning, seeing coverage, closing the month and rolling over
    were all here; this is the one a reader does most — "that category is short, take it from this
    one" — and it repairs coverage without redoing the month's allocation.

    IT IS TWO POSTINGS SHARING A `source_id`, and that is the whole design. Done as two separate
    adjustments the audit trail shows one envelope losing money and another gaining it for no
    recorded reason; the shared id is what says they are one thing. `posting_type` stays `adjust`
    and `source_type` stays `manual` because both columns are CHECK-constrained and a new value in
    either is a migration this does not need.

    THE POOL DOES NOT MOVE. A move is not income and not an allocation: the same euros are inside
    envelopes before and after, so `ready_to_assign` is untouched by construction — since B2 it is
    the accounts minus what is in envelopes, and a move changes neither side.

    An envelope may go negative on the way out. That is the state a reader is repairing FROM, and
    refusing it would leave the only route out of an overspend closed.
    """
    if from_category_id == to_category_id:
        msg = "A move needs two different envelopes."
        raise ValueError(msg)
    if amount.amount <= 0:
        msg = "A move needs a positive amount; move the other way instead."
        raise ValueError(msg)

    move_id = f"mv_{uuid.uuid4().hex[:16]}"
    out_row = await apply_manual_change(
        db,
        month_key=month_key,
        category_id=from_category_id,
        amount=Money(Decimal(0), amount.currency) - amount,
        posting_type="adjust",
        notes=notes,
        source_id=move_id,
    )
    in_row = await apply_manual_change(
        db,
        month_key=month_key,
        category_id=to_category_id,
        amount=amount,
        posting_type="adjust",
        notes=notes,
        source_id=move_id,
    )
    return out_row, in_row


@dataclass(frozen=True)
class ReadyToAssign:
    """The money on the accounts that is not in an envelope, on one date.

    ``amount`` is ``None`` when a currency in the accounts or in the roll-back has no rate: a pool
    that silently under-reports the accounts tells the reader they have LESS to assign than they
    do, which is the one direction this figure must never fail in.
    """

    amount: Money | None
    accounts_total: Money | None
    envelopes_total: Money | None
    #: What the envelopes are SHORT, as a positive figure. It is the third term of the identity
    #: below and the reason the pool no longer offers money that has already left the account.
    overspent_total: Money
    as_of: date
    accounts: int
    envelopes: int
    trace: FigureTrace


# THE RULE THIS FUNCTION IMPLEMENTS, in the words it was given in. The designer wrote it in Dutch
# on 9 September 2026 and it is kept here rather than only in translation, because a rule paraphrased
# is a rule that drifts. The word peildatum means the date a stock is stated on.
#
#   "Nog te verdelen is een voorraad, en een voorraad heeft een peildatum. Op de lopende maand
#   is dat nu. Op een voorbije of toekomstige maand is dat de laatste dag van die maand."
async def compute_ready_to_assign(
    db: AsyncSession,
    month_key: str,
    *,
    envelopes_total: Money | None,
    overspent_total: Money,
    envelope_count: int,
    put_aside: Sequence[HiddenEnvelope] | None = None,
) -> ReadyToAssign:
    """``accounts on the measurement date - what the envelopes HOLD`` (B2, floored 10 September).

    THE PUT-ASIDE ENVELOPES HOLD MONEY TOO (#1955): what each kept above zero comes off as its own
    step, from ``put_aside`` where the caller has the board's hidden line, read here otherwise.

    The rule this implements is the designer own ruling of 9 September 2026, quoted in Dutch in the
    comment above this function: a stock has a date it is measured on, and that date is now on the
    current month and the last day of the month on any other. See `budget_rollover.stock_date`.

    WHAT THIS REPLACES, and why the replacement is not a refinement of it. Until B2 this was a
    MONTHLY FLOW -- income booked in the month, minus what was assigned, plus what the previous
    close handed back, minus the overspend it charged forward. Every term of that sum except the
    first was written by the close, and B2's whole point is that nothing reads the close any more.
    Two of the four terms stopped existing; keeping the other two would have been a sum with holes
    in it rather than a smaller sum.

    IT ALSO ENDS A DOUBLE COUNT THAT WAS LIVE ON THE MAINTAINER'S INSTALL. `carried_surplus` read
    the previous month's closed rows WITHOUT the board's own visibility filter, while `budgeted`
    read the rows `ensure_month_envelopes` creates, WITH it. Measured on 9 September 2026 by
    running the two against a copy of the database: September's pool came out at EUR 450,00, which
    is exactly Kleding (EUR 350) plus Persoonlijke Verzorging (EUR 100) -- the two subcategories
    under a budgeted parent that the board drops and the pool kept. Money offered to the reader
    that is on no account at all. Under a stock it cannot recur: there is one term for the
    envelopes and it is the figure the board itself prints.

    THE ENVELOPES TOTAL IS HANDED IN, NOT SUMMED AGAIN. `_board` already folds it for the meter,
    and her R18 -- *a euro is in exactly one place: in an envelope, or in Ready to assign; never in
    both, never nowhere* -- is only a guarantee while both sides read ONE figure. Summing it a
    second time here would make R18 an assertion about two sums that happen to agree, which is the
    class of bug this codebase keeps finding (the settlement IBAN answered by three readers, the
    FX fold every datasource had except one).

    AN ENVELOPE IN THE RED IS NOT MONEY TO ASSIGN, and that is the designer's ruling of 10 September
    2026. The sum is ``accounts - sum(max(available, 0))`` rather than ``accounts - sum(available)``,
    and the difference is exactly what the envelopes are short.

    An envelope standing at -29 lowers the envelopes total by 29, so an unfloored pool stands 29
    HIGHER -- and that money is already off the account. Assign it and the same euro has been spent
    twice while the identity still balances. In her words a pool that allows that is not slightly
    inaccurate, it is lying about how much there is to hand out, and a sum that permits it is
    measuring the wrong thing. Charging an overspend to Ready to assign, rather than letting it
    inflate the pool, is the same rule seen from the other side.

    THE FLOOR IS ON THE POOL AND NEVER ON THE ROW. Her other candidate was the common one: the row
    goes to a grey zero and the deficit comes off the pool. She refused it because it erases the red
    where it happened, and then nobody can see where it went wrong. The row keeps its -29 and keeps
    its colour; only this sum reads past it.

    R18 GAINS A THIRD TERM AND THE SCREEN SHOWS IT. Her invariant was ``pool + sum(available) =
    accounts``; it is now ``pool + sum(available) + overspent = accounts``. She accepted that on
    one condition, and it is the reason ``overspent_total`` is a parameter rather than a local: a
    sum with an extra term in it is only a rule while that term is on the screen, and otherwise it
    is a hole. The board publishes it, the card prints it, and the trace carries it as its own step.

    IT IS HANDED IN, LIKE THE ENVELOPES TOTAL, and for the same reason: both come off the ONE walk
    the board itself printed. Summing either here would make R18 an agreement between two sums
    rather than a guarantee.

    A NEGATIVE RESULT IS A REAL STATE and it has two meanings now, not one. On the current month it
    is over-allocated: more is in envelopes than is on the accounts. On a FUTURE month it is
    ordinary and expected -- next month's salary has not landed yet -- which is why her fifth
    sentence says so in as many words. It arrives as a number the board prints, never as a refusal
    and never clamped; a ``max(0.0, ...)`` here would be the absorber defect
    ``scripts/check_nan_absorbers.py`` exists to forbid, wearing a different coat.
    """
    from app.services import budget_rollover

    normalized = normalize_month_key(month_key)
    as_of = budget_rollover.stock_date(normalized, today=today_local())
    money = await budget_rollover.budget_money_as_of(db, on=as_of)
    base = await fx.get_base_currency(db)
    accounts_money = None if money.unconvertible else money.total
    kept = put_aside if put_aside is not None else await hidden_envelopes(db, normalized)
    kept_total = _total([_floor_at_zero(row.balance) for row in kept], base)

    if accounts_money is None or envelopes_total is None or kept_total is None:
        # A withheld ENVELOPES total lands here too -- the two halves of one subtraction cannot be
        # withheld separately, because the half that survives is not the answer to any question
        # the reader asked.
        return ReadyToAssign(
            amount=None,
            accounts_total=accounts_money,
            envelopes_total=envelopes_total,
            overspent_total=overspent_total,
            as_of=as_of,
            accounts=money.accounts,
            envelopes=envelope_count,
            trace=withheld_for_fx(
                READY_TO_ASSIGN_FIGURE_ID,
                READY_TO_ASSIGN_SPEC_VERSION,
                money.unconvertible,
                base=base,
                count=money.accounts,
            ),
        )

    # Exact, in the base (#1849): the pool is the terms' difference in minor units, the steps its sum.
    zero = Money(Decimal(0), base)
    pool = accounts_money - envelopes_total - overspent_total - kept_total
    steps = [
        CalcStep(
            op="accounts",
            label="On your accounts",
            # THE DATE TRAVELS AS DATA, not only inside the English sentence -- the screen renders
            # this step in the reader's own language, and a translated sentence cannot recover a
            # value that exists only baked into another language's wording. It is the one thing
            # about this step a reader cannot see anywhere else: on a past month the figure is not
            # today's balance and the panel is where that is said.
            detail={"as_of": as_of.isoformat()},
            result=trace_value(accounts_money),
            count=money.accounts,
            currency=base,
        ),
        CalcStep(
            op="envelopes",
            label="Already in envelopes",
            result=trace_value(zero - envelopes_total),
            count=envelope_count,
            currency=base,
        ),
    ]
    # THE LAST TWO TERMS APPEAR ONLY WHERE THERE IS ONE. A nil step under every ordinary month would
    # be an explanation of a state the reader is not in, and her rule for a zero holds here as it
    # does on the gauges: a zero is a measurement, an absence shows nothing. Minor units decide it.
    if overspent_total != zero:
        steps.append(
            CalcStep(
                op="overspent",
                label="Overspent, not on offer",
                result=trace_value(zero - overspent_total),
                count=0,
                currency=base,
            )
        )
    if kept_total != zero:
        steps.append(
            CalcStep(
                op="put_aside",
                label="Kept in envelopes put aside",
                result=trace_value(zero - kept_total),
                count=sum(1 for row in kept if row.balance is not None and row.balance.amount > 0),
                currency=base,
            )
        )
    # NO ROUNDING STEP (#1849): every term is on the grid and the pool is their exact difference,
    # so the steps reconcile to the number the board prints without one.

    return ReadyToAssign(
        amount=pool,
        accounts_total=accounts_money,
        envelopes_total=envelopes_total,
        overspent_total=overspent_total,
        as_of=as_of,
        accounts=money.accounts,
        envelopes=envelope_count,
        trace=FigureTrace(
            figure_id=READY_TO_ASSIGN_FIGURE_ID,
            spec_version=READY_TO_ASSIGN_SPEC_VERSION,
            computed_at=now_local(),
            currency=base,
            steps=steps,
            result=trace_value(pool),
        ),
    )


def _compute_preview_item(
    row: EnvelopeRow,
    *,
    carry_deficit: bool,
    base: str,
    carries: bool = True,
) -> ClosePreviewItem:
    # Exact, in the base (#1849): opening + budgeted - spent = pre-close, and pre-close - rolled out
    # = closing, in whole minor units.
    opening, budgeted, spent = (
        _column(row.envelope, name, base)
        for name in ("opening_balance", "budgeted_amount", "spent_amount")
    )
    pre_close = opening + budgeted - spent
    # A SURPLUS ALWAYS ROLLS (#1774), in every category, as on the board: `rollover_enabled` decides
    # nothing. A shortfall rolls only with `carry_deficit`. NO TARGET CAPS IT (#1783), so a stored
    # close opens where the board does.
    rollover_out = Money(Decimal(0), base)
    if carries and (pre_close.amount > 0 or (pre_close.amount < 0 and carry_deficit)):
        rollover_out = pre_close

    closing_balance = pre_close - rollover_out

    return ClosePreviewItem(
        envelope_id=row.envelope.id,
        category_id=row.category.id,
        category_name=row.category.name,
        status=row.envelope.status,
        opening_balance=opening,
        budgeted_amount=budgeted,
        spent_amount=spent,
        pre_close_balance=pre_close,
        rollover_out=rollover_out,
        closing_balance=closing_balance,
        next_opening_balance=rollover_out,
    )


async def preview_month_close(
    db: AsyncSession,
    *,
    month_key: str,
    carry_deficit: bool,
) -> ClosePreview:
    normalized = normalize_month_key(month_key)
    rows = await ensure_month_envelopes(db, normalized)
    # THE ROWS THE CLOSE CLOSES, AND NO OTHERS (#1655). A row the board draws from the plan is not
    # in the session and the close writes none, so the close skipped a category without a row in
    # the month while this preview carried that category's plan forward.
    stored = [row for row in rows if row.envelope in db]
    from app.services import fx

    base = await fx.get_base_currency(db)
    # A CARRY LANDS IN A ROW OR IS NOT POSTED (#2187): next month's open row, or the one the close,
    # the recording or a change writes there -- never for an archived or put-aside category (#1659).
    following = dict(
        (
            await db.execute(
                select(BudgetEnvelope.category_id, BudgetEnvelope.status).where(
                    BudgetEnvelope.month_key == shift_month_key(normalized, 1)
                )
            )
        ).tuples().all()
    )

    def receives(category: Category) -> bool:
        if category.id in following:
            return following[category.id] == "open"
        return not (category.is_archived or category.is_hidden_from_budgets)

    items = [
        _compute_preview_item(row, carry_deficit=carry_deficit, base=base, carries=receives(row.category))
        for row in stored
    ]
    # AND EVERY OTHER ROW OF THE MONTH (#1659, #2186): a month is open while it holds any open row,
    # so one left out kept it open and every later close refused behind it. None is a board row.
    others = await db.execute(
        select(BudgetEnvelope, Category)
        .join(Category, Category.id == BudgetEnvelope.category_id)
        .where(
            BudgetEnvelope.month_key == normalized,
            BudgetEnvelope.id.not_in([row.envelope.id for row in stored]),
        )
        .order_by(Category.sort_order.asc().nulls_last(), Category.name.asc())
    )
    for envelope, category in others.all():
        row = EnvelopeRow(envelope=envelope, category=category)
        if category.is_archived or category.is_hidden_from_budgets:
            item = _compute_preview_item(
                row, carry_deficit=carry_deficit, base=base, carries=receives(category)
            )
        elif envelope.status == "open":
            # IN PLACE, CARRYING NOTHING: a carry would be a second claim. A budgeted child under a
            # budgeted parent claims money the parent's budget covers, its spend in the parent's
            # branch (#1255); for any other such row the walk holds nothing or zero.
            item = _compute_preview_item(row, carry_deficit=carry_deficit, base=base, carries=False)
        else:
            continue
        items.append(replace(item, folded=False))
    return ClosePreview(
        month_key=normalized,
        next_month_key=shift_month_key(normalized, 1),
        carry_deficit=carry_deficit,
        items=items,
    )


@dataclass(frozen=True)
class EnvelopeMovement:
    """One thing the READER did to an envelope's balance, ready to render.

    NOT EVERY POSTING. The ledger also holds what the engine wrote -- a spend booked against a
    transaction, the rollover legs a close used to write -- and neither answers the question this
    column asks. The designer's §7 left-hand column answers exactly one: *"wat is er met deze
    envelop gebeurd?"* A transaction answers it, and so does money moved in or out by hand; a
    bookkeeping leg does not, and putting one there would be the ledger narrating itself.
    """

    #: The local calendar day, so the column sorts against transaction booking dates.
    on: date
    #: Signed: positive is money that arrived in this envelope, negative is money that left.
    amount: Money | None
    #: Where it came from or went to -- another envelope, or None for Ready to assign.
    counterpart_name: str | None
    #: THE ID TRAVELS WITH THE NAME, because a built-in category is named in the reader's own
    #: language on the screen and the column that stores it is English. Every other name on this
    #: board goes through the same pair; `check-category-name-sites.mjs` is the gate that says so.
    counterpart_category_id: str | None
    #: The reader's own note, which her example line carries in quotes.
    notes: str | None


async def envelope_movements(
    db: AsyncSession, *, month_key: str, category_id: str
) -> list[EnvelopeMovement]:
    """Every hand-made change to one envelope's balance in one month, oldest first.

    HER RULING OF 10 SEPTEMBER 2026, and the whole design is in one sentence of it: a spend and a
    move are both answers to *what happened to this envelope*, so they belong in the SAME column,
    interleaved by date -- not in two stacks under one another. What makes that safe is that the
    two read differently: a transaction is money that left the house, a movement is money that
    changed rooms, and the quieter of the two is the movement.

    THE COUNTERPART IS THE OTHER HALF OF A MOVE. `move_envelope_budget` writes two postings under
    one `source_id`, so the sibling posting names where the money went or came from. Where there is
    no sibling the other side is Ready to assign, which is what an allocate or an adjust is by
    definition -- and it stays None here rather than being spelled, because the pool's name is a
    translated string and this layer does not hold those.

    NO WINDOW, and that is hers too: a feed needs a window because it is a list; this column is
    scoped by the month the reader is looking at, which is a smaller and more honest bound.
    """
    normalized = normalize_month_key(month_key)
    envelope_id = (
        await db.execute(
            select(BudgetEnvelope.id).where(
                BudgetEnvelope.month_key == normalized,
                BudgetEnvelope.category_id == category_id,
            )
        )
    ).scalar_one_or_none()
    if envelope_id is None:
        return []

    postings = list(
        (
            await db.execute(
                select(BudgetEnvelopePosting)
                .where(
                    BudgetEnvelopePosting.envelope_id == envelope_id,
                    # WHAT THE READER DID, and nothing else: `spend` is written by a transaction
                    # that is already in this column under its own name, and the rollover and close
                    # legs are the engine's bookkeeping.
                    BudgetEnvelopePosting.posting_type.in_(("allocate", "adjust")),
                    BudgetEnvelopePosting.source_type == "manual",
                )
                .order_by(BudgetEnvelopePosting.posted_at.asc())
            )
        )
        .scalars()
        .all()
    )
    if not postings:
        return []

    counterparts = await _move_counterparts(db, postings, envelope_id=envelope_id)
    base = await fx.get_base_currency(db)
    movements: list[EnvelopeMovement] = []
    for posting in postings:
        movements.append(
            EnvelopeMovement(
                on=local_date_of(posting.posted_at),
                amount=exact_figures.stored(posting.amount_minor, posting.amount, base),
                counterpart_name=counterparts.get(posting.id, (None, None))[1],
                counterpart_category_id=counterparts.get(posting.id, (None, None))[0],
                notes=posting.notes,
            )
        )
    return movements


async def _move_counterparts(
    db: AsyncSession,
    postings: list[BudgetEnvelopePosting],
    *,
    envelope_id: str,
) -> dict[str, tuple[str, str]]:
    """For each posting that is half of a move, the `(category_id, name)` on the other side.

    ONE QUERY FOR THE WHOLE COLUMN rather than one per row: a detail panel that opened sixteen
    round trips to name sixteen rows would be slower than the board that contains it.
    """
    ids = [p.source_id for p in postings if p.source_id]
    if not ids:
        return {}
    rows = (
        await db.execute(
            select(BudgetEnvelopePosting.source_id, Category.id, Category.name)
            .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
            .join(Category, Category.id == BudgetEnvelope.category_id)
            .where(
                BudgetEnvelopePosting.source_id.in_(ids),
                BudgetEnvelopePosting.envelope_id != envelope_id,
            )
        )
    ).all()
    by_source = {source_id: (cid, name) for source_id, cid, name in rows}
    return {
        p.id: by_source[p.source_id]
        for p in postings
        if p.source_id and p.source_id in by_source
    }


async def first_month_with_data(db: AsyncSession) -> str | None:
    """The earliest month this installation has anything in, as ``YYYY-MM``, or ``None``.

    IT IS WHERE THE MONTH PICKER STOPS PAGING BACK, and the rule is the designer's own (section 9,
    9 September 2026): the picker pages back to the first month with a transaction or a budget and
    no further, because an empty month before the data begins is an empty screen with a question in
    it, and that question has no answer.

    TWO SOURCES, BECAUSE EITHER ONE ALONE IS WRONG. A household that imported a statement before
    budgeting anything has transactions and no envelopes; one that planned a month ahead of its
    first import has the reverse. The floor is the earlier of the two.

    A ROW IS NOT A BUDGET. Envelope rows are written by a month's recording as much as by assigning
    to one (and were by looking at a month until #1643), so their existence says nothing; only an
    amount does, in whole minor units (#1849).
    """
    # A booking on an account the reader hid is no data here (#1621): it counts nowhere, so a
    # month holding only such bookings is the empty screen this floor keeps the picker out of.
    earliest_booking: date | None = (
        await db.execute(
            select(func.min(Transaction.booking_date)).where(Account.booking_counts_in_totals())
        )
    ).scalar_one_or_none()
    earliest_budget: str | None = (
        await db.execute(
            select(func.min(BudgetEnvelope.month_key)).where(
                BudgetEnvelope.budgeted_amount_minor != 0
            )
        )
    ).scalar_one_or_none()

    candidates = [
        key
        for key in (
            None if earliest_booking is None else f"{earliest_booking:%Y-%m}",
            earliest_budget,
        )
        if key
    ]
    # `YYYY-MM` sorts the same as text and as a date, which is why the whole screen compares month
    # keys as strings; the minimum of two of them needs nothing cleverer.
    return min(candidates) if candidates else None


async def oldest_open_month(db: AsyncSession) -> str | None:
    """The earliest month that still holds an OPEN envelope row, or ``None``.

    A month with no rows at all is not open — it never had budgets, and `budget_envelope` has no
    per-month closed flag, so "closed" and "never budgeted" are the same absence. Only rows say
    anything.
    """
    return (
        await db.execute(
            select(func.min(BudgetEnvelope.month_key)).where(BudgetEnvelope.status == "open")
        )
    ).scalar_one_or_none()


@dataclass(frozen=True)
class ReopenMonthResult:
    month_key: str
    next_month_key: str
    reopened_count: int
    """What the close carried forward, taken back: its `rolled_over_total`, row next month or not."""
    rollback_total: Money


async def reopen_month(db: AsyncSession, *, month_key: str) -> ReopenMonthResult:
    """Undo a close: the month opens again and what it carried forward comes back out.

    WHY THIS EXISTS AT ALL, and it is not a convenience. R14 is "do it, and let it be taken back",
    and its sequencing clause is the load-bearing half: the undo is built BEFORE the confirmation
    is removed. Closing a month already had no confirmation dialog -- on the reasoning that it is
    reversible until the first of the next month -- and there was nothing to reverse it with. That
    is the one arrangement R14 forbids: an irreversible act with nothing in front of it.

    A TRUE UNDO, NOT A COMPENSATING ENTRY. The close's postings carry deterministic source ids
    (`{month}:{category}:close`, and for a carry `:rollover_out` with `:rollover_in:{next}`, or the
    next row's `carry_in` when that row was written after the close), so this removes exactly
    those and restores the fields they described. It takes back ALL the close carried, a row next
    month or not (#2234), so `rollback_total` is the close's `rolled_over_total`. Writing reversing
    postings instead would leave the ledger holding both halves of something the reader is saying
    never happened, and would double every row for a mistake.

    THE ONE CONDITION, and it is the mirror of the close's own ordering rule: the month the close
    carried INTO must still be open. Once that month is closed too, its opening balance has already
    been rolled onward and reversing this one would take money out of a figure a later month is
    built on. The close refuses to run while an OLDER month is open, for the same reason from the
    other side.

    Exact, in the base (#1849): it subtracts the exact figure the close added; the two round-trip.
    """
    normalized = normalize_month_key(month_key)
    next_month_key = shift_month_key(normalized, 1)
    base = await fx.get_base_currency(db)
    zero = Money(Decimal(0), base)

    rows = (
        await db.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.month_key == normalized, BudgetEnvelope.status == "closed"
            )
        )
    ).scalars().all()
    if not rows:
        return ReopenMonthResult(
            month_key=normalized,
            next_month_key=next_month_key,
            reopened_count=0,
            rollback_total=zero,
        )

    blocked = (
        await db.execute(
            select(func.count())
            .select_from(BudgetEnvelope)
            .where(
                BudgetEnvelope.month_key == next_month_key,
                BudgetEnvelope.status == "closed",
            )
        )
    ).scalar_one()
    if blocked:
        msg = (
            f"{next_month_key} is already closed; reopen it first — taking this month's carry back "
            f"out of a closed month would change a figure later months are built on"
        )
        raise ValueError(msg)

    next_rows = {
        envelope.category_id: envelope
        for envelope in (
            await db.execute(
                select(BudgetEnvelope).where(BudgetEnvelope.month_key == next_month_key)
            )
        ).scalars().all()
    }

    carries = {envelope.id: _readable(envelope, "rollover_out", base) for envelope in rows}
    for envelope in rows:
        receiver = next_rows.get(envelope.category_id)
        if carries[envelope.id] is None and receiver is not None and await _took_a_carry(
            db, receiver, normalized, base
        ):
            category = await db.get(Category, envelope.category_id)
            name = category.name if category is not None else envelope.category_id
            msg = (
                f"{normalized} carried no readable amount into {next_month_key} for '{name}' (a "
                f"figure stored before infinite amounts were refused), and {next_month_key} holds "
                f"a row for it; that carry cannot be taken back out exactly"
            )
            raise ValueError(msg)

    reopened = 0
    rollback_total = zero
    for envelope in rows:
        # NOT NULL, and the close refuses without a rate: the exact amount it carried, or None above.
        carried = carries[envelope.id]
        if carried is None:
            await _drop_posting(db, f"{normalized}:{envelope.category_id}:rollover_out")
        elif carried != zero:
            # ALL OF IT (#2234): the close counts a carry into a past month that has no row, and a
            # row written there after the close took it under that row's own `carry_in` posting.
            rollback_total += carried
            receiver = next_rows.get(envelope.category_id)
            if receiver is not None:
                _set(receiver, "opening_balance", _column(receiver, "opening_balance", base) - carried)
                _set(receiver, "rollover_in", _column(receiver, "rollover_in", base) - carried)
                _settle_closing(receiver, base)
                for source_id in (
                    f"{normalized}:{envelope.category_id}:rollover_in:{next_month_key}",
                    f"{next_month_key}:{envelope.category_id}:carry_in",
                ):
                    await _drop_posting(db, source_id)
            await _drop_posting(db, f"{normalized}:{envelope.category_id}:rollover_out")

        await _drop_posting(db, f"{normalized}:{envelope.category_id}:close")
        _set(envelope, "rollover_out", zero)
        envelope.status = "open"
        _settle_closing(envelope, base)
        reopened += 1

    await db.flush()
    return ReopenMonthResult(
        month_key=normalized,
        next_month_key=next_month_key,
        reopened_count=reopened,
        rollback_total=rollback_total,
    )


async def _took_a_carry(db: AsyncSession, receiver: BudgetEnvelope, normalized: str, base: str) -> bool:
    """Whether the next month's row holds a carry from ``normalized``'s close.

    A ROW WRITTEN AT A ZERO CARRY TOOK NOTHING (#3020). Before #3020 the month's recording wrote
    the next row at a zero carry where the close's carry was no amount, with no carry posting; the
    reopen read that row as having taken the carry and refused for good. A row that took a carry
    holds one of the two postings the close or the row's own seeding gives it, or a carry-in that
    is not a readable zero (an infinity a close added). Only a row with neither is passed over:
    there is nothing in it to take back.
    """
    if _readable(receiver, "rollover_in", base) != Money(Decimal(0), base):
        return True
    source_ids = (
        f"{normalized}:{receiver.category_id}:rollover_in:{receiver.month_key}",
        f"{receiver.month_key}:{receiver.category_id}:carry_in",
    )
    held = (
        await db.execute(
            select(func.count())
            .select_from(BudgetEnvelopePosting)
            .where(BudgetEnvelopePosting.source_id.in_(source_ids))
        )
    ).scalar_one()
    return bool(held)


async def _drop_posting(db: AsyncSession, source_id: str) -> None:
    """Remove the close's own posting, by the id the close gave it.

    By SOURCE ID rather than by type-and-envelope: the id is what makes this an undo of one close
    rather than of whatever happens to look like one. A manual adjustment carries `manual:<uuid>`
    and can never match.
    """
    posting = (
        await db.execute(
            select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_id == source_id)
        )
    ).scalar_one_or_none()
    if posting is not None:
        await db.delete(posting)


#: Twelve months, because three months of a seasonal envelope -- clothes, presents, holidays -- is
#: a different figure rather than a shorter one. The current month is excluded by the loop below: a month still being
#: spent in would drag every average down by however much of it is left.
MONTHS_AVERAGED = 12

#: The eight things her `Automatisch toewijzen` menu offers since 10 September 2026, and the same
#: eight her selection band runs over a chosen set.
AUTO_ASSIGN_STRATEGIES: tuple[str, ...] = (
    "toTarget",
    "likeLastMonth",
    "averageAssigned",
    "averageSpent",
    "spentLastMonth",
    "reduceOverfunding",
    "allBack",
    "resetAvailable",
)


@dataclass(frozen=True)
class AutoAssignPlan:
    strategy: str
    """What each envelope's `budgeted_amount` would BECOME, after the pool has been applied."""
    amounts: dict[str, Money]
    """The total this would take out of Ready to assign. Never more than there is."""
    applies: Money
    """What it WANTED before the pool capped it, so a screen can say when it could not all fit."""
    wanted: Money
    """How many envelopes asked for money, and how many of them got any.

    THE PILL COUNTS RATHER THAN HINTS, which is the designer's V8 of 9 September: the pill says
    what happened, with a tally, so that a reader who sees three rows get nothing knows it was the
    pot and not those rows. A sum on its own cannot say that; two counts can. Envelopes handing
    money BACK are in neither figure -- they never asked.
    """
    eligible_count: int
    funded_count: int
    """The first envelope with something DATED in this month that is still empty after the run.

    Her V6 of 10 September. Filling by date is the obvious order; she keeps the reader's own board
    order instead, because a machine that reorders what you have just arranged is taking a decision
    you already took. So the knowledge a date order would have given is given in the sentence
    instead -- "Rent falls due this month and is still empty". None
    when nothing dated in this month was left empty, which is the ordinary case.
    """
    unfunded_dated_category_id: str | None
    unfunded_dated_category_name: str | None


async def plan_auto_assign(
    db: AsyncSession,
    *,
    month_key: str,
    strategy: str,
    category_ids: list[str] | None = None,
) -> AutoAssignPlan:
    """What one of her eight actions would do, without doing any of it.

    EACH STRATEGY NAMES A FIGURE EACH ENVELOPE SHOULD BECOME, not an amount to add. "Zoals in
    augustus" means make it like August, so an envelope already at August's figure moves by nothing
    and one above it gives money back. That is what makes the menu's own number honest: it is the
    net effect of pressing, not a sum of wishes.

    IT NEVER APPLIES MORE THAN THERE IS TO DISTRIBUTE, which is her whole rule for this menu and
    the reason it is worth a function rather than a loop in the endpoint. Positive moves are capped by Ready to assign
    TOGETHER: when they do not all fit, they are filled in the board's own order until the pool is
    gone, and the last one to be reached takes what is left. Negative moves always apply, because
    they hand money back rather than asking for it.

    ORDER-IN-THE-LIST WAS OURS, AND SHE CONFIRMED IT ON 5 OCTOBER 2026 (B6): the board's drawn
    order. Filling in order gives every envelope either what it asked for or the remainder, and
    nothing fractional; scaling everything down proportionally would put invented cents on rows
    the reader never chose.

    A WITHHELD POOL REFUSES rather than guesses: `compute_ready_to_assign` returns None when a
    currency in the month has no rate, and a cap computed from a figure the screen could not
    measure would be a claim about money.
    """
    if strategy not in AUTO_ASSIGN_STRATEGIES:
        msg = f"strategy must be one of {', '.join(AUTO_ASSIGN_STRATEGIES)}"
        raise ValueError(msg)

    board = await _auto_assign_board(db, normalize_month_key(month_key))
    return await _plan_on_board(db, board, strategy, category_ids)


@dataclass(frozen=True)
class _AutoAssignBoard:
    """What every strategy plans from: the month's rows and the walk they are drawn from, what is
    still coming, and Ready to assign. None of it depends on the strategy (#1597)."""

    month_key: str
    base: str
    rows: list[EnvelopeRow]
    derived: dict[str, DerivedMonthInBase]
    planned: dict[str, PlannedCharges]
    pool: Money | None


async def _auto_assign_board(db: AsyncSession, month_key: str) -> _AutoAssignBoard:
    """Read the month once, for one strategy or for all of them. A board with no rows reads nothing
    more: no strategy has an envelope to plan for."""
    base = await fx.get_base_currency(db)
    # THE WHOLE BOARD, BEFORE THE SELECTION NARROWS IT. The pool is a property of the month, not of
    # the rows the reader ticked: capping a five-envelope selection against a pool computed from
    # those five would offer money the other envelopes are already holding.
    rows, derived = await month_rows_and_walk(db, month_key)
    if not rows:
        return _AutoAssignBoard(
            month_key=month_key, base=base, rows=rows, derived=derived, planned={}, pool=None
        )
    # THE ORDER THE BOARD DRAWS (#2130, her B6): groups as their live heads stand, then by name under
    # an archived or gone head (#2151), the headless rows last; each group's rows in the walk's order.
    parent_ids = {row.category.parent_id for row in rows if row.category.parent_id}
    heads = {
        head.id: (
            (True, False, 0, head.name, head.id)
            if head.is_archived
            else (False, head.sort_order is None, head.sort_order or 0, head.name, head.id)
        )
        for head in (
            await db.execute(
                select(Category.id, Category.sort_order, Category.name, Category.is_archived).where(
                    Category.id.in_(parent_ids)
                )
            )
        ).all()
    }
    rows = sorted(
        rows,
        key=lambda row: (
            row.category.parent_id is None,
            heads.get(row.category.parent_id or "", (True, False, 0, row.category.parent_id or "", "")),
        ),
    )
    board_available = _total([row.available for row in derived.values()], base)
    # THE SAME WALK ANSWERS BOTH TERMS: an envelope in the red no longer raises this cap by what it
    # is short (the designer's ruling of 10 September), here as well as on the card. A withheld
    # balance is short of nothing known; it withholds the pool through the term above.
    board_overspent = _total(
        [
            _floor_at_zero(_negated(row.available))
            for row in derived.values()
            if row.available is not None
        ],
        base,
    )
    assert board_overspent is not None

    # WHAT IS STILL COMING reaches the strategy too, because `toTarget` funds it (see there). One
    # reading for the whole board: the detector behind it caches, but the board's rule since #942 is
    # one figure computed once, and a second call is a second chance to disagree with the first.
    from app.services import budget_planned

    # Over the WHOLE board's branches, not the selection's (#1611): a branch ends where another
    # row's begins, ticked or not, so a selection folding only itself would hand a child's charges
    # to its parent.
    planned = await budget_planned.planned_for_month(
        db, month_key=month_key, category_ids=list(derived)
    )
    pool = (
        await compute_ready_to_assign(
            db,
            month_key,
            envelopes_total=board_available,
            overspent_total=board_overspent,
            envelope_count=len(derived),
        )
    ).amount
    return _AutoAssignBoard(
        month_key=month_key, base=base, rows=rows, derived=derived, planned=planned, pool=pool
    )


async def plan_every_auto_assign(db: AsyncSession, *, month_key: str) -> list[AutoAssignPlan]:
    """Every line of her menu, in the order the strategies are listed, from ONE reading of the month.

    THE STRATEGIES SHARE THEIR STEPS (#1597). The preview asked `plan_auto_assign` eight times, and
    each walked the board, read what is still coming and measured Ready to assign from nothing,
    though none of the three depends on the strategy. Each line is still the plan its strategy makes
    when asked for on its own; only the reading of the month under it is shared.
    """
    board = await _auto_assign_board(db, normalize_month_key(month_key))
    return [await _plan_on_board(db, board, strategy, None) for strategy in AUTO_ASSIGN_STRATEGIES]


async def _plan_on_board(
    db: AsyncSession, board: _AutoAssignBoard, strategy: str, category_ids: list[str] | None
) -> AutoAssignPlan:
    """One strategy's plan on a month already read: the rules `plan_auto_assign` states."""
    base = board.base
    zero = Money(Decimal(0), base)
    rows = board.rows
    if category_ids is not None:
        chosen = set(category_ids)
        rows = [row for row in rows if row.category.id in chosen]
    if not rows:
        return AutoAssignPlan(
            strategy=strategy,
            amounts={},
            applies=zero,
            wanted=zero,
            eligible_count=0,
            funded_count=0,
            unfunded_dated_category_id=None,
            unfunded_dated_category_name=None,
        )

    targets = await _auto_assign_targets(
        db,
        board.month_key,
        strategy,
        rows,
        {category_id: row.available for category_id, row in board.derived.items()},
        # A plan with a charge no rate prices is no measure of what is coming (#1984): withheld.
        {
            category_id: None
            if any(amount is None for _on, _name, amount in charges.charges_in_base)
            else charges.total_in_base
            for category_id, charges in board.planned.items()
        },
    )

    pool = board.pool
    if pool is None:
        msg = (
            "Ready to assign is withheld because a currency in this month has no rate; "
            "auto-assign would have to cap against a figure that could not be measured"
        )
        raise ValueError(msg)

    # Exact, in the base (#1849): in whole minor units, so the grants add up to what leaves the pool.
    amounts: dict[str, Money] = {}
    wanted = zero
    remaining = pool
    eligible = 0
    funded = 0
    granted: dict[str, Money] = {}
    for row in rows:
        current = assigned_in_base(row.envelope, base)
        want = targets.get(row.category.id, current)
        delta = want - current
        # WHAT A MOVE COSTS THE POOL, not the move itself (#2826, APP-4): Ready to assign is the
        # accounts less every envelope's balance above zero, so a red envelope's overspend is
        # already off it. The part of a grant that only lifts the red to zero costs nothing, and
        # money taken back below zero gives nothing back. A withheld balance is charged in full.
        held = derived.available if (derived := board.derived.get(row.category.id)) else None
        # nan-ok: a withheld `held` is the `held is None` branch, charged in full as said above;
        # `zero - held` is exact Money, `_floor_at_zero` hands back None only for None, and Money
        # has no falsy value, so `or zero` only narrows the type and never replaces a figure.
        red = zero if held is None else _floor_at_zero(zero - held) or zero
        if delta.amount <= 0:
            # Giving money back always fits, and it makes the pool bigger for what follows. It is
            # in neither count: an envelope handing money back never asked for any.
            amounts[row.category.id] = want
            given_back = (
                delta
                if held is None
                # nan-ok: `held` is not None on this branch and `delta` is exact Money, so neither
                # floor can be None; `or zero` only narrows the type.
                else (_floor_at_zero(held + delta) or zero) - (_floor_at_zero(held) or zero)
            )
            wanted += given_back
            remaining -= given_back
            continue
        # nan-ok: `delta` and `red` are exact Money, so the floor is never None; `or zero` only
        # narrows the type.
        wanted += _floor_at_zero(delta - red) or zero
        eligible += 1
        # The floor is against a pool a negative move drove below zero; a withheld one was refused.
        # nan-ok: `remaining` starts at the pool, refused above when withheld, and only exact Money
        # is taken off it, so `max(0, …)` floors a measured figure, never an absent one.
        grant = from_minor(min(to_minor(delta), to_minor(red) + max(0, to_minor(remaining))), base)
        if grant.amount <= 0:
            continue
        funded += 1
        granted[row.category.id] = grant
        amounts[row.category.id] = current + grant
        # nan-ok: `grant` and `red` are exact Money, so the floor is never None; `or zero` only
        # narrows the type.
        remaining -= _floor_at_zero(grant - red) or zero

    dated = _first_dated_envelope_left_empty(
        rows,
        available={category_id: item.available for category_id, item in board.derived.items()},
        granted=granted,
        planned=board.planned,
        month_key=board.month_key,
        base=base,
    )

    return AutoAssignPlan(
        strategy=strategy,
        amounts=amounts,
        applies=pool - remaining,
        wanted=wanted,
        eligible_count=eligible,
        funded_count=funded,
        unfunded_dated_category_id=None if dated is None else dated.category.id,
        unfunded_dated_category_name=None if dated is None else dated.category.name,
    )


def _needed_to_finish_the_month(
    row: EnvelopeRow,
    *,
    available: Money | None,
    coming: Money | None,
    month_key: str,
    base: str,
) -> Money | None:
    """What one envelope still needs assigned for this month to be finished. Never negative.

    "TOT HUN STREEFBEDRAG" USED TO MEAN ONLY THE TARGET, and that made the button lie by omission:
    the reader pressed it, the pool emptied, and a red envelope was still red. Filling an
    underfunded month has to do three things in one press: fund the targets, cover what is still
    coming, and clear what was overspent.

    THREE STEPS, IN THIS ORDER, so a reader can count the figure back off their own row:

      1. **clear the red.** An envelope at -29 needs 29 before anything else is true of it.
      2. **then the target**, in full: where the two meet, the overspend is covered AND the
         target is funded completely.
      3. **then what is still coming**, but only the part the first two did not already cover --
         an envelope that ends on 300 with 210 due needs nothing more for it.

    WHY NOT max() OF THE THREE. Because they are different claims on the same envelope, not three
    readings of one. A category that is 29 in the red AND owes 210 next week needs both; taking the
    larger would leave the smaller unfunded and call the month finished.

    IT NEVER RETURNS A NEGATIVE. An envelope past all three lacks nothing; a negative here would
    hand its surplus to the caller as room to fund somebody else's gap, which is a move the reader
    did not ask for. Giving money back is what *"Alles terug naar Nog te verdelen"* is for.

    EXACT, IN THE BASE (#1849): the three steps are exact differences in whole minor units, the
    target rounded once where it is made. None, never zero, where the balance or what is coming is
    withheld: an envelope whose currency has no rate must not report needing nothing.
    """
    held, due = available, coming
    target = target_needed_in_base(
        target_type=row.category.target_type,
        target_amount=target_amount_in_base(row.category, base),
        target_date=row.category.target_date,
        budgeted=assigned_in_base(row.envelope, base),
        # The target on the balance step 1 leaves (#2826, APP-15): a kind that reads the balance
        # (`refill`, `weeklyRefill`, `yearly`, `byDate`) asks `X - available`, which on a red
        # envelope already holds the red, so step 1 added it twice and one press left a refill
        # to 100 at 129. The kinds that read `budgeted` do not see it.
        available=_floor_at_zero(available),
        month_key=month_key,
        target_snoozed_month=row.category.target_snoozed_month,
        base=base,
    )
    if held is None or due is None or target is None:
        return None
    zero = Money(Decimal(0), base)
    red = _floor_at_zero(zero - held) or zero
    after = held + red + target
    upcoming = _floor_at_zero(due - after) or zero
    return _floor_at_zero(red + target + upcoming)


async def _auto_assign_targets(
    db: AsyncSession,
    month_key: str,
    strategy: str,
    rows: list[EnvelopeRow],
    available: Mapping[str, Money | None],
    planned: Mapping[str, Money | None] | None = None,
) -> dict[str, Money]:
    """What each envelope's budget should BECOME under one strategy.

    ``available`` is the running balance per category (B2) — `toTarget` asks how far an envelope
    is from its target, and since B2 that distance is measured against the derived available and
    not against a column the close writes.

    EXACT, IN THE BASE (#1849): each figure in whole minor units, an average the one division,
    rounded once. AN ENVELOPE WHOSE FIGURE IS WITHHELD gets no target and stays where it is, as
    `resetAvailable` always did: a target computed from a figure nobody could count would be a
    claim about money.
    """
    ids = [row.category.id for row in rows]
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    zero = Money(Decimal(0), base)

    def assigned(envelope: BudgetEnvelope) -> Money:
        return assigned_in_base(envelope, base)

    if strategy == "allBack":
        return dict.fromkeys(ids, zero)

    if strategy == "toTarget":
        targets: dict[str, Money] = {}
        for row in rows:
            needed = _needed_to_finish_the_month(
                row,
                available=available.get(row.category.id, zero),
                coming=(planned or {}).get(row.category.id, zero),
                month_key=month_key,
                base=base,
            )
            if needed is not None:
                targets[row.category.id] = assigned(row.envelope) + needed
        return targets

    previous = shift_month_key(month_key, -1)

    if strategy in {"likeLastMonth", "spentLastMonth"}:
        prior = {
            envelope.category_id: envelope
            for envelope in (
                await db.execute(
                    select(BudgetEnvelope).where(
                        BudgetEnvelope.month_key == previous,
                        BudgetEnvelope.category_id.in_(ids),
                    )
                )
            ).scalars().all()
        }
        # A MONTH THAT DID NOT EXIST IS NOT A ZERO. An envelope with no row last month is left
        # exactly where it is, rather than being emptied on the strength of a month nobody budgeted.
        if strategy == "likeLastMonth":
            return {cid: assigned(prior[cid]) for cid in ids if cid in prior}
        # spentLastMonth READS THE FIGURE THE BOARD SHOWS for last month, not the stored column:
        # spend is net since #1236 and the column of a closed month keeps what the close wrote, so
        # the two can differ by a refund. FLOORED AT ZERO through the module's own NaN-safe floor —
        # a month that netted below zero (more back than out) is not a negative amount to assign.
        last_month_spent = await _sum_spending_for_month_in_base(
            db, previous, [cid for cid in ids if cid in prior], *conversion
        )
        spent_targets: dict[str, Money] = {}
        for cid in ids:
            spent = _floor_at_zero(last_month_spent.get(cid, zero))
            if cid in prior and spent is not None:
                spent_targets[cid] = spent
        return spent_targets

    if strategy == "averageAssigned":
        # WHAT WAS PUT IN, averaged: a rolling average of what was assigned to this envelope over
        # up to the last twelve months. A month with no row is not a zero: it is a
        # month nobody budgeted, and counting it as zero would drag the average of an envelope that
        # started in March down by the nine months before it existed.
        months = [shift_month_key(month_key, -delta) for delta in range(1, MONTHS_AVERAGED + 1)]
        rows_by_category: dict[str, list[Money]] = {cid: [] for cid in ids}
        for envelope in (
            await db.execute(
                select(BudgetEnvelope).where(
                    BudgetEnvelope.month_key.in_(months),
                    BudgetEnvelope.category_id.in_(ids),
                )
            )
        ).scalars().all():
            rows_by_category[envelope.category_id].append(assigned(envelope))
        return {
            cid: divide(sum(values, zero), len(values))
            for cid, values in rows_by_category.items()
            if values
        }

    if strategy == "reduceOverfunding":
        # THE MIRROR OF FILLING, and the only strategy that looks at what an envelope holds rather
        # than at what it wants: it returns money sitting ABOVE the target and appears only where
        # there is some. An envelope with no target, or holding no more than it asked for,
        # is left exactly where it is -- returning money from those would be a reset wearing
        # another name.
        returned: dict[str, Money] = {}
        for row in rows:
            over = _overfunded_by(row, available=available.get(row.category.id, zero), base=base)
            # Above the target in whole minor units; a withheld balance returns nothing.
            if over is not None and over.amount > 0:
                returned[row.category.id] = _floor_at_zero(assigned(row.envelope) - over) or zero
        return returned

    if strategy == "resetAvailable":
        # EVERY ENVELOPE TO ZERO, carried balance included -- a plan reset. It is not `allBack`:
        # setting `budgeted` to zero returns what was assigned THIS month and leaves whatever
        # rolled in, which resets only what was assigned. To empty the envelope the month has
        # to absorb what carried in as well: `budgeted` becomes `budgeted - available`, so that
        # `available = opening + budgeted - spent` lands on nothing.
        #
        # FROM THE AVAILABLE THE BOARD SHOWS (#1339). This read the stored
        # `spent_amount - opening_balance`, and B2 retired the stored opening from the board: the
        # board shows the DERIVED one. Where the two differed the reset wrote the wrong figure —
        # measured: derived opening 60, budgeted 100, spent 30, available 130; after the reset the
        # board said 60 where the strategy promises 0. A euro was then in an envelope and in Ready
        # to assign at once. An available that could not be measured (a missing rate) is not
        # written over: the envelope keeps its budget rather than receiving a NaN.
        reset: dict[str, Money] = {}
        for row in rows:
            now_available = available.get(row.category.id, zero)
            if now_available is None:
                continue
            reset[row.category.id] = assigned(row.envelope) - now_available
        return reset

    # averageSpent -- the MEAN of what went out, which is not the trailing MEDIAN the one-click
    # suggestion uses. A median under the word "average" would be a different figure wearing its
    # name. It is the most honest of the averages, because an average of what you INTENDED still
    # carries every month you intended wrong.
    #
    # OVER THE MONTHS THE LEDGER SAW WHOLE (#1622), as `averageAssigned` counts only the months
    # that had a row: this divided by twelve whatever the ledger's age, so three months of 400
    # proposed 100.
    per_category: dict[str, list[Money | None]] = {cid: [] for cid in ids}
    observed = await _observed_month_keys(
        db, [shift_month_key(month_key, -delta) for delta in range(1, MONTHS_AVERAGED + 1)]
    )
    for key in observed:
        sums = await _sum_spending_for_month_in_base(db, key, ids, *conversion)
        for cid in ids:
            per_category[cid].append(sums.get(cid, zero))
    # FLOORED AT ZERO (#1236): spend is net, so a refund-heavy year can average below zero, and
    # a negative assignment is not what "what I consume" means. The mean is the one division,
    # rounded once; a month whose spend is withheld withholds it.
    averages: dict[str, Money] = {}
    for cid, spent_by_month in per_category.items():
        measured = [value for value in spent_by_month if value is not None]
        if (
            spent_by_month
            and len(measured) == len(spent_by_month)
            and any(v.amount > 0 for v in measured)
        ):
            averages[cid] = _floor_at_zero(divide(sum(measured, zero), len(measured))) or zero
    return averages


def _first_dated_envelope_left_empty(
    rows: list[EnvelopeRow],
    *,
    available: Mapping[str, Money | None],
    granted: Mapping[str, Money],
    planned: Mapping[str, object],
    month_key: str,
    base: str,
) -> EnvelopeRow | None:
    """The first envelope with something DUE THIS MONTH that is still empty after the run.

    HER V6 OF 10 SEPTEMBER, and it exists because of what she did NOT do. Filling by when money is
    needed is the obvious order; she keeps the reader's own board order, which since 9 September is a decision the
    reader made rather than the alphabet. Her reason: a machine that reorders what you have just
    arranged is taking a decision you already took. But the gap a date order closes is real --
    the pot runs out while something further down falls due -- so the pill says it instead of the
    sort order hiding it.

    THREE KINDS OF DATE COUNT, because a reader does not distinguish them. A target with a date in
    this month (`byDate`, `yearly`) is a thing the envelope is meant to hold BY a day inside the
    month; a target carrying a DUE DAY (`monthly`, `refill`) falls due inside every month, this one
    included; a recurring charge whose next one falls in this month is a payment that will leave.
    All three are something with a date in this month.

    THE DUE DAY IS WHAT MAKES HER SENTENCE WORK AT ALL (designer, 10 September 2026): without it,
    she wrote, the pill can never say that the rent falls due this month and is still empty, so that
    half of it stays silent for good. Rent is a `monthly` target, and until the column existed the
    clause could only ever fire for the two DATED kinds -- the two a household uses least. Naming a
    day is the reader's own way of saying "this one is a bill", which is why an envelope without one
    stays out of the sentence rather than being guessed into it.

    EMPTY IS MEASURED AFTER THE RUN, not before: the figure is what the envelope will hold once
    this plan is posted, so an envelope the run filled is not reported as left behind. Zero or
    below in whole minor units of the base is empty (#1849).

    IT RETURNS THE FIRST IN BOARD ORDER rather than the nearest date, and that is deliberate: the
    sentence names ONE envelope as an example of a state, and picking it by a second sort would put
    a hidden ordering next to the visible one she just made the reader's own.
    """
    first, last = month_bounds(month_key)
    zero = Money(Decimal(0), base)
    for row in rows:
        category_id = row.category.id
        held = available.get(category_id, zero)
        # Above zero in minor units is not empty (#1849); a withheld balance holds nothing known.
        if held is not None and (held + granted.get(category_id, zero)).amount > 0:
            continue
        target_date = row.category.target_date
        # A `yearly` date is a DAY OF THE YEAR (`months_to_target(recurring=True)` rolls a date
        # gone by forward whole years), so it falls due in its month every year from the one typed
        # on, not in that one year only (#2825, TIME-7). A `byDate` date is a deadline: its month.
        due_by_target = target_date is not None and (
            (row.category.target_type == "byDate" and first <= target_date < last)
            or (
                row.category.target_type == "yearly"
                and target_date.month == first.month
                and target_date.year <= first.year
            )
        )
        # NO CALENDAR CHECK ON THE DAY, and that is not an oversight: a monthly target falls due in
        # every month, so "does this month hold it" is always yes. Day 31 in a 30-day month is the
        # only edge, and a bill dated on a day the month does not have is taken on the last one --
        # inside the month either way. What the column decides is WHETHER this envelope is a dated
        # charge at all, not which month it lands in.
        due_by_day = (
            row.category.target_type in DUE_DAY_TARGET_TYPES and row.category.target_due_day is not None
        )
        charges = planned.get(category_id)
        next_date = getattr(charges, "next_date", None)
        due_by_charge = next_date is not None and first <= next_date < last
        if due_by_target or due_by_day or due_by_charge:
            return row
    return None


async def apply_auto_assign(
    db: AsyncSession,
    *,
    month_key: str,
    strategy: str,
    category_ids: list[str] | None = None,
) -> AutoAssignPlan:
    """Run one of her eight actions, through the same posting path a hand-typed change uses."""
    plan = await plan_auto_assign(
        db, month_key=month_key, strategy=strategy, category_ids=category_ids
    )
    normalized = normalize_month_key(month_key)
    rows = {row.category.id: row for row in await get_month_envelopes(db, normalized)}
    base = await fx.get_base_currency(db)
    for category_id, becomes in plan.amounts.items():
        row = rows.get(category_id)
        if row is None:
            continue
        # The move in whole minor units of the base (#1849); nothing to post where it is zero.
        delta = becomes - assigned_in_base(row.envelope, base)
        if delta.amount == 0:
            continue
        # THROUGH `apply_manual_change`, not by assignment: an auto-assign is a posting like any
        # other, so the month's ledger reads the same whether a figure was typed or chosen from a
        # menu — and the undo that R14 puts on it has something to reverse.
        await apply_manual_change(
            db,
            month_key=normalized,
            category_id=category_id,
            amount=delta,
            posting_type="adjust",
            notes=f"auto-assign: {strategy}",
        )
    return plan


async def month_closed_on(db: AsyncSession, month_key: str) -> date | None:
    """The local calendar day a month was closed on, or None while it is still open.

    WHY THIS IS DERIVED AND NOT STORED. Nothing writes "when was this closed" — the designer's §2
    kicker asks for it ("afgesloten op 1 september") and until now the clause simply dropped out.
    A column would need a migration for a fact the ledger already carries: the close writes one
    `close` posting per envelope, and `posted_at` is when it wrote them.

    A REOPEN TAKES THEM WITH IT, which is the whole reason this is honest rather than merely cheap.
    `reopen_month` removes the close's three postings by their deterministic source ids, so a month
    that was closed and reopened has no close postings and reads as open here — the same answer its
    envelopes give. A re-close writes new ones and this moves to the new day.

    `posting_type == "close"` and not merely the source: an envelope in THIS month also carries the
    `rollover_in` that the PREVIOUS month's close wrote onto it, and that posting is `month_close`
    too. Reading it would date every month by the close of the one before it.

    THE EARLIEST OF THEM, converted through `local_date_of`. The column is naive UTC
    (`server_default=func.now()`), and a close run at 00:30 on the 1st in Amsterdam is 22:30 on the
    last day of the previous month in UTC — a bare `.date()` would print the day before the one the
    reader lived through.
    """
    normalized = normalize_month_key(month_key)
    stamp = (
        await db.execute(
            select(BudgetEnvelopePosting.posted_at)
            .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
            .where(
                BudgetEnvelope.month_key == normalized,
                BudgetEnvelopePosting.source_type == "month_close",
                BudgetEnvelopePosting.posting_type == "close",
            )
            .order_by(BudgetEnvelopePosting.posted_at.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return None if stamp is None else local_date_of(stamp)


@dataclass(frozen=True)
class SpendCurrencies:
    foreign: tuple[str, ...]
    without_rate: tuple[str, ...]


async def month_spend_currencies(
    db: AsyncSession, month_key: str, *, conversion: Conversion | None = None
) -> SpendCurrencies:
    """The codes a month spends in besides the base, and those of them without a rate (#2186)."""
    conversion = conversion or await exact_figures.conversion(db)
    period_from, period_to_exclusive = month_bounds(normalize_month_key(month_key))
    month_codes = await db.execute(
        select(Transaction.currency)
        .where(
            Transaction.booking_date >= period_from,
            Transaction.booking_date < period_to_exclusive,
            *_cashflow_spend_filters(categories_per_part=True),
        )
        .distinct()
    )
    codes = {(code or conversion.base).upper() for (code,) in month_codes.all()}
    foreign = tuple(sorted(codes - {conversion.base}))
    return SpendCurrencies(
        foreign=foreign,
        without_rate=tuple(code for code in foreign if not converts_to_base(code, *conversion)),
    )


async def close_month(
    db: AsyncSession,
    *,
    month_key: str,
    carry_deficit: bool,
) -> CloseMonthResult:
    normalized = normalize_month_key(month_key)

    """An OLDER OPEN MONTH MAKES THIS IMPOSSIBLE, rather than merely inadvisable.

    Closing out of order does not fail loudly — it loses money quietly. The rollover is credited
    to the next month only while that month is still `open` (see the `status == "open"` test
    further down), but the `rollover_out` posting is written and counted in `rolled_over_total`
    either way. So closing M-1 before M-2 leaves M-2's surplus credited nowhere while the API
    reports it as transferred.

    Ordering was previously a convention, and a convention is a second way of doing it. There is
    now one way: a month refuses to close while an older one is open, and the caller is told
    which. `history_health` turns that into the notice the reader acts on.
    """
    # NOT WHILE IT RUNS (#1978): its spend is still arriving, so its rollover would not be final.
    if normalized >= month_key_for_date(today_local()):
        raise MonthCloseRefused(
            f"{normalized} has not ended yet; a month closes once it is over",
            reason="not_ended",
            month=normalized,
        )
    oldest_open = await oldest_open_month(db)
    if oldest_open is not None and oldest_open < normalized:
        raise MonthCloseRefused(
            f"{oldest_open} is still open; close it first — closing {normalized} now would "
            f"credit its rollover to a month that no longer accepts it",
            reason="older_open",
            month=oldest_open,
        )

    # THE CLOSE WRITES NO PLAN (#1643, #1655). It closes every row of the month (#1659, #2186); the
    # plan of a month nobody changed is written by `record_the_month_that_ended`, committed on its
    # own first. The one row it may write is next month's, while that month runs.
    preview = await preview_month_close(db, month_key=normalized, carry_deficit=carry_deficit)
    next_month_key = preview.next_month_key
    rows_result = await db.execute(
        select(BudgetEnvelope, Category)
        .join(Category, Category.id == BudgetEnvelope.category_id)
        .where(BudgetEnvelope.month_key == normalized)
    )
    row_map = {
        envelope.id: EnvelopeRow(envelope=envelope, category=category)
        for envelope, category in rows_result.all()
    }

    # REFUSE RATHER THAN DISCLOSE (#166): the rollover writes next month's opening balance, so a
    # 1:1-valued foreign amount would become the figure every later month builds on. The month
    # stays open and closes once a rate is loaded. ONLY WHAT THIS CLOSE FOLDS (#1626): this month's
    # spend in each open envelope the board folds, asked again because `ensure_month_envelopes`
    # keeps a stored spend rather than write a NaN, over the same list so each branch is the one
    # its stored spend was computed over. A row the board does not fold is taken as it stands and
    # converts nothing (#1659, #2186).
    folded = [item for item in preview.items if item.folded]
    open_ids = {item.category_id for item in folded if item.status == "open"}
    conversion = await exact_figures.conversion(db)
    spend = await _sum_spending_for_month_in_base(
        db, normalized, [item.category_id for item in folded], *conversion
    )
    if any(value is None for cid, value in spend.items() if cid in open_ids):
        # The month's codes without a rate NAME the refusal; they do not decide it. The envelope's
        # own code is always among them, and a code the close did not need may stand beside it.
        missing = (await month_spend_currencies(db, normalized, conversion=conversion)).without_rate
        raise MonthCloseRefused(
            f"No rate from {', '.join(missing)} into {conversion.base}; month not "
            "closed — closing would carry a 1:1 estimate into next month's opening balance",
            reason="no_rate",
            currencies=missing,
        )

    # ONLY A ROW STILL OPEN, AND ALL OF THEM, OR NONE (#2186): a close racing another process --
    # the command-line script -- wrote a second set of postings, which carry no unique source id.
    to_close = [
        item.envelope_id
        for item in preview.items
        if item.envelope_id in row_map and row_map[item.envelope_id].envelope.status != "closed"
    ]
    if to_close:
        changed = cast(
            CursorResult[Any],
            await db.execute(
                update(BudgetEnvelope)
                .where(BudgetEnvelope.id.in_(to_close), BudgetEnvelope.status == "open")
                .values(status="closed")
                .execution_options(synchronize_session=False)
            ),
        ).rowcount
        if changed < len(to_close):
            shortfall = len(to_close) - changed
            raise MonthCloseRefused(
                f"{shortfall} row(s) of {normalized} were closed by another close while this one "
                "ran; it stops rather than post them twice",
                reason="left_open",
                count=shortfall,
            )

    # NEXT MONTH'S ROW IS WRITTEN ONLY WHILE THAT MONTH RUNS (#1655): a new row is seeded from
    # today's plan, that month's own only while it is the month we are in. A month without a row is
    # otherwise left alone: the board draws it from the standing plan, the carry into it the walk's.
    next_rows = {
        envelope.category_id: envelope
        for envelope in (
            await db.execute(select(BudgetEnvelope).where(BudgetEnvelope.month_key == next_month_key))
        ).scalars().all()
    }
    next_is_running = next_month_key == month_key_for_date(today_local())

    base = conversion.base
    closed_count = 0
    already_closed_count = 0
    rolled_over_total = Money(Decimal(0), base)
    rolled_entries: list[tuple[str, str, Money]] = []

    for item in preview.items:
        row = row_map.get(item.envelope_id)
        if row is None:
            continue

        envelope = row.envelope
        category = row.category
        if envelope.status == "closed":
            already_closed_count += 1
            continue

        _set(envelope, "rollover_out", item.rollover_out)
        _set(envelope, "closing_balance", item.closing_balance)
        envelope.status = "closed"
        closed_count += 1

        _add_posting(
            db,
            envelope_id=envelope.id,
            posting_type="close",
            amount=item.closing_balance,
            source_type="month_close",
            source_id=f"{normalized}:{category.id}:close",
            notes="Month closed.",
        )

        if to_minor(item.rollover_out):
            rolled_over_total += item.rollover_out
            rolled_entries.append((category.id, category.name, item.rollover_out))
            _add_posting(
                db,
                envelope_id=envelope.id,
                posting_type="rollover_out",
                amount=item.rollover_out,
                source_type="month_close",
                source_id=f"{normalized}:{category.id}:rollover_out",
                notes="Carry to next month envelope.",
            )

            next_envelope = next_rows.get(category.id)
            # An archived or put-aside category's carry reaches only a row it has (#1659).
            if (
                next_envelope is None
                and next_is_running
                and not category.is_archived
                and not category.is_hidden_from_budgets
            ):
                next_envelope = await _get_or_create_envelope_for_category(
                    db,
                    month_key=next_month_key,
                    category=category,
                    apply_prev_rollover=False,
                )
            if next_envelope is not None and next_envelope.status == "open":
                for name in ("opening_balance", "rollover_in"):
                    _set(next_envelope, name, _column(next_envelope, name, base) + item.rollover_out)
                _settle_closing(next_envelope, base)
                _add_posting(
                    db,
                    envelope_id=next_envelope.id,
                    posting_type="rollover_in",
                    amount=item.rollover_out,
                    source_type="month_close",
                    source_id=f"{normalized}:{category.id}:rollover_in:{next_month_key}",
                    notes="Carry-in from previous closed month.",
                )

    await db.flush()
    # A HALF-CLOSED MONTH IS NO CLOSE (#2186): it held every later month back while this returned.
    left = (
        await db.execute(
            select(func.count())
            .select_from(BudgetEnvelope)
            .where(BudgetEnvelope.month_key == normalized, BudgetEnvelope.status == "open")
        )
    ).scalar_one()
    if left:
        raise MonthCloseRefused(
            f"its close leaves {left} row(s) open that it does not reach", reason="left_open", count=left
        )
    return CloseMonthResult(
        month_key=normalized,
        next_month_key=next_month_key,
        closed_count=closed_count,
        already_closed_count=already_closed_count,
        rolled_over_total=rolled_over_total,
        rolled_entries=rolled_entries,
    )


#: The scheduled close's carry, so a month the sweep closes ends as it would on the 1st.
SWEEP_CARRY_DEFICIT = True


@dataclass(frozen=True)
class MonthClose:
    """One past month, and what its close did: ``refusal`` in words (codes and counts, never an
    amount or a name) with its ``reason`` and ``currencies``, or None when it closed."""

    month_key: str
    #: The open rows its close takes: the ones its preview counts.
    rows: int
    refusal: str | None
    reason: MonthCloseReason | None = None
    currencies: tuple[str, ...] = ()


async def past_open_months(db: AsyncSession) -> list[str]:
    """The months before this one that still hold an open row, oldest first."""
    from app.services import history_health

    return [cost.month_key for cost in await history_health.unclosed_past_months(db)]


async def close_months_oldest_first(
    db: AsyncSession, months: Sequence[str], *, commit: bool
) -> list[MonthClose]:
    """Close ``months`` oldest first through `close_month`, up to the first that does not close;
    each month after it is counted and said to wait behind it (#2186).

    A MONTH WHOSE PLAN IS NOT RECORDED is left out: the scheduled close records it, then closes it,
    and closed first it would get open rows from the recording afterwards. With ``commit`` each
    month that closes is committed on its own and one that refuses is rolled back. Without, nothing
    is committed and the caller rolls the whole sweep back.
    """
    pending = set(await unrecorded_months(db))
    outcomes: list[MonthClose] = []
    stuck: str | None = None
    for month in sorted(m for m in months if m not in pending):
        preview = await preview_month_close(db, month_key=month, carry_deficit=SWEEP_CARRY_DEFICIT)
        rows = sum(1 for item in preview.items if item.status == "open")
        if stuck is not None:
            outcomes.append(MonthClose(month, rows, f"{stuck} stays open before it", "older_open"))
            continue
        try:
            await close_month(db, month_key=month, carry_deficit=SWEEP_CARRY_DEFICIT)
        except ValueError as why:
            stuck = month
            if commit:
                await db.rollback()
            typed = why if isinstance(why, MonthCloseRefused) else None
            outcomes.append(
                MonthClose(
                    month, rows, str(why), typed.reason if typed else None, typed.currencies if typed else ()
                )
            )
            continue
        if commit:
            await db.commit()
        outcomes.append(MonthClose(month, rows, None))
    return outcomes
