"""Pressing "to their target" finishes the month, rather than leaving the red behind.

WHAT IT USED TO DO. `toTarget` computed one figure per envelope -- the distance to its target -- and
nothing else. So the reader pressed it, the pool emptied, and an envelope that was 29 in the red was
still 29 in the red. The button did not lie; it omitted, which on a money screen is the same thing.

WHAT ONE PRESS HAS TO DO is three things: fund the targets in their order, cover what is still
coming, and clear what was overspent. Ours did one of the three.

WHY THE THREE ARE ADDED AND NOT MAXED, which is the case these tests exist to pin: they are
different claims on the same envelope. A category that is 29 in the red AND owes 210 next week needs
both. Taking the larger would leave the smaller unfunded and still call the month finished -- the
same defect in a new place.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import EnvelopeRow, _needed_to_finish_the_month

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


def _eur(amount: float) -> Money:
    return Money(Decimal(repr(amount)), "EUR")


def _row(*, budgeted: float, target: float | None, target_type: str | None) -> EnvelopeRow:
    return EnvelopeRow(
        envelope=BudgetEnvelope(
            id="env_x", month_key=_MONTH, category_id="cat_x",
            opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
        ),
        category=Category(
            id="cat_x", name="Clothing", monthly_budget=budgeted,
            target_amount=target, target_type=target_type,
        ),
    )


async def test_it_clears_the_red_even_with_no_target_at_all() -> None:
    """THE CASE THAT WAS BROKEN. No target means the old formula asked for nothing, so a red
    envelope stayed red through a press that emptied the pool."""
    needed = _needed_to_finish_the_month(
        _row(budgeted=100.0, target=None, target_type=None),
        available=_eur(-29.0), coming=_eur(0.0), month_key=_MONTH, base="EUR",
    )

    assert needed is not None and needed.amount == Decimal("29")


async def test_it_covers_the_red_and_then_funds_the_target_in_full() -> None:
    """Where the two meet, the press covers the overspending AND funds the target in full:
    29 to get back to zero, then 300 - 100 assigned."""
    needed = _needed_to_finish_the_month(
        _row(budgeted=100.0, target=300.0, target_type="monthly"),
        available=_eur(-29.0), coming=_eur(0.0), month_key=_MONTH, base="EUR",
    )

    assert needed is not None and needed.amount == Decimal("229")


async def test_it_funds_what_is_still_coming() -> None:
    """An envelope holding 90 with 210 due needs 120 more, and that is the whole of gap 1's other
    half: seeing the charge is worth something, funding it is worth more."""
    needed = _needed_to_finish_the_month(
        _row(budgeted=90.0, target=None, target_type=None),
        available=_eur(90.0), coming=_eur(210.0), month_key=_MONTH, base="EUR",
    )

    assert needed is not None and needed.amount == Decimal("120")


async def test_a_charge_the_target_already_covers_asks_for_nothing_more() -> None:
    """The third step counts only what the first two did not already do. Topping up to 300 with 210
    due leaves 90 over, so the charge needs no money of its own -- adding it again would assign 210
    twice for one debit."""
    needed = _needed_to_finish_the_month(
        _row(budgeted=0.0, target=300.0, target_type="monthly"),
        available=_eur(0.0), coming=_eur(210.0), month_key=_MONTH, base="EUR",
    )

    assert needed is not None and needed.amount == Decimal("300")


async def test_red_and_a_charge_are_both_funded_because_they_are_two_claims() -> None:
    """THE max() TRAP. -29 and 210 coming: the larger alone (210) leaves the envelope at 181 after
    the debit but never repairs the 29 it was already short. Both, and it lands on exactly 210."""
    needed = _needed_to_finish_the_month(
        _row(budgeted=0.0, target=None, target_type=None),
        available=_eur(-29.0), coming=_eur(210.0), month_key=_MONTH, base="EUR",
    )

    assert needed is not None and needed.amount == Decimal("239")


async def test_an_envelope_past_all_three_asks_for_nothing_rather_than_giving_back() -> None:
    """A negative here would hand a surplus to the caller as room to fund somebody else's gap, which
    is a move the reader did not make. Giving money back is what *all back to Ready to assign* is
    for."""
    needed = _needed_to_finish_the_month(
        _row(budgeted=400.0, target=300.0, target_type="monthly"),
        available=_eur(400.0), coming=_eur(50.0), month_key=_MONTH, base="EUR",
    )

    assert needed is not None and needed.amount == Decimal("0")


async def test_the_board_reports_the_wider_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """END TO END, because the three steps above are arithmetic and the button is what the reader
    presses. A red envelope with no target used to make the preview offer nothing."""
    db_session.add(
        Account(
            id="acc_fill", iban="NL91SPNRFILL0001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    # The test database ships nine budgeted categories; a preview over the board would measure
    # theirs too and the assertion would be about somebody else's envelopes.
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add(Category(id="cat_fill", name="Clothing", monthly_budget=100.0))
    await db_session.flush()
    db_session.add(
        BudgetEnvelope(
            id="env_fill", month_key=_MONTH, category_id="cat_fill",
            opening_balance=0.0, budgeted_amount=100.0, spent_amount=0.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=0.0, status="open",
        )
    )
    day = date(2026, 6, 4)
    db_session.add(
        Transaction(
            id="txn_fill", account_id="acc_fill", booking_date=day, value_date=day,
            amount=-129.0, currency="EUR", category_id="cat_fill",
            counterparty_name="Winkel", is_internal_transfer=False,
        )
    )
    await db_session.commit()

    preview = await client.get(
        "/api/v1/budgets/envelopes/auto-assign",
        params={"month_key": _MONTH, "strategy": "toTarget"},
    )
    assert preview.status_code == 200, preview.text
    option = next(
        item for item in preview.json()["options"] if item["strategy"] == "toTarget"
    )

    # Clearing the red takes nothing out of Ready to assign, which never held it (#2826, APP-4):
    # the line costs the pool nothing, and nothing is short.
    assert option["applies"] == pytest.approx(0.0)
    assert option["wanted"] == pytest.approx(0.0)

    pressed = await client.post(
        "/api/v1/budgets/envelopes/auto-assign", json={"month_key": _MONTH, "strategy": "toTarget"}
    )
    assert pressed.status_code == 200, pressed.text
    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert board.status_code == 200, board.text
    item = next(i for i in board.json()["items"] if i["category_id"] == "cat_fill")
    assert item["available_amount"] == pytest.approx(0.0), (
        "the envelope is 29 in the red with no target, and filling the month means clearing it"
    )
