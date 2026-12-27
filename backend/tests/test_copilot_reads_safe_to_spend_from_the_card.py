"""The copilot's Safe to spend is the card's, card balances due included (#1836).

Safe to spend sets the open credit-card balance aside since #1824 (spec `safe_to_spend.v2`):
buffer − bills still due − card balances due, and the monthly payment that settles a card is that
card's balance, not a bill as well. The copilot's answer to "how much can I safely spend" and its
affordability tool still worked out buffer − bills themselves (#1453's rule), so on a ledger with a
card they named a different figure than the dashboard: the card's 900 went off nowhere, and the
payment to the issuer went off as a bill of 875 instead.

Both read the card itself now. The ledger is #1824's: a payment account holding 3,000, a rent of
1,000 due on the 28th, a card with 900 open whose issuer is paid monthly from the payment account.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard
from app.core.constants import MONEY_EPSILON
from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant, assistant_agent, exact_figures
from app.services.recurring_expenses import invalidate_recurring_cache


def _number(figure):
    """A figure (`Money`, a plain number, or None where withheld) as a number (#1849)."""
    return float(figure.amount) if isinstance(figure, Money) else figure


pytestmark = pytest.mark.asyncio

_TODAY = "2026-08-25 12:00:00"
_CHECKING = "acc_chk_1836"
_ISSUER_IBAN = "NL55ISSU0001836000"
_RENT_IBAN = "NL11RENT0001836000"


def _row(txn_id: str, day: date, amount: float, *, iban: str, name: str) -> Transaction:
    return Transaction(
        id=txn_id, account_id=_CHECKING, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_iban=iban, counterparty_name=name, is_internal_transfer=False,
    )


async def _seed(db: AsyncSession, *, with_card: bool) -> None:
    db.add(Account(
        id=_CHECKING, iban="NL91CHEK0001836000", name="Checking", balance=3000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    ))
    if with_card:
        db.add(Account(
            id="acc_card_1836", iban="NL44CARD0001836000", name="Visa", balance=-900.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True, manual_account_kind="card",
            balance_source="provider", settlement_iban=_ISSUER_IBAN,
        ))
    await db.flush()
    for i, day in enumerate((date(2026, 5, 28), date(2026, 6, 28), date(2026, 7, 28))):
        db.add(_row(f"txn_rent_1836_{i}", day, -1000.0, iban=_RENT_IBAN, name="Woonstichting"))
    if with_card:
        for i, (day, amount) in enumerate(
            ((date(2026, 5, 25), 850.0), (date(2026, 6, 25), 900.0), (date(2026, 7, 25), 875.0))
        ):
            db.add(_row(f"txn_pay_1836_{i}", day, -amount, iban=_ISSUER_IBAN, name="Card issuer"))
    await db.commit()
    invalidate_recurring_cache()


def _question() -> AssistantQuery:
    today = today_local()
    return AssistantQuery(
        intent="safe_to_spend", entity=None, date_from=today.replace(day=1), date_to=today,
        period_label="custom",
    )


@time_machine.travel(_TODAY, tick=False)
async def test_a_card_with_an_open_balance_is_set_aside_as_the_card_does(db_session: AsyncSession) -> None:
    await _seed(db_session, with_card=True)
    card = await dashboard.get_safe_to_spend(db=db_session)
    assert _number(card.card_balances_due) == pytest.approx(900.0, abs=MONEY_EPSILON)
    assert _number(card.upcoming_bills) == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert _number(card.safe_to_spend) == pytest.approx(3000.0 - 1000.0 - 900.0, abs=MONEY_EPSILON)

    answer = await assistant.execute_query(db_session, _question(), source="test")
    assert _number(answer.value) == pytest.approx(_number(card.safe_to_spend), abs=MONEY_EPSILON)
    rows = {row.key: _number(row.amount) for row in answer.rows}
    assert rows["buffer"] == pytest.approx(_number(card.buffer), abs=MONEY_EPSILON)
    assert rows["upcoming_bills"] == pytest.approx(_number(card.upcoming_bills), abs=MONEY_EPSILON)
    assert rows["card_balances_due"] == pytest.approx(_number(card.card_balances_due), abs=MONEY_EPSILON)

    what_if = exact_figures.json_numbers(await assistant_agent._affordability(db_session, amount=Decimal(50), recurring=False, today=today_local()))
    assert what_if["safe_to_spend_now"] == pytest.approx(_number(card.safe_to_spend), abs=MONEY_EPSILON)
    assert what_if["safe_to_spend_after"] == pytest.approx(_number(card.safe_to_spend) - 50.0, abs=MONEY_EPSILON)
    assert what_if["upcoming_bills"] == pytest.approx(_number(card.upcoming_bills), abs=MONEY_EPSILON)
    assert what_if["card_balances_due"] == pytest.approx(_number(card.card_balances_due), abs=MONEY_EPSILON)
    assert what_if["affordable"] is True


@time_machine.travel(_TODAY, tick=False)
async def test_without_a_card_the_answer_has_no_card_line(db_session: AsyncSession) -> None:
    await _seed(db_session, with_card=False)
    card = await dashboard.get_safe_to_spend(db=db_session)
    assert _number(card.safe_to_spend) == pytest.approx(3000.0 - 1000.0, abs=MONEY_EPSILON)

    answer = await assistant.execute_query(db_session, _question(), source="test")
    assert _number(answer.value) == pytest.approx(_number(card.safe_to_spend), abs=MONEY_EPSILON)
    assert [row.key for row in answer.rows] == ["buffer", "upcoming_bills"]
