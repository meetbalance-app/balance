"""Safe to spend sets a loan's or a mortgage's instalment aside once, and a transfer never twice
(#2826, APP-6, the owner's ruling of 14 November 2026).

"Safe to spend must take upcoming loan and mortgage payments into account. Reserve the amount once,
and never count internal transfers twice as spending." A payment to an own account of the loan kind
(`debt`) leaves the buffer for good, so it is a bill however the matcher marked it; a move to savings
stays out; the burn, the six months' spending the runway reads, counts neither.
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 6, 5, 12, 0, tzinfo=ZoneInfo("Europe/Amsterdam"))
_CURRENT_IBAN = "NL00LOAN0000000001"
_LOAN_IBAN = "NL00LOAN0000000002"
_SAVINGS_IBAN = "NL00LOAN0000000003"


def _months_back() -> list[date]:
    """The 28th of the twelve months before June 2026."""
    days = []
    for k in range(1, 13):
        month = 6 - k
        year, month = (2026, month) if month >= 1 else (2025, month + 12)
        days.append(date(year, month, 28))
    return days


async def _current(db: AsyncSession) -> None:
    db.add(Account(id="acc_cur", iban=_CURRENT_IBAN, name="Current", balance=3000.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True))
    await db.flush()


def _out(tid: str, day: date, amount: float, iban: str | None, name: str) -> Transaction:
    return Transaction(id=tid, account_id="acc_cur", booking_date=day, value_date=day, amount=-amount,
                       currency="EUR", counterparty_name=name, counterparty_iban=iban,
                       is_internal_transfer=False)


async def _card(client: AsyncClient) -> dict:
    invalidate_recurring_cache()
    body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert body["buffer"] == 3000.0, body["buffer_trace"]
    return body


async def test_a_payment_to_a_linked_loan_paired_as_a_transfer_is_set_aside_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A loan kept as a synced account: each month's 500 leaves the current account and arrives on
    the loan, and the matcher pairs the two legs as one transfer. The June instalment is set aside
    once, and neither leg counts as spending in the burn."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_loan", iban=_LOAN_IBAN, name="Car loan", balance=-6000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="debt"))
        await db_session.flush()
        for i, day in enumerate(_months_back()):
            db_session.add(_out(f"loan_out_{i}", day, 500.0, _LOAN_IBAN, "Car loan"))
            db_session.add(Transaction(id=f"loan_in_{i}", account_id="acc_loan", booking_date=day,
                                       value_date=day, amount=500.0, currency="EUR",
                                       counterparty_name="Current", counterparty_iban=_CURRENT_IBAN,
                                       is_internal_transfer=False))
        await db_session.commit()
        await match_internal_transfers(db_session, adjust_manual_balances=False)
        await db_session.commit()
        paired = await db_session.get(Transaction, "loan_out_0")
        assert paired is not None and (paired.is_internal_transfer, paired.matched_transfer_id) == (True, "loan_in_0")
        card = await _card(client)

    assert [(b["label"], b["expected_date"], b["amount"]) for b in card["bills"]] == [
        ("Car loan", "2026-06-28", 500.0)
    ]
    assert (card["upcoming_bills"], card["safe_to_spend"]) == (500.0, 2500.0)
    assert card["monthly_burn"] == 0.0


async def test_a_mortgage_instalment_moved_onto_a_hand_kept_mortgage_is_set_aside_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A mortgage kept by hand: the matcher marks each 1,200 to its IBAN a transfer and moves the
    mortgage by it. June's instalment is set aside once; the burn counts none of them."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_mort", iban=_LOAN_IBAN, name="Mortgage", balance=-200000.0,
                               currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                               manual_account_kind="debt", balance_source="user",
                               created_at=datetime(2024, 1, 1, 12, 0), balance_as_of=date(2024, 1, 1)))
        await db_session.flush()
        for i, day in enumerate(_months_back()):
            db_session.add(_out(f"mort_{i}", day, 1200.0, _LOAN_IBAN, "Mortgage bank"))
        await db_session.commit()
        await match_internal_transfers(db_session, adjust_manual_balances=True)
        await db_session.commit()
        moved = await db_session.get(Transaction, "mort_0")
        assert moved is not None and moved.is_internal_transfer is True
        card = await _card(client)

    assert [(b["expected_date"], b["amount"]) for b in card["bills"]] == [("2026-06-28", 1200.0)]
    assert (card["upcoming_bills"], card["safe_to_spend"]) == (1200.0, 1800.0)
    assert card["monthly_burn"] == 0.0


async def test_an_instalment_paid_this_month_is_not_set_aside_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Paid on the 2nd of each month, June's already on 2 June: nothing is left to set aside."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_mort", iban=_LOAN_IBAN, name="Mortgage", balance=-200000.0,
                               currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                               manual_account_kind="debt", balance_source="user"))
        await db_session.flush()
        for i, day in enumerate([d.replace(day=2) for d in _months_back()] + [date(2026, 6, 2)]):
            db_session.add(_out(f"mort_{i}", day, 1200.0, _LOAN_IBAN, "Mortgage bank"))
        await db_session.commit()
        card = await _card(client)

    assert (card["upcoming_bills"], card["safe_to_spend"]) == (0.0, 3000.0), card["bills"]


async def test_a_transfer_to_savings_changes_nothing(client: AsyncClient, db_session: AsyncSession) -> None:
    """A standing order of 300 into an own savings account every month is a move between own
    accounts: no bill, no burn, Safe to spend the buffer (#1714)."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_sav", iban=_SAVINGS_IBAN, name="Savings", balance=5000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="savings"))
        await db_session.flush()
        for i, day in enumerate(_months_back()):
            db_session.add(_out(f"sav_out_{i}", day, 300.0, _SAVINGS_IBAN, "Savings"))
            db_session.add(Transaction(id=f"sav_in_{i}", account_id="acc_sav", booking_date=day,
                                       value_date=day, amount=300.0, currency="EUR",
                                       counterparty_name="Current", counterparty_iban=_CURRENT_IBAN,
                                       is_internal_transfer=False))
        await db_session.commit()
        await match_internal_transfers(db_session, adjust_manual_balances=False)
        await db_session.commit()
        card = await _card(client)

    assert (card["upcoming_bills"], card["safe_to_spend"], card["monthly_burn"]) == (0.0, 3000.0, 0.0), card["bills"]


async def test_an_instalment_known_only_by_its_move_onto_a_hand_kept_loan_is_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The debit names no IBAN: the instalment is a loan's only because it moved the hand-kept loan
    (`moved_manual_account_id`). It is set aside once, and the burn leaves it out."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_loan", iban="NL00LOAN0000000004", name="Family loan", balance=-4000.0,
                               currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                               manual_account_kind="debt", balance_source="user"))
        await db_session.flush()
        for i, day in enumerate(_months_back()):
            row = _out(f"fam_{i}", day, 250.0, None, "Family loan")
            row.is_internal_transfer = True
            row.moved_manual_account_id = "acc_loan"
            db_session.add(row)
        await db_session.commit()
        card = await _card(client)

    assert [(b["expected_date"], b["amount"]) for b in card["bills"]] == [("2026-06-28", 250.0)]
    assert (card["upcoming_bills"], card["safe_to_spend"], card["monthly_burn"]) == (250.0, 2750.0, 0.0)


async def test_an_instalment_known_only_by_its_pair_on_the_loan_is_set_aside(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The debit names no IBAN, but it is paired with the loan's own leg (`matched_transfer_id`):
    set aside once; the loan's credit leg is no bill and the burn counts neither."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_loan", iban=_LOAN_IBAN, name="Car loan", balance=-6000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="debt"))
        await db_session.flush()
        for i, day in enumerate(_months_back()):
            out = _out(f"car_out_{i}", day, 400.0, None, "Car loan")
            leg = Transaction(id=f"car_in_{i}", account_id="acc_loan", booking_date=day, value_date=day,
                              amount=400.0, currency="EUR", counterparty_name="Current",
                              counterparty_iban=None, is_internal_transfer=True)
            out.is_internal_transfer = True
            out.matched_transfer_id = leg.id
            leg.matched_transfer_id = out.id
            db_session.add_all([out, leg])
        await db_session.commit()
        card = await _card(client)

    assert [(b["expected_date"], b["amount"]) for b in card["bills"]] == [("2026-06-28", 400.0)]
    assert (card["upcoming_bills"], card["safe_to_spend"], card["monthly_burn"]) == (400.0, 2600.0, 0.0)


@pytest.mark.parametrize(
    ("day", "extra"),
    [(date(2026, 5, 28), 10000.0), (date(2026, 5, 30), 10000.0), (date(2026, 5, 31), 1000.0)],
    ids=["same-day", "two-days-later", "end-of-month"],
)
async def test_an_extra_repayment_is_not_set_aside_as_the_next_instalment(
    client: AsyncClient, db_session: AsyncSession, day: date, extra: float
) -> None:
    """500 a month to the loan and one extra repayment last: June's bill is the 500 instalment,
    never the extra amount that happened to come last."""
    with time_machine.travel(_NOW, tick=False):
        await _current(db_session)
        db_session.add(Account(id="acc_loan", iban=_LOAN_IBAN, name="Car loan", balance=-6000.0,
                               currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                               manual_account_kind="debt"))
        await db_session.flush()
        for i, month_day in enumerate(_months_back()):
            db_session.add(_out(f"loan_{i}", month_day, 500.0, _LOAN_IBAN, "Car loan"))
        db_session.add(_out("loan_extra", day, extra, _LOAN_IBAN, "Car loan"))
        await db_session.commit()
        card = await _card(client)

    assert [b["amount"] for b in card["bills"]] == [500.0], card["bills"]
    assert (card["upcoming_bills"], card["safe_to_spend"]) == (500.0, 2500.0)
