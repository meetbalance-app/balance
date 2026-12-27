"""What every envelope holds when no month is ever closed — and what is left over (B2).

THE BOARD READS THIS MODULE NOW. It was written for B1 as a measurement beside the stored figures,
and `compare_with_stored` still is one: the close keeps running and keeps writing its six columns,
and nothing reads them any more. That is the whole of B2 — the close became *demonstrably*
redundant instead of probably redundant, and B3 deletes it.

THE DERIVATION, and what it deliberately does not look at::

    opening(M)   = max(available(M-1), 0)  # and 0.0 for the first month the category has a row
    available(M) = opening(M) + budgeted(M) - spent(M)

A SURPLUS ROLLS; A SHORTFALL DOES NOT — the owner's decision of 9 September 2026.
The month it happened keeps its red; only the carry is floored, so nothing is rewritten. The reason
is the pool: Ready to assign is a stock (`accounts_total - sum(available)`), so a negative available
lifts the pool by money that has already left the account. See `derive_available_series_in_base`
for the whole of it.

It reads `budgeted_amount` (the reader assigned it; there is nothing to derive it from) and folds
`spent` from the transactions through the SAME definition the board uses. It reads NONE of
`status`, `opening_balance`, `rollover_in`, `rollover_out`, `rollover_enabled` or the carry-over
cap — the six things the close writes. That is the whole point: a derivation that consulted the
stored carry would agree with it by construction and would prove nothing.

THREE CHOICES IN HERE WERE CHOICES, not deductions, and B2 settled them:

* **The series starts at the first month the category has an envelope row, with an opening of
  zero.** Balance has no "budget start date", so there is no other anchor available. A category
  budgeted since May with spending going back to 2023 must not open in May at minus four years of
  groceries — that would be arithmetic, not a balance anyone recognises. KEPT.
* **A month with no envelope row is worth ZERO, and the app stopped writing one into a past
  month.** Both halves are one decision, because a running balance is only stable while the reader
  and the writer agree about an empty month.

  NOT THE STANDING PLAN: a missing month carrying `Category.monthly_budget` let one stray envelope
  row decades back carry a full budget through every month since, hundreds of thousands of euros
  and more months than `MAX_DERIVED_MONTHS` allows. A rule that can invent that from one stray row
  is not a rule, whatever the reasoning behind it.

  ZERO CANNOT INVENT MONEY, which is the property that matters on this path: nothing assigns on a
  reader's behalf, and a month they never opened holds nothing.

  **THE DEFECT THIS LEFT STANDING IS CLOSED (#1607, #1643).** The other half of the stability
  argument was to stop `ensure_month_envelopes` writing `Category.monthly_budget` into a month on
  a read. B2 did not. Paging back to a month BEFORE a category's first envelope row materialised
  one, which moved that category's anchor backwards and raised every later balance, for good
  (#1607); a past month AFTER the anchor with no row of its own got the plan written into it and
  so into every month after it, and a category with no row at all got its first one wherever it
  was read first (#1643). A figure that moves because it was READ is exactly what a running
  balance may not do. A read now writes no envelope row in any month: the board draws a month
  without one from the standing plan and stores nothing.

  WHO WRITES THE PLAN INSTEAD (#1643). The reader's own change writes its month's row. A month
  nobody changed is RECORDED once it has ended (`record_the_month_that_ended`, which the scheduled
  close runs first and apart from the close), and a row in `app_settings` says how far the
  recording has come; its first run on a database writes nothing, so a reader's first budgets
  never land in the month before them. Until a month is recorded the walk counts its standing
  plan -- the month we are in, and every month the recording has not reached: the one that just
  ended until it runs, and any it missed (#1655); never more than a year back, so no marker left
  behind can make it count fifty years -- which is what lets next month's opening count what this
  month's plan leaves, and what makes the recording move no figure. A month AHEAD without its row
  counts the standing plan too (#2748), up to `PLAN_AHEAD_MONTHS`, as the board draws it.

  AND THE WALK ONLY VISITS MONTHS THAT CARRY SOMETHING. With an empty month worth zero, a month
  with no row and no spend cannot change the running total, so skipping it is exact rather than an
  approximation — and it is what turns hundreds of queries into six.
* **An unconvertible currency poisons the rest of the series, on purpose.**
  `_sum_spending_by_month_in_base` withholds (None) a month whose currency has no rate, and that is
  carried forward rather than absorbed: under a running balance, a month whose spend is unknown
  makes every LATER month unknown too, and
  that is the true statement. `compare_with_stored` names it rather than reporting it as a
  difference (`check_nan_absorbers.py` forbids the zero that would hide it).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.services import exact_figures

# The private helpers are imported rather than restated, and that is the point of importing them:
# a second definition of "spend" here would be a second answer to a question the board has already
# answered, and the two would drift the first time either changed (`main.py` imports a private
# helper from `system.py` for the same reason). What this module must not reuse is the CARRY.
from app.services.budget_envelopes import (
    _sum_spending_by_month_in_base,
    _without_budgeted_descendants,
    board_subtrees,
    month_bounds,
    month_key_for_date,
    months_the_plan_stands_in,
    normalize_month_key,
    shift_month_key,
    unrecorded_months,
)
from app.services.exact_figures import Conversion

#: The *tracking* accounts, the kinds that are never budget money: an investment account holds
#: value, not money you assign this month, and a loan or mortgage account holds money OWED — the
#: debt kind of #1021, which the sync seeds for LOAN/MGLD/ODFT and which this set missed, so Ready
#: to assign fell by a whole mortgage on an install that linked one (#1333). Balance has no
#: budget/tracking flag of its own, and the kind is the nearest thing it does have. `savings`,
#: `checking` and `card` all stay in.
TRACKING_KINDS = ("broker", "debt")

#: A span longer than this is a caller mistake rather than a long history — the walk folds every
#: month it visits, so a bad `first_month` would otherwise sit there folding spend for centuries.
MAX_DERIVED_MONTHS = 600

#: How far past the month we are in the walk counts the standing plan in a month without its row
#: (#2748): five years, so the months it adds stay far below `MAX_DERIVED_MONTHS` beside a long
#: history. A month further ahead counts 0 in the walk; the board still draws the plan in the
#: month it shows, as it did for every month ahead before #2748.
PLAN_AHEAD_MONTHS = 60


@dataclass(frozen=True)
class DerivedMonthInBase:
    """One category-month as a continuous rollover would have it, exact, in the installation's base
    (#1849). No status, no rollover columns. None is a withheld figure (a currency without a quote,
    or a stored row without its minor-unit twin), never a zero; it withholds `available` and every
    month after it.

    `opening_balance + budgeted_amount - spent_amount == available` holds exactly whenever all four
    are answered: the walk adds and subtracts whole minor units and rounds nothing."""

    month_key: str
    category_id: str
    opening_balance: Money | None
    budgeted_amount: Money | None
    spent_amount: Money | None
    available: Money | None
    #: No envelope row, and counted at the standing plan: a month whose plan is not recorded yet
    #: (#1643). The plan is already in `budgeted_amount` and `available`.
    from_plan: bool = False


def _floored(figure: Money | None) -> Money | None:
    """`floor_money` on an exact figure: a shortfall carries as zero, a withheld figure stays
    withheld."""
    if figure is None or figure.amount >= 0:
        return figure
    return Money(Decimal(0), figure.currency)


def _less(left: Money | None, right: Money | None) -> Money | None:
    return None if left is None or right is None else left - right


@dataclass(frozen=True)
class Divergence:
    """One category-month where the stored figures and the derived ones disagree.

    ``reasons`` names the rules of the stored model that account for the gap. An EMPTY tuple with a
    non-zero gap is the finding this whole module exists to surface: a difference no rule explains.
    """

    month_key: str
    category_id: str
    category_name: str
    stored_opening: Money | None
    derived_opening: Money | None
    stored_budgeted: Money | None
    derived_budgeted: Money | None
    stored_spent: Money | None
    derived_spent: Money | None
    stored_available: Money | None
    derived_available: Money | None
    reasons: tuple[str, ...]
    #: The base the figures are in (#1849): the gaps are exact differences in its minor units.
    currency: str

    @property
    def opening_gap(self) -> Money | None:
        return _less(self.stored_opening, self.derived_opening)

    @property
    def spend_gap(self) -> Money | None:
        return _less(self.stored_spent, self.derived_spent)

    @property
    def available_gap(self) -> Money | None:
        return _less(self.stored_available, self.derived_available)

    @property
    def decomposes(self) -> bool:
        """``available_gap == opening_gap - spend_gap``, exactly, in whole minor units (#1849). A
        withheld figure decomposes nothing.

        Both sides read the SAME `budgeted_amount` — the stored row where there is one, and zero
        where there is not — so the identity is exact and there is no third cause a difference
        could have. It is a property rather than a comment because it is what makes "these reasons
        cover it" a claim instead of a hope: a divergence that does not decompose has a cause
        neither reason names.

        IT BRIEFLY TOOK A THIRD TERM, while a missing month was read as the standing plan and the
        two sides could disagree about the budget. That reading is gone (see the module docstring)
        and so is the term; `stored_budgeted` and `derived_budgeted` stay on the record, because a
        divergence that fails this check is read by a human who will want them.
        """
        return _same(self.available_gap, _less(self.opening_gap, self.spend_gap))


def _same(left: Money | None, right: Money | None) -> bool:
    """The two figures are equal in whole minor units of the base (#1849); a withheld one (None) is
    equal to nothing."""
    return left is not None and right is not None and to_minor(left) == to_minor(right)


def month_range(first_month: str, last_month: str) -> list[str]:
    """Every month key from ``first_month`` through ``last_month`` inclusive, ascending."""
    current = normalize_month_key(first_month)
    stop = normalize_month_key(last_month)
    if current > stop:
        return []
    months: list[str] = []
    while current <= stop:
        months.append(current)
        if len(months) > MAX_DERIVED_MONTHS:
            raise ValueError(
                f"{first_month}..{last_month} spans more than {MAX_DERIVED_MONTHS} months; "
                "that is a caller mistake, not a history"
            )
        current = shift_month_key(current, 1)
    return months


async def derive_available_series_in_base(
    db: AsyncSession,
    *,
    category_ids: Sequence[str],
    first_month: str,
    last_month: str,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    anchors: Mapping[str, str] | None = None,
    read_months: Sequence[str] = (),
    plans: Mapping[str, Money | None] | None = None,
    plan_months: Sequence[str] = (),
) -> dict[str, list[DerivedMonthInBase]]:
    """The running balance per category over a contiguous month span, ascending, exact and in the
    base (#1849): the assigned amounts from their minor-unit twins, the spend per currency
    converted once (`_sum_spending_by_month_in_base`), the walk in whole minor units.

    ONLY THE MONTHS THAT CARRY SOMETHING ARE VISITED, plus ``last_month`` itself. An empty month
    is worth zero on both terms, so it cannot move a running total and skipping it is exact — and
    the span between a stray old row and today is not hypothetical: the screenshot database holds
    eleven envelope rows dated 1974-02, which is 620 calendar months and one query each.
    The cap is therefore on months that HOLD something rather than on the calendar distance between
    the first and the last: 1974 to today is 620 calendar months and six real ones.

    ``anchors`` says where each category's balance STARTS -- months before its anchor are not
    emitted at all. THE ANCHOR IS PER CATEGORY AND HAS TO BE, which the demo dataset proved rather
    than the design: with one anchor for the whole board, a category the app has never made an
    envelope for (Rent, on that seed) began accumulating from another category's first month and
    arrived at minus seven months of rent -- a figure no reading of the data supports. Without
    ``anchors`` every category starts at ``first_month``.

    ``read_months`` are months a caller reads besides ``last_month``, each within the span: one
    walk answering for every month of a period (#1532, `derived_months_for_categories`). Each is
    visited, and a category whose anchor is later than one of them gets a row there ON ITS OWN --
    opening at zero, the month's own budget and spend, and nothing carried out of it. That is the
    row the walk to that month alone gives it, since there its anchor is the month itself.

    ``plans`` are standing budgets by category, counted in each of ``plan_months`` where that
    category has no envelope row, and marked `from_plan`: the months whose plan is not recorded yet
    (#1643) and the months ahead (#2748, `derived_months_for_categories`). Anywhere else a month
    without a row is worth zero.
    """
    wanted = list(dict.fromkeys(category_ids))
    first = normalize_month_key(first_month)
    last = normalize_month_key(last_month)
    if not wanted or first > last:
        return {}
    asked = {normalize_month_key(month) for month in read_months}
    if any(month < first or month > last for month in asked):
        raise ValueError(f"read_months must lie within {first}..{last}")

    budgeted_rows = (
        await db.execute(
            select(
                BudgetEnvelope.month_key,
                BudgetEnvelope.category_id,
                BudgetEnvelope.budgeted_amount_minor,
            ).where(
                BudgetEnvelope.category_id.in_(wanted),
                BudgetEnvelope.month_key >= first,
                BudgetEnvelope.month_key <= last,
            )
        )
    ).all()
    # The stored amount's twin, in whole minor units of the base (#1847); a row without one is
    # withheld, never read as zero.
    budgeted: dict[tuple[str, str], Money | None] = {
        (m, c): None if minor is None else from_minor(minor, base) for m, c, minor in budgeted_rows
    }
    # A MONTH WHOSE PLAN IS NOT RECORDED YET COUNTS IT (#1643), where the category has no row there.
    planned: set[tuple[str, str]] = set()
    for month in (m for m in plan_months if first <= m <= last):
        for category_id, amount in (plans or {}).items():
            if category_id in wanted and (month, category_id) not in budgeted:
                budgeted[(month, category_id)] = amount
                planned.add((month, category_id))

    # THE SPEND OF EVERY MONTH IN THE SPAN AT ONCE (#1532): the booking month is a column of the
    # split-aware sum, so the span costs the same statements for three months or three years. The
    # category tree once for the whole walk, not once per month.
    subtrees = await board_subtrees(db, wanted)
    spend_by_month = await _sum_spending_by_month_in_base(
        db, first, last, wanted, base, quotes, coin_prices, subtrees=subtrees
    )

    # THE MONTHS THAT CAN MOVE A BALANCE: the ones holding an envelope row, the ones holding spend,
    # and the ones being asked about. A month with neither contributes 0 + 0 to a running total, so
    # it is not visited at all -- which is the difference between six months and 620 on a tree
    # carrying one stray ancient row.
    #
    # A MONTH HOLDS SPEND WHEN THE SUM FOUND A COUNTED ROW IN IT, whatever its category, and that is
    # the difference between a superset and a wrong answer. The sum is SPLIT-AWARE: a payment filed
    # under one category can send part of itself to a budgeted one, and those parts live inside a
    # JSON column no `IN (...)` reaches. A month whose rows all fold into other envelopes is visited
    # for nothing and moves nothing. NO SIGN FILTER EITHER, since spend is net: a month holding only
    # a refund moves the running balance too, and a walk that skipped it would carry the wrong
    # opening.
    months = sorted({month for month, _ in budgeted} | set(spend_by_month) | {last, *asked})
    if len(months) > MAX_DERIVED_MONTHS:
        raise ValueError(
            f"{first}..{last} carries more than {MAX_DERIVED_MONTHS} months that hold something; "
            "that is a caller mistake, not a history"
        )
    spent = {
        (month, category_id): total
        for month, folded in spend_by_month.items()
        for category_id, total in folded.items()
    }

    zero = Money(Decimal(0), base)
    series: dict[str, list[DerivedMonthInBase]] = {}
    for category_id in wanted:
        anchor = (anchors or {}).get(category_id, months[0])
        running: Money | None = zero
        rows: list[DerivedMonthInBase] = []
        for month in months:
            # BEFORE ITS ANCHOR a category is read only in a month the caller asked for, and there
            # on its own (#1532): `running` is still zero, and the month moves nothing below.
            if month < anchor and month not in asked:
                continue
            month_budgeted = budgeted.get((month, category_id), zero)
            month_spent = spent.get((month, category_id), zero)
            # A withheld spend must reach `available` and every month after it — see the module
            # docstring. Whole minor units added and taken off: nothing here rounds.
            opening = running
            available = _less(
                None if opening is None or month_budgeted is None else opening + month_budgeted,
                month_spent,
            )
            rows.append(
                DerivedMonthInBase(
                    month_key=month,
                    category_id=category_id,
                    opening_balance=opening,
                    budgeted_amount=month_budgeted,
                    spent_amount=month_spent,
                    available=available,
                    from_plan=(month, category_id) in planned,
                )
            )
            # A SURPLUS ROLLS; A SHORTFALL DOES NOT — owner's decision of 9 September 2026: in the
            # new month the envelope shows zero, and the shortfall is taken off Ready to assign.
            #
            # IT IS NOT A PREFERENCE, it is what keeps the pool honest. Ready to assign is a stock
            # since B2 — `accounts_total - sum(available)` — so an envelope sitting at -200 makes
            # that sum 200 lower and the pool 200 HIGHER. The money has already left the account
            # and the pool offers it again; assign it and the envelope stays red for ever while the
            # identity still balances. Flooring here raises the sum by the same 200 and drops the
            # pool by it, which is where a shortfall belongs: with the plan, not with next month's
            # groceries.
            #
            # THE MONTH IT HAPPENED KEEPS ITS RED. Only `running` is floored, never the row, so
            # January still answers -200 and February opens clean. Nothing is rewritten.
            #
            # `_floored`, NOT a zero — a withheld balance must stay withheld and reach every month
            # after it, as `floor_money` keeps a NaN on the float view.
            if month >= anchor:
                running = _floored(available)
        series[category_id] = rows
    return series


async def board_categories(db: AsyncSession) -> list[Category]:
    """The categories the Budgets board shows — the same four conditions `ensure_month_envelopes`
    applies, so a comparison is made against the rows a reader can actually see."""
    result = await db.execute(
        select(Category)
        .where(
            Category.monthly_budget > 0,
            Category.is_archived.is_(False),
            Category.is_hidden_from_budgets.is_(False),
        )
        .order_by(Category.name.asc())
    )
    return _without_budgeted_descendants(list(result.scalars().all()))


async def first_envelope_months(
    db: AsyncSession, category_ids: Sequence[str]
) -> dict[str, str]:
    """The earliest month EACH category has an envelope row for — where its own series starts.

    A category absent from the result has never had a row at all. There is nothing to run a
    balance forward from, so the caller anchors it at the month being asked about: what it shows
    is then this month's spend against this month's assignment, which is the true statement about
    a category the app has never budgeted.
    """
    wanted = list(dict.fromkeys(category_ids))
    if not wanted:
        return {}
    rows = (
        await db.execute(
            select(BudgetEnvelope.category_id, func.min(BudgetEnvelope.month_key))
            .where(BudgetEnvelope.category_id.in_(wanted))
            .group_by(BudgetEnvelope.category_id)
        )
    ).all()
    return {str(category_id): str(month) for category_id, month in rows if month is not None}


# THE ROW RULE THE DESIGNER SET ON 20 SEPTEMBER 2026 (#1257), in the Dutch she wrote it in — kept
# beside the code that carries it out, one sentence per line, so a reader can hold the code against
# her words (a comment rather than a docstring, because the English-only gate reads a quotation in
# a docstring as prose):
#
#   "Een categorie krijgt een rij als ze door de wandeling komt of als ze beschikbaar ≠ 0 heeft."
#   "Gearchiveerd en verborgen blijven uitgesloten."
#   "Een envelop zonder begroting die nog geld houdt, is een envelop."
async def holding_candidates(db: AsyncSession, budgeted: Sequence[Category]) -> list[Category]:
    """Categories that are NOT budgeted and may still hold money — the second half of the row rule.

    The rule itself is quoted in the comment above this function.

    The case it exists for: a parent whose budget moved to its child. It is not archived, not
    hidden, still choosable, still receives transactions — a full holder — and fell off the board
    on one condition, `monthly_budget > 0`. Its row disappeared and its balance with it, the same
    fault as the phantom zeros of an archived row but worse, because this envelope is alive.

    What can hold money is what has ever had an envelope row: a category the app never budgeted
    has nothing to run a balance from. Archived and hidden stay out whatever they hold — archiving
    gives the balance back to Ready to assign (the dialog says so), hiding keeps it on the
    `hidden` line. Under a budgeted parent the branch fold already carries the spend of the child, so
    such a child is not a row of its own here either, the same one-level rule as
    `_without_budgeted_descendants`. Whether a candidate actually holds anything is for the walk to
    say, in `derived_board`.
    """
    budgeted_ids = {c.id for c in budgeted}
    result = await db.execute(
        select(Category)
        .where(
            # nan-ok: monthly_budget is NOT NULL with default 0, which this app reads as "unbudgeted".
            Category.monthly_budget <= 0,
            Category.is_archived.is_(False),
            Category.is_hidden_from_budgets.is_(False),
            Category.id.in_(select(BudgetEnvelope.category_id).distinct()),
        )
        .order_by(Category.name.asc())
    )
    return [c for c in result.scalars().all() if c.parent_id not in budgeted_ids]


def holds_money(month: DerivedMonthInBase, base: str) -> bool:
    """``available ≠ 0`` as the rule means it: a red envelope holds a shortfall, a withheld
    balance holds something nobody can yet count — both are rows. Only a balance that is
    measured AND zero, in whole minor units of the base (#1849), is nothing."""
    return not _same(month.available, Money(Decimal(0), base))


def is_an_envelope_this_month(category: Category, month: DerivedMonthInBase, base: str) -> bool:
    """The second half of the row rule for a category the four conditions do not admit.

    Without a budget is read as the board reads it: an envelope is budgeted this month when the
    standing plan says so (`monthly_budget`, the walk's own condition), when the reader assigned
    it money this month (the row's `budgeted_amount` — assigned and spent in full is still this
    month's plan, and its spend belongs on the board), or when it carries a target (a target is a
    plan for the month whether or not a euro has been found for it yet — `month_cost` and the
    fourth gauge count it). Holding money is the rule's own clause. An envelope with none of the
    four is, this month, no envelope.
    """
    assigned = month.budgeted_amount
    return (
        holds_money(month, base)
        or (assigned is not None and to_minor(assigned) != 0)
        or category.target_type is not None
    )


async def derived_board(
    db: AsyncSession,
    *,
    month_key: str,
    conversion: Conversion | None = None,
) -> dict[str, DerivedMonthInBase]:
    """Every board row's running balance in ``month_key``, keyed by category id.

    This is the reader half of B2: `opening_balance` and `available` on the board come from here
    instead of from the columns the close writes. A category with no row of its own in this month
    is still present in the result — under a running balance there is always a figure, and zero is
    one — which is why the caller can index it by category rather than having to handle a miss.

    THE WALK DECIDES THE ROWS (#1257). What comes back is exactly the set of categories the board
    shows this month: every budgeted category (`board_categories`, the four conditions) plus every
    unbudgeted one that is still an envelope this month (`holding_candidates`, kept by
    `is_an_envelope_this_month`: it holds money, was assigned money, or carries a target). The row
    list in `budget_envelopes.month_rows_and_walk` is filtered on these keys, so a row the walk
    does not know cannot reach the board with figures from nowhere — the fault #1257 measured:
    an archived category's row with `budgeted` from the stored row and zeros from a fallback.
    """
    normalized = normalize_month_key(month_key)
    return (await derived_boards(db, month_keys=[normalized], conversion=conversion))[normalized]


async def derived_boards(
    db: AsyncSession,
    *,
    month_keys: Sequence[str],
    conversion: Conversion | None = None,
) -> dict[str, dict[str, DerivedMonthInBase]]:
    """`derived_board` for every month in ``month_keys``, keyed by month, from ONE walk (#1532).

    THE DASHBOARD READS A PERIOD, and it asked for the board once for every month of it and once
    more for the first month's carry-in: 1 + P walks per request, each paying for its categories,
    its anchors and two to three statements for every month of history. Each month here is the
    board `derived_board` gives for it alone -- the same four conditions, the same holders, the
    same running balances (`derived_months_for_categories` says why one walk holds them all).

    ONE CONVERSION, read once where the caller has none (`exact_figures.conversion`), for this and
    every board function below (#1849): a rate typed without a quote is withheld, as in every exact
    answer.
    """
    asked = sorted({normalize_month_key(month) for month in month_keys})
    if not asked:
        return {}
    categories = await board_categories(db)
    candidates = await holding_candidates(db, categories)
    if not categories and not candidates:
        return {month: {} for month in asked}
    conversion = conversion or await exact_figures.conversion(db)
    derived = await derived_months_for_categories(
        db, [*categories, *candidates], month_keys=asked, conversion=conversion
    )
    budgeted_ids = {c.id for c in categories}
    candidate_by_id = {c.id: c for c in candidates}
    return {
        month: {
            category_id: row
            for category_id, row in derived[month].items()
            if category_id in budgeted_ids
            or is_an_envelope_this_month(candidate_by_id[category_id], row, conversion.base)
        }
        for month in asked
    }


async def board_with_standing_budgets(
    db: AsyncSession,
    *,
    month_key: str,
    conversion: Conversion | None = None,
) -> dict[str, DerivedMonthInBase]:
    """The board's rows for ``month_key``, a month without an envelope row budgeted at the standing
    ``monthly_budget`` of its category (#1334, #1335).

    ONE DEFINITION FOR EVERY READER OF A BUDGET. The walk counts 0 assigned for a category that has no
    envelope row that month -- except in a month whose plan is not recorded yet (#1643) and in a month
    ahead, up to `PLAN_AHEAD_MONTHS` (#2748), where it counts the standing budget itself; the
    dashboard's budget card and the board's own GET use the standing budget in every month ahead of
    the past, past `PLAN_AHEAD_MONTHS` too. A recorded past month without its row
    stays at 0 (#2260, `months_the_plan_stands_in`): the plan is never its realised value. The copilot, Welzijn
    and Reports read this, so they agree with the board on what a category may spend and has spent.
    """
    normalized = normalize_month_key(month_key)
    return (
        await boards_with_standing_budgets(db, month_keys=[normalized], conversion=conversion)
    )[normalized]


async def boards_with_standing_budgets(
    db: AsyncSession,
    *,
    month_keys: Sequence[str],
    conversion: Conversion | None = None,
) -> dict[str, dict[str, DerivedMonthInBase]]:
    """`board_with_standing_budgets` for every month in ``month_keys``, keyed by month (#1532): one
    walk (`derived_boards`), one read of the months that already have an envelope row and one of
    the standing budgets, however many months there are. A standing budget is read by the walk's
    rule for a plan (`exact_figures.read`)."""
    conversion = conversion or await exact_figures.conversion(db)
    boards = await derived_boards(db, month_keys=month_keys, conversion=conversion)
    board_ids = list(dict.fromkeys(category_id for board in boards.values() for category_id in board))
    if not board_ids:
        return boards
    with_row = set(
        (
            await db.execute(
                select(BudgetEnvelope.month_key, BudgetEnvelope.category_id).where(
                    BudgetEnvelope.month_key.in_(list(boards)),
                    BudgetEnvelope.category_id.in_(board_ids),
                )
            )
        ).tuples().all()
    )
    standing = (
        await db.execute(select(Category.id, Category.monthly_budget).where(Category.id.in_(board_ids)))
    ).all()
    # A recorded past month without its row keeps the walk's 0 (#2260).
    plan_stands = await months_the_plan_stands_in(db, boards)
    for category_id, monthly_budget in standing:
        amount = exact_figures.read(monthly_budget, conversion.base)
        for month_key, board in boards.items():
            month = board.get(category_id)
            # A month the walk already counts at the plan (#1643) keeps what it has.
            if (
                month is not None
                and month_key in plan_stands
                and not month.from_plan
                and (month_key, category_id) not in with_row
                and amount is not None
                and amount.amount > 0
            ):
                board[category_id] = replace(
                    month,
                    budgeted_amount=amount,
                    available=None if month.available is None else month.available + amount,
                )
    return boards


async def derived_for_categories(
    db: AsyncSession,
    categories: Sequence[Category],
    *,
    month_key: str,
    conversion: Conversion | None = None,
) -> dict[str, DerivedMonthInBase]:
    """``derived_board`` over a category list the caller already has.

    Split out because the board loads its categories anyway and `compare_with_stored` loads the
    same ones: three queries for the same rows, twice on one request, was the shape this codebase
    keeps finding under a figure that disagrees with itself.
    """
    normalized = normalize_month_key(month_key)
    by_month = await derived_months_for_categories(
        db, categories, month_keys=[normalized], conversion=conversion
    )
    return by_month[normalized]


async def derived_months_for_categories(
    db: AsyncSession,
    categories: Sequence[Category],
    *,
    month_keys: Sequence[str],
    conversion: Conversion | None = None,
) -> dict[str, dict[str, DerivedMonthInBase]]:
    """``derived_for_categories`` for every month in ``month_keys``, keyed by month, from ONE walk
    to the last of them (#1532).

    EACH MONTH IS THE ONE THE WALK TO THAT MONTH ALONE GIVES, and a single walk holds them all:

    * a category whose first envelope row is at or before a month runs from that row either way,
      and a month visited or skipped on the way moves nothing -- an empty month is worth zero --
      so its balance there is the same;
    * a category whose first row is later than a month, or that has none, is anchored AT that month
      in the walk to it alone: opening at zero, with the month's own budget and spend.
      `derive_available_series_in_base` gives it exactly that row, on its own, for a month in
      ``read_months`` before its anchor.

    `test_every_month_of_one_walk_is_the_month_read_on_its_own` holds the two to one answer.
    """
    asked = sorted({normalize_month_key(month) for month in month_keys})
    category_ids = [c.id for c in categories]
    if not category_ids or not asked:
        return {month: {} for month in asked}

    last = asked[-1]
    anchors = await first_envelope_months(db, category_ids)
    # THE STANDING PLAN OF A MONTH NOT RECORDED YET (#1643): the month we are in, and every month
    # the recording has not reached -- the one that just ended until it runs, and any it missed
    # (#1655). No read writes a row, so without this a plan nobody changed would reach the months
    # after it only once its month had ended, and next month's opening -- with the Ready to assign
    # beside it -- would offer this month's unspent plan again. Only the board's own budgeted
    # categories carry one; a holder has no plan to count.
    #
    # AND EVERY MONTH AHEAD (#2748), up to `PLAN_AHEAD_MONTHS`: it has not happened yet, so the
    # board draws it at the plan, and the walk counts it the same way -- otherwise April read 300
    # assigned and 800 available while May opened at 500, the walk having counted April at 0.
    this_month = month_key_for_date(today_local())
    ahead = [shift_month_key(this_month, step) for step in range(1, PLAN_AHEAD_MONTHS + 1)]
    plan_months = [month for month in [*await unrecorded_months(db), *ahead] if month <= last]
    base, quotes, coin_prices = conversion or await exact_figures.conversion(db)
    plans: dict[str, Money | None] = {}
    if plan_months:
        budgeted_here = [
            category
            for category in categories
            # nan-ok: monthly_budget is NOT NULL with default 0, which this app reads as "unbudgeted".
            if (category.monthly_budget or 0.0) > 0
            and not category.is_archived
            and not category.is_hidden_from_budgets
        ]
        # On the base's grid, read once by the one rule (#1849).
        plans = {
            category.id: exact_figures.read(category.monthly_budget, base)
            for category in _without_budgeted_descendants(budgeted_here)
        }
    # A category with no row anywhere, and one whose first row is in the FUTURE, both anchor at the
    # last month asked about -- or at the first month whose plan it counts: there is no earlier
    # balance to run forward, so that month is the start, and a month before it is read on its own.
    anchors = {
        category_id: min(
            anchors.get(category_id, last),
            last,
            plan_months[0] if category_id in plans else last,
        )
        for category_id in category_ids
    }
    series = await derive_available_series_in_base(
        db,
        category_ids=category_ids,
        first_month=min([*anchors.values(), asked[0]]),
        last_month=last,
        base=base,
        quotes=quotes,
        coin_prices=coin_prices,
        anchors=anchors,
        read_months=asked,
        plans=plans,
        plan_months=plan_months,
    )
    by_month: dict[str, dict[str, DerivedMonthInBase]] = {month: {} for month in asked}
    for category_id, rows in series.items():
        for row in rows:
            if row.month_key in by_month:
                by_month[row.month_key][category_id] = row
    return by_month


def stock_date(month_key: str, *, today: date) -> date:
    """The date a stock is measured on — the designer's rule of 9 September 2026.

    Her wording is quoted in Dutch in the comment above this function; in English it is that Ready
    to assign is a stock, that a stock has a date it is measured on, and that the date is today on
    the current month and the last day of the month on any other.

    Without it the pool on a past month has no meaning: the accounts hold what they hold TODAY, and
    subtracting August's envelopes from September's bank balance is two different days in one sum.
    """
    start, end_exclusive = month_bounds(month_key)
    last_day = end_exclusive - timedelta(days=1)
    return today if start <= today <= last_day else last_day


@dataclass(frozen=True)
class BudgetMoney:
    """The reader's account money on one date, in the installation's base, and what it is made of."""

    as_of: date
    #: None where it is withheld (#1849): a currency without a quote, an unverified card, a twin.
    total: Money | None
    accounts: int
    """Currency codes with no rate. Non-empty means ``total`` is withheld, not a figure."""
    unconvertible: frozenset[str]


async def budget_money_as_of(
    db: AsyncSession, *, on: date, conversion: Conversion | None = None
) -> BudgetMoney:
    """What was on the reader's accounts on ``on``, in the installation's base (#1849), and the
    currencies that stopped it. One conversion, read once where the caller has none.

    TODAY'S TOTAL IS `account_balances_in_base`, not a second sum of the same rows. That function is
    the one walk the dashboard's account split and the net-worth trace both reconcile to (#262),
    and it puts every row through `card_balance.measured_money` first — a raw `func.sum` beside it agrees
    with it only until an install has a card. Less the debits the bank has not booked (#2005).

    A BROKER ACCOUNT IS NOT BUDGET MONEY, AND NEITHER IS A LOAN (#1333), and they are taken off that
    total rather than summed separately, so the two can never disagree about the rows they share. This is the budget /
    tracking split, which Balance has no flag for — but `manual_account_kind` already names the one
    kind that is always tracking. The three other kinds stay in: a
    savings account IS budget money under this model (that is the whole envelope idea), and a
    credit card's negative balance belongs in the total: it is money already spent.

    AN EARLIER DATE IS THE NET-WORTH HISTORY'S WALK of the same accounts (#1743), and that is a
    reconstruction rather than a record. `account_balance_snapshots` looks like the right source
    and is not: nothing ever writes a snapshot for a PAST date, so the series only ever holds what
    was true on the day it ran. A peildatum answered from that table would return today's balance for
    every month and the rule would be decoration.

    The walk is exact wherever the transactions are complete, and where they are not it degrades to
    "today's balance", which is what the snapshot table would have said anyway. It is the walk
    `net_worth_history` takes, so a past month's pool and the net-worth line read one balance for
    one day: from the balance the bank sent with a booking where it sent one. The pool values it at
    the board's one conversion, which its envelopes are valued at too (#2826, APP-16); the net-worth
    line at that day's quotes.
    Duplicates are excluded — a hidden duplicate never moved a balance — and so is a transaction on
    no account at all, for the same reason.

    NO CASHFLOW FILTER HERE, deliberately. `_cashflow_spend_filters` exists to keep internal
    transfers and own-account movement out of SPEND; a bank balance is moved by exactly those
    too. This is the one place in the codebase where an internal transfer must count.
    """
    from app.services import card_balance, fx
    from app.services.account_balances import account_balances_in_base, converts_to_base

    # TODAY IN THE BASE, EXACT (#1849): the accounts' total and the tracking accounts taken off it
    # are both in the installation's base, each currency's total converted once at the quotes the
    # dashboard's walk reads.
    base, quotes, coin_prices = conversion or await exact_figures.conversion(db)
    balances = await account_balances_in_base(db, base, quotes, coin_prices)
    # Only the tracking accounts `account_balances_in_base` counted (#1621): a hidden broker is not
    # in that total, so it is not taken off it either.
    tracking_rows = (
        await db.execute(
            select(
                Account.balance_minor,
                Account.currency,
                Account.manual_account_kind,
                Account.is_manual,
                Account.balance_source,
            ).where(Account.counts_in_totals(), Account.manual_account_kind.in_(TRACKING_KINDS))
        )
    ).all()
    tracking_amounts: list[Money] = []
    tracking_withheld = False
    for minor, currency, kind, is_manual, source in tracking_rows:
        # The SAME treatment `account_balances_in_base` gave the row, so the subtraction is exact:
        # a figure it withheld is withheld here too, and the total stays unanswerable either way.
        code = (currency or base).upper()
        figure = (
            card_balance.measured_money(minor, code, kind, is_manual=is_manual, source=source)
            if converts_to_base(code, base, quotes, coin_prices)
            else None
        )
        if figure is None:
            tracking_withheld = True
        else:
            tracking_amounts.append(figure)
    tracking = (
        None if tracking_withheld else fx.sum_to_base(tracking_amounts, base, quotes, coin_prices)
    )
    budget_accounts = balances.count - len(tracking_rows)

    if on >= today_local():
        from app.services.buffer import compute_card_balances_due_in_base, unbooked_debits_in_base
        from app.services.category_memory import normalize_iban

        scope = [
            Account.counts_in_totals(),
            or_(
                Account.manual_account_kind.is_(None),
                Account.manual_account_kind.not_in(TRACKING_KINDS),
            ),
        ]
        cards = await compute_card_balances_due_in_base(db, base, quotes, coin_prices)
        # A move to another linked budget account moves nothing (#2005); a hand-kept one moved at once.
        linked = await db.execute(select(Account.iban).where(*scope, Account.is_manual.is_(False)))
        unbooked = await unbooked_debits_in_base(
            db,
            scope,
            base,
            quotes,
            coin_prices,
            leaving_out=frozenset(filter(None, map(normalize_iban, linked.scalars())))
            - cards.settlement_ibans,
        )
        held = _less(balances.total, tracking)
        return BudgetMoney(
            as_of=on,
            total=(
                None
                if held is None or unbooked.total is None or cards.pending_repaid is None
                else held + unbooked.total + cards.pending_repaid
            ),
            accounts=budget_accounts,
            unconvertible=balances.unconvertible | unbooked.unconvertible,
        )

    # A PAST DAY IS THE NET-WORTH HISTORY'S WALK (#1743), or a past month's pool and the net-worth
    # line give two balances for one day: every account the history holds that day (a closed one up
    # to its closing day, #1078), less the tracking kinds, is walked as the history walks it, each
    # currency's total converted once (#1849), known that day or not.
    # AT THE BOARD'S ONE CONVERSION, NOT THE DAY'S QUOTES (#2826, APP-16). The envelopes this total
    # is set against come from the board's walk at one conversion (`exact_figures.conversion`), so a
    # foreign spend that month is in both terms; valued at the day's quotes on one side and today's
    # on the other, one subtraction held two rates and the pool moved with the rate alone. The
    # net-worth line keeps the day's quotes: there the figure is the day's worth, not one term of
    # the board's sum.
    from app.services import net_worth_history
    from app.services.net_worth_entries import LEG_ACCOUNT

    budget = [
        holding
        for holding in await net_worth_history.load_holdings(db, walk_to=on)
        if holding.leg == LEG_ACCOUNT and holding.kind not in TRACKING_KINDS and holding.open_on(on)
    ]
    unconvertible = {
        code
        for holding in budget
        for code in (
            (currency or base).upper()
            for currency in (
                holding.currency,
                *(currency for _day, _amount, currency in holding.moves + holding.moved_in),
            )
        )
        if fx.base_ratio(code, base, quotes, coin_prices) is None
    }
    # A part that cannot be stated (an unverified card, a missing twin) withholds the total too.
    parts = [part for holding in budget for part in holding.walked_on(on)]
    known = [part for part in parts if part is not None]
    return BudgetMoney(
        as_of=on,
        total=(
            fx.sum_to_base(known, base, quotes, coin_prices) if len(known) == len(parts) else None
        ),
        accounts=budget_accounts,
        unconvertible=frozenset(unconvertible),
    )


def explain_opening_gap(
    category: Category,
    previous: BudgetEnvelope | None,
    *,
    base: str,
) -> tuple[str, ...]:
    """Which rules of the STORED model account for this month opening where it does.

    Pure, and separate from the walk, because this is the part that has to be believed: each name
    is a rule of the stored model -- one in `budget_envelopes.py` today, or one an earlier close
    applied whose rows remain -- and the check for it is written against what that rule leaves
    behind on the previous month's row.

    In whole minor units of the base (#1849): the stored figures are their twins, the balance
    before the close is their exact sum, and "nothing carried" is a carry of zero. A stored figure
    that is no amount explains nothing.
    """
    if previous is None:
        return ("no_previous_row",)

    reasons: list[str] = []
    if previous.status != "closed":
        # Nothing carries out of a month that was never closed — the carry is written BY the close.
        reasons.append("previous_month_open")

    figures = [
        _stored(previous, name, base)
        for name in ("opening_balance", "budgeted_amount", "spent_amount", "rollover_out")
    ]
    known = [to_minor(figure) for figure in figures if figure is not None]
    if len(known) < len(figures):
        return tuple(reasons)
    opening, assigned, spent, carried = known
    pre_close = opening + assigned - spent
    if pre_close < 0 and carried == 0:
        # `carry_deficit` was off when this month closed: the overspend stayed behind as a negative
        # `closing_balance` and `compute_ready_to_assign` charged it to the pool instead.
        reasons.append("deficit_not_carried")
    stored_target = _stored(category, "target_amount", base)
    target = None if stored_target is None else to_minor(stored_target)
    if target is not None and pre_close > target and carried == target:
        reasons.append("target_cap")
    elif previous.status == "closed" and pre_close > 0 and carried == 0:
        reasons.append("surplus_not_carried")
    return tuple(reasons)


def _stored(row: BudgetEnvelope | Category, name: str, base: str) -> Money | None:
    """A stored figure of the base: its twin, else its float read once (a row not flushed yet);
    None for one that is no amount (`exact_figures.stored`)."""
    return exact_figures.stored(getattr(row, f"{name}_minor"), getattr(row, name), base)


async def compare_with_stored(
    db: AsyncSession,
    *,
    month_key: str,
    conversion: Conversion | None = None,
) -> list[Divergence]:
    """Every board category whose stored figures for ``month_key`` differ from the derived ones.

    A category is reported once, with the gap on BOTH the opening and the available, because the
    two have different causes and the difference decomposes exactly::

        available_gap = opening_gap - (stored_spent - derived_spent)

    The left term is the carry the close wrote; the right one is the spend a closed month froze.
    """
    normalized = normalize_month_key(month_key)
    categories = await board_categories(db)
    if not categories:
        return []
    category_ids = [c.id for c in categories]

    conversion = conversion or await exact_figures.conversion(db)
    series = await derived_for_categories(
        db, categories, month_key=normalized, conversion=conversion
    )

    previous_key = shift_month_key(normalized, -1)
    stored_rows = (
        await db.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.category_id.in_(category_ids),
                BudgetEnvelope.month_key.in_([previous_key, normalized]),
            )
        )
    ).scalars().all()
    stored = {(row.month_key, row.category_id): row for row in stored_rows}

    base = conversion.base
    zero = Money(Decimal(0), base)
    divergences: list[Divergence] = []
    for category in categories:
        derived = series.get(category.id)
        if derived is None:
            continue
        row = stored.get((normalized, category.id))
        if row is None:
            # The month has no row for a category the board would show one for. Under a running
            # balance there is always a figure, so this is a difference rather than an absence.
            #
            # WHAT THE DERIVED BUDGET IS HERE: zero, because the record holds no assignment for
            # that month -- and the board reads zero there too, the owner's decision of 9 November
            # 2026 (#2260): the standing plan is never the realised value of a recorded past month
            # (`budget_envelopes.months_the_plan_stands_in`).
            #
            # A MONTH WHOSE PLAN IS NOT RECORDED YET (#1643) is the exception: the walk counts the
            # plan there, so it is set beside the row its recording will write -- the plan, a closed
            # previous month's carry (#2234), nothing spent -- and both sides read the same budget.
            # nan-ok: a flag picks this zero, never a figure: it is the assignment no row records.
            recorded_plan = derived.budgeted_amount if derived.from_plan else zero
            previous = stored.get((previous_key, category.id))
            carried_in: Money | None = zero
            if previous is not None and previous.status == "closed":
                carried_in = _stored(previous, "rollover_out", base)
            stored_available = exact_figures.add([carried_in, recorded_plan], base)
            if _same(derived.opening_balance, carried_in) and _same(stored_available, derived.available):
                # Nothing on either side. Reporting it would be noise in a list whose whole value
                # is that every line on it means something.
                continue
            divergences.append(
                Divergence(
                    month_key=normalized,
                    category_id=category.id,
                    category_name=category.name,
                    stored_opening=carried_in,
                    derived_opening=derived.opening_balance,
                    stored_budgeted=recorded_plan,
                    derived_budgeted=derived.budgeted_amount,
                    stored_spent=zero,
                    derived_spent=derived.spent_amount,
                    stored_available=stored_available,
                    derived_available=derived.available,
                    reasons=("no_stored_row",),
                    currency=base,
                )
            )
            continue

        # THE STORED SIDE IN WHOLE MINOR UNITS OF THE BASE (#1849): each column its twin, as the
        # walk reads an assignment, its available their exact sum.
        stored_opening, stored_budgeted, stored_spent = (
            _stored(row, name, base) for name in ("opening_balance", "budgeted_amount", "spent_amount")
        )
        stored_available = _less(exact_figures.add([stored_opening, stored_budgeted], base), stored_spent)
        if derived.available is None or derived.spent_amount is None:
            divergences.append(
                Divergence(
                    month_key=normalized,
                    category_id=category.id,
                    category_name=category.name,
                    stored_opening=stored_opening,
                    derived_opening=derived.opening_balance,
                    stored_budgeted=stored_budgeted,
                    derived_budgeted=derived.budgeted_amount,
                    stored_spent=stored_spent,
                    derived_spent=derived.spent_amount,
                    stored_available=stored_available,
                    derived_available=derived.available,
                    reasons=("spend_withheld_for_fx",),
                    currency=base,
                )
            )
            continue

        opening_now = derived.opening_balance
        if _same(stored_opening, opening_now) and _same(stored_available, derived.available):
            continue

        # THE TWO GAPS ARE ATTRIBUTED SEPARATELY, and that is a repair rather than a refinement.
        # Both figures share the same `budgeted_amount`, so the difference decomposes exactly:
        #
        #     `available_gap = opening_gap - spend_gap`
        #
        # A single fallback over the pair let an EXPLAINED spend gap silence an UNEXPLAINED
        # opening gap -- found on the demo seed, where a closed month with rollover on had carried
        # nothing and no rule said why, while `spend_frozen_by_close` filled the list beside it.
        reasons: list[str] = []
        if not _same(stored_opening, opening_now):
            reasons.extend(
                explain_opening_gap(category, stored.get((previous_key, category.id)), base=base)
                or ("unexplained_opening",)
            )
        if not _same(stored_spent, derived.spent_amount):
            # A closed month keeps the spend it was closed with: `ensure_month_envelopes` refolds
            # only OPEN rows. Under a running balance there is nothing to freeze it against.
            reasons.append("spend_frozen_by_close" if row.status == "closed" else "spend_stale")
        if not reasons:
            # Neither gap is a minor unit off zero yet the available still moved: the
            # decomposition above says that cannot happen, so it is a defect in this function
            # rather than in the data. It is named rather than dropped.
            reasons.append("unexplained")

        divergences.append(
            Divergence(
                month_key=normalized,
                category_id=category.id,
                category_name=category.name,
                stored_opening=stored_opening,
                derived_opening=derived.opening_balance,
                stored_budgeted=stored_budgeted,
                derived_budgeted=derived.budgeted_amount,
                stored_spent=stored_spent,
                derived_spent=derived.spent_amount,
                stored_available=stored_available,
                derived_available=derived.available,
                reasons=tuple(reasons),
                currency=base,
            )
        )

    return divergences
