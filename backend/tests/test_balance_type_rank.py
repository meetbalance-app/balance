"""The booked balance wins, in whatever order the bank lists its balances (#1612).

`_extract_best_balance` returned the first listed balance whose type was in an unordered set, and
every fake in the suite carried exactly one balance, so the order was never tested. A bank that
lists its available balance first had that figure stored as the account's balance on every sync:
on a current account it can include the overdraft limit, and on a card it is the credit left
rather than the amount owed, which the card's sign rule then withheld from net worth.

The payloads below are shaped like the balance object Enable Banking documents and list the
available balance first. Which banks send that order is not measured, so every order is tried.
"""

from __future__ import annotations

import itertools

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import net_worth
from app.services.sync_extractors import _extract_best_balance
from tests.sync_harness import CARD, CHECKING, run_sync

# The ISO 20022 codes in the order `_extract_best_balance` ranks them, best first.
RANKED = ["CLBD", "ITBD", "OPBD", "CLAV", "ITAV", "OPAV", "XPCD"]


def _balance(balance_type: str, amount: str, name: str) -> dict:
    """One balance as Enable Banking documents it: the amount as a string, the type as a code."""
    return {
        "name": name,
        "balance_amount": {"currency": "EUR", "amount": amount},
        "balance_type": balance_type,
        "reference_date": "2026-09-25",
    }


# A current account with a € 1,000 overdraft limit: € 1,500 booked, € 2,500 available, and
# the day opened on € 1,400. The available balance is listed first.
CURRENT_ACCOUNT = [
    _balance("ITAV", "2500.00", "Available balance"),
    _balance("OPBD", "1400.00", "Opening booked balance"),
    _balance("CLBD", "1500.00", "Booked balance"),
]

# A credit card with a € 2,500 limit and € 250 owed: its available balance is the credit left.
CREDIT_CARD = [
    _balance("ITAV", "2250.00", "Available credit"),
    _balance("CLBD", "-250.00", "Booked balance"),
]


@pytest.mark.parametrize("order", list(itertools.permutations(CURRENT_ACCOUNT)))
def test_the_booked_balance_wins_in_every_order(order: tuple[dict, ...]) -> None:
    parsed = _extract_best_balance(list(order))

    assert parsed is not None
    assert parsed[0] == pytest.approx(1500.0), "not the booked balance"
    assert parsed[1] == "EUR"


@pytest.mark.parametrize(("better", "worse"), list(itertools.combinations(RANKED, 2)))
def test_a_better_ranked_type_wins_when_it_is_listed_second(better: str, worse: str) -> None:
    parsed = _extract_best_balance(
        [_balance(worse, "200.00", "listed first"), _balance(better, "100.00", "listed second")]
    )

    assert parsed is not None
    assert parsed[0] == pytest.approx(100.0), f"{worse} listed first beat {better}"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("interimAvailable", "closingBooked"),
        ("available", "interimBooked"),
        ("interimAvailable", "closingAvailable"),
        ("expected", "openingAvailable"),
        ("closing_available", "interim_booked"),
    ],
)
def test_a_descriptive_name_sits_at_its_codes_rank(first: str, second: str) -> None:
    parsed = _extract_best_balance(
        [
            {"balanceType": first, "balanceAmount": {"amount": "200.00", "currency": "EUR"}},
            {"balanceType": second, "balanceAmount": {"amount": "100.00", "currency": "EUR"}},
        ]
    )

    assert parsed is not None
    assert parsed[0] == pytest.approx(100.0), f"{first} listed first beat {second}"


def test_a_tie_keeps_the_banks_order() -> None:
    parsed = _extract_best_balance(
        [
            _balance("CLBD", "100.00", "Booked balance"),
            _balance("closingBooked", "200.00", "Booked balance"),
        ]
    )

    assert parsed is not None
    assert parsed[0] == pytest.approx(100.0)


def test_an_unranked_type_is_taken_only_when_no_ranked_one_parses() -> None:
    ranked_second = _extract_best_balance(
        [
            _balance("FWAV", "3000.00", "Forward available"),
            _balance("XPCD", "100.00", "Expected"),
        ]
    )
    assert ranked_second is not None
    assert ranked_second[0] == pytest.approx(100.0)

    # The booked balance does not parse, so the unranked one is all there is.
    nothing_ranked = _extract_best_balance(
        [
            _balance("CLBD", "n/a", "Booked balance"),
            _balance("PRCD", "900.00", "Previously closed booked balance"),
        ]
    )
    assert nothing_ranked is not None
    assert nothing_ranked[0] == pytest.approx(900.0)


async def test_a_sync_stores_the_booked_balance_not_the_available_one(
    db_session: AsyncSession,
) -> None:
    await run_sync(db_session, [CHECKING], {"acc-checking": CURRENT_ACCOUNT})

    account = (
        await db_session.execute(select(Account).where(Account.id == "acc-checking"))
    ).scalar_one()
    assert account.balance == pytest.approx(1500.0), "the overdraft limit stored as money held"
    assert account.balance_source == "provider"


async def test_a_card_stores_what_it_owes_not_the_credit_left(db_session: AsyncSession) -> None:
    """On a card the available balance is positive, and a positive balance on a synced card is a
    sign nobody established: stored first, it withheld net worth on every sync."""
    await run_sync(
        db_session,
        [CHECKING, CARD],
        {"acc-checking": CURRENT_ACCOUNT, "acc-card-visa": CREDIT_CARD},
    )

    card = (
        await db_session.execute(select(Account).where(Account.id == "acc-card-visa"))
    ).scalar_one()
    assert card.manual_account_kind == "card"
    assert card.balance == pytest.approx(-250.0), "the credit left stored as the card's balance"

    value, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert value == pytest.approx(1250.0), "the booked balance less what the card owes"
