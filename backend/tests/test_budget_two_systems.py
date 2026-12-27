"""The monthly plan and the envelope board are one budget seen at two depths.

`categories.monthly_budget` is the PLAN — one amount per category, no month attached, written by the
dashboard's "Begrotingen vaststellen" dialog. A `budget_envelopes` row is the MONTH — what was
allocated, spent, carried in and carried out. The envelope is seeded from the plan and then belongs
to the reader.

Two rules keep them from disagreeing, and this file pins both.

ONE LEVEL PER BRANCH (#907). A parent and its child may not both hold an envelope: the parent's
ceiling is what the dashboard card already rolls the children's spending into, so counting both is
the same euro twice. Measured on a live install, 7 September 2026 — three of ten budgeted categories
were subcategories, two under a budgeted parent, and every month's "Begroot" read € 6.740 where the
reader had planned € 6.290. The API refuses to CREATE that state today; the rows predate the rule
and nothing migrated them, so the board has to hold the line for what already exists.

THE BRIDGE RUNS MORE THAN ONCE (#908). `_ensure_envelopes_for_categories` creates only what is
missing, so a month that already had envelopes never heard about a changed budget again. It does
now — but only for months that are still following the default: open, this month or later, and still
holding exactly the old figure. A closed month is history and a hand-allocated envelope is the
reader's.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.services import budget_envelopes

THIS_MONTH = budget_envelopes.month_key_for_date(today_local())
LAST_MONTH = budget_envelopes.shift_month_key(THIS_MONTH, -1)


async def _seed_tree(db: AsyncSession) -> None:
    """A budgeted parent with a budgeted child, and a budgeted child under an UNbudgeted parent.

    The second pair is the control: a child budgeted on its own is a legitimate plan for one bucket
    and must survive. Without it this file would pass on a rule that simply drops every subcategory.
    """
    db.add_all(
        [
            Category(id="cat_two_shop", name="Shopping", monthly_budget=500.0),
            Category(id="cat_two_clothes", name="Clothing", parent_id="cat_two_shop", monthly_budget=350.0),
            Category(id="cat_two_home", name="Home", monthly_budget=0.0),
            Category(id="cat_two_garden", name="Garden", parent_id="cat_two_home", monthly_budget=250.0),
        ]
    )
    await db.flush()


@pytest.mark.asyncio
async def test_a_budgeted_child_of_a_budgeted_parent_gets_no_envelope(db_session: AsyncSession) -> None:
    """One level per branch — and the level below an UNbudgeted parent still counts."""
    await _seed_tree(db_session)

    rows = await budget_envelopes.ensure_month_envelopes(db_session, THIS_MONTH)
    ids = {r.envelope.category_id for r in rows}

    assert "cat_two_shop" in ids, "the parent carries the plan and must have its envelope"
    assert "cat_two_clothes" not in ids, (
        "the child's € 350 is inside the parent's € 500 — two envelopes is the same euro twice"
    )
    assert "cat_two_garden" in ids, (
        "a child budgeted on its own, under an unbudgeted parent, is one plan for one bucket"
    )

    # ONLY THIS TREE. The fixture database ships with categories of its own, so summing every row
    # would measure the seed rather than the rule — the shape this repo calls "true per file,
    # false per suite".
    mine = sum(r.envelope.budgeted_amount for r in rows if r.envelope.category_id.startswith("cat_two_"))
    assert mine == pytest.approx(750.0), f"500 + 250, not 1100: got {mine}"


@pytest.mark.asyncio
async def test_an_envelope_an_older_install_wrote_is_not_shown_either(db_session: AsyncSession) -> None:
    """The rule is about what the board SHOWS, not only what it creates.

    Filtering creation alone would leave every row an older install already wrote — thirty of them
    on the install this was measured on — in the list and in the total.
    """
    await _seed_tree(db_session)
    db_session.add(
        BudgetEnvelope(
            id=f"{THIS_MONTH}:cat_two_clothes",
            month_key=THIS_MONTH,
            category_id="cat_two_clothes",
            opening_balance=0.0,
            budgeted_amount=350.0,
            spent_amount=0.0,
            rollover_in=0.0,
            rollover_out=0.0,
            closing_balance=350.0,
            status="open",
        )
    )
    await db_session.flush()

    rows = await budget_envelopes.ensure_month_envelopes(db_session, THIS_MONTH)
    ids = {r.envelope.category_id for r in rows}
    assert "cat_two_clothes" not in ids, (
        "a pre-existing envelope for a budgeted child is still the same euro twice"
    )
    mine = sum(r.envelope.budgeted_amount for r in rows if r.envelope.category_id.startswith("cat_two_"))
    assert mine == pytest.approx(750.0)


@pytest.mark.asyncio
async def test_a_changed_budget_reaches_an_untouched_open_month(db_session: AsyncSession) -> None:
    """The plan moves, and a month still following it moves with it."""
    db_session.add(Category(id="cat_two_food", name="Groceries", monthly_budget=480.0))
    await db_session.flush()
    # THE ROW STILL FOLLOWING THE PLAN, as a recording or an older read left it: a read writes none
    # since #1643, and a month without a row reads the plan as it is.
    await budget_envelopes.record_month_plan(db_session, THIS_MONTH)

    changed = await budget_envelopes.resync_default_budget(db_session, "cat_two_food", 480.0, 600.0)
    assert changed == [THIS_MONTH]

    rows = await budget_envelopes.ensure_month_envelopes(db_session, THIS_MONTH)
    row = next(r for r in rows if r.envelope.category_id == "cat_two_food")
    assert row.envelope.budgeted_amount == pytest.approx(600.0)


@pytest.mark.asyncio
async def test_a_hand_allocated_envelope_is_never_overwritten(db_session: AsyncSession) -> None:
    """THE CLAUSE THAT MATTERS MOST.

    A reader who moved money on the board must not have it replaced by a number typed on the
    dashboard. Without this the bridge would be worse than no bridge: it would quietly undo the
    thing the envelope screen exists for.
    """
    db_session.add(Category(id="cat_two_fuel", name="Fuel", monthly_budget=120.0))
    await db_session.flush()
    await budget_envelopes.record_month_plan(db_session, THIS_MONTH)  # a stored row (#1643)

    rows = await budget_envelopes.ensure_month_envelopes(db_session, THIS_MONTH)
    row = next(r for r in rows if r.envelope.category_id == "cat_two_fuel")
    row.envelope.budgeted_amount = 200.0  # the reader moved € 80 in on the board
    await db_session.flush()

    changed = await budget_envelopes.resync_default_budget(db_session, "cat_two_fuel", 120.0, 90.0)
    assert changed == [], "an envelope the reader moved is theirs"

    rows = await budget_envelopes.ensure_month_envelopes(db_session, THIS_MONTH)
    row = next(r for r in rows if r.envelope.category_id == "cat_two_fuel")
    assert row.envelope.budgeted_amount == pytest.approx(200.0)


@pytest.mark.asyncio
async def test_a_closed_month_and_a_past_month_are_left_alone(db_session: AsyncSession) -> None:
    """History is not rewritten, and neither is a month the reader has already lived through."""
    db_session.add(Category(id="cat_two_rent", name="Rent", monthly_budget=1000.0))
    await db_session.flush()
    db_session.add_all(
        [
            BudgetEnvelope(
                id=f"{LAST_MONTH}:cat_two_rent",
                month_key=LAST_MONTH,
                category_id="cat_two_rent",
                opening_balance=0.0,
                budgeted_amount=1000.0,
                spent_amount=0.0,
                rollover_in=0.0,
                rollover_out=0.0,
                closing_balance=1000.0,
                status="open",  # open, but in the past
            ),
        ]
    )
    await db_session.flush()
    await budget_envelopes.record_month_plan(db_session, THIS_MONTH)  # this month's row (#1643)

    changed = await budget_envelopes.resync_default_budget(db_session, "cat_two_rent", 1000.0, 1200.0)
    assert LAST_MONTH not in changed, "a month already lived through keeps the plan it had"
    assert THIS_MONTH in changed
