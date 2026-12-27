from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.core.constants import FIXED_COST_CATEGORY_IDS
from app.core.region import categorisation_region
from app.data.shipped_categories import REGIONAL_IDS, SHIPPED_IDS
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.money import AmountNumber, MoneyNumber, MoneyTwins

#: The target kinds a writer may send. Spelled out rather than built from
#: `app.models.category.TARGET_TYPES`, because `Literal` needs its members at type-check time and a
#: runtime tuple cannot supply them. `test_target_type_literal_matches_the_model` holds the two
#: together, so a kind added to the model fails there rather than being silently
#: unwritable through the API.
TargetType = Literal[
    "monthly",
    "refill",
    "weekly",
    "weeklyRefill",
    "byDate",
    "yearly",
    "yearlySetAside",
    "balance",
]


class CategoryBase(BaseModel):
    """Common fields shared by category create, read and update payloads."""

    name: str = Field(
        ...,
        max_length=100,
        examples=["Groceries"],
        description="Display name of the category.",
    )
    color: str | None = Field(
        default=None,
        pattern=r"^#[0-9A-Fa-f]{6}$",
        examples=["#f59e0b"],
        description="Hex color code (#RRGGBB) used to render the category.",
    )
    monthly_budget: AmountNumber = Field(
        default=0.0,
        validate_default=True,
        ge=0,
        examples=[400.0],
        description="Monthly budget target in the installation's base currency. 0 = unbudgeted.",
    )
    target_amount: AmountNumber | None = Field(
        default=None,
        ge=0,
        examples=[600.0],
        description=(
            "The target's amount in the base currency — the X in `target_type`'s formula, and MEANINGLESS "
            "WITHOUT IT: 600 is assigned every month under `monthly`, is the level the balance is "
            "topped up to under `refill`, is a weekly figure under `weekly`, and is a balance to "
            "build under `byDate`, `yearly` and `balance`. Null = no amount set."
        ),
    )
    target_date: date | None = Field(
        default=None,
        examples=["2026-12-01"],
        description=(
            "When a `byDate` or `yearly` target is due; ignored by every other kind. For "
            "`yearly` it is the recurring day — after it passes the counter restarts on the same "
            "day the next year."
        ),
    )
    target_due_day: int | None = Field(
        default=None,
        ge=1,
        le=31,
        examples=[23],
        description=(
            "The day of the month a `monthly` or `refill` target falls due, or null for 'no day "
            "set'. A DIFFERENT COLUMN FROM `target_date`, which is a calendar date on a deadline: "
            "this recurs inside every month. It changes no amount — what it does is let the "
            "auto-assign pill name an envelope that falls due this month and is still empty, "
            "which for a rent or a subscription it otherwise never could."
        ),
    )
    target_snoozed_month: str | None = Field(
        default=None,
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        examples=["2026-09"],
        description=(
            "The month, as `YYYY-MM`, this target is deliberately skipped for. A MONTH KEY RATHER "
            "THAN A FLAG, so the skip is spent when the month turns and nobody has to switch it "
            "back on. `target_needed` is 0 for that month, which takes the envelope out of the "
            "target column, the fourth gauge, the below-target filter and auto-assign at once."
        ),
    )
    note: str | None = Field(
        default=None,
        max_length=200,
        examples=["Ski trip is booked, only the lift pass left."],
        description=(
            "A free note on the envelope, shown only in the envelope detail. It belongs to the "
            "envelope rather than to a month, so it survives every close."
        ),
    )
    icon: str | None = Field(
        default=None,
        max_length=50,
        examples=["shopping-cart"],
        description="Lucide icon slug.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Groceries",
                "color": "#f59e0b",
                "monthly_budget": 400.0,
                "icon": "shopping-cart",
            }
        }
    )


class CategoryCreate(CategoryBase):
    """Payload to create a new category."""

    id: str = Field(
        default_factory=lambda: f"cat_{uuid.uuid4().hex[:8]}",
        description="Slug-style ID. Auto-generated if not provided.",
        examples=["cat_groceries"],
    )
    parent_id: str | None = Field(
        default=None,
        description="ID of the parent category (max. 1 level deep).",
    )
    # DECLARED HERE AND NOT ON `CategoryBase`, which read and write share. A reader that inherits
    # this Literal refuses a value it merely FOUND, and one stored row would then 500 the whole
    # category list — the surface most screens start from. A writer states what it accepts; a
    # reader states what it found.
    target_type: TargetType | None = Field(
        default=None,
        examples=["monthly"],
        description=(
            "Which kind of target this envelope carries. Null = no target: the row prints an "
            "em-dash and the envelope drops out of the 'below target' filter. A category that "
            "carries an amount but no type is a real state rather than a broken one — it predates "
            "the kinds and keeps its amount until someone chooses one."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "cat_groceries",
                "name": "Groceries",
                "color": "#f59e0b",
                "monthly_budget": 400.0,
                "icon": "shopping-cart",
                "parent_id": None,
            }
        }
    )


class CategoryUpdate(BaseModel):
    """Partial update — all fields optional."""

    name: str | None = Field(
        default=None, max_length=100, description="New display name."
    )
    color: str | None = Field(
        default=None,
        pattern=r"^#[0-9A-Fa-f]{6}$",
        description="New hex color code (#RRGGBB).",
    )
    monthly_budget: AmountNumber | None = Field(
        default=None, ge=0, description="New monthly budget target in the installation's base currency."
    )
    target_amount: AmountNumber | None = Field(
        default=None,
        ge=0,
        description=(
            "New target amount, read through `target_type`. Null leaves it unchanged; send 0 for "
            "a target of zero, which is a real setting."
        ),
    )
    target_type: TargetType | None = Field(
        default=None,
        description=(
            "New target kind. Null leaves it unchanged — send `clear_target` to remove a target "
            "altogether, since null already means 'no change' on every other field here."
        ),
    )
    target_date: date | None = Field(
        default=None,
        description=(
            "New due date for a `byDate` or `yearly` target. Null leaves it unchanged. The server "
            "CLEARS it by itself when the type moves to a kind that has no date, "
            "so a client never has to remember to."
        ),
    )
    target_due_day: int | None = Field(
        default=None,
        ge=1,
        le=31,
        description=(
            "New due day for a `monthly` or `refill` target, 1-31. Null leaves it unchanged; send "
            "it EXPLICITLY as null to clear it, the way `parent_id` is cleared. The server clears "
            "it by itself when the type moves to a kind that has no day of the month."
        ),
    )
    target_snoozed_month: str | None = Field(
        default=None,
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description=(
            "Skip this target for one month, as `YYYY-MM`. Null leaves it unchanged; send it "
            "EXPLICITLY as null to un-skip. Nothing has to switch it back on afterwards — the "
            "skip is spent as soon as the month is no longer the one named here."
        ),
    )
    clear_target: bool = Field(
        default=False,
        description=(
            "Remove the target entirely: type, amount, date, due day and any snooze all become "
            "null. Exists because null means 'unchanged' on every other field, so there is "
            "otherwise no way to say 'this envelope no longer has a target'."
        ),
    )
    note: str | None = Field(
        default=None,
        max_length=200,
        description=(
            "New note on the envelope. Null leaves it unchanged; send an empty string to clear it."
        ),
    )
    is_hidden_from_budgets: bool | None = Field(
        default=None,
        description=(
            "Put the envelope aside on the Budgets screen, or bring it back. Null leaves it "
            "unchanged. NOT `is_archived`: hiding takes an envelope off ONE SCREEN -- no envelope "
            "row for the month, so outside every sum and filter there -- while the category stays "
            "choosable everywhere else. The balance it holds is kept, on the last row it has."
        ),
    )
    rollover_enabled: bool | None = Field(
        default=None,
        description=(
            "Kept for export and older clients; since #1740 and #1774 it decides nothing."
        ),
    )
    icon: str | None = Field(
        default=None, max_length=50, description="New Lucide icon slug."
    )
    is_excluded_from_cashflow: bool | None = Field(
        default=None, description="Whether this category is excluded from cashflow totals."
    )
    is_archived: bool | None = Field(
        default=None, description="Whether the category is archived and hidden."
    )
    parent_id: str | None = Field(
        default=None,
        description="Set to null string to remove parent; omit to leave unchanged.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "monthly_budget": 450.0,
                "rollover_enabled": True,
            }
        }
    )


class CategoryMoneyMovedMonth(BaseModel):
    """One month of what moved with a category into its group's envelope (#2187)."""

    month_key: str = Field(..., description="The month, as `YYYY-MM`.")
    amount: MoneyNumber = Field(
        ...,
        description=(
            "Into a group: in the running month what the category held, below zero a "
            "shortfall; in a later month what was assigned to it there. Out of a group: what the "
            "group gave up that month so that it and every other envelope keep their balance. In "
            "`base_currency`."
        ),
    )

    model_config = ConfigDict(json_schema_extra={"example": {"month_key": "2026-08", "amount": 120.0}})


class CategoryReadyToAssignChange(BaseModel):
    """One month of what a change of group did to Ready to assign (OA-24)."""

    month_key: str = Field(..., description="The month, as `YYYY-MM`.")
    amount: MoneyNumber | None = Field(
        ...,
        description=(
            "Above zero Ready to assign rose by it, below zero it fell, 0 it did not move; null "
            "where an envelope's figure could be read on one side only (a currency without a "
            "rate). In `base_currency`."
        ),
    )

    model_config = ConfigDict(json_schema_extra={"example": {"month_key": "2026-08", "amount": 0.0}})


class CategoryMoneyMoved(BaseModel):
    """What moved with a category put under a budgeted group, or what was kept when it left one
    (#2187, the owner's ruling A): nothing went back to Ready to assign unsaid."""

    direction: Literal["into_group", "out_of_group"] = Field(
        "into_group",
        description=(
            "`into_group`: the category went under the group and its money went with it. "
            "`out_of_group`: it left the group; the group and every other envelope kept their "
            "balance and Ready to assign did not move, and the category starts again at 0."
        ),
    )
    group_id: str = Field(..., description="The budgeted group the money moved to or from.")
    group_name: str = Field(..., description="That group's name.")
    running_month: str = Field(
        ..., description="The running month (`YYYY-MM`): the only one that can carry a shortfall."
    )
    months: list[CategoryMoneyMovedMonth] = Field(
        ...,
        description=(
            "Month by month, oldest first; a month that moved nothing is left out, so out of a "
            "group it can be empty."
        ),
    )
    ready_to_assign: list[CategoryReadyToAssignChange] = Field(
        default_factory=list,
        description=(
            "What the move did to Ready to assign, oldest first: every month from the running one "
            "to the month after the last one with a budget row; a month after the last of them "
            "moves by its figure plus `ready_to_assign_each_month_after` once for every month "
            "past it. Empty when it moved in none. Measured on the board before and after: Ready "
            "to assign counts what each envelope holds above zero, so money that covers a "
            "group's shortfall, or a shortfall that eats a group's money, changes it although no "
            "money entered or left the accounts."
        ),
    )
    ready_to_assign_each_month_after: MoneyNumber | None = Field(
        None,
        description=(
            "How much more the move changes Ready to assign in each month after the last one in "
            "`ready_to_assign`, above zero more risen, below zero more fallen. A month ahead "
            "without its row counts the standing plan, so a plan the move changed counts its "
            "difference again in every further month (up to the five years ahead the walk "
            "counts the plan in). Measured on the board's next month, before and after; null "
            "when `ready_to_assign` is empty or a figure there could be read on one side only. "
            "In `base_currency`."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "direction": "into_group",
                "group_id": "cat_wonen",
                "group_name": "Wonen",
                "running_month": "2026-08",
                "months": [
                    {"month_key": "2026-08", "amount": 120.0},
                    {"month_key": "2026-09", "amount": 50.0},
                ],
                "ready_to_assign": [],
                "ready_to_assign_each_month_after": None,
            }
        }
    )


class CategoryRead(MoneyTwins, CategoryBase):
    """A stored category with its system flags and timestamps."""

    money_twins = {
        "monthly_budget": ("monthly_budget_minor", None),
        "target_amount": ("target_amount_minor", None),
    }

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "cat_groceries",
                "name": "Groceries",
                "color": "#f59e0b",
                "monthly_budget": 400.0,
                "icon": "shopping-cart",
                "is_system": False,
                "is_excluded_from_cashflow": False,
                "is_archived": False,
                "rollover_enabled": False,
                "parent_id": None,
                "kind": "expense",
                "base_currency": "USD",
                "created_at": "2026-01-15T08:00:00Z",
                "updated_at": "2026-06-19T09:00:00Z",
            }
        },
    )

    # Unbounded, as on InvestmentRead: a stored value below the bound must stay readable rather
    # than 500 every category read (the category list feeds most screens).
    monthly_budget: MoneyNumber | None = Field(  # type: ignore[assignment]  # the twin's Money, where a body sends a Decimal
        ..., description="Monthly budget for this category in `base_currency`, 0 when unset; null where the stored value is no number."
    )
    target_amount: MoneyNumber | None = Field(  # type: ignore[assignment]  # the twin's Money, where a body sends a Decimal
        default=None,
        description="The target's amount in `base_currency`, read through `target_type`; null when none is set.",
    )
    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    # Same reason as the two above, and it is not hypothetical here: the kinds are enforced by
    # a CHECK the database gained in one migration, so a row written by an install that ran ahead
    # of this code — or restored from a backup taken after it — would 500 the category list for
    # every screen that reads it. A reader states what it found; only a writer states what it
    # accepts.
    target_type: str | None = Field(
        default=None,
        description="Which kind of target this envelope carries; null when none is set.",
    )
    # Third and fourth of the same, and both are stored values a reader must be able to SEE. A day
    # outside 1-31 or a month key in another shape is a row to be corrected, not a category list
    # that answers 500 — the write schemas above hold the bounds.
    target_due_day: int | None = Field(
        default=None,
        description="The day of the month the target falls due; null when no day is set.",
    )
    target_snoozed_month: str | None = Field(
        default=None,
        description="The month this target is skipped for, as `YYYY-MM`; null when none is.",
    )
    note: str | None = Field(
        default=None,
        description="The envelope's note, null when none is set.",
    )

    id: str = Field(..., description="Unique category identifier.")
    is_system: bool = Field(
        ..., description="Whether this is a built-in system category."
    )
    is_excluded_from_cashflow: bool = Field(
        default=False, description="Whether this category is excluded from cashflow totals."
    )
    is_archived: bool = Field(
        default=False, description="Whether the category is archived and hidden."
    )
    rollover_enabled: bool = Field(
        default=False,
        description=(
            "Kept for export and older clients; since #1740 and #1774 it decides nothing."
        ),
    )
    parent_id: str | None = Field(
        default=None, description="ID of the parent category, if nested."
    )
    # WHERE THE READER PUT IT (#1078, F54). The Categories settings screen drags the same order the
    # budget board reads, so the list it is drawn from has to carry it. A plain int on the read
    # side, for the reason the fields above give: a reader states what it found.
    sort_order: int | None = Field(
        default=None,
        description=(
            "Where the reader placed this category, from `POST /categories/reorder`; null when "
            "nobody has, and then its name decides. Sorted (sort_order, name) with nulls last."
        ),
    )
    # A plain string on the read side, for the reason the fields above give: a reader states what
    # it found. Only the ORM writes it (#1042), from where the category hangs.
    kind: str = Field(
        default="expense",
        description=(
            "`income` for the income category and everything under it, `expense` for every "
            "other category. Set by Balance from where the category hangs; not writable."
        ),
    )
    created_at: datetime = Field(..., description="When the category was created.")
    updated_at: datetime = Field(..., description="When the category was last updated.")
    money_moved: CategoryMoneyMoved | None = Field(
        default=None,
        description=(
            "Only on the answer to a move: what moved into the budgeted group the category now "
            "hangs under, or what stayed with the budgeted group it left (`direction`, #2187); "
            "null when nothing moved and no budgeted group was left."
        ),
    )

    # THE TREE SAYS WHICH ARE SHIPPED (#1359). Settings kept its own list of the standard ids and
    # it fell eight behind: Kinderen, Huisdieren, Wonen and five more showed their raw Dutch name in
    # an editable box and offered Delete. The one list is `SHIPPED_IDS`; the screen reads it here.
    @computed_field(  # type: ignore[prop-decorator]  # pydantic's documented computed_field-on-property form
        description="Whether Balance ships this category; its name is translated and it cannot be deleted."
    )
    @property
    def is_shipped(self) -> bool:
        # The country's own rows too (#1798), while the installation's country loads them.
        region = categorisation_region()
        return self.id in SHIPPED_IDS or (region is not None and self.id in REGIONAL_IDS[region])

    # AND WHICH ARE FIXED COSTS (#1359): the owner's list, the one the "Fixed costs" filter uses.
    @computed_field(  # type: ignore[prop-decorator]  # pydantic's documented computed_field-on-property form
        description="Whether this category is a fixed cost — the set the 'Fixed costs' filter lists."
    )
    @property
    def is_fixed_cost(self) -> bool:
        return self.id in FIXED_COST_CATEGORY_IDS


class CategoryReorder(BaseModel):
    """The board's order, sent whole.

    NOT ONE MOVE. Auto-assign fills in board order until Ready to assign is gone (designer's
    section 6), so this column is the priority when the pot is short -- and a half-written order is
    a priority nobody chose. Sending the list the reader is looking at means the order that lands is
    the order they saw.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"category_ids": ["cat_rent", "cat_groceries", "cat_fuel"]}
        }
    )

    category_ids: list[str] = Field(
        min_length=1,
        description=(
            "Every category on the board, in the order it should sit. Position in this list "
            "becomes 'sort_order', counting from 0. An id left out keeps what it had, which is how "
            "a board that is only partly ordered stays readable."
        ),
    )
