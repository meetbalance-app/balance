"""The open rows the month close left behind, as fixtures (#2186).

A month counts as open while it holds ANY open envelope row, and the close used to close only the
rows the Budgets board shows plus those of an archived or put-aside category (#1659). Any other
open row stayed open, the close still returned, and every later month refused behind it. These are
the ways such a row arises, each built on one ledger, the month that ended `MONTH` and the month
after it running:

  A  THE PRODUCTION SHAPE: two budgeted subcategories under a budgeted parent. Their rows of the
     three months before were closed by the scheduled close in the old shape (nothing carried, a
     closing balance left), and their rows of `MONTH` are open with the plan's `allocate` posting,
     written by a board read on the 5th, as the parent's row is.
  B  An unbudgeted subcategory under the budgeted parent, holding an open row from when it had a
     budget.
  C  An unbudgeted top-level category whose row the walk calls no envelope this month: a carried
     deficit, so assigned 0 and available 0 on the walk while the row opens at -20.
  D  A row `POST /envelopes/allocate` wrote for a category the board does not show, before #2187
     refused it: an unbudgeted subcategory under the budgeted parent.
  E  A row `reopen_month` opened again: it reopens every closed row of its month.

The parent's spend is in euros and in dollars, and the dollar's quote on the close day differs
from its quote on the booking day, so a close that converted anything at today's rates would show.

Shared by `test_the_close_reaches_every_row_of_its_month.py` and
`test_the_close_moves_no_board_figure.py`. The caller travels to `TODAY`. Every figure is made up.
"""

from __future__ import annotations

from datetime import date, datetime

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services.budget_envelopes import PLANS_RECORDED_KEY

#: The month that ended, the one the close takes.
MONTH = "2026-09"
#: The month we are in.
NEXT = "2026-10"
#: The close day: the 6th of the month after, as on production.
TODAY = "2026-10-06 12:00:00"
#: The three months before, closed by the scheduled close at each month's end.
EARLIER = ("2026-06", "2026-07", "2026-08")

PARENT = "cat_2186_shopping"
CLOTHING = "cat_2186_clothing"
CARE = "cat_2186_care"
GIFTS = "cat_2186_gifts"
HOBBY = "cat_2186_hobby"
GEAR = "cat_2186_gear"
LAPSED = "cat_2186_lapsed"

KINDS = ("A", "B", "C", "D", "E")
#: The categories whose open row in `MONTH` each kind leaves outside the board.
KIND_ROWS: dict[str, tuple[str, ...]] = {
    "A": (CLOTHING, CARE),
    "B": (GIFTS,),
    "C": (HOBBY,),
    "D": (GEAR,),
    "E": (LAPSED,),
}

ACCOUNT = "acc_2186"
#: Dollars per euro on the booking day, and on the close day.
USD_QUOTE_BOOKED = "1.25"
USD_QUOTE_TODAY = "1.10"


def row(
    month: str,
    category_id: str,
    *,
    budgeted: float,
    spent: float = 0.0,
    opening: float = 0.0,
    rollover_out: float = 0.0,
    status: str = "open",
) -> BudgetEnvelope:
    """A stored envelope row; its closing balance is what a close of the old shape left."""
    pre_close = opening + budgeted - spent
    return BudgetEnvelope(
        id=f"env_2186_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=opening, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=opening, rollover_out=rollover_out, closing_balance=pre_close - rollover_out,
        status=status,
    )


def posting(envelope: BudgetEnvelope, kind: str, amount: float, *, on: datetime) -> BudgetEnvelopePosting:
    """The plan's allocation (`allocate`/`system`) or a close's own posting (`close`/`month_close`)."""
    source_type, suffix = ("system", "base_allocation") if kind == "allocate" else ("month_close", "close")
    return BudgetEnvelopePosting(
        id=f"envp_2186_{envelope.id}_{kind}", envelope_id=envelope.id, posting_type=kind,
        amount=amount, source_type=source_type,
        source_id=f"{envelope.month_key}:{envelope.category_id}:{suffix}", posted_at=on,
    )


def _spend(txn_id: str, day: date, amount: float, category_id: str, currency: str = "EUR") -> Transaction:
    return Transaction(
        id=txn_id, account_id=ACCOUNT, booking_date=day, value_date=day, amount=amount,
        currency=currency, category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


def _month_end(month: str) -> datetime:
    """The scheduled close's moment: half past midnight on the 1st of the month after."""
    year, mon = int(month[:4]), int(month[5:])
    return datetime(year + mon // 12, mon % 12 + 1, 1, 0, 30)


async def board_ledger(db: AsyncSession, *, later_months: tuple[str, ...] = ()) -> None:
    """The board around every kind: a budgeted parent of 300 with a row in every month from June,
    June to August closed and spent in full, and `MONTH` open with the plan's allocation, 120 euros
    and 50 dollars spent in it. The plan is recorded through `MONTH`; each of ``later_months`` is a
    past month the recording reached since, holding the parent's open row as the recording writes
    it."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id=ACCOUNT, iban="NL91SPN2186000001", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=PARENT, name="Shopping", monthly_budget=300.0, sort_order=1))
    # The quote the dollar spend was booked at, and the one it stands at on the close day.
    db.add(ExchangeRate(currency="USD", rate=1 / float(USD_QUOTE_TODAY), quote=USD_QUOTE_TODAY, source="ecb"))
    db.add(
        ExchangeRateHistory(
            currency="USD", day=date(2026, 9, 12), rate=1 / float(USD_QUOTE_BOOKED),
            quote=USD_QUOTE_BOOKED,
        )
    )
    await db.flush()
    for index, month in enumerate(EARLIER):
        earlier = row(month, PARENT, budgeted=300.0, spent=300.0, status="closed")
        db.add(earlier)
        db.add(_spend(f"txn_2186_parent_{index}", date(int(month[:4]), int(month[5:]), 10), -300.0, PARENT))
        db.add(posting(earlier, "close", 0.0, on=_month_end(month)))
    current = row(MONTH, PARENT, budgeted=300.0)
    db.add(current)
    db.add(posting(current, "allocate", 300.0, on=datetime(2026, 9, 5, 9, 0)))
    db.add(_spend("txn_2186_parent_eur", date(2026, 9, 10), -120.0, PARENT))
    db.add(_spend("txn_2186_parent_usd", date(2026, 9, 12), -50.0, PARENT, currency="USD"))
    for month in later_months:
        db.add(row(month, PARENT, budgeted=300.0))
    db.add(AppSetting(key=PLANS_RECORDED_KEY, value=later_months[-1] if later_months else MONTH))
    await db.commit()


async def kind_a(db: AsyncSession) -> None:
    """Clothing (80) and personal care (40) under the parent, both budgeted, as migration
    `d7fc455d329a` left the seeded pairs. June to August closed with nothing carried and a closing
    balance left; `MONTH` open, spent 0, with the plan's allocation of the 5th. Clothing's 30 euros
    of `MONTH` sit in the parent's branch."""
    for category_id, name, plan in ((CLOTHING, "Clothing", 80.0), (CARE, "Personal care", 40.0)):
        db.add(Category(id=category_id, name=name, monthly_budget=plan, parent_id=PARENT, sort_order=2))
        await db.flush()
        for month in EARLIER:
            closed = row(month, category_id, budgeted=plan, status="closed")
            db.add(closed)
            db.add(posting(closed, "close", plan, on=_month_end(month)))
        current = row(MONTH, category_id, budgeted=plan)
        db.add(current)
        db.add(posting(current, "allocate", plan, on=datetime(2026, 9, 5, 9, 0)))
    db.add(_spend("txn_2186_clothing", date(2026, 9, 14), -30.0, CLOTHING))
    await db.commit()


async def kind_b(db: AsyncSession) -> None:
    """Gifts under the parent, its budget set to 0 after `MONTH`'s row was written with 25."""
    db.add(Category(id=GIFTS, name="Gifts", monthly_budget=0.0, parent_id=PARENT, sort_order=3))
    await db.flush()
    db.add(row(MONTH, GIFTS, budgeted=25.0))
    await db.commit()


async def kind_c(db: AsyncSession) -> None:
    """A hobby without a budget: August assigned 30 and spent 50, and its close carried the 20 short
    (`carry_deficit`), so `MONTH`'s row opens at -20. The walk floors that carry: assigned 0,
    available 0, no target, so no envelope this month."""
    db.add(Category(id=HOBBY, name="Hobby", monthly_budget=0.0, sort_order=4))
    await db.flush()
    db.add(row("2026-08", HOBBY, budgeted=30.0, spent=50.0, rollover_out=-20.0, status="closed"))
    db.add(_spend("txn_2186_hobby", date(2026, 8, 20), -50.0, HOBBY))
    db.add(row(MONTH, HOBBY, budgeted=0.0, opening=-20.0))
    await db.commit()


async def kind_d(db: AsyncSession, client: AsyncClient) -> None:
    """Gear under the parent, never budgeted: 15 allocated to it in `MONTH` through the API before
    #2187 refused it, an open row the board does not show. The API writes no such row any more."""
    db.add(Category(id=GEAR, name="Gear", monthly_budget=0.0, parent_id=PARENT, sort_order=5))
    await db.flush()
    written = row(MONTH, GEAR, budgeted=15.0)
    db.add(written)
    db.add(
        BudgetEnvelopePosting(
            id=f"envp_2186_{written.id}_manual", envelope_id=written.id, posting_type="allocate",
            amount=15.0, source_type="manual", source_id="manual:2186", posted_at=datetime(2026, 9, 20),
        )
    )
    await db.commit()
    response = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": MONTH, "category_id": GEAR, "amount": 15},
    )
    assert response.status_code == 422, response.text


async def kind_e(db: AsyncSession, client: AsyncClient) -> None:
    """A category without a budget that holds nothing, whose `MONTH` row an earlier close closed;
    the reopen of `MONTH` opens it again with every other closed row of the month."""
    db.add(Category(id=LAPSED, name="Lapsed", monthly_budget=0.0, sort_order=6))
    await db.flush()
    closed = row(MONTH, LAPSED, budgeted=0.0, status="closed")
    db.add(closed)
    db.add(posting(closed, "close", 0.0, on=datetime(2026, 10, 1, 0, 30)))
    await db.commit()
    response = await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": MONTH})
    assert response.status_code == 200, response.text
    assert response.json()["reopened_count"] == 1


async def a_ledger_with(kind: str, db: AsyncSession, client: AsyncClient) -> tuple[str, ...]:
    """The board ledger with one kind's open row in `MONTH`; returns that kind's categories."""
    await board_ledger(db)
    if kind == "A":
        await kind_a(db)
    elif kind == "B":
        await kind_b(db)
    elif kind == "C":
        await kind_c(db)
    elif kind == "D":
        await kind_d(db, client)
    else:
        await kind_e(db, client)
    return KIND_ROWS[kind]


async def stored(db: AsyncSession, month: str, category_id: str) -> BudgetEnvelope | None:
    """The stored row of ``category_id`` in ``month``, read fresh."""
    return (
        await db.execute(
            select(BudgetEnvelope)
            .where(BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def open_rows(db: AsyncSession, month: str) -> list[str]:
    """The categories whose row of ``month`` is open."""
    result = await db.execute(
        select(BudgetEnvelope.category_id).where(
            BudgetEnvelope.month_key == month, BudgetEnvelope.status == "open"
        )
    )
    return sorted(result.scalars().all())
