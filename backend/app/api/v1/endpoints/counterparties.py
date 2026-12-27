"""One page per counterparty (#1082, F52).

The parts existed in four places — the row menu lists a counterparty's rows with a count and a
total, the copilot answers how much and how often, the report builder has a top-merchants block,
the dashboard ranks who sends the income — and no one page put them together. This route does the
figures; the page under `/counterparty/<name>` draws them and mounts the ordinary transaction list
underneath, filtered on the same name, so the rows themselves are the list the reader already
knows.

WHICH ROWS. The stored `counterparty_name`, matched case-insensitively — the same name the row menu
hands to "show every transaction from …". Internal transfers and hidden duplicates are out, as the
list leaves them out; a counterparty that is one of your own accounts is a transfer, not a
counterparty. A row on an account the reader hid is in no figure (#1621), though the list under
the page still shows it. Money is in the base, each currency's total converted once, and a row whose
currency has no rate withholds the total it belongs to (never a zero, never a partial sum): the four
totals go null together with the currency named.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_db
from app.core.money import Money
from app.core.sql_functions import unicode_fold
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.counterparty import (
    CounterpartyCategoryShare,
    CounterpartyMonth,
    CounterpartyOverview,
)
from app.services import account_balances, exact_figures, money_agg

router = APIRouter()

MONTHS_SHOWN = 12


def _month_keys(today: date, count: int) -> list[str]:
    keys: list[str] = []
    year, month = today.year, today.month
    for _ in range(count):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return list(reversed(keys))


def counterparty_conditions(
    names: Iterable[str], *, every_account: bool = False
) -> list[ColumnElement[bool]]:
    """The rows one counterparty stands for — the one definition this page and the copilot share.

    The stored `counterparty_name` in any case (`unicode_lower`), internal transfers and hidden
    duplicates out: money moved between your own accounts is paid to no one, and a hidden duplicate
    is a row the list does not show. The copilot's answers kept the duplicate half only, so a
    transfer to an own account under the same name was a payment (#1453). Several names are allowed:
    a reader's words can point at more than one stored spelling, each matched whole.

    NOR A ROW ON AN ACCOUNT THE READER HID (#1621, the owner's ruling of 27 September 2026): it
    counts nowhere, and only the transaction list still shows it. `every_account` keeps those
    rows for the page alone, which counts none of them but has to know they are there: the list
    it mounts shows them.
    """
    wanted = sorted({unicode_fold(name.strip()) for name in names if name and name.strip()})
    conditions: list[ColumnElement[bool]] = [
        func.unicode_lower(Transaction.counterparty_name).in_(wanted),
        Transaction.is_internal_transfer.is_(False),
        Transaction.duplicate_of_id.is_(None),
    ]
    if not every_account:
        conditions.append(Account.booking_counts_in_totals())
    return conditions


@router.get(
    "/{name:path}",
    response_model=CounterpartyOverview,
    summary="One counterparty: paid, received, how often, where it went",
    description=(
        "The figures of one counterparty by its stored name (case-insensitive): totals paid and received "
        "in the base currency (`base_currency`), the count and the span of its rows, the categories they were filed under and the last "
        "twelve months. Internal transfers and hidden duplicates are left out, and a row on an account "
        "the reader hid counts in no figure (#1621). A row whose currency has no "
        "exchange rate withholds the totals and names the currency."
    ),
    responses={404: {"description": "No row names this counterparty."}},
)
async def counterparty_overview(
    name: str,
    months: int = Query(default=MONTHS_SHOWN, ge=1, le=36, description="How many calendar months to list, ending today."),
    db: AsyncSession = Depends(get_db),
) -> CounterpartyOverview:
    """The figures of one counterparty, by the name its rows carry."""
    wanted = name.strip()
    if not wanted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counterparty not found.")
    listed = (
        await db.execute(
            select(
                Transaction.booking_date,
                Transaction.amount_minor,
                Transaction.currency,
                Transaction.counterparty_name,
                Transaction.counterparty_iban,
                Transaction.category_id,
                Transaction.counterparty_label,
                Account.booking_counts_in_totals().label("counts"),
            )
            .where(*counterparty_conditions([wanted], every_account=True))
            .order_by(Transaction.booking_date)
        )
    ).all()
    if not listed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Counterparty not found.")
    # THE LIST SHOWS THEM, THE FIGURES DO NOT (#1621). A row on an account the reader hid counts
    # nowhere, so no figure below holds it; who the counterparty is — its name, its label, its
    # IBAN — is read off every row, and one paid only from such an account is still a page, each
    # figure at zero, over the transaction list that shows its rows.
    rows = [row for row in listed if row.counts]
    ibans = Counter(str(row[4]) for row in listed if row[4])

    # EXACT, IN THE BASE (#1849): each figure is its rows' minor-unit twins, each currency's total
    # converted once (`money_agg`).
    conversion = await exact_figures.conversion(db)
    base = conversion.base
    unconvertible: set[str] = set()
    paid: dict[str, int | None] = {}
    received: dict[str, int | None] = {}
    by_category: dict[str | None, dict[str, int | None]] = defaultdict(dict)
    category_rows: Counter[str | None] = Counter()
    month_sides: dict[str, tuple[dict[str, int | None], dict[str, int | None]]] = defaultdict(
        lambda: ({}, {})
    )
    month_rows_count: Counter[str] = Counter()
    month_withheld: set[str] = set()
    for booking_date, minor, currency, _cp_name, _cp_iban, category_id, _label, _counts in rows:
        code = money_agg._code(currency, base)
        month = booking_date.strftime("%Y-%m")
        if not account_balances.converts_to_base(code, *conversion):
            unconvertible.add(currency or "")
            month_withheld.add(month)
        money_agg._add(by_category[category_id], code, minor)
        category_rows[category_id] += 1
        month_rows_count[month] += 1
        out, came_in = month_sides[month]
        if minor is None:
            # A row whose twin is missing cannot be put on either side: it withholds both.
            for side in (paid, received, out, came_in):
                money_agg._add(side, code, None)
        elif minor < 0:
            money_agg._add(paid, code, -minor)
            money_agg._add(out, code, -minor)
        else:
            money_agg._add(received, code, minor)
            money_agg._add(came_in, code, minor)

    measurable = not unconvertible

    category_ids = [c for c in by_category if c is not None]
    names: dict[str, str] = {}
    if category_ids:
        names = {
            row[0]: row[1]
            for row in (await db.execute(select(Category.id, Category.name).where(Category.id.in_(category_ids)))).all()
        }

    def _figure(totals: dict[str, int | None]) -> Money | None:
        # A withheld row poisons its own group only: a category or a month with no such row still sums.
        return money_agg._fold(totals, conversion)

    categories = sorted(
        (
            CounterpartyCategoryShare(
                category_id=category_id,
                category_name=names.get(category_id) if category_id else None,
                transaction_count=category_rows[category_id],
                amount=_figure(totals),
            )
            for category_id, totals in by_category.items()
        ),
        key=lambda share: (-share.transaction_count, share.category_name or "~"),
    )
    top = categories[0] if categories else None

    month_rows: list[CounterpartyMonth] = []
    for key in _month_keys(today_local(), months):
        count = month_rows_count.get(key, 0)
        if key in month_withheld:
            month_rows.append(CounterpartyMonth(month=key, paid=None, received=None, transaction_count=count))
            continue
        out, came_in = month_sides.get(key, ({}, {}))
        month_rows.append(
            CounterpartyMonth(
                month=key,
                paid=_figure(out),
                received=_figure(came_in),
                transaction_count=count,
            )
        )

    # THE READER'S OWN NAME (#1234): the label most of the labelled rows carry heads the page; the
    # bank's text stays `name`, because that is what the rows and the rules match on.
    labels = Counter(str(row[6]) for row in listed if row[6])
    return CounterpartyOverview(
        name=str(listed[-1][3] or wanted),
        base_currency=base,
        label=labels.most_common(1)[0][0] if labels else None,
        iban=ibans.most_common(1)[0][0] if ibans else None,
        transaction_count=len(rows),
        paid_total=_figure(paid) if measurable else None,
        received_total=_figure(received) if measurable else None,
        first_date=rows[0][0] if rows else None,
        last_date=rows[-1][0] if rows else None,
        top_category_id=top.category_id if top else None,
        top_category_name=top.category_name if top else None,
        categories=categories,
        months=month_rows,
        unconvertible_currencies=sorted(c for c in unconvertible if c),
    )
