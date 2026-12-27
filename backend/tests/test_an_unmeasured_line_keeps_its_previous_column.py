"""A P&L line that cannot be measured now still prints what it held last period (#2106, item 2).

A category whose currency has no rate this period stands apart, before the result (#2008), and its
own previous column was written as 0 whatever it held: the previous `Net result` counts that
category at its own net (#1999), so the column the reader adds up came to a different figure than
the result under it. Groceries below spent 100 euros in May and 10 dirhams in June, a currency with
no rate on file.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)
_MAY = date(2026, 5, 5)
_JUNE = date(2026, 6, 5)


def _txn(tid: str, account: str, day: date, amount: float, currency: str, category_id: str) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=day, value_date=day, amount=amount,
        currency=currency, category_id=category_id, counterparty_name="Shop", is_internal_transfer=False,
    )


async def _seed(db: AsyncSession, *, dirhams_in_june: bool) -> None:
    db.add_all([
        Account(id="a_eur_2106", iban="NL00EUR0000002106", name="Main", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="a_aed_2106", iban="AE00AED0000002106", name="Dubai", balance=0.0, currency="AED",
                is_active=True, is_manual=False, is_own_account=True),
        Category(id="c_wage_2106", name="Wages", monthly_budget=0.0),
        Category(id="c_rent_2106", name="Rent", monthly_budget=0.0),
        Category(id="c_groc_2106", name="Groceries", monthly_budget=0.0),
    ])
    await db.flush()
    db.add_all([
        _txn("t_wage_may", "a_eur_2106", _MAY, 3000.0, "EUR", "c_wage_2106"),
        _txn("t_rent_may", "a_eur_2106", _MAY, -1000.0, "EUR", "c_rent_2106"),
        _txn("t_groc_may", "a_eur_2106", _MAY, -100.0, "EUR", "c_groc_2106"),
        _txn("t_wage_jun", "a_eur_2106", _JUNE, 3000.0, "EUR", "c_wage_2106"),
        _txn("t_rent_jun", "a_eur_2106", _JUNE, -1000.0, "EUR", "c_rent_2106"),
        _txn("t_groc_jun", "a_eur_2106", _JUNE, -400.0, "EUR", "c_groc_2106"),
    ])
    if dirhams_in_june:
        db.add(_txn("t_groc_aed", "a_aed_2106", _JUNE, -10.0, "AED", "c_groc_2106"))
    await db.commit()


async def _previous(db: AsyncSession) -> dict[tuple[str, str, str], float | None]:
    rows = await _dataset_for_widget(
        db=db, datasource_key="profit_loss", from_date=_FROM, to_date=_TO, dimensions=["line"],
        metrics=["amount", "previous"], merged_filters={"compare_to": "previous_period"},
    )
    return {(r["group"], r["kind"], r["label"]): r["previous"] for r in rows}


async def test_an_unmeasured_line_prints_what_it_held_last_period(db_session: AsyncSession) -> None:
    await _seed(db_session, dirhams_in_june=True)
    previous = await _previous(db_session)

    # Groceries spent 100 in May: income less expense, as the result it stands above is signed.
    assert previous[("result", "line", "Groceries")] == pytest.approx(-100.0)
    # The column adds up: the two totals as printed and the line apart make the result.
    assert previous[("income", "total", "Total income")] == pytest.approx(3000.0)
    assert previous[("expense", "total", "Total expenses")] == pytest.approx(1000.0)
    assert previous[("result", "total", "Net result")] == pytest.approx(1900.0)


async def test_a_measured_groceries_line_prints_its_previous_on_its_side(db_session: AsyncSession) -> None:
    """The control: without the dirhams Groceries is measured, sits on the expense side with its 100
    of May, and no line stands apart."""
    await _seed(db_session, dirhams_in_june=False)
    previous = await _previous(db_session)

    assert previous[("expense", "line", "Groceries")] == pytest.approx(100.0)
    assert ("result", "line", "Groceries") not in previous
    assert previous[("result", "total", "Net result")] == pytest.approx(1900.0)
