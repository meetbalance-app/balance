"""What an envelope still has coming this month, from the recurring charges already detected.

WHY THIS EXISTS. Balance has known about recurring expenses for months
(`services/recurring_expenses.py` groups them, dates them and prices them, and the subscriptions
screen draws them) and the budget board has never looked. In an envelope plan a scheduled
transaction belongs to the plan — an envelope shows what is still coming and what will be left after
it, an under-funded one is flagged, and filling the month funds them and uses their dates to decide
what gets money first. Here an envelope
holding EUR 90 with a EUR 210 direct debit four days out looked like an envelope that was fine.

Her spec asks for it in two places and neither was built: the envelope row's subline
(`uit augustus EUR 120 · EUR 210 gepland`, section 6) and the detail's transaction list, where
planned payments sit under the real ones in muted ink with `· gepland` (section 7).

ONLY ON THE CURRENT MONTH, and that is hers rather than a simplification. Her section 9 table gives
`gepland` for the current month and takes it off both neighbours: on a past month *"een geplande
betaling in een maand die geweest is, is geen betaling"*, and a future month shows neither the inbox
nor the planned line. That is what makes this cheap — there is no projecting a cadence forward, only
reading the next expected date the detector already computed.

AND ONLY WHAT IS STILL TO COME, by the test the Safe-to-spend card and the forecast use
(`recurring_expenses.bills_due`, #1608). A charge that happened is in `spent` already, where
the board folds it, and its booking moved the detector's next expected date a cadence on, so it is
not planned a second time — the same euro twice is the one thing this board's invariant forbids. A
charge whose expected date has come with nothing booked has not happened: it stays planned until
the bank books it. This read an expected date that had come as "happened or never will", so from
that day until the debit booked, the envelope looked funded while the money was still to go.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). The prices are `recurring_expenses`' own
`Money` of the base (`projected_bill`), each rounded once where the detector makes it. The total
is the exact sum of the charges as listed, and where the month lands is the available minus that
total, a subtraction that never rounds. `test_budget_planned_parity.py` holds them to the float sums.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_minor
from app.core.timezone import today_local
from app.models.subscription_profile import SubscriptionProfile
from app.services import fx
from app.services.budget_envelopes import (
    board_subtrees,
    cashflow_excluded_category_ids,
    month_bounds,
    normalize_month_key,
)
from app.services.recurring_expenses import (
    bills_due,
    detect_recurring_expenses,
    projected_bill,
    stopped_by_reader,
)

#: One charge still due: its expected date, its name and its price in the base, None unpriced.
Charge = tuple[date, str, Money | None]


@dataclass(frozen=True)
class PlannedCharges:
    """What one envelope still expects this month, exactly, in the installation's base (#1849)."""

    #: Positive, each charge at the price Safe to spend sets aside for it (#1611), added exactly.
    #: A charge with no price is not in it; it is in `count` and `charges_in_base` (#1581).
    total_in_base: Money
    count: int
    #: The earliest one still to come — what a reading line would name first.
    next_date: date
    #: Each charge on its own: `(date, name, amount)`, oldest first, the amount None where the
    #: charge has no price (#1581).
    #:
    #: THE ROW SUMS THEM AND THE DETAIL LISTS THEM, which is her §7: the left-hand column carries
    #: "Geplande betalingen uit Terugkerend eronder in gedempte inkt met `· gepland`". A total
    #: cannot say WHICH payment is coming, and on an envelope holding € 90 against € 210 expected
    #: that is exactly what the reader needs to see.
    charges_in_base: tuple[Charge, ...] = ()


def _in_order(charge: Charge) -> tuple[date, str, bool, int]:
    """Oldest first, then by name and amount, a charge without a price after those with one."""
    on, name, amount = charge
    # nan-ok: a sort key; `amount is None` before it already puts every unpriced charge last.
    return on, name, amount is None, 0 if amount is None else to_minor(amount)


def _envelope_charges(charges: Sequence[Charge], base: str) -> PlannedCharges:
    """One envelope's charges (at least one), ordered, and the exact sum of those with a price."""
    ordered = sorted(charges, key=_in_order)
    priced = [amount for _, _, amount in ordered if amount is not None]
    return PlannedCharges(
        total_in_base=sum(priced, from_minor(0, base)),
        count=len(ordered),
        next_date=ordered[0][0],
        charges_in_base=tuple(ordered),
    )


async def planned_for_month(
    db: AsyncSession,
    *,
    month_key: str,
    category_ids: Sequence[str],
    today: date | None = None,
) -> dict[str, PlannedCharges]:
    """Recurring charges still expected in ``month_key``, per envelope in ``category_ids``.

    Empty for every month but the current one (her section 9), and empty for an envelope that has
    none — a caller reading `.get(cid)` gets `None` and draws nothing, which is what "no news" looks
    like on her row.

    THE ENVELOPE IS THE BRANCH HERE TOO (#1611). Each envelope gathers the charges of its whole
    branch (`board_subtrees`), as its Spent has since #1255. Keyed on the charge's own category, a
    premium filed on a subcategory reached no envelope of the budgeted category above it: Spent
    counted it the day it booked, and nothing said it was coming before that. The budget dialog
    offers top-level categories and the shipped tree files bills on their children, so that was
    most bills. The walk stops where Spent's does — a descendant with an envelope of its own keeps
    its charges — and a charge in no envelope's branch, or on a category excluded from the totals
    (whose spend no envelope counts), is on no envelope, as its spend is.

    SAFE TO SPEND'S PRICE AND TEST (#1611, #1608). Each charge is priced by
    `recurring_expenses.projected_bill` — the last amount when it rose, or when the reader
    keeps a profile for the charge — and counted on each day `recurring_expenses.bills_due` says it
    is still due by the end of the month, as the card's upcoming bills are: expected after today,
    or expected already with nothing booked since. This took the average and a window of its own,
    so a bill that went up had two prices (#1611). Both then dropped a charge on its expected day,
    while its money stayed in the account until the bank booked it (#1608).

    AN UNCONVERTIBLE CHARGE IS STILL COMING (#1581), and never counted as zero, for the same reason
    the detector's own figures are `None` when a currency has no rate: there is no figure
    in the base. It was skipped, and the envelope's expected month-end came out higher than the truth
    by exactly that bill. It is counted and listed, its amount None (null on the wire);
    `total_in_base` adds up the charges that have a price, which is what the pace alert and
    auto-assign can act on, and `expected_end_of_month_in_base` has no answer.
    """
    normalized = normalize_month_key(month_key)
    now = today or today_local()
    start, end_exclusive = month_bounds(normalized)
    if not (start <= now < end_exclusive):
        return {}

    base = await fx.get_base_currency(db)
    groups = await detect_recurring_expenses(db, active_only=True, reference=now)
    profiled = {
        (row.key_kind, row.key_value)
        for row in (
            await db.execute(select(SubscriptionProfile.key_kind, SubscriptionProfile.key_value))
        ).all()
    }
    excluded = set(await cashflow_excluded_category_ids(db))
    # Not a bill the reader paused or canceled (#2825, TIME-3), until the bank books it again.
    stopped = await stopped_by_reader(db, groups)

    def charges_within(counted: set[str]) -> list[Charge]:
        """Weighed per envelope (#2656): the reading of a bill that sets the most aside in THIS one."""
        return [
            # None where there is no price, never left out (#1581).
            (due, bill.label, projected_bill(bill, has_profile=(bill.key_kind, bill.key_value) in profiled))
            for group in groups
            if (group.key_kind, group.key_value) not in stopped
            # Each day until the bank books it, not only until its expected day (#1608, #2006).
            for bill, due in bills_due(
                group,
                today=now,
                until=end_exclusive - timedelta(days=1),
                has_profile=(group.key_kind, group.key_value) in profiled,
                counts=lambda each: each.category_id in counted,
            )
            if bill.category_id in counted
        ]

    planned: dict[str, PlannedCharges] = {}
    for envelope_id, members in (await board_subtrees(db, list(category_ids))).items():
        charges = charges_within({envelope_id, *members} - excluded)
        if charges:
            planned[envelope_id] = _envelope_charges(charges, base)
    return planned


def expected_end_of_month_in_base(
    available: Money | None, planned: PlannedCharges | None
) -> Money | None:
    """Where the envelope lands if every planned charge books: ``available`` minus the total, a
    subtraction that never rounds (#1849).

    ONE DEFINITION OF "WHERE DO I COME OUT" (#1044, her answer of 20 September 2026): the planned
    charges are an addition of known facts, where the run-rate the pace alert used to project was
    a guess about behaviour. The row's third figure and the pace alert both read this one. ``None``
    when nothing is planned -- an envelope without planned charges has no projection, so the detail
    draws no line and the alert stays silent.

    ``None`` TOO WHEN A PLANNED CHARGE HAS NO PRICE (#1581): where the envelope lands is then
    unknown, and the total holds only the others. The row's `planned_count` tells this from nothing
    planned. And ``None`` when the available is withheld.
    """
    if planned is None or planned.count == 0:
        return None
    if available is None or any(amount is None for _, _, amount in planned.charges_in_base):
        return None
    return available - planned.total_in_base
