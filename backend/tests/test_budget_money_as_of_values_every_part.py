"""`budget_money_as_of` values every part at the conversion it is given (#3036).

Its tests read it at the conversion the database holds, in euros and dollars, so the weekly
mutation run left alive every hand-over of the coins' prices, the tracking rows' own fields, the
scope of the debits the bank has not booked, the day it answers for, a past day whose part is no
figure, and a tracking row in no currency code. Each test here passes one conversion: the euro, the dollar at 1.25 and a coin, BTC, at
40,000 euros. The coin stands in any account's currency, as `fx.base_ratio` reads it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.budget_rollover import budget_money_as_of
from app.services.exact_figures import Conversion

pytestmark = pytest.mark.asyncio

_CONVERSION = Conversion(
    "EUR", {"EUR": Decimal(1), "USD": Decimal("1.25")}, {"BTC": Decimal(40000)}
)
_BROKER_IBAN = "NL00BMAS0000000002"
_USD_ISSUER = "NL00BMAS0000000091"
_BTC_ISSUER = "NL00BMAS0000000092"


def _account(account_id: str, balance: float, kind: str | None, **extra: Any) -> Account:
    fields: dict[str, Any] = {
        "iban": f"NL00BMAS{account_id[-10:].rjust(10, '0')}",
        "name": account_id,
        "currency": "EUR",
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "balance_source": "provider",
        "created_at": datetime(2025, 1, 1, 12, 0),
    }
    fields.update(extra)
    return Account(id=account_id, balance=balance, manual_account_kind=kind, **fields)


def _pending(
    txn_id: str, account_id: str, amount: float, *, currency: str = "EUR", to: str | None = None
) -> Transaction:
    """A debit the bank lists and has not booked, as the sync writes it."""
    day = today_local()
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        counterparty_name="Party",
        description="Party",
        is_internal_transfer=False,
        counterparty_iban=to,
        raw_payload={"status": "PDNG"},
    )


async def test_today_values_coins_cards_and_unbooked_debits_at_the_conversion_given(
    db_session: AsyncSession,
) -> None:
    """Today, booked:

    * budget money: 3,000 on the current account, 0.5 BTC (20,000), 1,000 on an account of no
      kind, a dollar card owing 125 dollars (100) and a coin card owing 0.1 BTC (4,000): 19,900;
    * tracking, counted and taken off again: a linked broker holding 0.25 BTC (10,000) and a
      hand-kept debt account standing at 200.

    Not booked yet: 50 and 0.05 BTC (2,000) from the current account, the coin to its card's issuer;
    125 dollars (100) to the dollar card's issuer; 100 to the broker, which is no budget account;
    30 from the account of no kind. 2,280 in all, of which the 2,100 to the cards' issuers comes off
    the cards as well: 19,900 - 2,280 + 2,100 = 19,720, over five budget accounts.
    """
    db_session.add_all(
        [
            _account("bma_current", 3000.0, "checking"),
            _account("bma_coin", 0.5, "savings", currency="BTC"),
            _account("bma_nokind", 1000.0, None),
            _account("bma_usd_card", -125.0, "card", currency="USD", settlement_iban=_USD_ISSUER),
            _account("bma_btc_card", -0.1, "card", currency="BTC", settlement_iban=_BTC_ISSUER),
            _account("bma_broker", 0.25, "broker", currency="BTC", iban=_BROKER_IBAN),
            _account("bma_debt", 200.0, "debt", is_manual=True, balance_source="user"),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            _pending("eb_bma_shop", "bma_current", -50.0),
            _pending("eb_bma_btc", "bma_current", -0.05, currency="BTC", to=_BTC_ISSUER),
            _pending("eb_bma_usd", "bma_current", -125.0, currency="USD", to=_USD_ISSUER),
            _pending("eb_bma_broker", "bma_current", -100.0, to=_BROKER_IBAN),
            _pending("eb_bma_nokind", "bma_nokind", -30.0),
        ]
    )
    await db_session.commit()
    today = today_local()

    money = await budget_money_as_of(db_session, on=today, conversion=_CONVERSION)

    assert money.as_of == today
    assert money.total == Money(Decimal("19720"), "EUR")
    assert money.accounts == 5
    assert money.unconvertible == frozenset()


async def test_a_past_day_values_a_coin_at_the_conversion_given(db_session: AsyncSession) -> None:
    """Ten days back: the current account before the 200 booked since, and 0.5 BTC (20,000); the
    broker is tracking and not walked."""
    day = today_local() - timedelta(days=10)
    db_session.add_all(
        [
            _account("bma_current", 3000.0, "checking"),
            _account("bma_coin", 0.5, "savings", currency="BTC"),
            _account("bma_broker", 0.25, "broker", currency="BTC", iban=_BROKER_IBAN),
        ]
    )
    await db_session.flush()
    booked = day + timedelta(days=5)
    db_session.add(
        Transaction(
            id="eb_bma_rent",
            account_id="bma_current",
            booking_date=booked,
            value_date=booked,
            amount=-200.0,
            currency="EUR",
            raw_payload={"status": "BOOK"},
        )
    )
    await db_session.commit()

    money = await budget_money_as_of(db_session, on=day, conversion=_CONVERSION)

    assert money.as_of == day
    assert money.total == Money(Decimal("23200"), "EUR")
    assert money.unconvertible == frozenset()


async def test_a_past_day_with_a_part_that_is_no_figure_has_no_total(
    db_session: AsyncSession,
) -> None:
    """A linked card in credit is a sign nobody established: its part of the day is no figure, so
    the day has no total, though the current account's is known."""
    day = today_local() - timedelta(days=10)
    db_session.add_all(
        [
            _account("bma_current", 3000.0, "checking"),
            _account("bma_card", 50.0, "card"),
        ]
    )
    await db_session.commit()

    money = await budget_money_as_of(db_session, on=day, conversion=_CONVERSION)

    assert money.total is None
    assert money.unconvertible == frozenset()


async def test_a_tracking_row_in_no_currency_code_leaves_a_past_day_its_total(
    db_session: AsyncSession,
) -> None:
    """A broker whose row carries "EU", no currency code: it cannot be measured, so it is withheld
    from the tracking total, never read. A past day walks the budget accounts alone and keeps its
    figure."""
    day = today_local() - timedelta(days=10)
    db_session.add_all(
        [
            _account("bma_current", 3000.0, "checking"),
            _account("bma_broker", 10.0, "broker", currency="EU", iban=_BROKER_IBAN),
        ]
    )
    await db_session.commit()

    money = await budget_money_as_of(db_session, on=day, conversion=_CONVERSION)

    assert money.total == Money(Decimal("3000"), "EUR")
