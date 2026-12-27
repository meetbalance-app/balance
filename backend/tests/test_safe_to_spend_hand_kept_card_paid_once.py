"""Safe to spend with a card kept by hand that names no settlement IBAN: its payment goes off once (#2000).

#1824 sets what is open on a card aside and keeps the card's monthly payment out of the recurring
bills, but it knew that payment only by the card's settlement IBAN (#410) or by the matcher's pair.
A card kept by hand in the United States has neither: the issuer has no IBAN, and the matcher does
not touch a hand-kept card (#594). Its payment from checking is known only by its category, *Credit
card payment* (#1798), where the engine files it (#1872) and where the reader can. While that
category stays out of cash flow, the detector never sees the payment; a reader who keeps card
payments in cash flow saw it go off twice, as a bill and as the card's open balance. Measured on the
ledger below before the change: buffer 2,400, bills 1,500 (rent 800 and the card payment 700), the
card 720, Safe to spend 180, where 880 belongs.

The checking account comes in through the SimpleFIN sync on a fake wire (`tests/simplefin_bridge.py`)
on an American installation, in dollars, with a rent paid on the 28th and the card paid on the 25th
of each month; the card is made through the endpoint, with no settlement IBAN. Measured on the 25th:
the card's open balance goes off once and its payment is no bill; once the bank books the payment and
the reader states the card's new balance, Safe to spend is where it was. Without a card in Balance
the same payment is a bill: nothing else sets that money aside. So is each when a second card, one
not in Balance, is paid from checking too: nothing says which payment is the hand-kept card's. A
card payee that stopped paying half a year ago is no such second card.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.buffer import CARD_PAYMENT_CATEGORY
from app.services.recurring_expenses import detect_recurring_expenses, invalidate_recurring_cache
from app.services.regional_categories import ensure_regional_categories
from tests.simplefin_bridge import SETUP_TOKEN, FakeBridge, epoch, install
from tests.test_american_categories import american_country

pytestmark = pytest.mark.asyncio

_ZONE = ZoneInfo("Europe/Amsterdam")
_NOW = datetime(2026, 8, 25, 12, 0, tzinfo=_ZONE)
_CHK = "ACT-chk-2000"
_RATE = 0.8  # EUR per USD, as `fx.refresh_rates` stores a rate: the inverse of the quote 1.25
#: The card paid from checking on the 25th of the three months before.
_PAID = ((5, "850.00"), (6, "900.00"), (7, "875.00"))
_RENT = "RENT PAYMENT OAK PROPERTIES"
_CARD_PAYMENT = "CHASE CREDIT CRD AUTOPAY"
#: A second card, not in Balance, paid 400 on the 27th.
_OTHER_CARD_PAYMENT = "AMEX EPAYMENT CREDIT CARD PAYMENT"
#: A card paid 300 on the 20th of September 2025 to February 2026, and not since: closed, or its payee renamed.
_STOPPED_CARD_PAYMENT = "DISCOVER E-PAYMENT CREDIT CARD PAYMENT"


def _on(month: int, day: int, year: int = 2026) -> int:
    return epoch(datetime(year, month, day, 9, 0, tzinfo=_ZONE))


def _row(txn_id: str, posted: int, amount: str, description: str) -> dict[str, Any]:
    return {"id": txn_id, "posted": posted, "amount": amount, "description": description}


def _bridge(*, other_card: bool, stopped_card: bool) -> FakeBridge:
    checking = [_row(f"T-rent-{m}", _on(m, 28), "-1000.00", _RENT) for m in (5, 6, 7)]
    checking += [_row(f"T-cardpay-{m}", _on(m, 25), f"-{amount}", _CARD_PAYMENT) for m, amount in _PAID]
    if other_card:
        checking += [_row(f"T-other-{m}", _on(m, 27), "-400.00", _OTHER_CARD_PAYMENT) for m in (5, 6, 7)]
    if stopped_card:
        checking += [
            _row(f"T-stopped-{y}-{m}", _on(m, 20, y), "-300.00", _STOPPED_CARD_PAYMENT)
            for y, m in ((2025, 9), (2025, 10), (2025, 11), (2025, 12), (2026, 1), (2026, 2))
        ]
    return FakeBridge(
        connections=[{"conn_id": "CON-chase", "name": "Chase Bank", "org_id": "chase",
                      "sfin_url": "https://bridge.test/simplefin"}],
        accounts=[
            {"id": _CHK, "name": "TOTAL CHECKING", "conn_id": "CON-chase", "currency": "USD",
             "balance": "3000.00", "balance-date": epoch(_NOW), "transactions": checking},
        ],
    )


async def _safe_to_spend(client: AsyncClient) -> dict[str, Any]:
    invalidate_recurring_cache()
    response = await client.get("/api/v1/dashboard/safe-to-spend")
    assert response.status_code == 200, response.text
    return response.json()


async def _connect(
    db_session: AsyncSession, client: AsyncClient, monkeypatch: pytest.MonkeyPatch, *, with_card: bool,
    other_card: bool = False, stopped_card: bool = False,
) -> tuple[FakeBridge, str | None]:
    """The American installation, the hand-kept card (when asked), checking synced, and card payments
    put in cash flow by the reader: the case where nothing but the category names the payment."""
    bridge = _bridge(other_card=other_card, stopped_card=stopped_card)
    install(monkeypatch, bridge)
    sync_service._last_sync_at = None
    sync_service._last_error = None
    await ensure_regional_categories(db_session, "US")
    db_session.add(ExchangeRate(currency="USD", rate=_RATE, source="test"))
    await db_session.commit()
    card_id = None
    if with_card:
        made = await client.post("/api/v1/accounts", json={
            "iban": "CHASE-FREEDOM-2000", "name": "Freedom Unlimited", "balance": -900.0,
            "currency": "USD", "is_own_account": True, "account_kind": "card",
        })
        assert made.status_code in (200, 201), made.text
        assert made.json()["settlement_iban"] is None
        card_id = str(made.json()["id"])
    in_cash_flow = await client.patch(
        f"/api/v1/categories/{CARD_PAYMENT_CATEGORY}", json={"is_excluded_from_cashflow": False}
    )
    assert in_cash_flow.status_code == 200, in_cash_flow.text
    connected = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert connected.status_code == 201, connected.text
    # The engine filed the payments as the card's, and nothing paired them.
    for month, _amount in _PAID:
        paid = await db_session.get(Transaction, f"sfin_T-cardpay-{month}")
        assert paid is not None
        await db_session.refresh(paid)
        assert paid.category_id == CARD_PAYMENT_CATEGORY, f"month {month} filed as {paid.category_id}"
        assert not paid.is_internal_transfer
    return bridge, card_id


async def test_a_hand_kept_card_payment_goes_off_once_and_paying_it_moves_nothing(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        bridge, card_id = await _connect(db_session, client, monkeypatch, with_card=True)
        before = await _safe_to_spend(client)

        # Before this month's payment: the card's 900 goes off once, and the payment is no bill.
        assert before["buffer"] == pytest.approx(3000.0 * _RATE, abs=MONEY_EPSILON)
        assert before["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
        assert [bill["label"].upper() for bill in before["bills"]] == [_RENT]
        assert before["upcoming_bills"] == pytest.approx(1000.0 * _RATE, abs=MONEY_EPSILON)
        assert before["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0) * _RATE, abs=MONEY_EPSILON)

        # The payment day: the bank books it on checking, and the reader states the card's balance.
        bridge.accounts[0]["transactions"].append(_row("T-cardpay-8", _on(8, 25), "-900.00", _CARD_PAYMENT))
        bridge.accounts[0]["balance"] = "2100.00"
        synced = await client.post("/api/v1/simplefin/sync")
        assert synced.status_code == 202, synced.text
        stated = await client.patch(f"/api/v1/accounts/{card_id}", json={"balance": 0.0})
        assert stated.status_code == 200, stated.text
        after = await _safe_to_spend(client)

    assert after["buffer"] == pytest.approx(2100.0 * _RATE, abs=MONEY_EPSILON)
    assert after["card_balances_due"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert abs(after["safe_to_spend"] - before["safe_to_spend"]) <= MONEY_EPSILON, (
        f"paying the card moved the figure: {before['safe_to_spend']} -> {after['safe_to_spend']}"
    )
    assert card_id in {card["account_id"] for card in before["cards"]}


async def test_without_a_card_in_balance_the_card_payment_stays_a_bill(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        await _connect(db_session, client, monkeypatch, with_card=False)
        figures = await _safe_to_spend(client)

    assert figures["card_balances_due"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert sorted(bill["label"].upper() for bill in figures["bills"]) == sorted([_CARD_PAYMENT, _RENT])
    assert figures["upcoming_bills"] == pytest.approx((1000.0 + 875.0) * _RATE, abs=MONEY_EPSILON)
    assert figures["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 875.0) * _RATE, abs=MONEY_EPSILON)


async def test_with_more_card_payees_than_such_cards_every_card_payment_stays_a_bill(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        await _connect(db_session, client, monkeypatch, with_card=True, other_card=True)
        other = await db_session.get(Transaction, "sfin_T-other-7")
        assert other is not None
        await db_session.refresh(other)
        assert other.category_id == CARD_PAYMENT_CATEGORY
        figures = await _safe_to_spend(client)

    # Too low by the hand-kept card's payment rather than too high by the other card's.
    assert figures["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert sorted(bill["label"].upper() for bill in figures["bills"]) == sorted(
        [_CARD_PAYMENT, _OTHER_CARD_PAYMENT, _RENT]
    )
    assert figures["upcoming_bills"] == pytest.approx((1000.0 + 875.0 + 400.0) * _RATE, abs=MONEY_EPSILON)
    assert figures["safe_to_spend"] == pytest.approx(
        (3000.0 - 1000.0 - 875.0 - 400.0 - 900.0) * _RATE, abs=MONEY_EPSILON
    )


async def test_a_card_payee_that_stopped_does_not_count_as_a_second_card(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        await _connect(db_session, client, monkeypatch, with_card=True, stopped_card=True)
        stopped = await db_session.get(Transaction, "sfin_T-stopped-2025-11")
        assert stopped is not None
        await db_session.refresh(stopped)
        assert stopped.category_id == CARD_PAYMENT_CATEGORY
        groups = await detect_recurring_expenses(db_session, reference=_NOW.date())
        assert any(
            g.category_id == CARD_PAYMENT_CATEGORY and not g.is_active
            and g.key_value == "".join(c for c in _STOPPED_CARD_PAYMENT.lower() if c.isalnum())
            for g in groups
        ), [(g.key_kind, g.key_value, g.category_id, g.is_active) for g in groups]
        figures = await _safe_to_spend(client)

    # A payee that no longer pays is no card that could still be billed: the hand-kept card's payment
    # goes off once, as without it.
    assert [bill["label"].upper() for bill in figures["bills"]] == [_RENT]
    assert figures["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0) * _RATE, abs=MONEY_EPSILON)
