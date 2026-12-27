"""One transfer out of a hand-kept pot moves the pot once (#2859, item 1).

The counterpart of APP-10 (#2826) for the outgoing side. The reader books the pot's side of a
transfer by hand (kind "transfer", a negative amount: internal, the reader's own, the pot's balance
moved by the endpoint), and the bank books its credit for the same move on the current account. The
walk reads only unmarked debits, so the hand row is never its debit, and the one-sided pass moved
the pot a second time by the bank's credit, which names the pot.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00AUDP0000000001"
IBAN_POT = "NL00AUDP0000000002"
IBAN_STRANGER = "NL00AUDP0000000009"
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _accounts(db: AsyncSession) -> None:
    """The current account, and the pot stated at 1,000.00, which the hand row took to 900.00."""
    for aid, iban, name, manual, balance in (
        ("chk", IBAN_CHK, "Current account", False, 2000.0),
        ("pot", IBAN_POT, "Holiday jar", True, 900.0),
    ):
        db.add(Account(
            id=aid, iban=iban, name=name, balance=balance, currency="EUR", is_active=True,
            is_manual=manual, is_own_account=True, manual_account_kind="savings" if manual else "checking",
            created_at=_CREATED, balance_as_of=date(2026, 1, 1) if manual else None,
        ))
    await db.flush()


async def _hand_leg(db: AsyncSession, tid: str, day: date, *, amount: float = 100.0, name: str | None = None,
                    override: bool = True, internal: bool = True, linked: str | None = None,
                    currency: str = "EUR") -> None:
    """The pot's side, typed by hand as "transfer out"."""
    db.add(Transaction(
        id=tid, account_id="pot", booking_date=day, value_date=day, amount=-amount, currency=currency,
        description="Transfer out", counterparty_name=name, category_id=CAT_INTERNAL,
        is_manual_override=override, is_locked_by_user=override, is_internal_transfer=internal,
        matched_transfer_id=linked,
    ))
    await db.flush()


async def _bank_leg(db: AsyncSession, tid: str, day: date, *, amount: float = 100.0,
                    iban: str | None = IBAN_POT, name: str | None = "Holiday jar") -> None:
    """The bank's credit on the current account, from the pot."""
    db.add(Transaction(
        id=tid, account_id="chk", booking_date=day, value_date=day, amount=amount, currency="EUR",
        counterparty_iban=iban, counterparty_name=name, is_internal_transfer=False,
        is_manual_override=False,
    ))
    await db.flush()


async def _run(db: AsyncSession) -> tuple[float, dict[str, tuple[bool, str | None]]]:
    await db.commit()
    await match_internal_transfers(db, timeframe_days=2, adjust_manual_balances=True)
    await db.commit()
    pot = await db.get(Account, "pot")
    assert pot is not None
    await db.refresh(pot)
    links: dict[str, tuple[bool, str | None]] = {}
    for row in (await db.execute(select(Transaction).order_by(Transaction.id))).scalars():
        await db.refresh(row)
        links[row.id] = (row.is_internal_transfer, row.matched_transfer_id)
    return pot.balance, links


@pytest.mark.parametrize(
    "bank_day",
    [date(2026, 5, 8), date(2026, 5, 9), date(2026, 5, 12), date(2026, 5, 4)],
    ids=["same-day", "next-day", "four-days-later", "four-days-before"],
)
async def test_a_pot_leg_out_booked_by_hand_and_the_banks_credit_move_the_pot_once(
    db_session: AsyncSession, bank_day: date
) -> None:
    """On Friday 8 May the reader books "transfer out, 100.00" on the pot by hand (the endpoint
    moves it to 900.00). The bank books the credit on the current account. The pot holds 900.00."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_in", bank_day)
    balance, links = await _run(db_session)
    assert links["bank_in"] == (True, "manual_a")
    assert links["manual_a"] == (True, "bank_in")
    assert balance == pytest.approx(900.0), f"pot moved twice for one transfer: {balance}"


async def test_a_bank_credit_naming_the_pot_by_name_only_pairs(db_session: AsyncSession) -> None:
    """A provider that sends the pot's name and no IBAN: the one-sided pass reads the name, so the
    pairing does too."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_in", date(2026, 5, 11), iban=None)
    balance, links = await _run(db_session)
    assert (links["bank_in"], balance) == ((True, "manual_a"), pytest.approx(900.0))


@pytest.mark.parametrize(("bank_day", "pairs"), [(date(2026, 5, 12), True), (date(2026, 5, 13), False)],
                         ids=["four-days", "five-days"])
async def test_a_hand_leg_out_pairs_up_to_four_days_from_the_banks_credit(
    db_session: AsyncSession, bank_day: date, pairs: bool
) -> None:
    """Five days on, the bank's credit is another transfer, and the one-sided pass moves the pot by it."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_in", bank_day)
    balance, links = await _run(db_session)
    assert links["bank_in"] == ((True, "manual_a") if pairs else (True, None))
    assert balance == pytest.approx(900.0 if pairs else 800.0)


@pytest.mark.parametrize(
    "hand",
    [
        {"tid": "imp_typed_elsewhere"},
        {"tid": "manual_b", "override": False},
        {"tid": "manual_b", "internal": False},
        {"tid": "manual_b", "linked": "elsewhere"},
        {"tid": "manual_b", "name": "Cash"},
        {"tid": "manual_b", "amount": 100.01},
        {"tid": "manual_b", "currency": "USD"},
    ],
    ids=["not-typed-by-hand", "not-the-readers-own", "not-a-transfer", "linked-already", "names-another-account",
         "another-amount", "another-currency"],
)
async def test_only_an_unlinked_hand_transfer_to_the_credits_account_is_its_leg(
    db_session: AsyncSession, hand: dict[str, object]
) -> None:
    await _accounts(db_session)
    hand = dict(hand)  # the parameter is shared: a second run in one process (the mutation run's) sees it whole
    tid = str(hand.pop("tid"))
    if "linked" in hand:
        db_session.add(Transaction(
            id=str(hand["linked"]), account_id="chk", booking_date=date(2026, 4, 1),
            value_date=date(2026, 4, 1), amount=100.0, currency="EUR", is_internal_transfer=True,
            is_manual_override=True,
        ))
        await db_session.flush()
    await _hand_leg(db_session, tid, date(2026, 5, 8), **hand)
    await _bank_leg(db_session, "bank_in", date(2026, 5, 11))
    _balance, links = await _run(db_session)
    assert links["bank_in"][1] != tid


async def test_a_hand_leg_another_row_links_to_is_taken(db_session: AsyncSession) -> None:
    """A credit already linked TO the hand row (an earlier run, or the reader) is its leg: a second
    credit of the same amount is a transfer of its own."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    db_session.add(Transaction(
        id="bank_earlier", account_id="chk", booking_date=date(2026, 5, 8), value_date=date(2026, 5, 8),
        amount=100.0, currency="EUR", counterparty_iban=IBAN_POT, is_internal_transfer=True,
        is_manual_override=False, matched_transfer_id="manual_a",
    ))
    await db_session.flush()
    await _bank_leg(db_session, "bank_in", date(2026, 5, 9))
    _balance, links = await _run(db_session)
    assert links["bank_in"] == (True, None)


async def test_a_credit_from_a_strangers_iban_under_the_pots_name_pairs_with_nothing(
    db_session: AsyncSession,
) -> None:
    """A stranger's IBAN names the party the money came from (#1625): no pot leg, no pot move."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_in", date(2026, 5, 9), iban=IBAN_STRANGER)
    balance, links = await _run(db_session)
    assert links["bank_in"] == (False, None)
    assert links["manual_a"] == (True, None)
    assert balance == pytest.approx(900.0)


async def test_a_hand_leg_naming_the_credits_own_account_pairs(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8), name="current  ACCOUNT")
    await _bank_leg(db_session, "bank_in", date(2026, 5, 11))
    balance, links = await _run(db_session)
    assert (links["bank_in"], balance) == ((True, "manual_a"), pytest.approx(900.0))


@pytest.mark.parametrize("nearer_first", [True, False], ids=["nearer-synced-first", "farther-synced-first"])
async def test_two_bank_credits_share_one_hand_leg_once(db_session: AsyncSession, nearer_first: bool) -> None:
    """One hand leg on 8 May; the bank books 100 on 9 and 100 on 12 May. The nearer is the hand
    leg's other side; the other is a transfer of its own and moves the pot: 800, whatever the order."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    legs = [("bank_near", date(2026, 5, 9)), ("bank_far", date(2026, 5, 12))]
    for tid, day in legs if nearer_first else legs[::-1]:
        await _bank_leg(db_session, tid, day)
    balance, links = await _run(db_session)
    assert links["bank_near"] == (True, "manual_a")
    assert links["bank_far"] == (True, None)
    assert balance == pytest.approx(800.0)


async def test_two_hand_legs_and_two_bank_credits_pair_once_each(db_session: AsyncSession) -> None:
    """Two transfers out, each typed once and booked once: the pot stays, and the run says two."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _hand_leg(db_session, "manual_b", date(2026, 5, 9))
    await _bank_leg(db_session, "bank_a", date(2026, 5, 12))
    await _bank_leg(db_session, "bank_b", date(2026, 5, 12))
    await db_session.commit()
    assert await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True) == 2
    balance, links = await _run(db_session)
    assert {links["bank_a"][1], links["bank_b"][1]} == {"manual_a", "manual_b"}
    assert balance == pytest.approx(900.0)


async def test_a_paired_hand_leg_out_stays_paired_on_the_next_run(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_in", date(2026, 5, 11))
    await _run(db_session)
    await _bank_leg(db_session, "bank_next", date(2026, 5, 10))
    balance, links = await _run(db_session)
    assert links["bank_in"] == (True, "manual_a")
    assert links["bank_next"] == (True, None)
    assert balance == pytest.approx(800.0)
