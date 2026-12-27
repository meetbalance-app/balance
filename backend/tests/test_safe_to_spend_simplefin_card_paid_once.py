"""Safe to spend with a SimpleFIN card: the payment that settles it goes off once (#1839).

#1824 keeps a card's monthly payment out of the recurring bills by the card's settlement IBAN,
because the card's balance already sets that money aside. A card through SimpleFIN Bridge (#1795)
has no IBAN, and none is named on the payment either: there the payment from checking is known as
a move between own accounts by the matcher's pass without an IBAN, from the amount, the days and
the bank's own words on both legs. Whether Safe to spend then also keeps it out of the bills was not
measured.

The ledger comes in through the SimpleFIN sync itself, on a bridge on a fake wire
(`tests/simplefin_bridge.py`): a checking account and a credit card at one bank, in dollars, with a
rent paid on the 28th and the card paid from checking on the 25th of each month. Measured on the
25th: before the bank books this month's payment, the card's open balance goes off once and the
payment is no bill; after the payment is booked on both accounts, Safe to spend is where it was.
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
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.simplefin_sync import local_account_id
from tests.simplefin_bridge import SETUP_TOKEN, FakeBridge, epoch, install

pytestmark = pytest.mark.asyncio

_ZONE = ZoneInfo("Europe/Amsterdam")
_NOW = datetime(2026, 8, 25, 12, 0, tzinfo=_ZONE)
_CHK, _CARD = "ACT-chk-1839", "ACT-card-1839"
_RATE = 0.8  # EUR per USD, as `fx.refresh_rates` stores a rate: the inverse of the quote 1.25
#: The card paid from checking on the 25th of the three months before, both legs in the bank's words.
_PAID = ((5, "850.00"), (6, "900.00"), (7, "875.00"))


def _on(month: int, day: int) -> int:
    return epoch(datetime(2026, month, day, 9, 0, tzinfo=_ZONE))


def _row(txn_id: str, posted: int, amount: str, description: str) -> dict[str, Any]:
    return {"id": txn_id, "posted": posted, "amount": amount, "description": description}


def _bridge() -> FakeBridge:
    checking = [_row(f"T-rent-{m}", _on(m, 28), "-1000.00", "RENT PAYMENT OAK PROPERTIES") for m in (5, 6, 7)]
    checking += [_row(f"T-cardpay-{m}", _on(m, 25), f"-{amount}", "CHASE CREDIT CRD AUTOPAY") for m, amount in _PAID]
    card = [_row(f"T-card-got-{m}", _on(m, 25), amount, "AUTOMATIC PAYMENT - THANK YOU") for m, amount in _PAID]
    card += [_row(f"T-shop-{m}", _on(m, 12), "-310.00", "AMAZON.COM*2K4") for m in (5, 6, 7, 8)]
    return FakeBridge(
        connections=[{"conn_id": "CON-chase", "name": "Chase Bank", "org_id": "chase",
                      "sfin_url": "https://bridge.test/simplefin"}],
        accounts=[
            {"id": _CHK, "name": "TOTAL CHECKING", "conn_id": "CON-chase", "currency": "USD",
             "balance": "3000.00", "balance-date": epoch(_NOW), "transactions": checking},
            {"id": _CARD, "name": "Freedom Unlimited credit card", "conn_id": "CON-chase", "currency": "USD",
             "balance": "-900.00", "balance-date": epoch(_NOW), "transactions": card},
        ],
    )


async def _safe_to_spend(client: AsyncClient) -> dict[str, Any]:
    invalidate_recurring_cache()
    response = await client.get("/api/v1/dashboard/safe-to-spend")
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_simplefin_card_payment_goes_off_once_and_paying_it_moves_nothing(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    bridge = _bridge()
    install(monkeypatch, bridge)
    sync_service._last_sync_at = None
    sync_service._last_error = None
    db_session.add(ExchangeRate(currency="USD", rate=_RATE, source="test"))
    await db_session.commit()

    with time_machine.travel(_NOW, tick=False):
        connected = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
        assert connected.status_code == 201, connected.text
        # The matcher's pass without an IBAN paired the three past payments (#1795).
        for month, _amount in _PAID:
            paid = await db_session.get(Transaction, f"sfin_T-cardpay-{month}")
            assert paid is not None
            await db_session.refresh(paid)
            assert paid.is_internal_transfer, f"the payment of month {month} was not paired"
        before = await _safe_to_spend(client)

        # Before this month's payment: the card's 900 goes off once, and the payment is no bill.
        assert before["buffer"] == pytest.approx(3000.0 * _RATE, abs=MONEY_EPSILON)
        assert before["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
        assert [bill["label"].upper() for bill in before["bills"]] == ["RENT PAYMENT OAK PROPERTIES"]
        assert before["upcoming_bills"] == pytest.approx(1000.0 * _RATE, abs=MONEY_EPSILON)
        assert before["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0) * _RATE, abs=MONEY_EPSILON)

        # The payment day: the bank books the payment on both accounts, and the balances follow.
        bridge.accounts[0]["transactions"].append(_row("T-cardpay-8", _on(8, 25), "-900.00", "CHASE CREDIT CRD AUTOPAY"))
        bridge.accounts[1]["transactions"].append(_row("T-card-got-8", _on(8, 25), "900.00", "AUTOMATIC PAYMENT - THANK YOU"))
        bridge.accounts[0]["balance"] = "2100.00"
        bridge.accounts[1]["balance"] = "0.00"
        synced = await client.post("/api/v1/simplefin/sync")
        assert synced.status_code == 202, synced.text
        paid = await db_session.get(Transaction, "sfin_T-cardpay-8")
        assert paid is not None
        await db_session.refresh(paid)
        assert paid.is_internal_transfer and paid.matched_transfer_id == "sfin_T-card-got-8"
        after = await _safe_to_spend(client)

    assert after["buffer"] == pytest.approx(2100.0 * _RATE, abs=MONEY_EPSILON)
    assert after["card_balances_due"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert abs(after["safe_to_spend"] - before["safe_to_spend"]) <= MONEY_EPSILON, (
        f"paying the card moved the figure: {before['safe_to_spend']} -> {after['safe_to_spend']}"
    )
    assert local_account_id(_CARD) in {card["account_id"] for card in before["cards"]}
