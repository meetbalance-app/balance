"""A card's monthly payment is a transfer only beside the card's own row of it — #1553, ADR-0037.

THE DECISION (the owner, 25 September 2026, option (a)). The purchases on the card are the
spending. The monthly collection from the current account to the issuer is a transfer to the card
ONLY when the card holds its own row of that payment: a credit of the same amount (within
`MONEY_EPSILON`), in the same currency, booked within `CARD_SETTLEMENT_WINDOW_DAYS` either way.
That is how a bank row to PayPal counts (#1395, ADR-0036). Without the card's row the collection is
spending, so the figures never lose a month of card spending.

WHAT IT REPLACES (#410). With a settlement IBAN set, the one-sided pass flagged every collection,
and the settlement IBAN sat on the cashflow filters' own-IBAN list, which kept the collection out
of every figure even without a flag. On a card with no rows of its own, that month's card spending
showed nowhere.

The rows are built the way the sync and the statement reader store them: the collection names the
issuer's IBAN, and the card's row names nobody (a card statement row carries no IBAN). No test sets
`is_internal_transfer` by hand except where the state under test IS a flag an earlier run left
behind, and those tests say so. Three scopes are measured because they are three definitions: the
dashboard's filter, the reports' cashflow scope and the envelopes' spend filter.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.core.constants import CAT_INTERNAL
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.budget_envelopes import _cashflow_spend_filters
from app.services.report_scope import SCOPE_CASHFLOW, build_scope
from app.services.transfer_matcher import CARD_SETTLEMENT_WINDOW_DAYS, match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000001"
_SAVINGS_IBAN = "NL01BANK0000000002"
# The issuer's collection account: nobody in the household holds it.
_ISSUER_IBAN = "NL99ICSB0000000099"
# What the sync stores for a card the provider gives no IBAN for, and what a hand-kept card gets.
_CARD_UID = "1c1c1c1c-1111-2222-3333-444444444444"
_SECOND_CARD_UID = "2c2c2c2c-1111-2222-3333-444444444444"
_ISSUER = "INTERNATIONAL CARD SERVICES"
_COLLECTED = "GEINCASSEERD VORIG SALDO"
_PAID = 250.0
_MONTH = (date(2026, 8, 1), date(2026, 9, 1))
# A Tuesday. On the statements that were read, the card booked the payment the next day.
_COLLECTION_DAY = date(2026, 8, 18)
_CARD_BOOKS_IT = _COLLECTION_DAY + timedelta(days=1)


async def _accounts(
    db: AsyncSession,
    *,
    card_manual: bool = False,
    settlement_iban: str | None = _ISSUER_IBAN,
) -> None:
    """A current account with a real IBAN, and a card that is paid at the issuer's IBAN."""
    db.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban=_CARD_UID, name="ICS Visa", balance=-_PAID, currency="EUR",
                is_active=True, is_manual=card_manual, is_own_account=True,
                manual_account_kind="card", settlement_iban=settlement_iban,
            ),
        ]
    )
    await db.flush()


async def _txn(
    db: AsyncSession,
    *,
    id: str,
    account_id: str,
    amount: float,
    day: date,
    counterparty_name: str,
    counterparty_iban: str | None = None,
    category_id: str | None = None,
    is_internal_transfer: bool = False,
    is_manual_override: bool = False,
) -> None:
    db.add(
        Transaction(
            id=id,
            account_id=account_id,
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            counterparty_name=counterparty_name,
            counterparty_iban=counterparty_iban,
            category_id=category_id,
            is_internal_transfer=is_internal_transfer,
            is_manual_override=is_manual_override,
        )
    )
    await db.flush()


async def _purchases(db: AsyncSession) -> None:
    """€ 250 spent on the card: € 200 and € 50."""
    await _txn(db, id="buy_200", account_id="card", amount=-200.0, day=date(2026, 8, 3),
               counterparty_name="Albert Heijn")
    await _txn(db, id="buy_50", account_id="card", amount=-50.0, day=date(2026, 8, 6),
               counterparty_name="NS")


async def _collection(
    db: AsyncSession,
    *,
    id: str = "collection",
    amount: float = -_PAID,
    day: date = _COLLECTION_DAY,
    category_id: str | None = None,
    is_internal_transfer: bool = False,
    is_manual_override: bool = False,
) -> None:
    """The monthly collection: it leaves the current account towards the ISSUER, never the card."""
    await _txn(db, id=id, account_id="chk", amount=amount, day=day, counterparty_name=_ISSUER,
               counterparty_iban=_ISSUER_IBAN, category_id=category_id,
               is_internal_transfer=is_internal_transfer, is_manual_override=is_manual_override)


async def _cards_row(
    db: AsyncSession,
    *,
    id: str = "cards_row",
    account_id: str = "card",
    amount: float = _PAID,
    day: date = _CARD_BOOKS_IT,
) -> None:
    """The card's own row of the payment, as its statement prints it: money in, naming nobody."""
    await _txn(db, id=id, account_id=account_id, amount=amount, day=day,
               counterparty_name=_COLLECTED)


async def _totals(db: AsyncSession, *, money_in: bool = False) -> dict[str, float]:
    """The month's money out (or in) per scope, as a positive figure."""
    scopes: dict[str, list[ColumnElement[bool]]] = {
        "dashboard": _external_cashflow_filter(
            await _eb_account_ids(db),
            await _own_ibans(db),
            await _cashflow_excluded_category_ids(db),
        ),
        "report": list((await build_scope(db, SCOPE_CASHFLOW)).conditions),
        "envelope": _cashflow_spend_filters(),
    }
    direction = Transaction.amount > 0 if money_in else Transaction.amount < 0
    totals: dict[str, float] = {}
    for name, filters in scopes.items():
        total = (
            await db.execute(
                select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                    *filters,
                    direction,
                    Transaction.booking_date >= _MONTH[0],
                    Transaction.booking_date < _MONTH[1],
                )
            )
        ).scalar_one()
        totals[name] = abs(float(total))
    return totals


def _everywhere(amount: float) -> dict[str, float]:
    return {"dashboard": amount, "report": amount, "envelope": amount}


async def _row(db: AsyncSession, txn_id: str) -> Transaction:
    """The row as the database holds it — call after a flush, a refresh drops unflushed changes."""
    txn = await db.get(Transaction, txn_id)
    assert txn is not None
    await db.refresh(txn)
    return txn


async def test_with_the_cards_rows_the_purchases_are_the_spend(db_session: AsyncSession) -> None:
    """The acceptance sentence of #1553, first half. The collection is internal and paired with the
    card's own row, and the month's spending is € 250 — the purchases — not € 500."""
    await _accounts(db_session)
    await _purchases(db_session)
    await _collection(db_session)
    await _cards_row(db_session)
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PAID))

    assert await match_internal_transfers(db_session) == 1

    collection = await _row(db_session, "collection")
    cards_row = await _row(db_session, "cards_row")
    assert collection.is_internal_transfer is True
    assert collection.matched_transfer_id == "cards_row"
    assert cards_row.is_internal_transfer is True
    assert cards_row.matched_transfer_id == "collection"
    assert (await _row(db_session, "buy_200")).is_internal_transfer is False
    assert (await _row(db_session, "buy_50")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(_PAID))
    assert await _totals(db_session, money_in=True) == pytest.approx(_everywhere(0.0)), (
        "the card's row of the payment is not income"
    )

    # A second run finds nothing new, and keeps the pair.
    assert await match_internal_transfers(db_session) == 0
    assert (await _row(db_session, "collection")).matched_transfer_id == "cards_row"


@pytest.mark.parametrize("card_manual", [False, True], ids=["linked card", "hand-kept card"])
async def test_without_the_cards_rows_the_payment_stays_spend(
    db_session: AsyncSession, card_manual: bool
) -> None:
    """The second half: a card with a settlement IBAN and no rows of its own. The collection is the
    only record of that month's card spending, so it counts — € 250, in every scope."""
    await _accounts(db_session, card_manual=card_manual)
    await _collection(db_session)

    await match_internal_transfers(db_session)

    collection = await _row(db_session, "collection")
    assert collection.is_internal_transfer is False
    assert collection.matched_transfer_id is None
    assert await _totals(db_session) == pytest.approx(_everywhere(_PAID))


async def test_a_payment_an_earlier_run_flagged_on_its_own_comes_down(
    db_session: AsyncSession,
) -> None:
    """THE STATE UNDER TEST IS AN EARLIER RUN'S OUTPUT, so the flag is set here by hand: until
    #1553 the one-sided pass flagged every payment to a settlement IBAN, and the categoriser filed
    it under `cat_internal`. With nothing on the card beside it, that payment is spending now, and
    its category goes back to the categoriser."""
    await _accounts(db_session)
    await _collection(db_session, is_internal_transfer=True, category_id=CAT_INTERNAL)
    assert await _totals(db_session) == pytest.approx(_everywhere(0.0))

    await match_internal_transfers(db_session)

    collection = await _row(db_session, "collection")
    assert collection.is_internal_transfer is False
    assert collection.category_id is None
    assert await _totals(db_session) == pytest.approx(_everywhere(_PAID))


async def test_a_lowered_payment_pairs_in_the_same_run_when_the_cards_row_is_there(
    db_session: AsyncSession,
) -> None:
    """Lowered before the pair path, so an old one-sided flag becomes a pair in one run once the
    card's rows arrive (an imported statement, a card linked later)."""
    await _accounts(db_session)
    await _collection(db_session, is_internal_transfer=True, category_id=CAT_INTERNAL)
    await _cards_row(db_session)

    assert await match_internal_transfers(db_session) == 1

    collection = await _row(db_session, "collection")
    assert collection.is_internal_transfer is True
    assert collection.matched_transfer_id == "cards_row"
    assert (await _row(db_session, "cards_row")).matched_transfer_id == "collection"


async def test_a_payment_the_reader_marked_internal_keeps_its_mark(
    db_session: AsyncSession,
) -> None:
    """The reader's mark is theirs (ADR-0027): the lowering reads only what the matcher wrote."""
    await _accounts(db_session)
    await _collection(db_session, is_internal_transfer=True, category_id=CAT_INTERNAL,
                      is_manual_override=True)

    await match_internal_transfers(db_session)

    collection = await _row(db_session, "collection")
    assert collection.is_internal_transfer is True
    assert collection.category_id == CAT_INTERNAL


async def test_a_friday_collection_pairs_with_the_cards_row_on_the_monday(
    db_session: AsyncSession,
) -> None:
    """Why the pass has its own window: a collection on a Friday is on the card on the Monday, three
    days on, and the pair window's two days would leave both rows standing."""
    friday = date(2026, 8, 21)
    monday = date(2026, 8, 24)
    assert (friday.weekday(), monday.weekday()) == (4, 0)
    await _accounts(db_session)
    await _collection(db_session, day=friday)
    await _cards_row(db_session, day=monday)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "collection")).matched_transfer_id == "cards_row"


async def test_the_window_reaches_both_ways_and_stops(db_session: AsyncSession) -> None:
    """Either way up to `CARD_SETTLEMENT_WINDOW_DAYS`, and not a day further."""
    await _accounts(db_session)
    await _collection(db_session, id="early", day=date(2026, 8, 10))
    await _cards_row(db_session, id="early_row",
                     day=date(2026, 8, 10) - timedelta(days=CARD_SETTLEMENT_WINDOW_DAYS))
    await _collection(db_session, id="late", amount=-80.0, day=date(2026, 8, 20))
    await _cards_row(db_session, id="late_row", amount=80.0,
                     day=date(2026, 8, 20) + timedelta(days=CARD_SETTLEMENT_WINDOW_DAYS + 1))

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "early")).matched_transfer_id == "early_row"
    late = await _row(db_session, "late")
    assert late.is_internal_transfer is False
    assert late.matched_transfer_id is None


async def test_a_cent_apart_is_not_the_cards_row(db_session: AsyncSession) -> None:
    """Within `MONEY_EPSILON`, as every pair: € 250,01 on the card is not the € 250,00 collected."""
    await _accounts(db_session)
    await _collection(db_session)
    await _cards_row(db_session, amount=_PAID + 0.01)

    await match_internal_transfers(db_session)

    collection = await _row(db_session, "collection")
    assert collection.is_internal_transfer is False
    assert collection.matched_transfer_id is None


async def test_two_cards_paid_at_one_iban_each_find_their_own_row(db_session: AsyncSession) -> None:
    """Two cards from one issuer share its collection IBAN. The payment is paired or it is
    spending, so each card's payment has to reach that card's row, not only the first card's."""
    await _accounts(db_session)
    db_session.add(
        Account(
            id="card_2", iban=_SECOND_CARD_UID, name="ICS Mastercard", balance=-80.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="card", settlement_iban=_ISSUER_IBAN,
        )
    )
    await db_session.flush()
    await _collection(db_session, id="collection_1")
    await _collection(db_session, id="collection_2", amount=-80.0)
    await _cards_row(db_session, id="cards_row_1")
    await _cards_row(db_session, id="cards_row_2", account_id="card_2", amount=80.0)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "collection_1")).matched_transfer_id == "cards_row_1"
    assert (await _row(db_session, "collection_2")).matched_transfer_id == "cards_row_2"


async def test_an_own_accounts_iban_is_never_read_as_a_settlement(db_session: AsyncSession) -> None:
    """A settlement IBAN typed as the IBAN of an account the household holds is that account: a
    move to the savings account pairs with the savings account's row, as it did before."""
    await _accounts(db_session, settlement_iban=_SAVINGS_IBAN)
    db_session.add(
        Account(
            id="savings", iban=_SAVINGS_IBAN, name="Spaarrekening", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="savings",
        )
    )
    await db_session.flush()
    await _txn(db_session, id="to_savings", account_id="chk", amount=-100.0, day=_COLLECTION_DAY,
               counterparty_name="Spaarrekening", counterparty_iban=_SAVINGS_IBAN)
    await _txn(db_session, id="savings_in", account_id="savings", amount=100.0,
               day=_COLLECTION_DAY, counterparty_name="Betaalrekening",
               counterparty_iban=_CHECKING_IBAN)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "to_savings")).matched_transfer_id == "savings_in"
