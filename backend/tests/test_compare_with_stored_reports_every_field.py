"""`compare_with_stored` reports each divergence whole, on every branch (#3036).

Its tests in `test_a_balance_that_never_closes.py` read a divergence's reasons and gaps, so the
weekly mutation run left alive the fields nobody read (the month, the name, the stored budget, the
currency), the whole branch of a spend withheld for want of a quote, and the categories after one
that agrees or is withheld. Each test here compares the whole divergence, on two envelopes the
board orders by name, "Envelope A" (groceries) before "Envelope B" (housing):

* a category with no row for the month;
* a spend in a currency without a quote, in the month itself and in the month before it;
* a category that agrees, followed by one whose spend moved after its row was written;
* a conversion passed in, which the walk uses instead of the one the database holds.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import exact_figures
from app.services.budget_rollover import Divergence, compare_with_stored

pytestmark = pytest.mark.asyncio


def _eur(amount: str) -> Money:
    return Money(Decimal(amount), "EUR")


async def _board(db: AsyncSession) -> None:
    """An account and a board of exactly two envelopes, A before B: every other budget zeroed."""
    db.add(
        Account(
            id="acc_cws",
            iban="NL91SPNCWS0000001",
            name="Payment account",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    for category_id, name in (("cat_groceries", "Envelope A"), ("cat_housing", "Envelope B")):
        category = await db.get(Category, category_id)
        assert category is not None
        category.name = name
        category.monthly_budget = 300.0
        category.rollover_enabled = False
        category.target_amount = None
        category.is_archived = False
        category.is_hidden_from_budgets = False
        category.parent_id = None
    await db.commit()


def _envelope(month: str, category_id: str, **kwargs: object) -> BudgetEnvelope:
    fields: dict[str, object] = {
        "id": f"env_cws_{category_id}_{month}",
        "month_key": month,
        "category_id": category_id,
        "opening_balance": 0.0,
        "budgeted_amount": 300.0,
        "spent_amount": 0.0,
        "rollover_in": 0.0,
        "rollover_out": 0.0,
        "closing_balance": 300.0,
        "status": "open",
    }
    fields.update(kwargs)
    return BudgetEnvelope(**fields)


def _spend(
    txn_id: str, day: date, amount: float, category_id: str, currency: str = "EUR"
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id="acc_cws",
        booking_date=day,
        value_date=day,
        amount=-amount,
        currency=currency,
        category_id=category_id,
    )


def _divergence(month: str, category_id: str, name: str, **fields: Any) -> Divergence:
    return Divergence(
        month_key=month, category_id=category_id, category_name=name, currency="EUR", **fields
    )


async def test_a_category_without_a_row_is_reported_whole(db_session: AsyncSession) -> None:
    """B has no row in March: it is reported with the month, its name, nothing stored and nothing
    assigned, and March's spend against it."""
    await _board(db_session)
    db_session.add(_envelope("2026-03", "cat_groceries"))
    db_session.add(_spend("txn_cws_rent", date(2026, 3, 3), 1200.0, "cat_housing"))
    await db_session.commit()

    assert await compare_with_stored(db_session, month_key="2026-03") == [
        _divergence(
            "2026-03",
            "cat_housing",
            "Envelope B",
            stored_opening=_eur("0"),
            derived_opening=_eur("0"),
            stored_budgeted=_eur("0"),
            derived_budgeted=_eur("0"),
            stored_spent=_eur("0"),
            derived_spent=_eur("1200"),
            stored_available=_eur("0"),
            derived_available=_eur("-1200"),
            reasons=("no_stored_row",),
        )
    ]


async def test_a_spend_without_a_quote_is_reported_whole_and_the_next_category_too(
    db_session: AsyncSession,
) -> None:
    """A spends yen, which has no quote: its spend and available are withheld, and it is reported
    with the stored side in full. B, after it, spent 100 its row does not hold, and is reported as
    well."""
    await _board(db_session)
    db_session.add_all(
        [
            _envelope("2026-03", "cat_groceries", spent_amount=20.0),
            _envelope("2026-03", "cat_housing"),
            _spend("txn_cws_yen", date(2026, 3, 4), 1000.0, "cat_groceries", currency="JPY"),
            _spend("txn_cws_b", date(2026, 3, 5), 100.0, "cat_housing"),
        ]
    )
    await db_session.commit()

    assert await compare_with_stored(db_session, month_key="2026-03") == [
        _divergence(
            "2026-03",
            "cat_groceries",
            "Envelope A",
            stored_opening=_eur("0"),
            derived_opening=_eur("0"),
            stored_budgeted=_eur("300"),
            derived_budgeted=_eur("300"),
            stored_spent=_eur("20"),
            derived_spent=None,
            stored_available=_eur("280"),
            derived_available=None,
            reasons=("spend_withheld_for_fx",),
        ),
        _divergence(
            "2026-03",
            "cat_housing",
            "Envelope B",
            stored_opening=_eur("0"),
            derived_opening=_eur("0"),
            stored_budgeted=_eur("300"),
            derived_budgeted=_eur("300"),
            stored_spent=_eur("0"),
            derived_spent=_eur("100"),
            stored_available=_eur("300"),
            derived_available=_eur("200"),
            reasons=("spend_stale",),
        ),
    ]


async def test_an_opening_withheld_by_the_month_before_is_a_withheld_month(
    db_session: AsyncSession,
) -> None:
    """February's yen withholds what A carries into March: March's own spend is known, its
    available is not, and that is the withheld case, not an opening gap."""
    await _board(db_session)
    db_session.add_all(
        [
            _envelope("2026-02", "cat_groceries"),
            _envelope("2026-03", "cat_groceries", spent_amount=40.0),
            _envelope("2026-03", "cat_housing"),
            _spend("txn_cws_yen_feb", date(2026, 2, 4), 1000.0, "cat_groceries", currency="JPY"),
            _spend("txn_cws_mar", date(2026, 3, 4), 40.0, "cat_groceries"),
        ]
    )
    await db_session.commit()

    assert await compare_with_stored(db_session, month_key="2026-03") == [
        _divergence(
            "2026-03",
            "cat_groceries",
            "Envelope A",
            stored_opening=_eur("0"),
            derived_opening=None,
            stored_budgeted=_eur("300"),
            derived_budgeted=_eur("300"),
            stored_spent=_eur("40"),
            derived_spent=_eur("40"),
            stored_available=_eur("260"),
            derived_available=None,
            reasons=("spend_withheld_for_fx",),
        )
    ]


async def test_a_category_that_agrees_is_skipped_and_the_next_one_reported_whole(
    db_session: AsyncSession,
) -> None:
    """A's row holds what the walk derives; B's row was written before its 100 was spent."""
    await _board(db_session)
    db_session.add_all(
        [
            _envelope("2026-03", "cat_groceries", spent_amount=50.0),
            _envelope("2026-03", "cat_housing", budgeted_amount=250.0),
            _spend("txn_cws_a", date(2026, 3, 4), 50.0, "cat_groceries"),
            _spend("txn_cws_b", date(2026, 3, 5), 100.0, "cat_housing"),
        ]
    )
    await db_session.commit()

    assert await compare_with_stored(db_session, month_key="2026-03") == [
        _divergence(
            "2026-03",
            "cat_housing",
            "Envelope B",
            stored_opening=_eur("0"),
            derived_opening=_eur("0"),
            stored_budgeted=_eur("250"),
            derived_budgeted=_eur("250"),
            stored_spent=_eur("0"),
            derived_spent=_eur("100"),
            stored_available=_eur("250"),
            derived_available=_eur("150"),
            reasons=("spend_stale",),
        )
    ]


async def test_the_conversion_passed_in_is_the_one_the_walk_uses(db_session: AsyncSession) -> None:
    """The database holds no yen quote; the caller's conversion does (200 yen to the euro), so A's
    1000 yen is 5 euro its row does not hold, not a withheld spend."""
    await _board(db_session)
    db_session.add_all(
        [
            _envelope("2026-03", "cat_groceries"),
            _envelope("2026-03", "cat_housing"),
            _spend("txn_cws_yen", date(2026, 3, 4), 1000.0, "cat_groceries", currency="JPY"),
        ]
    )
    await db_session.commit()
    held = await exact_figures.conversion(db_session)
    with_yen = held._replace(quotes={**held.quotes, "JPY": Decimal(200)})

    assert await compare_with_stored(db_session, month_key="2026-03", conversion=with_yen) == [
        _divergence(
            "2026-03",
            "cat_groceries",
            "Envelope A",
            stored_opening=_eur("0"),
            derived_opening=_eur("0"),
            stored_budgeted=_eur("300"),
            derived_budgeted=_eur("300"),
            stored_spent=_eur("0"),
            derived_spent=_eur("5"),
            stored_available=_eur("300"),
            derived_available=_eur("295"),
            reasons=("spend_stale",),
        )
    ]
