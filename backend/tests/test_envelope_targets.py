"""A target is what an envelope should HOLD, not what you put in — issue #408.

THE DISTINCTION IS THE WHOLE FEATURE, and it only bites where money carries over. On a category
that does not roll over the two questions have the same answer, which is why `monthly_budget` felt
like a target for a year. On a rollover category they come apart: a monthly_budget of 600 adds 600
on top of whatever carried in, while a target of 600 means "top it up TO 600". Every test below is
written on that seam.

Why a new column rather than reusing `monthly_budget`, pinned here so the reasoning survives:
it is silently zeroed when a category is reparented, and it doubles as the envelope-existence gate
(`monthly_budget > 0`), which would make a target of zero unrepresentable.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_rollover

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


async def _category(db: AsyncSession, cid: str, name: str, **kw) -> Category:
    cat = Category(id=cid, name=name, monthly_budget=kw.pop("monthly_budget", 300.0), **kw)
    db.add(cat)
    await db.flush()
    return cat


async def _envelope(db: AsyncSession, cid: str, *, opening: float, budgeted: float = 0.0) -> None:
    """This month's envelope, with ``opening`` really carried into it from last month.

    IT USED TO WRITE THE OPENING ON THE ROW, and since B2 nothing reads that column: the opening is
    the PREVIOUS month's available, derived. So the carry is staged where a carry actually comes
    from -- a row last month holding exactly that much and nothing spent against it -- and the
    figure under test is produced by the same walk the board uses rather than by the fixture.
    """
    db.add(
        BudgetEnvelope(
            id=f"env_prev_{cid}", month_key=budget_envelopes.shift_month_key(_MONTH, -1),
            category_id=cid, opening_balance=0.0, budgeted_amount=opening, spent_amount=0.0,
            closing_balance=opening, status="open",
        )
    )
    db.add(
        BudgetEnvelope(
            id=f"env_{cid}", month_key=_MONTH, category_id=cid,
            opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
            closing_balance=budgeted, status="open",
        )
    )
    await db.flush()


async def _suggest(db: AsyncSession, cid: str) -> dict[str, float]:
    """The suggestion for one category, through the board's own derived openings, as floats.

    The endpoint hands `suggested_allocations` the running balance it already folded; a test that
    passed its own opening would be checking its own arithmetic against itself.
    """
    derived = await budget_rollover.derived_for_categories(
        db, [await db.get(Category, cid)], month_key=_MONTH
    )
    openings = {k: v.opening_balance for k, v in derived.items()}
    got = await budget_envelopes.suggested_allocations(db, _MONTH, [cid], openings=openings)
    return {k: float(v.amount) for k, v in got.items()}


async def _spend(db: AsyncSession, cid: str, amount: float) -> None:
    """Spend has to be REAL. `ensure_month_envelopes` recomputes `spent_amount` from the month's
    transactions, so a hand-written figure on the row is silently replaced by 0.0 — which is how
    the deficit case below first passed while measuring nothing."""
    db.add(
        Account(
            id=f"acc_{cid}", iban=f"NL91TGT{cid[-8:].rjust(8, '0')}", name="Target",
            balance=0.0, currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db.flush()
    db.add(
        Transaction(
            id=f"txn_{cid}", account_id=f"acc_{cid}", booking_date=date(2026, 6, 12),
            value_date=date(2026, 6, 12), amount=-amount, currency="EUR", category_id=cid,
            counterparty_name="Winkel", is_internal_transfer=False,
        )
    )
    await db.flush()


# ── the seam ──────────────────────────────────────────────────────────────────────────────────


async def test_a_target_tops_the_envelope_up_rather_than_adding_to_it(
    db_session: AsyncSession,
) -> None:
    """THE POINT. 250 carried in, target 600 → suggest 350, not 600. A monthly_budget of 600 would
    have put the envelope at 850, which is the confusion this column exists to end."""
    await _category(db_session, "cat_tgt_a", "Target A", rollover_enabled=True, target_amount=600.0)
    await _envelope(db_session, "cat_tgt_a", opening=250.0)

    got = await _suggest(db_session, "cat_tgt_a")

    assert got["cat_tgt_a"] == pytest.approx(350.0)


async def test_an_envelope_already_over_its_target_suggests_nothing(
    db_session: AsyncSession,
) -> None:
    """700 carried in against a target of 600 suggests 0, never −100. This one-click action adds
    money; it does not take it out, and a negative suggestion would silently do exactly that."""
    await _category(db_session, "cat_tgt_b", "Target B", rollover_enabled=True, target_amount=600.0)
    await _envelope(db_session, "cat_tgt_b", opening=700.0)

    got = await _suggest(db_session, "cat_tgt_b")

    assert got["cat_tgt_b"] == pytest.approx(0.0)


async def test_a_target_of_zero_is_a_real_setting(db_session: AsyncSession) -> None:
    """Unrepresentable if the target had reused `monthly_budget`, because that column doubles as
    the envelope-existence gate — a target of 0 would have deleted the envelope."""
    await _category(db_session, "cat_tgt_c", "Target C", rollover_enabled=True, target_amount=0.0)
    await _envelope(db_session, "cat_tgt_c", opening=120.0)

    got = await _suggest(db_session, "cat_tgt_c")

    assert got["cat_tgt_c"] == pytest.approx(0.0), "0 means 'should hold nothing', not 'no target'"


async def test_without_a_target_the_trailing_median_still_decides(
    db_session: AsyncSession,
) -> None:
    """The default path is untouched: a category with no target keeps the data-driven suggestion,
    so nothing changes for an install that never sets one."""
    await _category(db_session, "cat_tgt_d", "Target D", rollover_enabled=True)
    await _envelope(db_session, "cat_tgt_d", opening=250.0)

    got = await _suggest(db_session, "cat_tgt_d")

    assert "cat_tgt_d" not in got, "no history and no target means no suggestion at all"


# ── the rule that follows the budget ──────────────────────────────────────────────────────────


async def test_a_subcategory_cannot_carry_a_target(client: AsyncClient, db_session: AsyncSession) -> None:
    """An envelope only exists for a budgeted PARENT, so a target on a child would be a setting
    that does nothing — the same reason a subcategory cannot carry a budget."""
    await _category(db_session, "cat_tgt_parent", "Target parent")
    await db_session.commit()

    resp = await client.post(
        "/api/v1/categories",
        json={"name": "Target child", "parent_id": "cat_tgt_parent", "target_amount": 100.0},
    )

    assert resp.status_code == 422, resp.text
    assert "target" in resp.text.lower()


async def test_a_target_survives_a_move_into_a_group(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """IT USED TO BE CLEARED SILENTLY on the reasoning that a subcategory has no envelope. It has
    one now -- a group carries no money and its envelopes carry theirs -- so the target has
    something to fill and stays where the reader put it."""
    await _category(db_session, "cat_tgt_group", "Target group", monthly_budget=0.0)
    await _category(db_session, "cat_tgt_moved", "Target moved", target_amount=400.0)
    await db_session.commit()

    resp = await client.patch(
        "/api/v1/categories/cat_tgt_moved", json={"parent_id": "cat_tgt_group"}
    )
    assert resp.status_code == 200, resp.text

    moved = await db_session.get(Category, "cat_tgt_moved")
    await db_session.refresh(moved)
    assert moved is not None and moved.target_amount == 400.0
    assert moved.parent_id == "cat_tgt_group"


# ── a target does not cap the carry (#1783) ──────────────────────────────────────────────────
#
# #408 capped the carry at the target, and the board never did; the owner's decision of 30 September
# 2026 took the cap out of the close too. `test_a_target_does_not_cap_the_close.py` pins a target
# below the surplus, and a target of zero, against the board; these two pin the rest of the close.


async def test_without_a_target_the_whole_surplus_still_rolls(db_session: AsyncSession) -> None:
    """Without a target the whole surplus rolls, as it does with one."""
    await _category(db_session, "cat_cap_b", "Cap B", rollover_enabled=True)
    db_session.add(
        BudgetEnvelope(
            id="env_cap_b", month_key=_MONTH, category_id="cat_cap_b",
            opening_balance=0.0, budgeted_amount=150.0, spent_amount=0.0,
            closing_balance=150.0, status="open",
        )
    )
    await db_session.flush()

    preview = await budget_envelopes.preview_month_close(
        db_session, month_key=_MONTH, carry_deficit=False
    )
    item = next(i for i in preview.items if i.category_id == "cat_cap_b")

    assert float(item.rollover_out.amount) == pytest.approx(150.0)
    assert float(item.closing_balance.amount) == pytest.approx(0.0)


async def test_a_shortfall_is_not_capped_by_the_target(db_session: AsyncSession) -> None:
    """A target leaves a shortfall alone as it leaves a surplus alone: with `carry_deficit` the
    whole -50 carries (#409's ruling)."""
    await _category(db_session, "cat_cap_c", "Cap C", rollover_enabled=True, target_amount=100.0)
    db_session.add(
        BudgetEnvelope(
            id="env_cap_c", month_key=_MONTH, category_id="cat_cap_c",
            opening_balance=0.0, budgeted_amount=100.0, spent_amount=0.0,
            closing_balance=100.0, status="open",
        )
    )
    await db_session.flush()
    await _spend(db_session, "cat_cap_c", 150.0)

    preview = await budget_envelopes.preview_month_close(
        db_session, month_key=_MONTH, carry_deficit=True
    )
    item = next(i for i in preview.items if i.category_id == "cat_cap_c")

    assert float(item.rollover_out.amount) == pytest.approx(-50.0)
    assert float(item.closing_balance.amount) == pytest.approx(0.0)


async def test_a_budgeted_child_cannot_sit_under_a_target_only_parent(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One predicate on both sides of the branch rule (#1037).

    The routes trigger the check for a row carrying a budget OR a target, but the relatives were
    read on `monthly_budget > 0` alone — so this passed while its mirror (a target-only child under
    a budgeted parent) was refused. A target is a plan for the envelope as a budget is.
    """
    await _category(db_session, "cat_tgt_only_parent", "Target-only parent", monthly_budget=0.0, target_amount=600.0)
    await db_session.commit()

    resp = await client.post(
        "/api/v1/categories",
        json={"name": "Budgeted child", "parent_id": "cat_tgt_only_parent", "monthly_budget": 150.0},
    )

    assert resp.status_code == 422, resp.text
    assert "Target-only parent" in resp.text
