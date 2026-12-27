from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.category import TargetType
from app.schemas.figure_trace import FigureTrace
from app.schemas.money import AmountNumber, MoneyNumber


class PlannedChargeRead(BaseModel):
    """One recurring charge still expected out of an envelope this month."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"on": "2026-09-23", "name": "Netflix", "amount": 13.99}}
    )

    on: date = Field(
        description=(
            "The day it is expected: inside this month, or before it for a charge whose day has "
            "passed with nothing booked yet (#1608)."
        )
    )
    name: str = Field(description="What the detector calls it — the label the reader already sees.")
    amount: MoneyNumber | None = Field(
        description=(
            "Positive, in the base currency: the price Safe to spend sets aside for this bill "
            "(#1611); null when the bill is in a currency with no rate into the base (#1581)."
        )
    )


class BranchLine(BaseModel):
    """One line of the drawer under a budgeted category's row: what one of its subcategories spent.

    The envelope is the branch (designer, 20 September 2026): a budgeted category's Spent folds every
    category under it. The drawer says where within the branch the money went — one line per
    subcategory that spent, gross (outflows, magnitude), with the board's own filters, so the lines
    add up to the row together with what was booked directly on the category and what came back.
    """

    category_id: str = Field(..., description="Identifier of the subcategory (any depth under the envelope's category).")
    category_name: str = Field(..., description="Display name of the subcategory.")
    spent_gross: MoneyNumber = Field(..., description="Outflows booked on this subcategory in the month, as a positive magnitude in the base currency; the board's spend filters applied.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"category_id": "cat_supermarket", "category_name": "Supermarket", "spent_gross": 120.0}}
    )


class BudgetEnvelopeRead(BaseModel):
    """A single budget envelope for one category in a given month, including its computed balances.

    Every amount is in `base_currency`, exact on its grid (#1849, #1850); null where a currency in
    it has no rate into the base, never zero, but for the two that say they read zero then."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    envelope_id: str = Field(..., description="Unique identifier of the budget envelope.")
    month_key: str = Field(..., description="Month the envelope belongs to, in YYYY-MM format.")
    category_id: str = Field(..., description="Identifier of the category this envelope budgets for.")
    category_name: str = Field(..., description="Display name of the category.")
    category_color: str | None = Field(default=None, description="Optional color associated with the category.")
    category_icon: str | None = Field(default=None, description="Optional icon name associated with the category.")
    parent_id: str | None = Field(
        default=None,
        description=(
            "The group this envelope sits in -- the category's parent, which the tree allows to be "
            "one level deep and no more. None means the envelope has no group and stands on its "
            "own in the list."
        ),
    )
    parent_name: str | None = Field(
        default=None,
        description=(
            "The group's display name, resolved here so a client rendering the grouped list does "
            "not have to fetch the category tree to write a heading. None exactly when "
            "'parent_id' is."
        ),
    )
    rollover_enabled: bool = Field(
        ..., description="Kept for export and older clients; since #1740 and #1774 it decides nothing."
    )
    status: str = Field(..., description="Lifecycle status of the envelope (e.g. open or closed).")
    opening_balance: MoneyNumber | None = Field(
        ...,
        description=(
            "What the envelope held when the month began: the previous month's 'available_amount', "
            "derived (B2). Not a stored column and not written by anything -- a running balance "
            "needs no month to be closed for it to exist, so it is filled on every month rather "
            "than only after a close."
        ),
    )
    budgeted_amount: MoneyNumber = Field(..., description="Amount allocated to the envelope for the month.")
    spent_amount: MoneyNumber | None = Field(
        ...,
        description=(
            "Spend folded from the transactions for this month, every time it is read. A month "
            "that has been closed is refolded like any other: a correction to an old statement "
            "reaches the envelope it belongs to (designer, 9 September 2026). NET, with the sign, "
            "since 20 September 2026: an inflow under the category lowers it, and a month with "
            "more back than out reads below zero."
        ),
    )
    available_amount: MoneyNumber | None = Field(
        ...,
        description="'opening_balance + budgeted_amount - spent_amount'. Derived, never stored.",
    )
    refunded_amount: MoneyNumber | None = Field(
        ...,
        description=(
            "What came back into this envelope this month: the sum of its inflows, already netted "
            "inside 'spent_amount' (a refund is a spend undone, not income). Zero when nothing came "
            "back; null, never zero, where what came back cannot be converted into the base (then "
            "'spent_amount' is null too). The row prints it as the last segment of its subline "
            "when it is above zero, and as a dash when it is null. The whole branch: a refund on a "
            "subcategory is here too."
        ),
    )
    own_spent_gross: MoneyNumber | None = Field(
        ...,
        description=(
            "Outflows booked directly on the envelope's own category this month, as a positive "
            "magnitude in the base. With 'branch_lines' and 'refunded_amount' it adds up to "
            "'spent_amount': own + every subcategory's gross - what came back — to the cent where "
            "every booking is in the base. Each term is converted on its own, so where bookings "
            "were converted the sum can be off by up to a cent for every converted currency in "
            "every category of the branch."
        ),
    )
    branch_lines: list[BranchLine] = Field(
        default_factory=list,
        description=(
            "Where within the branch the money went: one line per subcategory (any depth) that spent "
            "this month, gross, largest first. Empty for a category without subcategories or whose "
            "subcategories spent nothing."
        ),
    )
    branch_category_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Every category below this one whose bookings count in its Spent (any depth), sorted: "
            "the branch the envelope stands for, without the categories that have an envelope of "
            "their own or are left out of the totals. With 'category_id' it is the category filter "
            "of the rows Spent counts, so "
            "the envelope's detail lists them all. Empty for a category without such subcategories."
        ),
    )
    target_amount: MoneyNumber | None = Field(
        default=None,
        description=(
            "What this envelope should HOLD by the end of the month -- a different question from "
            "'budgeted_amount', which is what gets PUT IN, and the two diverge the moment a "
            "category rolls over. Shown against 'available_amount' so the reader sees the gap. "
            "None means no target is set (#408)."
        ),
    )
    target_type: TargetType | None = Field(
        default=None,
        description=(
            "Which kind of target 'target_amount' is the X of. None means no target is set, and "
            "then 'target_needed' is 0 and the row prints an em-dash. WITHOUT THIS FIELD "
            "'target_amount' CANNOT BE READ: the same 600 means assign 600 a month under "
            "'monthly', top the balance up to 600 under 'refill', and build 600 by a date under "
            "'byDate'."
        ),
    )
    target_date: date | None = Field(
        default=None,
        description=(
            "When a 'byDate' target is due, or which day a 'yearly' one comes round on. "
            "Meaningless for every other kind, and a 'byDate' or 'yearly' without it is a "
            "target that has not finished being set: 'target_needed' is 0 rather than guessed."
        ),
    )
    target_due_day: int | None = Field(
        default=None,
        description=(
            "The day of the month a 'monthly' or 'refill' target falls due, or null for 'no day "
            "set'. It changes no figure on this row -- what it does is tell the auto-assign pill "
            "that this envelope is a dated charge, so an empty one can be named."
        ),
    )
    target_snoozed_month: str | None = Field(
        default=None,
        description=(
            "The month, as 'YYYY-MM', this target is skipped for. When it equals this row's "
            "month, 'target_needed' is 0 and the envelope is outside the fourth gauge, the "
            "below-target filter and auto-assign. A month key rather than a flag, so the skip "
            "ends by itself when the month turns."
        ),
    )
    note: str | None = Field(
        default=None,
        description=(
            "The reader's own note on this envelope, shown in the envelope detail. It belongs to "
            "the envelope rather than to a month, so it is the same text in every month."
        ),
    )
    target_needed: MoneyNumber | None = Field(
        ...,
        description=(
            "What this envelope still needs THIS month to be on course for its target, computed "
            "through 'target_type' rather than by subtracting the target from a balance. Never "
            "negative: an envelope past its target lacks nothing. 0 for 'balance' targets (no "
            "month is behind) and for every target that is not finished being set. The row's "
            "target column, the below-target filter and the board's 'total_to_target' all read "
            "this one figure, so no two of them can disagree about it. Null when the balance it is "
            "measured against is withheld."
        ),
    )
    suggested_allocation: MoneyNumber = Field(
        ...,
        description=(
            "Suggested allocation. With a target set this is 'max(0, target - opening_balance)' -- "
            "top up TO the target rather than add on top of it. Without one it falls back to the "
            "trailing 3-month median of this category's spend (0 when there is too little "
            "history). Also 0 where a figure it reads -- the opening, a month of that history -- "
            "cannot be converted into the base: no suggestion, as the pre-fill reads it. A "
            "one-click pre-fill so budgets don't start from zero each month."
        ),
    )
    planned_amount: MoneyNumber = Field(
        ...,
        description=(
            "What this envelope still has COMING this month: the recurring charges already "
            "detected on its category or anywhere in its branch (#1611) that are still due by the "
            "end of the month -- expected after today, or expected on or before today with no "
            "booking yet (#1608). Positive, "
            "in the base. 0 where there is nothing coming, and 0 on every month but the current one -- a "
            "planned payment in a month that has been is not a payment, and a future month shows "
            "none. It is NOT part of 'available_amount': the money has not left yet, and counting "
            "it in both places would be the same euro twice. A charge with no rate into the base is "
            "not in this sum: it counts in 'planned_count' and stands in 'planned_charges' with a null "
            "amount (#1581)."
        ),
    )
    planned_count: int = Field(
        default=0,
        description=(
            "How many separate charges are planned, one with no rate into the base included "
            "(#1581); "
            "'planned_amount' sums those that have one. A reading line says 'EUR 210 planned' for "
            "one and can say how many for several, rather than implying a single debit."
        ),
    )
    planned_unmeasured: bool = Field(
        default=False,
        description=(
            "True when a planned charge has no rate into the base (#1581, #1781): 'planned_amount' then sums "
            "only the charges that have one, a part of what is coming rather than all of it, and "
            "the row prints a dash for it. False when every planned charge is priced, and when "
            "nothing is planned."
        ),
    )
    planned_charges: list[PlannedChargeRead] = Field(
        default_factory=list,
        description=(
            "Each planned charge, oldest first, so the envelope detail can list "
            "them rather than only sum them. Empty on every month but the current one, for the "
            "same reason 'planned_amount' is 0 there: a scheduled payment in a month that has "
            "been is not a payment but a mistake in the text."
        ),
    )
    planned_next_date: date | None = Field(
        default=None,
        description=(
            "The earliest of those charges. None exactly when 'planned_count' is 0. Predicted "
            "on the day of the month of the last booking for a monthly, quarterly or yearly "
            "charge (#1639), and one median interval on for a weekly or four-weekly one."
        ),
    )
    expected_end_of_month: MoneyNumber | None = Field(
        default=None,
        description=(
            "What this envelope is expected to hold at the end of the month: 'available_amount' "
            "minus 'planned_amount' -- the sum of two figures the row already prints, said once "
            "where the terms are (the envelope detail's third figure, #1044). Negative when the "
            "planned charges outrun what is available. None when nothing is planned: a "
            "projection rests on known charges, never on a guess about behaviour, so an envelope "
            "without planned charges has no projection -- and, by the same definition, no pace "
            "alert. None too when a planned charge has no rate into the base (#1581): where the "
            "envelope "
            "lands is then unknown, and 'planned_count' tells the two apart."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "envelope_id": "env_groceries_2026_06",
                "month_key": "2026-06",
                "category_id": "cat_groceries",
                "category_name": "Groceries",
                "category_color": "#4caf50",
                "category_icon": "shopping-cart",
                "parent_id": "cat_daily",
                "parent_name": "Daily",
                "rollover_enabled": True,
                "status": "open",
                "opening_balance": 50.0,
                "budgeted_amount": 400.0,
                "spent_amount": 220.5,

                "refunded_amount": 0.0,
                "own_spent_gross": 44.0,
                "branch_lines": [{"category_id": "cat_supermarket", "category_name": "Supermarket", "spent_gross": 120.0}],
                "available_amount": 229.5,
                "target_amount": 600.0,
                "target_type": "refill",
                "target_date": None,
                "note": "Keep two months of nappies in here.",
                "target_needed": 370.5,
                "suggested_allocation": 345.0,
                "planned_amount": 210.0,
                "planned_count": 2,
                "planned_unmeasured": False,
                "expected_end_of_month": 19.5,
            }
        }
    )


#: The eight her menu offers. Spelled out rather than built from the service tuple, because a
#: `Literal` needs its members at type-check time; a test holds the two together.
AutoAssignStrategy = Literal[
    "toTarget",
    "likeLastMonth",
    "averageAssigned",
    "averageSpent",
    "spentLastMonth",
    "reduceOverfunding",
    "allBack",
    "resetAvailable",
]


class AutoAssignOption(BaseModel):
    """One line of her menu, with the figure it carries."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"strategy": "toTarget", "applies": 132.0, "wanted": 400.0}}
    )

    strategy: AutoAssignStrategy = Field(description="Which of the eight this line is.")
    applies: MoneyNumber = Field(
        description=(
            "What pressing it would take out of Ready to assign, AFTER the pool has capped it -- "
            "so the menu's own number is the net effect of pressing rather than a sum of wishes. "
            "Negative for the one that hands everything back."
        )
    )
    wanted: MoneyNumber = Field(
        description=(
            "What it would have taken out of Ready to assign with an unlimited pool. Larger than "
            "'applies' exactly when there was not enough to go round, which is the one thing a reader cannot see from "
            "the figure alone."
        )
    )


class AutoAssignPreview(BaseModel):
    """Every line of the menu at once, so opening it costs one request rather than five."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-09",
                "options": [{"strategy": "toTarget", "applies": 132.0, "wanted": 400.0}],
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(description="The month the figures are for.")
    options: list[AutoAssignOption] = Field(description="One per strategy, in her menu's order.")


class AutoAssignRequest(BaseModel):
    """Run one of the five, over the month or over a chosen set of envelopes."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"month_key": "2026-09", "strategy": "toTarget"}
        }
    )

    month_key: str = Field(description="Month to assign in, as YYYY-MM.")
    strategy: AutoAssignStrategy = Field(description="Which of the five to run.")
    category_ids: list[str] | None = Field(
        default=None,
        description=(
            "Restrict it to these envelopes -- her selection band, which runs the same actions "
            "over what the reader ticked. Null means the whole month."
        ),
    )


class AutoAssignResult(BaseModel):
    """What actually moved."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-09",
                "strategy": "toTarget",
                "applies": 132.0,
                "wanted": 132.0,
                "changed_count": 4,
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(description="The month.")
    strategy: AutoAssignStrategy = Field(description="Which of the five ran.")
    applies: MoneyNumber = Field(description="What came out of Ready to assign.")
    wanted: MoneyNumber = Field(
        description="What it would have taken out of Ready to assign with an unlimited pool."
    )
    changed_count: int = Field(description="How many envelopes moved at all.")
    eligible_count: int = Field(
        default=0,
        description=(
            "How many envelopes ASKED for money -- the ones this strategy wanted to raise. "
            "Envelopes handing money back are in neither count: they never asked. With "
            "'funded_count' it is what lets the pill say '100 spread over 2 of 5 envelopes', "
            "which is how a reader learns that three rows got nothing because the pot ran out "
            "rather than because of anything about those rows."
        ),
    )
    funded_count: int = Field(
        default=0,
        description="How many of 'eligible_count' actually received something.",
    )
    unfunded_dated_category_id: str | None = Field(
        default=None,
        description=(
            "The first envelope, in board order, that has something falling due IN THIS MONTH -- "
            "a target dated inside it, or a recurring charge whose next one lands in it -- and is "
            "still empty once this run is posted. Null when there is none, which is the ordinary "
            "case. It exists because the board fills in the READER'S order rather than by date: "
            "the knowledge a date-first order would have given is given in the pill instead."
        ),
    )
    unfunded_dated_category_name: str | None = Field(
        default=None,
        description="That envelope's name, so the pill can say it without a second request.",
    )


class EnvelopeMovementRead(BaseModel):
    """One hand-made change to an envelope's balance, for the detail's left-hand column."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "on": "2026-08-18",
                "amount": 40.0,
                "counterpart_name": "Groceries",
                "notes": "holiday is coming",
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    on: date = Field(description="The local calendar day the change was made.")
    amount: MoneyNumber | None = Field(
        description=(
            "Signed. Positive is money that arrived in this envelope, negative is money that left "
            "it. It is never a spend: what left the household is already in this column as a "
            "transaction, under its own name. Null for a row stored before #1624 with an amount "
            "that is no number (an infinity), as it has always been sent."
        )
    )
    counterpart_name: str | None = Field(
        default=None,
        description=(
            "The envelope on the other side of a move. Null where there was no other envelope, "
            "which means the money came from or went back to Ready to assign -- the screen names "
            "that in the reader's own language, so it is not spelled here."
        ),
    )
    counterpart_category_id: str | None = Field(
        default=None,
        description=(
            "That envelope's category. It travels with the name because a BUILT-IN category is "
            "named in the reader's own language on the screen while this column stores English -- "
            "the same pair every other name on this board is handed over as."
        ),
    )
    notes: str | None = Field(default=None, description="The reader's own note, if they left one.")


class EnvelopeTrendMonthRead(BaseModel):
    """One month of one envelope's trend: what it spent, as the board prints it for that month."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"base_currency": "USD", "month_key": "2026-08", "spent_amount": 212.4}}
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(description="The month, in YYYY-MM format.")
    spent_amount: MoneyNumber | None = Field(
        description=(
            "What the envelope spent that month: net of refunds and the whole branch -- the Spent "
            "the board prints for it. Null when a booking in it could not be converted: withheld, "
            "never drawn as zero."
        )
    )


class HiddenEnvelopeRead(BaseModel):
    """An envelope put aside on this screen, and the balance it kept."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "category_id": "cat_wedding",
                "category_name": "Wedding",
                "balance": 212.0,
            }
        }
    )

    category_id: str = Field(description="The category whose envelope is put aside.")
    category_name: str = Field(description="Its display name.")
    balance: MoneyNumber | None = Field(
        description=(
            "What it holds on the board's month: the running balance its last envelope row left, "
            "carried on with no new money, because hiding writes nothing and stops new rows being "
            "made -- a late bill filed on it comes off this, not off 'ready_to_assign'. Zero for "
            "one that had no row by then; null when a currency in its history has no rate into "
            "the base."
        )
    )


class BudgetEnvelopeBoard(BaseModel):
    """Aggregated overview of all budget envelopes for a single month."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(..., description="Month the board covers, in YYYY-MM format.")
    items: list[BudgetEnvelopeRead] = Field(..., description="Individual envelopes belonging to the month.")
    total_budgeted: MoneyNumber = Field(..., description="Sum of budgeted amounts across all envelopes.")
    total_spent: MoneyNumber | None = Field(..., description="Sum of spent amounts across all envelopes. None when a currency in this month's spend has no exchange rate: withheld rather than estimated 1:1.")
    total_available: MoneyNumber | None = Field(..., description="Sum of remaining available amounts across all envelopes. None when a currency in this month's spend has no exchange rate: withheld rather than estimated 1:1.")
    ready_to_assign: MoneyNumber | None = Field(
        default=None,
        description=(
            "A STOCK, not a monthly flow: 'accounts_total' minus 'total_available' minus "
            "'total_overspent' minus what the 'hidden' envelopes kept above zero, measured on "
            "'as_of'. The money the reader has that is not yet in an envelope -- a put-aside one "
            "included -- and an envelope in the red is not money to assign, so what the envelopes "
            "are short comes off the pool as its own published term. NEGATIVE IS A REAL "
            "STATE and it means two different things -- on the current month, more is in envelopes "
            "than is on the accounts; on a future month, next month's income has not landed yet, "
            "which is ordinary. It is a number to show rather than an error, and it is never "
            "clamped. None when a currency in the accounts has no exchange rate, or when "
            "'total_available' or a 'hidden' balance is itself withheld: half of a subtraction is "
            "not an answer."
        ),
    )
    accounts_total: MoneyNumber | None = Field(
        default=None,
        description=(
            "What was on the reader's active accounts on 'as_of', FX-converted: the first term of "
            "'ready_to_assign', and the figure the screen's own sentence names beside what is in "
            "envelopes. For a past month it is today's total rolled back over everything booked "
            "since -- a reconstruction, because nothing writes a balance snapshot for a past "
            "date. None on the same condition as 'ready_to_assign'."
        ),
    )
    as_of: date | None = Field(
        default=None,
        description=(
            "The peildatum the stock is measured on: today while the reader is looking at the "
            "current month, otherwise the last day of the month shown. Without it the pool on a "
            "past month has no meaning -- the accounts hold what they hold today, and subtracting "
            "August's envelopes from today's balance is two different days in one sum."
        ),
    )
    total_to_target: MoneyNumber | None = Field(
        default=None,
        description=(
            "What every envelope still lacks to reach its target, summed. An envelope holding more "
            "than its target lacks nothing and contributes 0 -- never a negative, which would let "
            "one envelope's surplus quietly cover another's shortfall and report the household as "
            "closer to its targets than it is. Envelopes with no target are not counted. None when "
            "'total_available' is withheld, since each shortfall is measured against it."
        ),
    )
    hidden: list[HiddenEnvelopeRead] = Field(
        default_factory=list,
        description=(
            "The envelopes put aside on this screen: no row exists for them this month, so they "
            "are in none of the rows' figures and totals. The screen lists them under a line of "
            "their own with the balance each one kept, and that balance (above zero) stays out of "
            "'ready_to_assign' -- a euro is in one envelope or in the pool, a hidden envelope "
            "included."
        ),
    )
    outside_category_ids: list[str] = Field(
        default_factory=list,
        description=(
            "The categories that spent money this month without an envelope: net spend (more went "
            "out than came back) on a category that has no row on this board and is not in the "
            "branch of one that has. Read through the same filters and the same exclusion per part "
            "as the rows' Spent, so a euro of spend is on a row or in these, never in both. A "
            "booking with no category, the uncategorized category and the internal-transfer "
            "category are not here. Empty when everything spent reached an envelope."
        ),
    )
    outside_spent: MoneyNumber | None = Field(
        default=None,
        description=(
            "What 'outside_category_ids' spent together this month, net and as a positive figure. "
            "None when one of them holds a currency with no exchange rate: withheld rather than "
            "estimated 1:1."
        ),
    )
    total_overspent: MoneyNumber | None = Field(
        ...,
        description=(
            "What the envelopes are SHORT this month, as a POSITIVE figure: the sum over every "
            "envelope of max(-available, 0). It is the third term of the screen's identity -- "
            "'ready_to_assign' + 'total_available' + 'total_overspent' + what the 'hidden' "
            "envelopes kept above zero = 'accounts_total' -- and "
            "it is published because a sum with a term in it is only a rule while that term is on "
            "the screen. Zero on a month where nothing is in the red, which is most of them. None "
            "on the condition that withholds 'total_available': an envelope whose figure is "
            "withheld may be short as well, and the sum of the others is not what the envelopes "
            "are short."
        ),
    )
    month_cost: MoneyNumber = Field(
        ...,
        description=(
            "WHAT THIS MONTH COSTS: the sum over every envelope of what its target asks for in a "
            "full month, before a euro of it is assigned. It answers 'what kind of month is this' "
            "rather than 'how am I doing', which is why the screen carries it as a SENTENCE under "
            "the four gauges rather than as a fifth gauge beside them (designer, 10 September "
            "2026). Read through 'target_needed' with the envelope emptied, so no second reading "
            "of the eight kinds can grow here. A snoozed target costs nothing this month. Zero "
            "where no envelope carries a target, and the sentence then has nothing to say."
        ),
    )
    expected_income: MoneyNumber | None = Field(
        default=None,
        description=(
            "What is likely to come in this month, averaged over the three months before it: "
            "money that arrived from outside, through the same filters the board's spend uses. "
            "The window is named in the sentence itself so the figure reads as an estimate rather "
            "than a fact -- somebody who has just changed jobs sees why it is wrong and knows it "
            "will right itself. NULL HAS TWO MEANINGS AND NEITHER IS ZERO: no ground to stand on "
            "-- three months the ledger has not all seen from their first day (#1622), or three "
            "months holding no transaction at all -- and an inflow in a currency with no exchange "
            "rate, which makes the average unanswerable rather than smaller. 0 means three months "
            "that held transactions and no inflow, which is a fact about the household."
        ),
    )
    first_month: str | None = Field(
        default=None,
        description=(
            "The earliest month this installation has anything in -- a transaction or a budgeted "
            "envelope -- as YYYY-MM, or null on an installation with neither. It is where the "
            "month picker stops paging back: a month before the data begins is an empty screen "
            "with a question in it, and that question has no answer. Not scoped to the board's "
            "own month: it is a property of the installation, and the picker needs it wherever "
            "the reader happens to be standing."
        ),
    )
    open_count: int = Field(..., description="Number of envelopes still open.")
    closed_count: int = Field(..., description="Number of envelopes already closed.")
    closed_on: date | None = Field(
        default=None,
        description=(
            "The local calendar day this month was closed on, or null while it is still open. "
            "Derived from the close's own postings rather than stored: a reopen removes them, so "
            "this reads null again exactly when the envelopes do. It matters most for the close "
            "the reader did NOT press -- the month that ended is closed automatically on the 1st, "
            "and this is what lets the screen say so."
        ),
    )
    ready_to_assign_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'ready_to_assign': four signed steps (what is on the accounts "
            "on the peildatum, minus what is in envelopes, minus what the envelopes are short, "
            "minus what the put-aside envelopes kept -- the 'overspent' and 'put_aside' steps are "
            "omitted when they are zero) plus a rounding adjustment where the cents need one, "
            "reconciling exactly to the emitted figure."
        ),
    )
    total_available_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'total_available' ('left this month'): signed macro steps "
            "(carried-in + budgeted - spent, plus a rounding adjustment) that reconcile exactly to "
            "the emitted total. Its steps also tie total_budgeted and total_spent to the envelope rows."
        ),
    )
    total_spent_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Computation trace for 'total_spent' — the board's Spent gauge, and since 20 September "
            "2026 the figure the dashboard's Budgets card prints: one signed step per envelope (its "
            "net spend this month, the whole branch) plus a rounding adjustment, reconciling exactly "
            "to the emitted total. Withheld with the total when a currency has no rate."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-06",
                "items": [],
                "total_budgeted": 2000.0,
                "total_spent": 1250.75,
                "total_available": 749.25,
                "total_overspent": 0.0,
                "month_cost": 1450.0,
                "open_count": 8,
                "closed_count": 0,
                "closed_on": None,
                "total_available_trace": None,
                "total_spent_trace": None,
            }
        }
    )


class EnvelopeAllocateRequest(BaseModel):
    """Request to allocate a positive amount of budget to a category envelope for a month."""

    month_key: str = Field(..., description="Target month in YYYY-MM format.")
    category_id: str = Field(..., description="Identifier of the category to allocate budget to.")
    # A MONEY INPUT IS FINITE (#1624): `AmountNumber` refuses infinity, which passed `gt=0` once.
    amount: AmountNumber = Field(..., gt=0, description="Positive amount to allocate to the envelope.")
    notes: str | None = Field(default=None, description="Optional note describing the allocation.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "month_key": "2026-06",
                "category_id": "cat_groceries",
                "amount": 400.0,
                "notes": "Monthly groceries budget",
            }
        }
    )


class EnvelopeAdjustRequest(BaseModel):
    """Request to adjust an envelope's budget by a signed (non-zero) amount."""

    month_key: str = Field(..., description="Target month in YYYY-MM format.")
    category_id: str = Field(..., description="Identifier of the category whose envelope is adjusted.")
    amount: AmountNumber = Field(..., description="Signed amount (positive or negative).")
    notes: str | None = Field(default=None, description="Optional note describing the adjustment.")

    @field_validator("amount")
    @classmethod
    def _validate_non_zero_amount(cls, value: Decimal) -> Decimal:
        if value == 0:
            msg = "amount must be non-zero"
            raise ValueError(msg)
        return value

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "month_key": "2026-06",
                "category_id": "cat_groceries",
                "amount": -50.0,
                "notes": "Move budget to dining out",
            }
        }
    )


class EnvelopeClosePreviewItem(BaseModel):
    """Preview of how a single envelope will settle when the month is closed."""

    envelope_id: str = Field(..., description="Unique identifier of the budget envelope.")
    category_id: str = Field(..., description="Identifier of the category this envelope budgets for.")
    category_name: str = Field(..., description="Display name of the category.")
    status: str = Field(..., description="Lifecycle status of the envelope (e.g. open or closed).")
    opening_balance: MoneyNumber = Field(..., description="Balance carried into the envelope at the start of the month.")
    budgeted_amount: MoneyNumber = Field(..., description="Amount allocated to the envelope for the month.")
    spent_amount: MoneyNumber = Field(..., description="Amount already spent against the envelope.")
    pre_close_balance: MoneyNumber = Field(..., description="Envelope balance before applying the month close.")
    rollover_out: MoneyNumber = Field(..., description="Amount that will roll over to the next month.")
    closing_balance: MoneyNumber = Field(..., description="Balance remaining after the month is closed.")
    next_opening_balance: MoneyNumber = Field(..., description="Opening balance carried into the next month's envelope.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "envelope_id": "env_groceries_2026_06",
                "category_id": "cat_groceries",
                "category_name": "Groceries",
                "status": "open",
                "opening_balance": 50.0,
                "budgeted_amount": 400.0,
                "spent_amount": 220.5,
                "pre_close_balance": 229.5,
                "rollover_out": 229.5,
                "closing_balance": 0.0,
                "next_opening_balance": 229.5,
            }
        }
    )


class EnvelopeClosePreview(BaseModel):
    """Preview of the outcome of closing all envelopes for a month before it is applied."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(..., description="Month being previewed for close, in YYYY-MM format.")
    next_month_key: str = Field(..., description="Month that balances roll over into, in YYYY-MM format.")
    carry_deficit: bool = Field(..., description="Whether negative balances are carried over to the next month.")
    items: list[EnvelopeClosePreviewItem] = Field(..., description="Per-envelope close previews.")
    # THE TWO TOTALS ARE `Money` (#1850), sent as JSON numbers with their exact value
    # (`schemas/money.py`), in the base the answer names.
    total_rollover_out: MoneyNumber = Field(..., description="Total amount that will roll over to the next month.")
    total_pre_close_balance: MoneyNumber = Field(..., description="Total envelope balance before applying the close.")
    total_pre_close_balance_trace: FigureTrace | None = Field(
        default=None,
        description="Per-envelope steps (signed pre-close balances) reconciling to total_pre_close_balance.",
    )
    total_rollover_out_trace: FigureTrace | None = Field(
        default=None,
        description=(
            "Per-envelope steps (signed rollover-out amounts) reconciling to total_rollover_out. A net "
            "signed sum: surpluses positive, carried deficits negative (only when carry_deficit is set)."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-06",
                "next_month_key": "2026-07",
                "carry_deficit": False,
                "items": [],
                "total_rollover_out": 749.25,
                "total_pre_close_balance": 749.25,
                "total_pre_close_balance_trace": None,
                "total_rollover_out_trace": None,
            }
        }
    )


class PlanSuggestion(BaseModel):
    """The envelope board's suggestion for one top-level category (#1977)."""

    category_id: str = Field(..., description="Identifier of the top-level category.")
    suggested_allocation: MoneyNumber = Field(
        ...,
        description=(
            "The figure the category's board row carries as 'suggested_allocation', in the base "
            "currency; for a category without a row, what its envelope would hold: the whole "
            "branch, nothing carried in."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"category_id": "cat_groceries", "suggested_allocation": 420.0}}
    )


class PlanSuggestions(BaseModel):
    """What Suggest in the Set budgets dialog fills in: the board's suggestion per category."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(..., description="The month the suggestions are for, in YYYY-MM format.")
    items: list[PlanSuggestion] = Field(
        ..., description="One per top-level category that is not income and has a suggestion."
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-06",
                "items": [{"category_id": "cat_groceries", "suggested_allocation": 420.0}],
            }
        }
    )


class UnclosedMonthRead(BaseModel):
    """A past month that still holds open envelope rows (#409), and why the catch-up close left it
    open (#2186): filled for the month its last run stopped at, null for one it closes itself."""

    month_key: str = Field(..., description="The open month, in YYYY-MM format.")
    reason: Literal["no_rate", "no_backup", "left_open", "not_recorded"] | None = Field(
        default=None,
        description=(
            "Why the catch-up close after a start did not close this month: a spend in a currency "
            "without an exchange rate, no copy of the database could be made, its close left rows "
            "open (a fault), or its plan is not recorded yet. Null when it closes the month itself."
        ),
    )
    currencies: list[str] = Field(
        default_factory=list,
        description="With no_rate: the currency codes without a rate, never the base currency.",
    )

    model_config = ConfigDict(
        json_schema_extra={"example": {"month_key": "2026-08", "reason": "no_rate", "currencies": ["AED"]}}
    )


class EnvelopeCloseMonthRequest(BaseModel):
    """Request to close all envelopes for a month and roll balances into the next month."""

    month_key: str = Field(..., description="Target month in YYYY-MM format.")
    carry_deficit: bool = Field(default=False, description="Whether negative balances are carried over to the next month.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "month_key": "2026-06",
                "carry_deficit": False,
            }
        }
    )


class EnvelopeCloseMonthResult(BaseModel):
    """Result summary returned after closing all envelopes for a month."""

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(..., description="Month that was closed, in YYYY-MM format.")
    next_month_key: str = Field(..., description="Month that balances rolled over into, in YYYY-MM format.")
    closed_count: int = Field(..., description="Number of envelopes closed by this operation.")
    already_closed_count: int = Field(..., description="Number of envelopes that were already closed.")
    rolled_over_total: MoneyNumber = Field(..., description="Total amount rolled over into the next month.")
    rolled_over_total_trace: FigureTrace | None = Field(
        default=None,
        description="Per-envelope steps (signed rollover amounts) reconciling to rolled_over_total.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-06",
                "next_month_key": "2026-07",
                "closed_count": 8,
                "already_closed_count": 0,
                "rolled_over_total": 749.25,
                "rolled_over_total_trace": None,
            }
        }
    )


class EnvelopeReopenMonthRequest(BaseModel):
    """Take a close back: the month opens again and what it carried forward comes back out."""

    model_config = ConfigDict(json_schema_extra={"example": {"month_key": "2026-09"}})

    month_key: str = Field(description="The closed month to reopen, as YYYY-MM.")


class EnvelopeReopenMonthResult(BaseModel):
    """What the reopen actually undid, so the caller can say it rather than assume it."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-09",
                "next_month_key": "2026-10",
                "reopened_count": 16,
                "rollback_total": 1240.0,
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(description="The month that is open again.")
    next_month_key: str = Field(description="The month the carry was taken back out of.")
    reopened_count: int = Field(description="How many envelopes went from closed back to open.")
    rollback_total: MoneyNumber = Field(
        description=(
            "What the close had carried forward, taken back: its rolled_over_total, whether or "
            "not the next month had a row to receive it. Zero when nothing had rolled over."
        )
    )


class EnvelopeMoveRequest(BaseModel):
    """Take money out of one envelope and put it in another, in one handling."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "month_key": "2026-06",
                "from_category_id": "cat_groceries",
                "to_category_id": "cat_fixed_costs",
                "amount": 75.0,
                "notes": "Cover the energy bill",
            }
        }
    )

    month_key: str = Field(description="Month to move within, as YYYY-MM.")
    from_category_id: str = Field(description="Category whose envelope gives the money up.")
    to_category_id: str = Field(description="Category whose envelope receives it.")
    amount: AmountNumber = Field(
        gt=0,
        description="How much to move. Positive only — a negative move is the same move backwards.",
    )
    notes: str | None = Field(default=None, description="Why, if the reader wants it recorded.")


class EnvelopeMoveResult(BaseModel):
    """Both sides of a move, so a caller can show what each envelope now holds."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "month_key": "2026-06",
                "moved": 75.0,
                "from_envelope": {
                    "base_currency": "USD", "envelope_id": "env_groceries_2026_06",
                    "month_key": "2026-06", "category_id": "cat_groceries",
                    "category_name": "Groceries", "rollover_enabled": True, "status": "open",
                    "opening_balance": 0.0, "budgeted_amount": 325.0, "spent_amount": 220.5,
                    "available_amount": 104.5, "refunded_amount": 0.0, "own_spent_gross": 220.5,
                    "target_needed": 0.0, "suggested_allocation": 0.0, "planned_amount": 0.0,
                },
                "to_envelope": {
                    "base_currency": "USD", "envelope_id": "env_fixed_costs_2026_06",
                    "month_key": "2026-06", "category_id": "cat_fixed_costs",
                    "category_name": "Fixed costs", "rollover_enabled": False, "status": "open",
                    "opening_balance": 0.0, "budgeted_amount": 475.0, "spent_amount": 400.0,
                    "available_amount": 75.0, "refunded_amount": 0.0, "own_spent_gross": 400.0,
                    "target_needed": 0.0, "suggested_allocation": 0.0, "planned_amount": 0.0,
                },
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    month_key: str = Field(description="The month the move happened in.")
    moved: MoneyNumber = Field(description="The amount moved, as it was recorded.")
    from_envelope: BudgetEnvelopeRead = Field(description="The envelope after giving the money up.")
    to_envelope: BudgetEnvelopeRead = Field(description="The envelope after receiving it.")
