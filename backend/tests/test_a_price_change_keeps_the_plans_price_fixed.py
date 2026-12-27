"""A plan's price read from its own repeated amounts (#2784, box 4).

A purchase beside a rise (#2777) is read on a fixed price only: a bill whose own payments stray from
its price by more than a twentieth keeps the plain reading, since a bill that varies with use may
well be paid at any amount. The spread was measured over the whole cluster from its median, so a
plan whose price changed once (6.99 for a few months, then 7.99) or one payment off by more than a
twentieth never got the #2777 reading: the purchase after the rise read as the plan's payment, and
Safe to spend set aside the old price where the rise is due.

The price is now read from the plan's own runs: three or more payments, each within a twentieth of
the one before. A price change between runs, and at most one payment off from both neighbours while
those two agree, leave the price fixed at the newest run's; anything else keeps the plain reading.

Each case is measured as what Safe to spend sets aside for the rest of the month (`bills_due` until
month-end, each bill at `projected_bill`, as the dashboard does) against what it should.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import detect_recurring_expenses
from tests.test_an_old_price_purchase_never_takes_a_rises_place import _RISE, _series, _set_aside

pytestmark = pytest.mark.asyncio

_MONTHS = [*(date(2025, m, 5) for m in range(6, 13)), *(date(2026, m, 5) for m in (1, 2, 3))]


def _plan(prices: dict[int, str], default: str = "7.99") -> list[tuple[date, str]]:
    """7.99 on the 5th, June 2025 to March 2026, with the price of the n-th month (from 0) in ``prices``."""
    return [(day, prices.get(n, default)) for n, day in enumerate(_MONTHS)]


_CHANGED = _plan({0: "6.99", 1: "6.99", 2: "6.99"})
_RAISED = _plan(dict.fromkeys(range(6), "6.99"))
_ONE_OFF = _plan({3: "8.49"})


@pytest.mark.parametrize(
    ("history", "main"),
    [(_CHANGED, "7.99"), (_RAISED, "6.99"), (_ONE_OFF, "7.99")],
    ids=["three-months-at-6.99", "six-months-at-6.99", "one-payment-at-8.49"],
)
@pytest.mark.parametrize(
    "purchases",
    [[(date(2026, 4, 19), "5.00")], [(date(2026, 4, 14), "4.50"), (date(2026, 4, 19), "5.00")]],
    ids=["one-purchase", "two-purchases"],
)
async def test_a_purchase_after_a_rise_on_a_plan_whose_price_changed_leaves_the_rise_set_aside(
    db_session: AsyncSession, history: list[tuple[date, str]], main: str, purchases: list[tuple[date, str]]
) -> None:
    """The plan's price changed once, or one payment was off by more than a twentieth; then the rise
    to 17.99 on 5 April and a purchase (or two) at the old level on 14 and 19 April. On 1 May 17.99 is
    due on 5 May; main read the last purchase as the payment and set aside ``main``."""
    iban = "NL00TEST0000027846"
    await _series(db_session, "27846", iban, [*history, _RISE, *purchases])

    assert await _set_aside(db_session, iban, date(2026, 5, 1)) == Decimal("17.99")
    group = next(g for g in await detect_recurring_expenses(db_session, reference=date(2026, 5, 1)) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 5)


@pytest.mark.parametrize(
    "history",
    [_plan({3: "8.49", 6: "8.49"}), _plan({8: "8.99", 9: "8.99"}), _plan({7: "8.49", 8: "8.99"})],
    ids=["two-payments-off", "a-newest-run-of-two", "two-in-a-row-off"],
)
async def test_a_plan_without_a_fixed_price_keeps_the_plain_reading(
    db_session: AsyncSession, history: list[tuple[date, str]]
) -> None:
    """Two payments off, a newest price paid only twice, or two payments in a row off: no fixed price,
    so the 5.00 on 19 April after the rise stays the plan's payment, as on main."""
    iban = "NL00FLIX0000027847"
    await _series(db_session, "27847", iban, [*history, _RISE, (date(2026, 4, 19), "5.00")])

    group = next(g for g in await detect_recurring_expenses(db_session, reference=date(2026, 5, 1)) if g.key_value == iban)
    assert group.last_date == date(2026, 4, 19)
