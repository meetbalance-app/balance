"""The demo dataset must be a state the product can actually reach.

WHY THIS FILE EXISTS. The demo seed is not a fixture in the usual sense — it is what a stranger
sees when they open the public demo, it is what the review instance was built from, and it is what
several measurements in this repo were taken against. A seed the product would REFUSE is not a
fixture, it is a different product, and measuring on it produces bug reports about states no
installation can occupy. #906 was exactly that: filed against "the envelope board budgets income",
measured on a tree where Salary stood at top level carrying 3850, and withdrawn once a real
install was read.

WHAT THE API ENFORCES, and what this asserts against the seeded database:

1. ONE BUDGET PER BRANCH: a category and its parent never both carry one. `POST /categories` and
   `PATCH` both refuse it, because the dashboard rolls a child's spending into its parent's
   ceiling and would read the same euro in each. The rule used to be the narrower "no budget on a
   subcategory", and that refused the arrangement the designer's Budgets screen is built on -- a
   GROUP carrying nothing, holding envelopes that carry their own figures.
2. The tree is at most one level deep — the same rule, from the other side.
3. Income has a root. The shipped taxonomy hangs `cat_salary` under `cat_income`; the seed had no
   `cat_income` at all, so its income categories were top-level rows carrying spend budgets.
4. Every category a transaction points at has a `categories` row. Without this a screen prints the
   raw key at a reader — which the public demo did, for 54 rows, until `cat_shopping` was added.
5. Every seeded envelope belongs to a category the board will actually show. `ensure_month_envelopes`
   drops a child of a budgeted parent (#907), so an envelope seeded for one is written and then
   filtered out: money in the database that no screen totals.

These are asserted against the SEEDED DATABASE rather than against the source list, so a future
seeding path that writes categories some other way is covered by the same rules.
"""

from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import demo_data

# BOTH HOUSEHOLDS (#1822): the Dutch one and the American one each seed their own budgets,
# targets and envelopes on the shipped tree, and each is what a visitor of its demo backend sees.
pytestmark = pytest.mark.parametrize("household", demo_data.DEMO_HOUSEHOLDS)


async def _categories(household: str) -> list[Category]:
    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        return list((await session.execute(select(Category))).scalars().all())


@pytest.mark.asyncio
async def test_no_branch_carries_a_budget_at_two_levels(household: str) -> None:
    cats = {c.id: c for c in await _categories(household)}
    offenders = [
        (c.id, c.parent_id, c.monthly_budget, c.target_amount)
        for c in cats.values()
        if c.parent_id is not None
        and ((c.monthly_budget or 0.0) > 0 or c.target_amount is not None)
        and (cats[c.parent_id].monthly_budget or 0.0) > 0
    ]
    assert offenders == [], (
        "a parent and its child both claiming reads the same euro twice, and the API refuses it in "
        f"both directions, so these rows describe a tree no installation can reach: {offenders}"
    )


@pytest.mark.asyncio
async def test_the_demo_shows_a_group_and_a_budgeted_parent_side_by_side(household: str) -> None:
    """BOTH SHAPES, because the product supports both and a fixture showing one leaves the other
    unexercised -- and every screenshot and design round is taken on this seed.

    A GROUP is the designer's Budgets screen: a parent carrying no money of its own with budgeted
    envelopes inside it. A BUDGETED PARENT is the simple budget this product has always had: one
    ceiling over its subcategories, which the dashboard rolls their spending into. What the rule
    above forbids is a branch doing both at once.
    """
    cats = list(await _categories(household))
    children = {c.id: [k for k in cats if k.parent_id == c.id] for c in cats}

    groups = [
        c.name
        for c in cats
        if children[c.id]
        and (c.monthly_budget or 0.0) == 0
        and any((k.monthly_budget or 0.0) > 0 for k in children[c.id])
    ]
    budgeted_parents = [c.name for c in cats if children[c.id] and (c.monthly_budget or 0.0) > 0]

    assert groups, "no group with budgeted envelopes in it — her Budgets screen has nothing to draw"
    assert budgeted_parents, "no budgeted parent — the simple budget is unexercised in the demo"


@pytest.mark.asyncio
async def test_the_demo_carries_one_of_every_target_kind(household: str) -> None:
    """A target column with nothing in it teaches nothing, and this seed is what the public demo,
    the review instance and every screenshot are built from. EVERY kind, because the whole point of
    the kind is that the same amount means something different under each.

    IT READS `TARGET_TYPES` RATHER THAN SPELLING THE LIST, and that is the correction rather than a
    style. This test named six kinds by hand and went red on 11 September 2026 for the right
    reason and in the wrong direction: two more kinds had been added and the demo had grown to
    match, so the assertion failed on the improvement. A copy of a list is a second definition, and
    the one that drifts is always the copy.
    """
    from app.models.category import TARGET_TYPES

    kinds = {c.target_type for c in await _categories(household) if c.target_type}
    assert kinds == set(TARGET_TYPES), (
        f"the demo is missing target kinds: {sorted(set(TARGET_TYPES) - kinds)}"
    )
    without = [
        c.name
        for c in await _categories(household)
        if (c.monthly_budget or 0.0) > 0 and c.target_type is None
    ]
    assert without, "every budgeted category has a target, so the em-dash state is never on screen"


@pytest.mark.asyncio
async def test_the_tree_is_at_most_one_level_deep(household: str) -> None:
    cats = await _categories(household)
    parents = {c.id: c.parent_id for c in cats}
    too_deep = [c.id for c in cats if c.parent_id is not None and parents.get(c.parent_id) is not None]
    assert too_deep == [], f"a grandchild cannot exist — the API refuses it: {too_deep}"
    orphans = [c.id for c in cats if c.parent_id is not None and c.parent_id not in parents]
    assert orphans == [], f"a parent that is not itself a row: {orphans}"


@pytest.mark.asyncio
async def test_income_hangs_under_its_own_root_and_carries_no_budget(household: str) -> None:
    """A budget on income is a plan to spend it, and the envelope board offered to allocate one."""
    cats = {c.id: c for c in await _categories(household)}
    assert "cat_income" in cats, (
        "the shipped taxonomy has an income root and the seed had none, so Salary and Freelance "
        "stood at top level — which is how #906 came to be filed against a state no install has"
    )
    root = cats["cat_income"]
    assert root.parent_id is None
    for cid in ("cat_salary", "cat_income_other"):
        assert cid in cats, f"{cid} vanished from the seed"
        assert cats[cid].parent_id == "cat_income", f"{cid} must hang under the income root"
        assert (cats[cid].monthly_budget or 0.0) == 0.0, f"{cid} carries a spend budget"


@pytest.mark.asyncio
async def test_every_category_a_transaction_names_has_a_row(household: str) -> None:
    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        known = set((await session.execute(select(Category.id))).scalars().all())
        used = (
            await session.execute(
                select(Transaction.category_id, func.count())
                .where(Transaction.category_id.is_not(None))
                .group_by(Transaction.category_id)
            )
        ).all()
    missing = [(cid, n) for cid, n in used if cid not in known]
    assert missing == [], (
        "a transaction pointing at a category with no row makes every naming surface print the "
        f"raw key at a reader — on the public demo too: {missing}"
    )


@pytest.mark.asyncio
async def test_every_seeded_envelope_is_one_the_board_will_show(household: str) -> None:
    """Seeded money the board filters back out is money no screen totals.

    `ensure_month_envelopes` excludes a category whose parent already carries a budget, because the
    parent's ceiling already contains the child's spending (#907). An envelope seeded for such a
    child is written to the database and then dropped from every list and every sum.
    """
    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        cats = {c.id: c for c in (await session.execute(select(Category))).scalars().all()}
        env_cat_ids = set(
            (await session.execute(select(BudgetEnvelope.category_id))).scalars().all()
        )
    budgeted = {cid for cid, c in cats.items() if (c.monthly_budget or 0.0) > 0}
    hidden = sorted(
        cid
        for cid in env_cat_ids
        if cid in cats and cats[cid].parent_id in budgeted
    )
    assert hidden == [], f"envelopes seeded for a child of a budgeted parent, so never shown: {hidden}"


@pytest.mark.asyncio
async def test_the_demo_has_envelopes_put_aside_with_a_balance_each(household: str) -> None:
    """Her V5 line — *Show 2 hidden envelopes*, the sentence that they count for nothing here, and
    *Bring back* on each — had nothing to draw in the demo, which is what the public demo, the
    review instance and every screenshot are built from.

    TWO, so the plural string is on the screen too, and each with a real balance: `hidden_envelopes`
    reads the LAST row a hidden category has, so one with no row at all would sit on that line with
    nothing beside its name.
    """
    cats = await _categories(household)
    aside = [c for c in cats if c.is_hidden_from_budgets]

    assert len(aside) >= 2, "her hidden-envelopes line has nothing to show, or cannot show its plural"
    assert all(not c.is_archived for c in aside), (
        "a put-aside envelope that is also archived is off that line entirely — hiding is not archiving"
    )

    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        rows = list(
            (
                await session.execute(
                    select(BudgetEnvelope).where(
                        BudgetEnvelope.category_id.in_([c.id for c in aside])
                    )
                )
            ).scalars().all()
        )
    by_category = {c.id: [r for r in rows if r.category_id == c.id] for c in aside}
    for cat in aside:
        assert by_category[cat.id], f"{cat.name} is put aside with no envelope row, so it has no balance"
        assert any(
            abs(r.closing_balance) > 0.005 for r in by_category[cat.id]
        ), f"{cat.name} kept nothing, so the line says a balance is kept and shows zero"


@pytest.mark.asyncio
async def test_no_put_aside_envelope_is_left_open_in_a_past_month(household: str) -> None:
    """THE ONE THAT WOULD WEDGE THE DEMO. Every past month the demo seeds is closed, and a close
    takes a put-aside envelope's row with the rest of its month (#1659), so a closed month holds no
    open one. An open row for a put-aside category in a past month is a past month left open that
    the automatic close on each boot does not reach back to, and `close_month` then refuses every
    month after it; the boot would swallow that refusal into the log.
    """
    from app.core.timezone import today_local
    from app.services.budget_envelopes import month_key_for_date

    cats = await _categories(household)
    aside = {c.id for c in cats if c.is_hidden_from_budgets}
    this_month = month_key_for_date(today_local())

    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        rows = list(
            (
                await session.execute(
                    select(BudgetEnvelope).where(BudgetEnvelope.status == "open")
                )
            ).scalars().all()
        )
    stuck = [r for r in rows if r.category_id in aside and r.month_key < this_month]
    assert not stuck, (
        "put-aside envelopes left open in a past month: "
        + ", ".join(f"{r.category_id} {r.month_key}" for r in stuck)
        + " — a past month left open, and every later month would refuse behind it"
    )
