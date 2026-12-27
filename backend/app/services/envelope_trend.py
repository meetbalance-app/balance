"""What one envelope spent per month — the envelope detail's trend (#1079, F60).

The trend lives in the envelope detail and reuses the twelve-month chart rather than drawing a new
one. The drawing is the client's; this is the series under it, and the one thing it may not do is
disagree with the board it is drawn beside.

THE WALK'S OWN SPEND, NOT A SECOND DEFINITION. Every figure is ``spent_amount`` off
`budget_rollover.derive_available_series_in_base`, walked over the BOARD's categories — the
budgeted ones and the unbudgeted ones still holding money, as `derived_board` walks them — so a
month reads exactly the Spent the board prints for it: net of refunds, the whole branch, and a
branch that stops where a child has an envelope of its own. Walked over this one category alone,
that child's spend would land in the parent's trend and on no row of the board.

A READ, AND NOTHING ELSE. A row made for an earlier month moves that category's anchor and with it
every running balance after it, so a trend that made rows would change the screen it is drawn on.
The walk writes nothing, and nothing here makes a row.

WHICH MONTHS. Twelve up to the month on screen, but never past the month we are in — a month that
has not begun has spent nothing yet, and a zero drawn there reads as a month in which nothing was
spent — and never before the first month this installation holds anything, the month picker's own
floor (`first_month_with_data`): a month before the ledger begins was not measured, so it is left
out rather than drawn as zero. A month in between that holds no booking at all is one the walk
does not visit, and it is exactly zero. A month whose spend could not be converted is None:
withheld, never a zero. Exact, in the base (#1849): the walk's own `Money`.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor
from app.core.timezone import today_local
from app.services import exact_figures
from app.services.budget_envelopes import (
    first_month_with_data,
    month_key_for_date,
    normalize_month_key,
    shift_month_key,
)
from app.services.budget_rollover import (
    board_categories,
    derive_available_series_in_base,
    holding_candidates,
    month_range,
)

#: How far the trend looks back, the month on screen included.
TREND_MONTHS = 12


async def spent_by_month(
    db: AsyncSession, *, category_id: str, month_key: str
) -> list[tuple[str, Money | None]]:
    """``(month, spent)`` for one envelope, oldest first, ending with ``month_key`` — or with the
    month we are in when ``month_key`` lies after it. Empty when the ledger holds nothing yet, or
    begins after ``month_key``."""
    last = min(normalize_month_key(month_key), month_key_for_date(today_local()))
    floor = await first_month_with_data(db)
    if floor is None:
        return []
    first = max(shift_month_key(last, 1 - TREND_MONTHS), floor)
    if first > last:
        return []
    budgeted = await board_categories(db)
    holding = await holding_candidates(db, budgeted)
    category_ids = [category.id for category in (*budgeted, *holding)]
    if category_id not in category_ids:
        category_ids.append(category_id)
    base, quotes, coin_prices = await exact_figures.conversion(db)
    series = await derive_available_series_in_base(
        db,
        category_ids=category_ids,
        first_month=first,
        last_month=last,
        base=base,
        quotes=quotes,
        coin_prices=coin_prices,
    )
    spent = {month.month_key: month.spent_amount for month in series.get(category_id, [])}
    return [(month, spent.get(month, from_minor(0, base))) for month in month_range(first, last)]
