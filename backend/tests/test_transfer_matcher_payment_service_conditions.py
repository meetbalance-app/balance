"""Each condition of the payment-service funding pass on its own — issue #1645, ADR-0036.

`test_transfer_matcher_payment_service.py` states the rule through the whole matcher and the three
scopes that count. The first counted mutation run (26 September 2026) still left 81 mutants of
`_match_payment_service_funding` alive: conditions that decide something only when a second row
stands beside the first, or when a service row stops counting in a way no test there used. Each
condition here gets the ledger that needs it. The pass is called directly, so the pair it returns,
links made and links lowered, is read too: the matcher only logs the second.

Where a test needs a skipped row read before the row the pass links, the skipped row is written
first, dated earlier and named lower. The pass's answer does not depend on that order; only a
mutant that stops at the first skipped row does.

Nine of the 81 change nothing the pass does, so no test here reads them:
  * `<= 0` for `< 0` as a row's direction, on either side: a row of no amount is skipped before;
  * `"eur"` for `"EUR"` as the currency of a row without a code, on either side: it is upper-cased;
  * the bank query without either date bound, or without its test that the counterparty is named:
    the window test in the loop, and `payment_channel(None)`, drop the same rows;
  * `"XXXX"` for `""` as the account id a service row is looked up by: it always has one;
  * `edges.sort()` without its key: an edge's first three fields already tell it apart.
"""

import logging
from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import PAYMENT_SERVICE_KIND
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import _match_payment_service_funding

pytestmark = pytest.mark.asyncio

_PAYPAL = "PayPal Europe S.a r.l. et Cie, S.C.A."
_SHOP_NAME = "Corner Bike Shop"
_DAY = date(2026, 9, 10)
_NEXT_DAY = _DAY + timedelta(days=1)
_LOGGER = "app.services.transfer_matcher"


async def _accounts(db: AsyncSession) -> None:
    """A current account; PayPal and a Tikkie account, typed payment services and stored the way
    the sync stores one (a uid for an IBAN); and an account that is not the reader's own."""
    db.add_all(
        [
            Account(
                id="bank", iban="NL01BANK0000000001", name="Current account", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="service", iban="5a5a5a5a-1111-2222-3333-444444444444", name="PayPal",
                balance=0.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind=PAYMENT_SERVICE_KIND,
            ),
            Account(
                id="tikkie", iban="6b6b6b6b-1111-2222-3333-444444444444", name="Tikkie",
                balance=0.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind=PAYMENT_SERVICE_KIND,
            ),
            Account(
                id="partner", iban="NL02BANK0000000002", name="Partner's current account",
                balance=0.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=False, manual_account_kind="checking",
            ),
        ]
    )
    await db.flush()


async def _txn(
    db: AsyncSession,
    txn_id: str,
    amount: float,
    *,
    account_id: str,
    counterparty_name: str,
    currency: str,
    day: date,
    is_internal_transfer: bool = False,
    is_manual_override: bool = False,
    excluded_from_reports: bool = False,
    matched_transfer_id: str | None = None,
) -> Transaction:
    txn = Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        counterparty_name=counterparty_name,
        is_internal_transfer=is_internal_transfer,
        is_manual_override=is_manual_override,
        excluded_from_reports=excluded_from_reports,
        matched_transfer_id=matched_transfer_id,
    )
    db.add(txn)
    await db.flush()
    return txn


async def _service_row(
    db: AsyncSession,
    txn_id: str,
    amount: float,
    *,
    account_id: str = "service",
    currency: str = "EUR",
    day: date = _DAY,
    is_internal_transfer: bool = False,
    excluded_from_reports: bool = False,
) -> Transaction:
    """The shop, on a payment service."""
    return await _txn(
        db, txn_id, amount, account_id=account_id, counterparty_name=_SHOP_NAME,
        currency=currency, day=day, is_internal_transfer=is_internal_transfer,
        excluded_from_reports=excluded_from_reports,
    )


async def _bank_row(
    db: AsyncSession,
    txn_id: str,
    amount: float,
    *,
    account_id: str = "bank",
    counterparty_name: str = _PAYPAL,
    currency: str = "EUR",
    day: date = _NEXT_DAY,
    is_internal_transfer: bool = False,
    is_manual_override: bool = False,
    matched_transfer_id: str | None = None,
) -> Transaction:
    """A bank line to the channel: the funding, when a service row stands beside it."""
    return await _txn(
        db, txn_id, amount, account_id=account_id, counterparty_name=counterparty_name,
        currency=currency, day=day, is_internal_transfer=is_internal_transfer,
        is_manual_override=is_manual_override, matched_transfer_id=matched_transfer_id,
    )


async def _hide(db: AsyncSession, txn: Transaction) -> None:
    """The reader's hide: ADR-0013's soft-merge with the row as its own survivor."""
    txn.duplicate_of_id = txn.id
    await db.flush()


async def _run(db: AsyncSession, services: dict[str, str | None] | None = None) -> tuple[int, int]:
    """The pass as the matcher calls it: PayPal the one linked service unless a test names others,
    and the current account the one account that funds."""
    return await _match_payment_service_funding(
        db,
        service_channels={"service": "paypal"} if services is None else services,
        funding_account_ids={"bank"},
    )


async def test_a_link_comes_down_whichever_way_its_service_row_stops_counting(
    db_session: AsyncSession,
) -> None:
    """A bank row is funding only while its service row counts: not a transfer itself, not left
    out of the totals, not hidden. Each way down lowers the link, a refund's as well as a
    purchase's and one of under a euro too, and the pass counts every link it lowered."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_now_a_transfer", -11.0, is_internal_transfer=True)
    await _service_row(db_session, "pp_left_out", -22.0, excluded_from_reports=True)
    await _hide(db_session, await _service_row(db_session, "pp_small_refund", 0.75))
    fundings = [
        await _bank_row(db_session, "bank_to_transfer", -11.0, is_internal_transfer=True,
                        matched_transfer_id="pp_now_a_transfer"),
        await _bank_row(db_session, "bank_to_left_out", -22.0, is_internal_transfer=True,
                        matched_transfer_id="pp_left_out"),
        await _bank_row(db_session, "bank_refund_back", 0.75, is_internal_transfer=True,
                        matched_transfer_id="pp_small_refund"),
    ]

    assert await _run(db_session) == (0, 3)

    assert [(t.is_internal_transfer, t.matched_transfer_id) for t in fundings] == [
        (False, None)
    ] * 3


async def test_the_pass_lowers_only_a_flagged_link_between_two_rows_of_one_sign(
    db_session: AsyncSession,
) -> None:
    """What the pass re-reads is what it could have made. A row without the flag is not its to
    lower, link or no link; a row filed by hand is the reader's (ADR-0036, provisional); and a row
    of no amount has no sign, so a link from it or to it joins no two rows of one sign. Every
    service row here stopped counting, because the kind was taken back, and nothing comes down."""
    await _accounts(db_session)
    for proof_id, amount in (
        ("pp_unflagged", -11.0),
        ("pp_by_hand", -22.0),
        ("pp_debit", -33.0),
        ("pp_credit", 44.0),
        ("pp_zero_for_debit", 0.0),
        ("pp_zero_for_credit", 0.0),
    ):
        await _service_row(db_session, proof_id, amount)
    links = [
        await _bank_row(db_session, "bank_unflagged", -11.0, matched_transfer_id="pp_unflagged"),
        await _bank_row(db_session, "bank_by_hand", -22.0, is_internal_transfer=True,
                        is_manual_override=True, matched_transfer_id="pp_by_hand"),
        await _bank_row(db_session, "bank_zero_to_debit", 0.0, is_internal_transfer=True,
                        matched_transfer_id="pp_debit"),
        await _bank_row(db_session, "bank_zero_to_credit", 0.0, is_internal_transfer=True,
                        matched_transfer_id="pp_credit"),
        await _bank_row(db_session, "bank_debit_to_zero", -55.0, is_internal_transfer=True,
                        matched_transfer_id="pp_zero_for_debit"),
        await _bank_row(db_session, "bank_credit_to_zero", 66.0, is_internal_transfer=True,
                        matched_transfer_id="pp_zero_for_credit"),
    ]

    assert await _run(db_session, services={}) == (0, 0)

    assert [t.matched_transfer_id for t in links] == [
        "pp_unflagged", "pp_by_hand", "pp_debit", "pp_credit", "pp_zero_for_debit",
        "pp_zero_for_credit",
    ]
    assert [t.is_internal_transfer for t in links] == [False, True, True, True, True, True]


async def test_a_service_row_whose_funding_stands_takes_no_second_one(
    db_session: AsyncSession,
) -> None:
    """A link that still stands keeps its service row out of the open rows, every such row and
    not only the first one read: a second bank line of the same amount is a payment of its own."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_first", -11.0)
    await _service_row(db_session, "pp_second", -22.0)
    first = await _bank_row(db_session, "bank_first", -11.0, is_internal_transfer=True,
                            matched_transfer_id="pp_first")
    second = await _bank_row(db_session, "bank_second", -22.0, is_internal_transfer=True,
                             matched_transfer_id="pp_second")
    again = [
        await _bank_row(db_session, "bank_first_again", -11.0, day=_DAY + timedelta(days=2)),
        await _bank_row(db_session, "bank_second_again", -22.0, day=_DAY + timedelta(days=2)),
    ]

    assert await _run(db_session) == (0, 0)

    assert (first.matched_transfer_id, second.matched_transfer_id) == ("pp_first", "pp_second")
    assert [(t.is_internal_transfer, t.matched_transfer_id) for t in again] == [(False, None)] * 2


async def test_a_service_row_that_does_not_count_is_funded_by_nothing(
    db_session: AsyncSession,
) -> None:
    """Only a counting service row is open. One that is a transfer itself, or that the reader left
    out of the totals, is funded by no bank line of its amount; the row that counts beside them
    is."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_a_transfer", -11.0, is_internal_transfer=True)
    await _service_row(db_session, "pp_left_out", -22.0, excluded_from_reports=True)
    await _service_row(db_session, "pp_counts", -33.0)
    beside = [
        await _bank_row(db_session, "bank_to_transfer", -11.0),
        await _bank_row(db_session, "bank_to_left_out", -22.0),
    ]
    funding = await _bank_row(db_session, "bank_to_counting", -33.0)

    assert await _run(db_session) == (1, 0)

    assert funding.matched_transfer_id == "pp_counts"
    assert [t.is_internal_transfer for t in beside] == [False, False]


async def test_only_a_counting_row_on_a_funding_account_can_fund(db_session: AsyncSession) -> None:
    """The bank side. A line on an account that is not the reader's own (so not one the matcher
    hands the pass), a line that is already a transfer, and a hidden line fund nothing, each beside
    a service row of its amount; the ordinary line beside them does."""
    await _accounts(db_session)
    for txn_id, amount in (("pp_1", -11.0), ("pp_2", -22.0), ("pp_3", -33.0), ("pp_4", -44.0)):
        await _service_row(db_session, txn_id, amount)
    elsewhere = await _bank_row(db_session, "partner_to_paypal", -11.0, account_id="partner")
    # The one-sided pass's kind of transfer: flagged, with no row to link.
    already = await _bank_row(db_session, "bank_already_a_transfer", -22.0,
                              is_internal_transfer=True)
    hidden = await _bank_row(db_session, "bank_hidden", -33.0)
    await _hide(db_session, hidden)
    funding = await _bank_row(db_session, "bank_funding", -44.0)

    assert await _run(db_session) == (1, 0)

    assert funding.matched_transfer_id == "pp_4"
    assert [t.matched_transfer_id for t in (elsewhere, already, hidden)] == [None, None, None]
    assert [t.is_internal_transfer for t in (elsewhere, already, hidden)] == [False, True, False]


async def test_a_row_the_pass_skips_does_not_end_its_reading(db_session: AsyncSession) -> None:
    """Rows the pass passes over are read before the funding here: a service row and a bank line
    of no amount, a bank line of another amount, and one of the purchase's amount paid to a shop,
    not a channel. Each is passed over and the next row read; none of them ends the search."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_1_nothing", 0.0, day=_DAY - timedelta(days=1))
    await _service_row(db_session, "pp_2_purchase", -12.5)
    await _bank_row(db_session, "bank_1_nothing", 0.0, day=_DAY - timedelta(days=1))
    await _bank_row(db_session, "bank_2_other_amount", -99.0, day=_DAY)
    shop = await _bank_row(db_session, "bank_3_shop", -12.5, counterparty_name="Albert Heijn")
    funding = await _bank_row(db_session, "bank_4_funding", -12.5, day=_DAY + timedelta(days=2))

    assert await _run(db_session) == (1, 0)

    assert funding.matched_transfer_id == "pp_2_purchase"
    assert shop.is_internal_transfer is False


async def test_a_refund_under_one_euro_is_still_a_refund(db_session: AsyncSession) -> None:
    """A credit is a credit at any size: the money PayPal sends back for a refund of 0.75 is its
    funding, as it is for one of 12.50."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_refund", 0.75)
    back = await _bank_row(db_session, "bank_back", 0.75)

    assert await _run(db_session) == (1, 0)

    assert back.matched_transfer_id == "pp_refund"


async def test_two_currencies_never_fund_each_other_and_a_blank_code_is_euro(
    db_session: AsyncSession,
) -> None:
    """One currency on both sides. Dollars fund no euros and euros no dollars, whichever side holds
    the dollars; a row stored without a currency code is read as euro, on either side."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_dollars", -10.0, currency="USD")
    await _service_row(db_session, "pp_euros", -20.0)
    await _service_row(db_session, "pp_blank", -30.0, currency="")
    await _service_row(db_session, "pp_euros_too", -40.0)
    bank = [
        await _bank_row(db_session, "bank_euros_for_dollars", -10.0),
        await _bank_row(db_session, "bank_dollars_for_euros", -20.0, currency="USD"),
        await _bank_row(db_session, "bank_euros_for_blank", -30.0),
        await _bank_row(db_session, "bank_blank_for_euros", -40.0, currency=""),
    ]

    assert await _run(db_session) == (2, 0)

    assert [t.matched_transfer_id for t in bank] == [None, None, "pp_blank", "pp_euros_too"]


async def test_the_same_amount_is_the_same_cent_as_stored(db_session: AsyncSession) -> None:
    """The same amount in whole minor units as stored is the rule (#1849): each pair here is less
    than half a cent apart, and only the bank line whose twin is the service row's funds it. 12.507
    is 12.51 against 12.50, 20.493 is 20.49 against 20.50: a cent apart as stored, not linked;
    30.004 is 30.00, linked. Until #1849 the rule was within `MONEY_EPSILON`, read at the bank
    line's cent and the cent either side of it, and all three were linked."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_cent_below", -12.507)
    await _service_row(db_session, "pp_cent_above", -20.493)
    await _service_row(db_session, "pp_same_cent", -30.0)
    bank = [
        await _bank_row(db_session, "bank_below", -12.504),
        await _bank_row(db_session, "bank_above", -20.496),
        await _bank_row(db_session, "bank_same", -30.004),
    ]

    assert await _run(db_session) == (1, 0)

    assert [t.matched_transfer_id for t in bank] == [None, None, "pp_same_cent"]


async def test_a_row_on_the_other_channel_does_not_stop_the_search(
    db_session: AsyncSession,
) -> None:
    """A Tikkie request within half a cent of the bank line sits in the cent below the PayPal
    purchase's, so it is read first. It is passed over, not the end of the search: the bank line
    to PayPal funds the PayPal row."""
    await _accounts(db_session)
    await _service_row(db_session, "tk_request", -12.507, account_id="tikkie")
    await _service_row(db_session, "pp_purchase", -12.5)
    funding = await _bank_row(db_session, "bank_funding", -12.504)

    assert await _run(db_session, services={"service": "paypal", "tikkie": "tikkie"}) == (1, 0)

    assert funding.matched_transfer_id == "pp_purchase"


async def test_a_bank_line_between_two_service_rows_funds_the_lower_id(
    db_session: AsyncSession,
) -> None:
    """Two PayPal rows a day from one bank line, both within half a cent of it: the lower id is
    funded, not the row read first. `pp_b` sits in the cent below the bank line's, so it is read
    first."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_b", -12.507)
    await _service_row(db_session, "pp_a", -12.5)
    funding = await _bank_row(db_session, "bank_funding", -12.504)

    assert await _run(db_session) == (1, 0)

    assert funding.matched_transfer_id == "pp_a"


async def test_a_tie_at_the_nearest_distance_is_said_and_the_lower_id_funds(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Two bank lines to PayPal of the purchase's amount on one day are a tie (R1, K2). The lower
    id funds it, though it was written second, and the pass says how many service rows had a tie.
    The purchase beside it, with one candidate, is no tie and is not counted as one."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_purchase", -12.5)
    await _service_row(db_session, "pp_other", -20.0)
    written_first = await _bank_row(db_session, "bank_b", -12.5)
    lower_id = await _bank_row(db_session, "bank_a", -12.5)
    await _bank_row(db_session, "bank_other", -20.0)

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _run(db_session) == (2, 0)

    assert lower_id.matched_transfer_id == "pp_purchase"
    assert written_first.matched_transfer_id is None
    assert [r.getMessage() for r in caplog.records if r.name == _LOGGER] == [
        "transfer_matcher: 1 payment-service row(s) had two funding candidates at the same "
        "distance — picking the lowest id"
    ]


async def test_every_link_is_counted_and_named_by_id(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The pass returns how many links it made, and names each one: which bank line funds which
    service row, by id and never by amount."""
    await _accounts(db_session)
    await _service_row(db_session, "pp_first", -11.0)
    await _service_row(db_session, "pp_second", -22.0)
    await _bank_row(db_session, "bank_first", -11.0)
    await _bank_row(db_session, "bank_second", -22.0, day=_DAY + timedelta(days=2))

    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert await _run(db_session) == (2, 0)

    assert [r.getMessage() for r in caplog.records if r.name == _LOGGER] == [
        "Payment-service funding linked: bank_first → pp_first",
        "Payment-service funding linked: bank_second → pp_second",
    ]
