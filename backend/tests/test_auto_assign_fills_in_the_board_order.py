"""Auto-assign fills in the order the board draws (#2130, her B6 of 5 October 2026).

"Automatisch verdelen volgt de volgorde van het bord. Wat je bovenaan ziet, wordt als eerste
gevuld." The board draws its groups in their heads' order (`sort_order`, NULLs last, then the
name), the envelopes without a group last, and each group's rows in their own order. Auto-assign
read the rows in one flat list ordered by their own `sort_order` and name, so with nothing
reordered the alphabet of the envelopes decided who was funded, not the board: "Aa cinema" under
Leisure before "Zz rent" under Household, though Household stands above Leisure.

Every envelope asks for the same amount and the pot has room for fewer of them, so who is funded
is the order and nothing else. Each case is one the flat order answers differently.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"
_WANT = 200.0


async def _pot(db: AsyncSession, amount: float) -> None:
    """A month whose only envelopes are the case's own, and `amount` to distribute."""
    for cat in (await db.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2130", iban="NL91SPNORDR000001", name="Payment account",
            balance=amount, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    if amount:
        db.add(
            Transaction(
                id="txn_2130_income", account_id="acc_2130",
                booking_date=date(2026, 6, 1), value_date=date(2026, 6, 1),
                amount=amount, currency="EUR",
            )
        )


def _head(db: AsyncSession, cid: str, name: str, sort_order: int | None = None) -> None:
    """A group's head: a category with no budget of its own."""
    db.add(Category(id=cid, name=name, monthly_budget=0.0, sort_order=sort_order))


def _envelope(
    db: AsyncSession,
    cid: str,
    name: str,
    parent: str | None,
    sort_order: int | None = None,
    *,
    dated: bool = False,
) -> None:
    """An envelope asking for `_WANT`, empty this month; under `parent`, or without a group."""
    db.add(
        Category(
            id=cid, name=name, parent_id=parent, monthly_budget=0.0, sort_order=sort_order,
            target_amount=_WANT,
            target_type="byDate" if dated else "monthly",
            target_date=date(2026, 6, 28) if dated else None,
        )
    )
    db.add(
        BudgetEnvelope(
            id=f"env_{cid}_{_MONTH}", month_key=_MONTH, category_id=cid,
            opening_balance=0.0, budgeted_amount=0.0, spent_amount=0.0, closing_balance=0.0,
            rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )


async def _issue_board(db: AsyncSession, pot: float, *, dated: bool = False) -> None:
    """The issue's board: "Zz rent" under Household, "Aa cinema" under Leisure, "Aaa loose" alone."""
    await _pot(db, pot)
    _head(db, "cat_2130_household", "Household")
    _head(db, "cat_2130_leisure", "Leisure")
    _envelope(db, "cat_2130_rent", "Zz rent", "cat_2130_household", dated=dated)
    _envelope(db, "cat_2130_cinema", "Aa cinema", "cat_2130_leisure", dated=dated)
    _envelope(db, "cat_2130_loose", "Aaa loose", None, dated=dated)
    await db.commit()


async def _to_target(client: AsyncClient) -> dict:
    resp = await client.post(
        "/api/v1/budgets/envelopes/auto-assign", json={"month_key": _MONTH, "strategy": "toTarget"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _assigned(client: AsyncClient) -> dict[str, float]:
    """What each envelope holds assigned after the run, by name; an empty one is left out."""
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})).json()
    return {i["category_name"]: i["budgeted_amount"] for i in board["items"] if i["budgeted_amount"] > 0.005}


async def test_the_group_drawn_first_is_funded_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Household before Leisure by the heads' names, so "Zz rent" before "Aa cinema"."""
    await _issue_board(db_session, _WANT)

    result = await _to_target(client)

    assert result["eligible_count"] == 3
    assert result["funded_count"] == 1
    assert await _assigned(client) == {"Zz rent": pytest.approx(_WANT)}


async def test_the_envelopes_without_a_group_are_funded_last(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Room for two: both grouped envelopes, never "Aaa loose", first by its name alone."""
    await _issue_board(db_session, 2 * _WANT)

    result = await _to_target(client)

    assert result["funded_count"] == 2
    assert set(await _assigned(client)) == {"Zz rent", "Aa cinema"}


async def test_a_group_the_reader_moved_up_is_funded_first(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Leisure placed above Household: the board draws it first, so its row is funded, though the
    other group's row comes first by name."""
    await _pot(db_session, _WANT)
    _head(db_session, "cat_2130_household", "Household", sort_order=1)
    _head(db_session, "cat_2130_leisure", "Leisure", sort_order=0)
    _envelope(db_session, "cat_2130_rent", "Aa rent", "cat_2130_household")
    _envelope(db_session, "cat_2130_cinema", "Zz cinema", "cat_2130_leisure")
    await db_session.commit()

    await _to_target(client)

    assert set(await _assigned(client)) == {"Zz cinema"}


async def test_a_placed_head_comes_before_one_without_a_place(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """NULLs last, as the board sorts: Leisure has a place and Household has none."""
    await _pot(db_session, _WANT)
    _head(db_session, "cat_2130_household", "Household")
    _head(db_session, "cat_2130_leisure", "Leisure", sort_order=5)
    _envelope(db_session, "cat_2130_rent", "Aa rent", "cat_2130_household")
    _envelope(db_session, "cat_2130_cinema", "Zz cinema", "cat_2130_leisure")
    await db_session.commit()

    await _to_target(client)

    assert set(await _assigned(client)) == {"Zz cinema"}


async def test_within_a_group_the_rows_keep_their_own_order(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Household holds "Zz rent", placed first, and "Bb water"; Leisure holds "Aa cinema". Room for
    one and a half: the whole of Household's first row, the rest to its second, none to Leisure."""
    await _pot(db_session, 1.5 * _WANT)
    _head(db_session, "cat_2130_household", "Household")
    _head(db_session, "cat_2130_leisure", "Leisure")
    _envelope(db_session, "cat_2130_rent", "Zz rent", "cat_2130_household", sort_order=0)
    _envelope(db_session, "cat_2130_water", "Bb water", "cat_2130_household")
    _envelope(db_session, "cat_2130_cinema", "Aa cinema", "cat_2130_leisure")
    await db_session.commit()

    await _to_target(client)

    assert await _assigned(client) == {
        "Zz rent": pytest.approx(_WANT),
        "Bb water": pytest.approx(0.5 * _WANT),
    }


async def test_the_dated_envelope_named_is_the_first_the_board_draws(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Nothing in the pot and all three due on the 28th: the pill names "Zz rent", drawn first."""
    await _issue_board(db_session, 0.0, dated=True)

    result = await _to_target(client)

    assert result["funded_count"] == 0
    assert result["unfunded_dated_category_id"] == "cat_2130_rent"
