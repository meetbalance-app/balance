"""The Insights feed writes the base currency's sign, never a fixed euro (#1875).

The English `detail` lines wrote "€" before every amount whatever the base was, so an installation
with dollars as its base read "€25.00". Each line now writes the base's own sign
(`core/currency_sign.py`), or its code where a sign would name two currencies.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from app.core.currency_sign import sign_of
from app.services import insights
from app.services.exact_figures import Conversion
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.recurring_stub import figures

TODAY = date(2026, 9, 15)


def _bill(current: float, old: float, base: str) -> RecurringExpenseGroup:
    return RecurringExpenseGroup(
        key_kind="name", key_value="bill", label="Bill", counterparty_iban=None,
        category_id=None, category_name=None, cadence="monthly", occurrences=12,
        first_date=TODAY - timedelta(days=400), last_date=TODAY - timedelta(days=20),
        next_expected_date=TODAY + timedelta(days=10), is_active=True, amount_trend=None,
        confidence=0.9, is_subscription=True, is_fixed_cost=False,
        figures=figures(current, year_ago=old, base=base),
    )


@pytest.mark.parametrize(
    ("base", "line"),
    [
        ("EUR", "Bill now costs €30.00 a month, up 20% from €25.00 a month a year ago — about €60 more per year."),
        ("USD", "Bill now costs $30.00 a month, up 20% from $25.00 a month a year ago — about $60 more per year."),
        ("GBP", "Bill now costs £30.00 a month, up 20% from £25.00 a month a year ago — about £60 more per year."),
        ("CAD", "Bill now costs CAD 30.00 a month, up 20% from CAD 25.00 a month a year ago — about CAD 60 more per year."),
    ],
)
async def test_a_price_rise_is_written_in_the_base(base: str, line: str) -> None:
    found = await insights._price_creep(
        today=TODAY, recurring=[_bill(30.0, 25.0, base)], conversion=Conversion(base, {}, {})
    )
    assert [i.detail for i in found] == [line]


def test_a_sign_names_one_currency_and_any_other_is_its_code() -> None:
    assert [sign_of(c) for c in ("EUR", "USD", "GBP", "CAD", "JPY")] == ["€", "$", "£", "CAD ", "JPY "]


async def _ledger(db: Any, rows: list[tuple[str, date, float]]) -> None:
    """A dollar account holding `rows` (name, day, amount), and the dollar's quote."""
    from app.models.account import Account
    from app.models.exchange_rate import ExchangeRate
    from app.models.transaction import Transaction
    from tests.conftest import USD_QUOTE, USD_RATE

    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_sign", iban="NL00SIGN0000000001", name="Current", balance=0.0,
                   currency="USD", is_active=True, is_manual=False))
    await db.flush()
    db.add_all(
        Transaction(id=f"txn_sign_{n}", account_id="acc_sign", booking_date=day, amount=amount,
                    currency="USD", counterparty_name=name)
        for n, (name, day, amount) in enumerate(rows)
    )
    await db.commit()


async def test_a_double_charge_is_written_in_the_base(db_session: Any, base_currency: Any) -> None:
    """Two charges of 25.00 dollars a day apart are a possible double charge in the dollar base, and
    the line says dollars. In the euro base each is 20.00, under the floor."""
    await _ledger(db_session, [("Webshop", date(2026, 9, 10 + n), -25.0) for n in range(2)])

    found = await insights.duplicate_charge_signals(db_session, reference=TODAY)

    if base_currency.code == "USD":
        assert [i.detail for i in found] == [
            "Webshop was charged $25.00 twice within 1 day(s) (2026-09-10 and 2026-09-11). "
            "This may be a duplicate."
        ]
    else:
        assert found == []


async def test_with_dollars_as_the_base_no_line_of_the_feed_writes_a_euro(
    db_session: Any, base_currency: Any
) -> None:
    """Fourteen small expenses of 10.00 dollars and one of 1,000.00: the whole feed runs, and the
    large one is written in the base, in dollars or in euros at 1.25 a euro."""
    small = [(f"Shop {n}", TODAY - timedelta(days=40 + 4 * n), -10.0) for n in range(14)]
    await _ledger(db_session, [*small, ("Bigshop", date(2026, 9, 12), -1000.0)])

    feed = await insights.detect_insights(db_session, reference=TODAY)

    large = [i.detail for i in feed if i.kind == "large_unusual"]
    if base_currency.code == "USD":
        assert large == [
            "$1000 at Bigshop on 2026-09-12 is well above your typical transaction (median $10)."
        ]
        assert [i.detail for i in feed if "€" in i.detail] == []
    else:
        assert large == [
            "€800 at Bigshop on 2026-09-12 is well above your typical transaction (median €8)."
        ]
