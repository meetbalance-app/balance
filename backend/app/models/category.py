from __future__ import annotations

from datetime import date  # runtime import: SQLAlchemy resolves `Mapped[date | None]` on import
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, Date, Float, Index, String, event, false, select
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin

if TYPE_CHECKING:
    from app.models.budget_envelope import BudgetEnvelope
    from app.models.rule import Rule
    from app.models.transaction import Transaction

#: The kinds of target an envelope can carry (designer's spec §7, 8 September 2026). Each one
#: reads ``target_amount`` differently, which is why the type is stored beside it rather than
#: inferred: "500" means "assign 500 every month" under ``monthly`` and "top up to 500" under
#: ``refill``, and no value can tell those apart on its own.
#:
#: The database's CHECK constraint is BUILT from this tuple below, so a value added here reaches the
#: constraint in the same edit. Adding one still needs a migration — the constraint is written into
#: the table — but the two can never disagree about what the list is.
TARGET_TYPES: tuple[str, ...] = (
    "monthly",  # assign X every month
    "refill",   # top the available balance back up to X every month
    "weekly",   # X per week; a month counts as 4.35 weeks
    "weeklyRefill",  # top the available balance back up to X per week, a month being 4.35 of them
    "byDate",   # build a balance of X by a date
    "yearly",   # as byDate, and the counter restarts on the same day the next year
    "yearlySetAside",  # put X aside every year regardless of what the envelope already holds
    "balance",  # build a balance of X with no date
)

#: The kinds that can carry a `target_due_day`, and the reason is the cadence rather than the
#: behaviour: a DAY OF THE MONTH only says something about a target that comes round once a month.
#: A weekly target falls due every week, so the 23rd means nothing to it; `byDate` and `yearly`
#: already carry a calendar date in `target_date`; `yearlySetAside` and `balance` have no month
#: they land in at all. That leaves the monthly pair — and those are the two a household uses for
#: rent, insurance and a subscription, which is exactly what her sentence is about.
DUE_DAY_TARGET_TYPES: tuple[str, ...] = ("monthly", "refill")

#: The income subtree's root. Where a category HANGS decides whether it means money coming in:
#: `cat_income` and everything under it is income, everything else is not (#1042).
INCOME_ROOT_ID = "cat_income"
KIND_INCOME = "income"
KIND_EXPENSE = "expense"
CATEGORY_KINDS: tuple[str, ...] = (KIND_INCOME, KIND_EXPENSE)


class Category(Base, TimestampMixin):
    """
    A budget category for classifying transactions.

    System categories (is_system=True) are seeded by the initial Alembic
    migration and cannot be deleted via the API. They include
    'Uncategorized' and 'Internal Transfer'.
    """

    __tablename__ = "categories"

    id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        doc="Slug-style ID, e.g. 'cat_groceries'. Set by creator.",
    )
    name: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        nullable=False,
        doc="Display name shown in UI, e.g. 'Groceries'.",
    )
    color: Mapped[str | None] = mapped_column(
        String(7),
        nullable=True,
        doc="Hex color code for chart rendering, e.g. '#10b981'.",
    )
    monthly_budget: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        doc="Optional monthly budget target in the installation's base currency. 0.0 means unbudgeted.",
    )
    monthly_budget_minor: Mapped[int | None] = minor_twin(
        "`monthly_budget` in whole minor units of the base currency (#1847); written by "
        "triggers (the migration's, or `money_minor_triggers`' after a `create_all`) and read "
        "back after every flush (#1849); the budget alerts read it (#1849)."
    )
    target_amount: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc=(
            "The target's amount in the base currency — the X in `target_type`'s formula. WHAT IT "
            "MEANS DEPENDS ON `target_type` AND CANNOT BE READ WITHOUT IT: under `monthly` it is "
            "assigned every month, under `refill` the available balance is topped up TO it, under "
            "`weekly` it is a weekly figure (a month counts as 4.35 weeks), and under "
            "`byDate`/`yearly`/`balance` it is a balance to build up. A reading per kind, one "
            "column, and the reading lives next door. "
            "Until the types existed this column carried only the `refill` meaning ('what this "
            "envelope should HOLD by the end of the month'), and code written against that "
            "sentence will silently apply it to a `monthly` row. NULL means no amount is set. "
            "Deliberately NOT reusing `monthly_budget`: that column is silently zeroed when a "
            "category is reparented (api/v1/endpoints/categories.py), so a user-typed target would "
            "vanish without a warning, and it doubles as the envelope-existence gate "
            "(`monthly_budget > 0`), which would make a target of zero unrepresentable (#408)."
        ),
    )
    target_amount_minor: Mapped[int | None] = minor_twin(
        "`target_amount` in whole minor units of the base currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    target_type: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        default=None,
        doc=(
            "Which of the eight target kinds this envelope carries — see `TARGET_TYPES`. NULL means "
            "no target: the row prints an em-dash, `needed` is 0, and the envelope drops out of "
            "the 'below target' filter. A row that already had a `target_amount` before the types "
            "existed keeps its amount and gets NO type, because guessing one would silently assign "
            "a rule the reader never chose (designer, 8 September 2026)."
        ),
    )
    target_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        default=None,
        doc=(
            "The date a `byDate` or `yearly` target is due, and meaningless for the other six. "
            "For `yearly` it is the RECURRING day: after it passes the counter starts again on the "
            "same day the following year. Months remaining counts the current month and NOT the "
            "target month (September to December is three, never four) — the month the money is "
            "needed in is not a saving month (designer, 8 September 2026)."
        ),
    )
    target_due_day: Mapped[int | None] = mapped_column(
        nullable=True,
        default=None,
        doc=(
            "The day of the month a monthly-cadence target falls due — `DUE_DAY_TARGET_TYPES`, "
            "which is `monthly` and `refill` — as 1-31, or NULL for 'no day set', which is what "
            "every row carries until a reader types one. A monthly target has a day it is due ('the "
            "streaming subscription on the 23rd') and ours named one only on the two DATED "
            "kinds, which is a different column: `target_date` is a calendar date on a deadline, "
            "this is a recurring day inside every month. It is also what makes the pill's half "
            "possible: without it, the clause naming an envelope that falls due this month and is "
            "still empty can never fire for the two most-used kinds (designer, 10 September 2026)."
        ),
    )
    target_snoozed_month: Mapped[str | None] = mapped_column(
        String(7),
        nullable=True,
        default=None,
        doc=(
            "The month, as `YYYY-MM`, this target is deliberately skipped for — snoozed. "
            "A MONTH KEY RATHER THAN A BOOLEAN, so the skip is spent when the month "
            "turns and nobody has to remember to switch it back on. It reaches the reader through "
            "one figure: `target_needed` returns 0 for a snoozed month, which takes the envelope "
            "out of the row's target column, the fourth gauge, the 'below target' filter and "
            "auto-assign at once (designer, 10 September 2026)."
        ),
    )
    note: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        doc=(
            "A free note on the envelope, shown only in the envelope detail on the Budgets screen. "
            "It belongs to the envelope and not to a month, so it survives every close. Plain text "
            "with no formatting. NOT the report builder's caption — different column, different "
            "place, different length."
        ),
    )
    rollover_enabled: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        doc="When True, unused budget from the previous month is carried over to the current month (AB F6).",
    )
    icon: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        doc="Lucide icon slug, e.g. 'shopping-cart'. Rendered in the frontend.",
    )
    is_system: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        doc="True for built-in categories that cannot be deleted.",
    )
    is_excluded_from_cashflow: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        doc=(
            "When True: transactions in this category do not count toward the "
            "cashflow KPIs (income/expenses). Intended for 'Construction deposit', "
            "'Own transfer' and other non-recurring items that would otherwise "
            "distort the picture."
        ),
    )
    is_archived: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        doc=(
            "Soft-delete flag (item 9.3). Archived categories no longer appear "
            "in selection dropdowns but stay linked to "
            "historical transactions."
        ),
    )
    is_hidden_from_budgets: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        server_default=false(),
        doc=(
            "Put aside on the Budgets screen, and NOWHERE ELSE -- the designer's V5. A hidden "
            "envelope gets no `budget_envelopes` row for the month, so it is outside budgeted, "
            "spent, available, what it still needs, the four gauges, the foot and all four "
            "filters. NOT `is_archived`, the flag just above it, which is a different fact: "
            "archiving takes a category out of every selection list in the product. Her case is "
            "the one that decides it -- a wedding envelope is over and its balance is not empty, "
            "and a late invoice can still land on it, which archiving would make impossible. "
            "Hiding writes nothing to any envelope; the balance stays on the last row it has."
        ),
    )
    sort_order: Mapped[int | None] = mapped_column(
        nullable=True,
        default=None,
        doc=(
            "Where this category sits on the budget board, when the reader has said. NULL means "
            "they have not, and the board then falls back on the name -- so a database nobody has "
            "reordered lists exactly as it always did. Sorted as (sort_order, name) with NULLs "
            "LAST, which is what keeps a half-ordered board readable: what was placed stays where "
            "it was put, and the rest follows alphabetically underneath. "
            "IT IS NOT DECORATION. Auto-assign fills in board order until Ready to assign is gone "
            "(designer's section 6), so this column IS the priority when the pot is short. Without "
            "it that priority was the alphabet: Boodschappen was funded before Huur because B "
            "comes before H, which nobody chose and no reader could predict."
        ),
    )
    parent_id: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
        default=None,
        doc="FK to the parent category (max. 1 level deep). NULL = top-level.",
    )
    kind: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default=KIND_EXPENSE,
        server_default=KIND_EXPENSE,
        doc=(
            "`income` for `cat_income` and every category under it, `expense` for everything else "
            "— THE definition of an income category (#1042). Five places used to derive it, each "
            "its own way. Never written by hand: `_category_kind_follows_the_tree` below sets it "
            "on every flush from where the category hangs, and the migration that added it "
            "backfilled it from the tree the same way."
        ),
    )

    transactions: Mapped[list[Transaction]] = relationship(
        "Transaction",
        back_populates="category",
        lazy="select",
    )
    rules: Mapped[list[Rule]] = relationship(
        "Rule",
        back_populates="category",
        lazy="select",
    )
    budget_envelopes: Mapped[list[BudgetEnvelope]] = relationship(
        "BudgetEnvelope",
        back_populates="category",
        lazy="select",
    )

    # THE CHECK IS BUILT FROM `TARGET_TYPES`, never written out beside it. A list of allowed values
    # spelled twice is a list that drifts, and the drift is silent: the constraint would keep
    # refusing a type the application had already started writing.
    __table_args__ = (
        Index("ix_categories_name", "name"),
        CheckConstraint(
            "target_type IS NULL OR target_type IN ("
            + ", ".join(f"'{value}'" for value in TARGET_TYPES)
            + ")",
            name="ck_categories_target_type",
        ),
    )

    def __repr__(self) -> str:
        return f"<Category id={self.id!r} name={self.name!r} system={self.is_system!r}>"


def _kind_for(session: Session, category: Category) -> str:
    """Income when the category IS the income root or hangs under an income category."""
    if category.id == INCOME_ROOT_ID or category.parent_id == INCOME_ROOT_ID:
        return KIND_INCOME
    if category.parent_id is None:
        return KIND_EXPENSE
    # A parent in the same flush is not in the identity map yet, so look among the new rows first.
    parent = next(
        (obj for obj in session.new if isinstance(obj, Category) and obj.id == category.parent_id),
        None,
    ) or session.get(Category, category.parent_id)
    return KIND_INCOME if parent is not None and parent.kind == KIND_INCOME else KIND_EXPENSE


@event.listens_for(Session, "before_flush")
def _category_kind_follows_the_tree(session: Session, _flush_context: object, _instances: object) -> None:
    """ONE WRITE POINT FOR `kind` (#1042): every new or changed category takes its kind from the tree.

    A column is only one definition if every writer keeps it. The API (create, and a move to
    another parent) and the demo seeder write through the ORM, so they pass here. Writers that
    do not (a migration, `scripts/erase_instance.py`, a Core insert) set it themselves, and
    `tests/test_category_kind.py` lays the column against the tree after each of them. Code older
    than this listener writes past it, so `app.main` walks the tree again at every start (#1380).
    """
    touched = [obj for obj in (*session.new, *session.dirty) if isinstance(obj, Category)]
    if not touched:
        return
    with session.no_autoflush:
        changed: list[str] = []
        for category in touched:
            kind = _kind_for(session, category)
            if category.kind != kind:
                category.kind = kind
                changed.append(category.id)
        # AND EVERYTHING UNDER IT (#1347). A move changes the kind of the category that moved, and a
        # subcategory under it is not in this flush, so it kept the old kind: a branch moved out of
        # income left its children counted as income. The walk goes down from every category whose
        # kind changed; a child that already agrees ends that branch of the walk.
        while changed:
            parent_id = changed.pop()
            children = session.execute(select(Category).where(Category.parent_id == parent_id)).scalars().all()
            for child in children:
                kind = _kind_for(session, child)
                if child.kind != kind:
                    child.kind = kind
                    changed.append(child.id)
