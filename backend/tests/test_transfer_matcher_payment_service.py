"""A payment through a payment service is one spend, not two — issue #1395, ADR-0036.

THE DEFECT, STATED AS ARITHMETIC. A purchase paid through PayPal reaches the ledger twice when both
PayPal and the bank are linked: the PayPal account books -12.50 to the shop, and the bank books
-12.50 to "PayPal Europe S.a r.l. et Cie, S.C.A." a day later — the money that paid for it. Both are
debits, the matcher's pair path joins a debit to a credit, and the month's spending read 25.00.
Counted on production on 23 September 2026: 73 of 141 PayPal debits had such a bank row.

THE RULE (the owner, 23 and 24 September 2026). The reader marks the account a payment service —
the kind is the switch, not the account's name. The service's row stays the spend, because it names
the shop; the bank row that funds it becomes the transfer, linked one way to the row it paid for.
Refunds are the mirror image. A bank row with nothing beside it on the service stays spending, and
so does one whose service row stops counting.

Every test sets the KIND and builds the rows the way the sync stores them; none sets
`is_internal_transfer` by hand, for the reason `test_card_settlement_double_count.py` gives: the
thing under test is what the matcher RECOGNISES. A test that turns a figure measures the defect
first, so the fixture is shown to reproduce it. Three scopes are measured because they are three
definitions: the dashboard's filter, the reports' cashflow scope and the envelopes' spend filter.
"""

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.core.constants import CAT_INTERNAL, PAYMENT_SERVICE_KIND
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.alerts import _low_balance_alerts
from app.services.budget_envelopes import _cashflow_spend_filters
from app.services.categorization import apply_categorization
from app.services.merchant_lookup import payment_channel, payment_channel_named
from app.services.reconciliation import reconciliation_in_base
from app.services.report_scope import SCOPE_CASHFLOW, build_scope
from app.services.transfer_matcher import PAYMENT_SERVICE_WINDOW_DAYS, match_internal_transfers

pytestmark = pytest.mark.asyncio

_BANK_IBAN = "NL01BANK0000000001"
# What the sync stores for an account the provider gives no IBAN for: its uid (PayPal identifies
# by e-mail). That is how a payment service reaches the matcher's own-account index at all.
_SERVICE_UID = "5a5a5a5a-1111-2222-3333-444444444444"
# PayPal's collection account, as the bank row names it: no own account, so no pair path finds it.
_COLLECTION_IBAN = "LU00PPEU0000000000001"
_PAYPAL = "PayPal Europe S.a r.l. et Cie, S.C.A."
_SHOP_NAME = "Corner Bike Shop"
_SHOP = "cat_shopping"
_PURCHASE = 12.50
_DAY = date(2026, 9, 10)
_NEXT_DAY = _DAY + timedelta(days=1)


async def _accounts(
    db: AsyncSession,
    *,
    service_name: str = "PayPal",
    service_kind: str | None = PAYMENT_SERVICE_KIND,
    service_manual: bool = False,
) -> None:
    """A current account with a real IBAN, and the service stored the way the sync stores PayPal."""
    db.add_all(
        [
            Account(
                id="bank", iban=_BANK_IBAN, name="Current account", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="service", iban=_SERVICE_UID, name=service_name, balance=0.0,
                currency="EUR", is_active=True, is_manual=service_manual, is_own_account=True,
                manual_account_kind=service_kind,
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
            is_internal_transfer=False,
            is_manual_override=is_manual_override,
        )
    )
    await db.flush()


async def _purchase(
    db: AsyncSession,
    *,
    id: str = "pp_buy",
    amount: float = -_PURCHASE,
    day: date = _DAY,
    is_manual_override: bool = False,
) -> None:
    """The shop, on the payment service, under the shop's category."""
    await _txn(db, id=id, account_id="service", amount=amount, day=day,
               counterparty_name=_SHOP_NAME, category_id=_SHOP,
               is_manual_override=is_manual_override)


async def _bank_to_service(
    db: AsyncSession,
    *,
    id: str = "bank_funding",
    amount: float = -_PURCHASE,
    day: date = _NEXT_DAY,
    counterparty_name: str = _PAYPAL,
    counterparty_iban: str = _COLLECTION_IBAN,
    is_manual_override: bool = False,
) -> None:
    """The bank's line to PayPal: the funding, when a service row stands beside it."""
    await _txn(db, id=id, account_id="bank", amount=amount, day=day,
               counterparty_name=counterparty_name, counterparty_iban=counterparty_iban,
               is_manual_override=is_manual_override)


async def _totals(db: AsyncSession, *, money_in: bool = False) -> dict[str, float]:
    """Money out (or in) per scope, as a positive figure."""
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
                select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(*filters, direction)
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


async def test_the_channel_helpers_name_the_rail() -> None:
    """Two questions the pass asks of a name: which channel a counterparty IS, and which one the
    reader's name for an account mentions. They differ, and this pins both."""
    assert payment_channel(_PAYPAL) == "paypal"
    assert payment_channel("Tikkie") == "tikkie"
    # A shop whose name starts with a channel's is the shop.
    assert payment_channel("Tikkie Bakery") is None
    assert payment_channel(None) is None
    assert payment_channel_named("PayPal") == "paypal"
    assert payment_channel_named("My PayPal (personal)") == "paypal"
    assert payment_channel_named("Wallet") is None


async def test_a_payment_through_paypal_counts_once(db_session: AsyncSession) -> None:
    """The acceptance sentence of #1395, first half: 12.50, not 25.00, in every scope — and the
    shop's row is the one that stays, in its category."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session)
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))

    assert await match_internal_transfers(db_session) == 1

    assert await _totals(db_session) == pytest.approx(_everywhere(_PURCHASE))
    shop_row = await _row(db_session, "pp_buy")
    assert shop_row.is_internal_transfer is False
    assert shop_row.category_id == _SHOP
    # ONE way: a link is read as a pair of transfers everywhere, so the shop's row keeps none.
    assert shop_row.matched_transfer_id is None
    funding = await _row(db_session, "bank_funding")
    assert funding.is_internal_transfer is True
    assert funding.matched_transfer_id == "pp_buy"

    # A second run finds nothing new, and keeps what the first one found.
    assert await match_internal_transfers(db_session) == 0
    assert (await _row(db_session, "bank_funding")).matched_transfer_id == "pp_buy"


async def test_a_bank_payment_to_paypal_with_nothing_beside_it_stays_spend(
    db_session: AsyncSession,
) -> None:
    """The second half. The PayPal feed reaches back less far than the bank's, so an older bank line
    to PayPal has no service row beside it, and it is real spending. A service row of another amount
    stands there, so the pass runs and has to decline."""
    await _accounts(db_session)
    await _purchase(db_session, amount=-30.0)
    await _bank_to_service(db_session, id="bank_older")

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_older")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(30.0 + _PURCHASE))


async def test_the_kind_is_the_switch_not_the_name(db_session: AsyncSession) -> None:
    """The owner, 24 September 2026: the acceptance holds for every account of the kind, not only
    one called PayPal. An account whose name names no channel pairs on the channel the bank
    names."""
    await _accounts(db_session, service_name="Wallet")
    await _purchase(db_session)
    await _bank_to_service(db_session)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_funding")).matched_transfer_id == "pp_buy"
    assert await _totals(db_session) == pytest.approx(_everywhere(_PURCHASE))


async def test_an_account_called_paypal_pairs_nothing_until_it_has_the_kind(
    db_session: AsyncSession,
) -> None:
    """The other side of the switch: the name alone decides nothing, so the double count stands
    until the reader chooses the kind."""
    await _accounts(db_session, service_kind="checking")
    await _purchase(db_session)
    await _bank_to_service(db_session)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_funding")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))


async def test_a_hand_kept_payment_service_pairs_nothing(db_session: AsyncSession) -> None:
    """A hand-kept account's rows are outside the dashboard's and the reports' scope. Taking the
    bank row out there as well would leave the purchase in neither, so only a LINKED service proves
    anything."""
    await _accounts(db_session, service_manual=True)
    await _purchase(db_session)
    await _bank_to_service(db_session)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_funding")).is_internal_transfer is False
    totals = await _totals(db_session)
    assert totals["dashboard"] == pytest.approx(_PURCHASE)
    assert totals["report"] == pytest.approx(_PURCHASE)


async def test_a_category_chosen_by_hand_on_the_paypal_row_does_not_block_it(
    db_session: AsyncSession,
) -> None:
    """The working rule until the owner's count: a category alone does not block the pairing. On
    the service's row it cannot, because that row is only read — the reader's category stands, and
    the categoriser files the bank row as the transfer it now is."""
    await _accounts(db_session)
    await _purchase(db_session, is_manual_override=True)
    await _bank_to_service(db_session)

    await match_internal_transfers(db_session)

    shop_row = await _row(db_session, "pp_buy")
    funding = await _row(db_session, "bank_funding")
    assert funding.matched_transfer_id == "pp_buy"
    await apply_categorization(db_session, [shop_row, funding])
    assert shop_row.category_id == _SHOP
    assert shop_row.is_internal_transfer is False
    assert funding.category_id == CAT_INTERNAL
    await db_session.flush()
    assert await _totals(db_session) == pytest.approx(_everywhere(_PURCHASE))


async def test_a_bank_row_filed_by_hand_is_left_as_it_is(db_session: AsyncSession) -> None:
    """PROVISIONAL (ADR-0036): the matcher's standing rule, that a row the reader filed or marked is
    theirs. A funding flag on one would come back after every refusal, because a refusal and a
    category chosen by hand leave the same row behind. The owner decides after a count."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session, is_manual_override=True)

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_funding")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))


async def test_a_cent_apart_is_two_payments(db_session: AsyncSession) -> None:
    """Funding is no looser than a pair: within `MONEY_EPSILON`, and 12.51 against 12.50 is not."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session, amount=-(_PURCHASE + 0.01))

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_funding")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE + 0.01))


async def test_a_tikkie_of_the_same_amount_does_not_fund_an_account_called_paypal(
    db_session: AsyncSession,
) -> None:
    """Naming A payment channel is not naming THIS one. A Tikkie that happens to equal a PayPal
    payment is a second purchase."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(
        db_session, id="bank_tikkie", counterparty_name="Tikkie",
        counterparty_iban="NL00ABNA0000000099",
    )

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_tikkie")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))


async def test_one_paypal_row_funds_one_bank_row_the_nearest_first(
    db_session: AsyncSession,
) -> None:
    """Two bank lines to PayPal of the purchase's amount: the nearer one is its funding, and the
    other is a payment of its own."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session, id="bank_near", day=_DAY + timedelta(days=1))
    await _bank_to_service(db_session, id="bank_far", day=_DAY + timedelta(days=3))

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_near")).matched_transfer_id == "pp_buy"
    assert (await _row(db_session, "bank_far")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))


async def test_two_payments_of_one_amount_pair_one_to_one(db_session: AsyncSession) -> None:
    """Two PayPal payments of the same amount in one week: each funds one bank line, so both count
    once."""
    await _accounts(db_session)
    await _purchase(db_session, id="pp_first", day=_DAY)
    await _purchase(db_session, id="pp_second", day=_DAY + timedelta(days=2))
    await _bank_to_service(db_session, id="bank_first", day=_DAY + timedelta(days=1))
    await _bank_to_service(db_session, id="bank_second", day=_DAY + timedelta(days=3))

    await match_internal_transfers(db_session)

    links = {
        txn_id: (await _row(db_session, txn_id)).matched_transfer_id
        for txn_id in ("bank_first", "bank_second")
    }
    assert links == {"bank_first": "pp_first", "bank_second": "pp_second"}
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))


async def test_the_window_is_the_four_days_measured_on_production(db_session: AsyncSession) -> None:
    """Four days, by the owner's count of 25 September 2026 (ADR-0036): a purchase on a Friday that
    the bank funds on the Tuesday is one spend. Three days, the provisional window, left it counted
    twice — 21 of the 94 pairs on production were four days apart."""
    assert PAYMENT_SERVICE_WINDOW_DAYS == 4
    await _accounts(db_session)
    await _purchase(db_session, id="pp_fri", amount=-_PURCHASE)
    await _bank_to_service(db_session, id="bank_tue", amount=-_PURCHASE, day=_DAY + timedelta(days=4))

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_tue")).matched_transfer_id == "pp_fri"


async def test_the_window_reaches_both_ways_and_stops(db_session: AsyncSession) -> None:
    """The provisional window (ADR-0036) holds before the service's row as well as after it, and
    not a day further."""
    await _accounts(db_session)
    await _purchase(db_session, id="pp_a", amount=-_PURCHASE)
    await _purchase(db_session, id="pp_b", amount=-20.0)
    await _bank_to_service(
        db_session, id="bank_before", amount=-_PURCHASE,
        day=_DAY - timedelta(days=PAYMENT_SERVICE_WINDOW_DAYS),
    )
    await _bank_to_service(
        db_session, id="bank_past", amount=-20.0,
        day=_DAY + timedelta(days=PAYMENT_SERVICE_WINDOW_DAYS + 1),
    )

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_before")).matched_transfer_id == "pp_a"
    assert (await _row(db_session, "bank_past")).is_internal_transfer is False


async def test_a_refund_counts_once__the_mirror_image(db_session: AsyncSession) -> None:
    """The shop's refund lands on PayPal and counts there; the money PayPal then moves back to the
    bank is the transfer."""
    await _accounts(db_session)
    await _txn(db_session, id="pp_refund", account_id="service", amount=_PURCHASE, day=_DAY,
               counterparty_name=_SHOP_NAME, category_id=_SHOP)
    await _bank_to_service(db_session, id="bank_back", amount=_PURCHASE)
    assert await _totals(db_session, money_in=True) == pytest.approx(_everywhere(2 * _PURCHASE))

    await match_internal_transfers(db_session)

    refund = await _row(db_session, "pp_refund")
    assert refund.is_internal_transfer is False
    assert refund.category_id == _SHOP
    assert (await _row(db_session, "bank_back")).matched_transfer_id == "pp_refund"
    assert await _totals(db_session, money_in=True) == pytest.approx(_everywhere(_PURCHASE))


async def test_the_funding_falls_when_the_account_stops_being_a_payment_service(
    db_session: AsyncSession,
) -> None:
    """The kind is the reader's statement, so taking it back takes the pairing back: the bank line
    is spending again, and its category goes back to the categoriser instead of reading as a
    transfer while it counts as spending."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session)
    await match_internal_transfers(db_session)
    funding = await _row(db_session, "bank_funding")
    assert funding.is_internal_transfer is True
    # What the categoriser's first layer does with a flagged row on its next run.
    await apply_categorization(db_session, [funding])
    assert funding.category_id == CAT_INTERNAL
    service = await db_session.get(Account, "service")
    assert service is not None
    service.manual_account_kind = "checking"
    await db_session.flush()

    await match_internal_transfers(db_session)

    funding = await _row(db_session, "bank_funding")
    assert funding.is_internal_transfer is False
    assert funding.matched_transfer_id is None
    assert funding.category_id is None
    assert await _totals(db_session) == pytest.approx(_everywhere(2 * _PURCHASE))


async def test_the_funding_falls_when_the_paypal_row_is_hidden(db_session: AsyncSession) -> None:
    """A bank row is funding only while its service row counts. Hidden by the reader, the PayPal row
    leaves every figure — and without this the purchase would leave with it."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session)
    await match_internal_transfers(db_session)
    shop_row = await _row(db_session, "pp_buy")
    # The reader's hide: ADR-0013's soft-merge with the row as its own survivor.
    shop_row.duplicate_of_id = shop_row.id
    await db_session.flush()
    assert await _totals(db_session) == pytest.approx(_everywhere(0.0))

    await match_internal_transfers(db_session)

    assert (await _row(db_session, "bank_funding")).is_internal_transfer is False
    assert await _totals(db_session) == pytest.approx(_everywhere(_PURCHASE))


async def test_the_reconciliation_reads_a_funding_row_as_paired(db_session: AsyncSession) -> None:
    """The one-way link is what makes the reconciliation read the funding row as a pair, rather
    than as a one-sided leg it has to resolve."""
    await _accounts(db_session)
    await _purchase(db_session)
    await _bank_to_service(db_session)
    await match_internal_transfers(db_session)

    result = await reconciliation_in_base(
        db_session, base="EUR", quotes={}, today=_DAY + timedelta(days=30)
    )

    assert result.paired_total == 1
    assert result.one_sided_total == 0
    assert result.orphans == []


async def test_a_payment_service_raises_no_low_balance_warning(db_session: AsyncSession) -> None:
    """PayPal draws each payment from the bank as it is made, so zero is its ordinary balance. A
    checking account at zero beside it IS warned about: the threshold is live, and the silence on
    the service is the kind's doing."""
    await _accounts(db_session)
    db_session.add(
        Account(
            id="empty", iban="NL02BANK0000000002", name="Empty current", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="checking",
        )
    )
    await db_session.flush()

    alerts = await _low_balance_alerts(db_session, global_threshold=100.0)
    fired = {alert.account_id for alert in alerts}

    assert "empty" in fired
    assert "service" not in fired


async def test_turning_the_kind_on_or_off_rematches_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The kind decides which rows are transfers, so choosing it re-reads the ledger now — as
    `is_own_account` and the settlement IBAN do — and not at the next sync. A retype between two
    other kinds costs no re-sort."""
    await _accounts(db_session, service_kind="checking")

    async def patch_kind(kind: str) -> int:
        with patch(
            "app.api.v1.endpoints.accounts._trigger_rematch", new=AsyncMock(return_value=None)
        ) as rematch:
            resp = await client.patch(
                "/api/v1/accounts/service", json={"manual_account_kind": kind}
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["manual_account_kind"] == kind
        return rematch.await_count

    assert await patch_kind("savings") == 0
    assert await patch_kind(PAYMENT_SERVICE_KIND) == 1
    assert await patch_kind(PAYMENT_SERVICE_KIND) == 0
    assert await patch_kind("checking") == 1


async def test_a_hand_kept_account_is_not_created_as_a_payment_service(client: AsyncClient) -> None:
    """The create form keeps the manual list, and the endpoint refuses the kind outright: on a
    hand-kept account it would do nothing."""
    resp = await client.post(
        "/api/v1/accounts",
        json={"iban": "NL91ABNA0417164300", "name": "PayPal", "balance": 0.0,
              "account_kind": PAYMENT_SERVICE_KIND},
    )
    assert resp.status_code == 422
