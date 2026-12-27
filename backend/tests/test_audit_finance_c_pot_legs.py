"""One transfer into a hand-kept pot moves the pot once (#2826, APP-10).

The reader books the pot's side of a transfer by hand (kind "transfer": internal, the reader's own,
the pot's balance moved by the endpoint), and the bank's outgoing leg arrives a weekend later, past
the pair window: the one-sided pass moved the pot a second time. Also: two legs of one transfer
booked on 31 January and 1 February pair.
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
IBAN_SAV = "NL00AUDP0000000003"
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _account(db: AsyncSession, aid: str, iban: str, name: str, *, manual: bool, balance: float) -> None:
    db.add(Account(
        id=aid, iban=iban, name=name, balance=balance, currency="EUR", is_active=True,
        is_manual=manual, is_own_account=True, manual_account_kind="savings" if manual else "checking",
        created_at=_CREATED, balance_as_of=date(2026, 1, 1) if manual else None,
    ))
    await db.flush()


@pytest.mark.parametrize("bank_day", [date(2026, 5, 10), date(2026, 5, 11)], ids=["two-days-later", "three-days-later"])
async def test_a_pot_leg_booked_by_hand_and_the_banks_leg_a_weekend_later_move_the_pot_once(
    db_session: AsyncSession, bank_day: date
) -> None:
    """Pot stated at 1,000.00 on 1 January. On Friday 8 May the reader books "transfer in, 100.00" on
    the pot by hand (the endpoint moves it to 1,100.00). The bank books the outgoing leg on Sunday 10
    or Monday 11 May. The pot holds 1,100.00: the bank leg is the same transfer, not a second one."""
    await _account(db_session, "chk", IBAN_CHK, "Current account", manual=False, balance=2000.0)
    await _account(db_session, "pot", IBAN_POT, "Holiday jar", manual=True, balance=1100.0)
    db_session.add(Transaction(
        id="manual_0000000000000001", account_id="pot", booking_date=date(2026, 5, 8),
        value_date=date(2026, 5, 8), amount=100.0, currency="EUR", description="From current account",
        category_id=CAT_INTERNAL, is_manual_override=True, is_locked_by_user=True,
        is_internal_transfer=True,
    ))
    db_session.add(Transaction(
        id="bank_out", account_id="chk", booking_date=bank_day, value_date=bank_day,
        amount=-100.0, currency="EUR", counterparty_iban=IBAN_POT, counterparty_name="Holiday jar",
        is_internal_transfer=False, is_manual_override=False,
    ))
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()

    pot = await db_session.get(Account, "pot")
    bank = await db_session.get(Transaction, "bank_out")
    assert pot is not None and bank is not None
    await db_session.refresh(pot)
    await db_session.refresh(bank)
    assert bank.is_internal_transfer is True
    assert pot.balance == pytest.approx(1100.0), f"pot moved twice for one transfer: {pot.balance}"


async def test_the_two_legs_of_a_transfer_on_31_january_and_1_february_pair(db_session: AsyncSession) -> None:
    await _account(db_session, "chk", IBAN_CHK, "Current account", manual=False, balance=0.0)
    await _account(db_session, "sav", IBAN_SAV, "Savings account", manual=False, balance=0.0)
    db_session.add(Transaction(
        id="out", account_id="chk", booking_date=date(2026, 1, 31), value_date=date(2026, 1, 31),
        amount=-250.0, currency="EUR", counterparty_iban=IBAN_SAV, is_internal_transfer=False,
        is_manual_override=False,
    ))
    db_session.add(Transaction(
        id="in", account_id="sav", booking_date=date(2026, 2, 1), value_date=date(2026, 2, 1),
        amount=250.0, currency="EUR", counterparty_iban=IBAN_CHK, is_internal_transfer=False,
        is_manual_override=False,
    ))
    await db_session.commit()

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()

    out = await db_session.get(Transaction, "out")
    assert out is not None
    await db_session.refresh(out)
    assert (out.is_internal_transfer, out.matched_transfer_id) == (True, "in")



async def _hand_leg(db: AsyncSession, tid: str, day: date, *, amount: float = 100.0, name: str | None = None,
                    override: bool = True, internal: bool = True, linked: str | None = None,
                    currency: str = "EUR") -> None:
    db.add(Transaction(
        id=tid, account_id="pot", booking_date=day, value_date=day, amount=amount, currency=currency,
        description="Transfer in", counterparty_name=name, category_id=CAT_INTERNAL,
        is_manual_override=override, is_locked_by_user=override, is_internal_transfer=internal,
        matched_transfer_id=linked,
    ))
    await db.flush()


async def _bank_leg(db: AsyncSession, tid: str, day: date, *, amount: float = 100.0) -> None:
    db.add(Transaction(
        id=tid, account_id="chk", booking_date=day, value_date=day, amount=-amount, currency="EUR",
        counterparty_iban=IBAN_POT, counterparty_name="Holiday jar", is_internal_transfer=False,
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


async def _accounts(db: AsyncSession) -> None:
    await _account(db, "chk", IBAN_CHK, "Current account", manual=False, balance=2000.0)
    await _account(db, "pot", IBAN_POT, "Holiday jar", manual=True, balance=1100.0)


@pytest.mark.parametrize(("bank_day", "pairs"), [(date(2026, 5, 12), True), (date(2026, 5, 13), False)],
                         ids=["four-days", "five-days"])
async def test_a_hand_leg_pairs_up_to_four_days_from_the_bank_leg(
    db_session: AsyncSession, bank_day: date, pairs: bool
) -> None:
    """Typed on Friday 8 May: the bank's leg four days on is the same transfer, five days on is
    another one, and the one-sided pass moves the pot by it."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_1", bank_day)
    balance, links = await _run(db_session)
    assert links["bank_1"] == ((True, "manual_a") if pairs else (True, None))
    assert balance == pytest.approx(1100.0 if pairs else 1200.0)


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
async def test_only_an_unlinked_hand_transfer_from_the_debits_account_is_its_leg(
    db_session: AsyncSession, hand: dict
) -> None:
    """Each condition alone keeps the bank leg three days on from pairing with the hand row; the
    one-sided pass moves the pot by it, as a transfer of its own."""
    await _accounts(db_session)
    hand = dict(hand)  # the parameter is shared: a second run in one process (the mutation run's) sees it whole
    tid = hand.pop("tid")
    if hand.get("linked"):
        db_session.add(Transaction(
            id=hand["linked"], account_id="chk", booking_date=date(2026, 4, 1), value_date=date(2026, 4, 1),
            amount=-100.0, currency="EUR", is_internal_transfer=True, is_manual_override=True,
        ))
        await db_session.flush()
    await _hand_leg(db_session, tid, date(2026, 5, 8), **hand)
    await _bank_leg(db_session, "bank_1", date(2026, 5, 11))
    _balance, links = await _run(db_session)
    assert links["bank_1"][1] != tid


async def test_a_hand_leg_naming_the_debits_own_account_pairs(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8), name="current  ACCOUNT")
    await _bank_leg(db_session, "bank_1", date(2026, 5, 11))
    balance, links = await _run(db_session)
    assert (links["bank_1"], balance) == ((True, "manual_a"), pytest.approx(1100.0))


async def test_the_nearest_bank_leg_takes_the_hand_leg_whatever_order_they_synced_in(
    db_session: AsyncSession,
) -> None:
    """Typed on 8 May; the bank books it on 9 May and a second transfer of 100 on 12 May, the later
    one synced first. The 9th is the hand row's leg; the 12th moves the pot."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_1_later", date(2026, 5, 12))
    await _bank_leg(db_session, "bank_2_next_day", date(2026, 5, 9))
    balance, links = await _run(db_session)
    assert links["bank_2_next_day"] == (True, "manual_a")
    assert links["bank_1_later"] == (True, None)
    assert balance == pytest.approx(1200.0)


async def test_the_nearest_hand_leg_is_the_bank_legs_whatever_its_name(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_far", date(2026, 5, 7), name="Current account")
    await _hand_leg(db_session, "manual_near", date(2026, 5, 10))
    await _bank_leg(db_session, "bank_1", date(2026, 5, 11))
    _balance, links = await _run(db_session)
    assert links["bank_1"] == (True, "manual_near")


async def test_a_credit_in_the_pair_window_wins_over_a_hand_leg(db_session: AsyncSession) -> None:
    """A hand row a day off is a pair the walk finds itself; a hand row four days off waits behind it."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_far", date(2026, 5, 7))
    await _hand_leg(db_session, "manual_near", date(2026, 5, 10))
    await _bank_leg(db_session, "bank_1", date(2026, 5, 11))
    _balance, links = await _run(db_session)
    assert links["bank_1"] == (True, "manual_near")
    assert links["manual_far"] == (True, None)


@pytest.mark.parametrize("nearer_first", [True, False], ids=["nearer-synced-first", "farther-synced-first"])
async def test_two_bank_legs_past_the_pair_window_share_one_hand_leg_once(
    db_session: AsyncSession, nearer_first: bool
) -> None:
    """One hand leg on Friday 8 May; the bank books 100 on Monday 11 and 100 on Tuesday 12 May,
    both past the pair window, so both wait for the hand-leg pass. The nearer is the hand leg's
    other side; the other is a transfer of its own and moves the pot: 1,200, whatever the order."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    legs = [("bank_monday", date(2026, 5, 11)), ("bank_tuesday", date(2026, 5, 12))]
    for tid, day in legs if nearer_first else legs[::-1]:
        await _bank_leg(db_session, tid, day)
    balance, links = await _run(db_session)
    assert links["bank_monday"] == (True, "manual_a")
    assert links["bank_tuesday"] == (True, None)
    assert balance == pytest.approx(1200.0)


async def test_the_hand_leg_pair_counts_once(db_session: AsyncSession) -> None:
    """The run reports the one pair it linked through the hand-leg pass, and nothing else."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_1", date(2026, 5, 11))
    await db_session.commit()
    linked = await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    assert linked == 1


async def _two_by_two(db: AsyncSession) -> None:
    """Hand legs on Friday 8 and Saturday 9 May; two bank legs of 100 on Tuesday 12 May, three and
    four days off, so the walk pairs none of them and all four wait for the hand-leg pass."""
    await _accounts(db)
    await _hand_leg(db, "manual_a", date(2026, 5, 8))
    await _hand_leg(db, "manual_b", date(2026, 5, 9))
    await _bank_leg(db, "bank_a", date(2026, 5, 12))
    await _bank_leg(db, "bank_b", date(2026, 5, 12))


async def test_two_hand_legs_and_two_bank_legs_pair_nearest_first(db_session: AsyncSession) -> None:
    """The first bank leg takes the nearer hand leg; the second takes the other, past the two
    options a taken row ruled out. Two transfers, each typed once and booked once: the pot stays."""
    await _two_by_two(db_session)
    await db_session.commit()
    assert await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True) == 2
    balance, links = await _run(db_session)
    assert (links["bank_a"], links["bank_b"]) == ((True, "manual_b"), (True, "manual_a"))
    assert balance == pytest.approx(1100.0)


async def test_a_hand_pair_the_link_refuses_leaves_the_next_pair_alone(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row changed under the run and `_link` refuses the first pair: the second still links."""
    from app.services import transfer_matcher

    real_link = transfer_matcher._link

    async def refusing(session: AsyncSession, debit: Transaction, credit: Transaction) -> bool:
        return False if credit.id == "manual_b" else await real_link(session, debit, credit)

    monkeypatch.setattr(transfer_matcher, "_link", refusing)
    await _two_by_two(db_session)
    _balance, links = await _run(db_session)
    assert links["bank_b"] == (True, "manual_a")


async def test_two_hand_legs_as_far_from_the_bank_leg_go_by_id(db_session: AsyncSession) -> None:
    """Hand legs four days before and four days after the bank leg, the later id written first:
    the tie is the lower id's, whatever order the rows came in."""
    await _accounts(db_session)
    await _hand_leg(db_session, "manual_b", date(2026, 5, 16))
    await _hand_leg(db_session, "manual_a", date(2026, 5, 8))
    await _bank_leg(db_session, "bank_1", date(2026, 5, 12))
    _balance, links = await _run(db_session)
    assert links["bank_1"] == (True, "manual_a")
