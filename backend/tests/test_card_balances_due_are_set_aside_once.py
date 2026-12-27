"""Safe to spend sets the open credit-card balance aside, once (#1824).

The owner's decision of 30 September 2026: safe to spend = buffer − recurring bills still due −
what is open on the reader's credit cards, the last as its own line, *Card balances due*. A card is
still not in the buffer (#126): what is open on it is money already spent, and the monthly debit
from the payment account that settles it is a move between own accounts (#1553), not a bill.

SO THE SAME MONEY MAY GO OFF ONCE. The detector recognises the monthly payment to a card's issuer
as a recurring charge whenever the card's own row of it is not in Balance (a card linked later
than the payment account, a card kept by hand): three payments to one IBAN a month apart are a
bill by every rule it has. Measured on the ledger below, before this change: the rent of 1,000
and the card payment of 875 were both upcoming bills, and the 900 open on the card went off
nowhere. With the card step added and nothing else, both went off: 3,000 − 1,000 − 875 − 900.

THE DESIGNER'S ADDITION (30 September 2026): on the day the card is paid the figure does not move
because of the payment. The payment account drops by the amount, the card drops to zero, and the
line *Card balances due* drops with it: the same day, before and after, within the tolerance.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, safe_to_spend, transfer_matcher
from app.services.recurring_expenses import invalidate_recurring_cache

_TODAY = "2026-08-25 12:00:00"
_PAY_DAY = date(2026, 8, 25)
_CHECKING = "acc_chk_1824"
_CHECKING_IBAN = "NL91CHEK0001824000"
_CARD = "acc_card_1824"
_CARD_IBAN = "NL44CARD0001824000"
_ISSUER_IBAN = "NL55ISSU0001824000"
_ISSUER = "International Card Services"
_RENT_IBAN = "NL11RENT0001824000"
#: Three payments to the issuer a month apart: a monthly bill of 875 on the 25th, by the detector.
_CARD_PAYMENTS = ((date(2026, 5, 25), 850.0), (date(2026, 6, 25), 900.0), (date(2026, 7, 25), 875.0))
_RENT_DAYS = (date(2026, 5, 28), date(2026, 6, 28), date(2026, 7, 28))


def _checking(balance: float = 3000.0) -> Account:
    return Account(
        id=_CHECKING, iban=_CHECKING_IBAN, name="Checking", balance=balance, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True,
    )


def _card(
    *,
    account_id: str = _CARD,
    iban: str = _CARD_IBAN,
    name: str = "Visa",
    balance: float = -900.0,
    currency: str = "EUR",
    settlement_iban: str | None = _ISSUER_IBAN,
    is_manual: bool = False,
) -> Account:
    return Account(
        id=account_id, iban=iban, name=name, balance=balance, currency=currency, is_active=True,
        is_manual=is_manual, is_own_account=True, manual_account_kind="card",
        balance_source="user" if is_manual else "provider", settlement_iban=settlement_iban,
    )


def _row(
    txn_id: str, day: date, amount: float, *, account: str = _CHECKING,
    iban: str | None = None, name: str | None = None,
) -> Transaction:
    return Transaction(
        id=txn_id, account_id=account, booking_date=day, value_date=day, amount=amount,
        currency="EUR", counterparty_iban=iban, counterparty_name=name, is_internal_transfer=False,
    )


async def _seed(db: AsyncSession, *cards: Account, card_rows: bool = False) -> None:
    """A payment account holding 3,000, a rent of 1,000 due on the 28th, and three monthly
    payments to the card issuer — on their own, so the detector reads them as a bill, unless
    ``card_rows`` puts the card's own row of each payment beside it."""
    db.add_all([_checking(), *cards])
    await db.flush()
    for i, day in enumerate(_RENT_DAYS):
        db.add(_row(f"txn_rent_1824_{i}", day, -1000.0, iban=_RENT_IBAN, name="Woonstichting"))
    for i, (day, amount) in enumerate(_CARD_PAYMENTS):
        db.add(_row(f"txn_pay_1824_{i}", day, -amount, iban=_ISSUER_IBAN, name=_ISSUER))
        if card_rows:
            db.add(_row(f"txn_card_1824_{i}", day, amount, account=_CARD, iban=_CHECKING_IBAN))
    await db.commit()
    if card_rows:
        await transfer_matcher.match_internal_transfers(db)
        await db.commit()
    invalidate_recurring_cache()


async def _safe_to_spend(client: AsyncClient) -> dict:
    with time_machine.travel(_TODAY, tick=False):
        response = await client.get("/api/v1/dashboard/safe-to-spend")
    assert response.status_code == 200, response.text
    return response.json()


def _assert_reconciles(body: dict) -> None:
    trace = body["safe_to_spend_trace"]
    assert trace["spec_version"] == "safe_to_spend.v2"
    assert trace["result"] == pytest.approx(body["safe_to_spend"], abs=MONEY_EPSILON)
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON


# ── the acceptance: once before the debit, unchanged after it ────────────────────────────────────


async def test_before_the_debit_the_card_balance_goes_off_exactly_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, _card())

    body = await _safe_to_spend(client)

    assert body["buffer"] == pytest.approx(3000.0)
    assert body["card_balances_due"] == pytest.approx(900.0)
    assert [(c["name"], c["amount"]) for c in body["cards"]] == [("Visa", pytest.approx(900.0))]
    # The coming debit to the card is the card balance, so it is not a bill as well.
    assert [b["label"] for b in body["bills"]] == ["Woonstichting"]
    assert body["upcoming_bills"] == pytest.approx(1000.0)
    assert body["safe_to_spend"] == pytest.approx(3000.0 - 1000.0 - 900.0), (
        "the card payment went off as a bill AND as the card balance"
    )
    card_step = next(s for s in body["safe_to_spend_trace"]["steps"] if s["op"] == "card_balances_due")
    assert card_step["result"] == pytest.approx(-900.0)
    assert card_step["count"] == 1
    _assert_reconciles(body)


async def test_booking_the_debit_leaves_the_figure_where_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The designer's addition: the same day, before and after the debit, equal within tolerance."""
    await _seed(db_session, _card())
    before = await _safe_to_spend(client)
    assert before["safe_to_spend"] == pytest.approx(3000.0 - 1000.0 - 900.0)

    # The bank books the debit, the card books it arriving, and the card's balance goes to zero.
    db_session.add(_row("txn_pay_1824_aug", _PAY_DAY, -900.0, iban=_ISSUER_IBAN, name=_ISSUER))
    db_session.add(_row("txn_card_1824_aug", _PAY_DAY, 900.0, account=_CARD))
    checking = await db_session.get(Account, _CHECKING)
    card = await db_session.get(Account, _CARD)
    assert checking is not None and card is not None
    checking.balance = 2100.0
    card.balance = 0.0
    await db_session.commit()
    # What a sync does after it lands rows: the matcher pairs the two (#1553), the cache goes.
    await transfer_matcher.match_internal_transfers(db_session)
    await db_session.commit()
    paid = await db_session.get(Transaction, "txn_pay_1824_aug")
    assert paid is not None and paid.is_internal_transfer is True
    invalidate_recurring_cache()

    after = await _safe_to_spend(client)

    assert after["buffer"] == pytest.approx(2100.0)
    assert after["card_balances_due"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert abs(after["safe_to_spend"] - before["safe_to_spend"]) <= MONEY_EPSILON, (
        f"paying the card moved the figure: {before['safe_to_spend']} -> {after['safe_to_spend']}"
    )
    _assert_reconciles(after)


# ── the variants ─────────────────────────────────────────────────────────────────────────────────


async def test_without_a_card_the_figure_is_what_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(_checking())
    await db_session.flush()
    for i, day in enumerate(_RENT_DAYS):
        db_session.add(_row(f"txn_rent_1824_{i}", day, -1000.0, iban=_RENT_IBAN, name="Woonstichting"))
    await db_session.commit()
    invalidate_recurring_cache()

    body = await _safe_to_spend(client)

    assert body["card_balances_due"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert body["cards"] == []
    assert body["safe_to_spend"] == pytest.approx(3000.0 - 1000.0)
    # No card, no line for one: the trace is the buffer and the bills, as before.
    assert [s["op"] for s in body["safe_to_spend_trace"]["steps"]] == ["buffer", "upcoming_bills"]
    _assert_reconciles(body)


async def test_two_cards_in_two_currencies_are_each_converted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            _checking(),
            _card(account_id="acc_card_eur", iban="NL44CARD000000EUR1", name="Amex", balance=-400.0,
                  settlement_iban=None),
            _card(account_id="acc_card_usd", iban="US44CARD000000USD1", name="Chase", balance=-300.0,
                  currency="USD", settlement_iban=None),
            ExchangeRate(currency="USD", rate=0.8, source="test"),
        ]
    )
    await db_session.commit()

    body = await _safe_to_spend(client)

    rows = {c["name"]: c for c in body["cards"]}
    assert rows["Amex"]["amount"] == pytest.approx(400.0)
    assert rows["Chase"]["currency"] == "USD"
    assert rows["Chase"]["native_amount"] == pytest.approx(300.0)
    assert rows["Chase"]["amount"] == pytest.approx(240.0)  # 300 USD at 0.8 EUR each, never 1:1
    assert body["card_balances_due"] == pytest.approx(640.0)
    assert body["safe_to_spend"] == pytest.approx(3000.0 - 640.0)
    card_step = next(s for s in body["safe_to_spend_trace"]["steps"] if s["op"] == "card_balances_due")
    assert card_step["count"] == 2
    _assert_reconciles(body)


async def test_a_card_without_a_rate_is_withheld_not_counted_as_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [_checking(), _card(name="Barclaycard", balance=-500.0, currency="GBP", settlement_iban=None)]
    )
    await db_session.commit()

    body = await _safe_to_spend(client)

    assert body["buffer"] == pytest.approx(3000.0), "the buffer holds no pound and keeps its figure"
    assert body["card_balances_due"] is None
    assert body["safe_to_spend"] is None
    assert body["per_day"] is None
    [row] = body["cards"]
    assert row["name"] == "Barclaycard"
    assert row["native_amount"] == pytest.approx(500.0)
    assert row["amount"] is None
    [step] = body["safe_to_spend_trace"]["steps"]
    assert step["op"] == "fx_rate_missing"
    assert step["detail"]["currencies"] == "GBP"


async def test_a_card_in_credit_owes_nothing_and_adds_no_room(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Only a hand-kept card can stand above zero (a linked one there is refused, below): money
    left on a card is not in a payment account, so it is floored at nothing due, not counted."""
    db_session.add_all([_checking(), _card(balance=120.0, settlement_iban=None, is_manual=True)])
    await db_session.commit()

    body = await _safe_to_spend(client)

    assert body["cards"][0]["amount"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert body["card_balances_due"] == pytest.approx(0.0, abs=MONEY_EPSILON)
    assert body["safe_to_spend"] == pytest.approx(3000.0)


async def test_a_card_whose_sign_nobody_established_withholds_the_figure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A synced card standing at +250 with no indicator is refused everywhere (#410), here too."""
    db_session.add_all([_checking(), _card(balance=250.0, settlement_iban=None)])
    await db_session.commit()

    body = await _safe_to_spend(client)

    assert body["card_balances_due"] is None
    assert body["safe_to_spend"] is None
    assert body["cards"][0]["amount"] is None
    assert [s["op"] for s in body["safe_to_spend_trace"]["steps"]] == ["card_sign_unestablished"]


async def test_a_card_without_a_settlement_iban_whose_payment_nothing_pairs_goes_off_twice(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """WHAT HAPPENS WITHOUT THE SETTLEMENT IBAN, measured. The open balance still counts: it is
    owed whether or not Balance knows where it is paid. The payment to the issuer is then a party
    the household does not hold, and with no row of it on the card nothing pairs it (#1553), so
    the detector's monthly bill stays a bill: both go off. Recording the settlement IBAN is what
    tells Balance that bill is this card's — the card says so until it is set (#410)."""
    await _seed(db_session, _card(settlement_iban=None))

    body = await _safe_to_spend(client)

    assert sorted(b["label"] for b in body["bills"]) == [_ISSUER, "Woonstichting"]
    assert body["card_balances_due"] == pytest.approx(900.0)
    assert body["safe_to_spend"] == pytest.approx(3000.0 - 1000.0 - 875.0 - 900.0)


async def test_a_card_without_a_settlement_iban_is_counted_once_when_the_matcher_pairs_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other route: the card's own row of each payment names the payment account, and the
    matcher pairs the two by that cross-reference, so the payments are transfers and no bill."""
    await _seed(db_session, _card(settlement_iban=None), card_rows=True)

    body = await _safe_to_spend(client)

    assert [b["label"] for b in body["bills"]] == ["Woonstichting"]
    assert body["safe_to_spend"] == pytest.approx(3000.0 - 1000.0 - 900.0)


async def test_a_card_kept_by_hand_keeps_its_stated_balance_after_the_payment(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE LIMIT, stated. A hand-kept card's balance is the reader's statement, and paying the card
    never moves it (#594: what is owed depends on purchases a hand-kept card never shows). So on
    the day it is paid the payment account drops and the card does not: the figure drops by the
    payment until the reader states the card's new balance, and is back where it was once they do.
    """
    await _seed(db_session, _card(is_manual=True))
    before = await _safe_to_spend(client)
    assert before["safe_to_spend"] == pytest.approx(3000.0 - 1000.0 - 900.0)

    db_session.add(_row("txn_pay_1824_aug", _PAY_DAY, -900.0, iban=_ISSUER_IBAN, name=_ISSUER))
    checking = await db_session.get(Account, _CHECKING)
    assert checking is not None
    checking.balance = 2100.0
    await db_session.commit()
    await transfer_matcher.match_internal_transfers(db_session)
    await db_session.commit()
    invalidate_recurring_cache()

    paid = await _safe_to_spend(client)
    assert paid["card_balances_due"] == pytest.approx(900.0)
    assert paid["safe_to_spend"] == pytest.approx(before["safe_to_spend"] - 900.0)

    card = await db_session.get(Account, _CARD)
    assert card is not None
    card.balance = 0.0
    await db_session.commit()

    restated = await _safe_to_spend(client)
    assert abs(restated["safe_to_spend"] - before["safe_to_spend"]) <= MONEY_EPSILON


# ── the arithmetic on its own ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("buffer", "bills", "cards"),
    [(3000.0, 1000.0, 900.0), (3200.005, 849.994, 0.005), (500.0, 0.0, 900.0)],
)
def test_the_card_step_reconciles_exactly(buffer: float, bills: float, cards: float) -> None:
    res, trace = safe_to_spend.build_safe_to_spend_traced_in_base(
        base="EUR", buffer=exact_figures.read(buffer, "EUR"),
        upcoming_bills=exact_figures.read(bills, "EUR"),
        card_balances_due=exact_figures.read(cards, "EUR"), card_count=1, remaining_days=7,
        monthly_burn=exact_figures.read(2000.0, "EUR"), computed_at=datetime(2026, 8, 25, 12, 0),
        buffer_account_count=1, bills_count=1,
    )
    assert trace.spec_version == "safe_to_spend.v2"
    assert res.card_balances_due is not None and res.safe_to_spend is not None
    safe = float(res.safe_to_spend.amount)
    card_step = next(s for s in trace.steps if s.op == "card_balances_due")
    assert card_step.result == -float(res.card_balances_due.amount)
    assert sum(s.result or 0.0 for s in trace.steps) == pytest.approx(safe, abs=1e-9)
    assert safe == pytest.approx(buffer - bills - cards, abs=0.01)


def test_an_unanswerable_card_total_withholds_every_figure_below_it() -> None:
    res = safe_to_spend.build_safe_to_spend_in_base(
        base="EUR", buffer=exact_figures.read(3000.0, "EUR"),
        upcoming_bills=exact_figures.read(1000.0, "EUR"), card_balances_due=None,
        remaining_days=7, monthly_burn=exact_figures.read(2000.0, "EUR"),
    )
    assert res.card_balances_due is None
    assert res.safe_to_spend is None
    assert res.per_day is None
    # The runway divides the buffer alone, so it survives.
    assert res.runway_months == pytest.approx(1.5)
