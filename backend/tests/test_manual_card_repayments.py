"""A repayment is not wealth: what writes a hand-kept card's balance — issue #594.

THE DEFECT, AS ARITHMETIC. Somebody links their bank, adds their credit card BY HAND because PSD2
does not deliver it, and repays it monthly. The matcher's one-sided pass resolves each repayment to
the card and adds the amount to the card's stored balance — so twelve € 2 500 repayments make a
€ 30 000 asset out of twelve debt settlements, and net worth grows by exactly the amount that was
paid off. Measured on `f8614ed1`: card € 30 000,00 with ZERO transactions on it, net worth
€ 34 000,00 where € 4 000,00 belongs.

WHY IT WAS INVISIBLE FOR TWO MONTHS, which is why this file asserts numbers at both ends rather
than one flag: the card-settlement alert needs transactions ON the card and there are none; the
reconcile panel is switched off for manual accounts; the balance-history panel it opens instead is
empty because the matcher writes no adjustment row; the orphan monitor files a leg to a manual
account as legitimate by design; and every gate that could have caught it checks CONSISTENCY, which
holds — the net-worth trace reconciles and the statement's `assets − liabilities == net_worth`
identity survives a liability of MINUS thirty thousand.

THE REPAIR IS THE PREMISE, NOT THE KEY. `card_balance` refuses a positive card balance unless the
account is manual, and its stated reason is that "a human who typed the number is the authority".
That was false only because the matcher wrote it too. Keying the refusal on `balance_source`
instead was measured and rejected: NULL has to mean "counted" for a hand-kept card (an upgrade must
not blank an install) and "withheld" for a synced one (#410), and one source test cannot do both.
So the writer is removed instead — the matcher does not touch a card — and the sentence becomes
true again, with nothing in the predicate changing and no verdict moving.

The tests go through the ENDPOINTS where the state is built by them, because the thing under test
is what the app does to a reader's card, not what a helper does to a fixture that already carries
the answer.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import net_worth, report_planner
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio


def _eur(amount: float) -> Money:
    """A euro amount of the statement, exactly: its lines are `Money` of the base (#1849)."""
    return Money(Decimal(repr(amount)), "EUR")


_CARD_IBAN = "NL01BANK0000009001"
_CHECKING_IBAN = "NL01BANK0000009002"
_SAVINGS_IBAN = "NL01BANK0000009003"
_MONTHLY = 2500.0
_MONTHS = 12


async def _hand_kept(client: AsyncClient, *, iban: str, kind: str, balance: float = 0.0) -> str:
    """A manual account the way a reader creates one — through the endpoint, not as a fixture."""
    response = await client.post(
        "/api/v1/accounts",
        json={
            "iban": iban,
            "name": "Amex" if kind == "card" else "Spaarrekening",
            "balance": balance,
            "currency": "EUR",
            "is_own_account": True,
            "account_kind": kind,
        },
    )
    assert response.status_code in (200, 201), response.text
    return str(response.json()["id"])


async def _existed_before_the_transfers(db: AsyncSession, account_id: str) -> None:
    """The matcher only counts a transfer booked on or after the day the balance was STATED.

    A card added today is bounded out of its own history on purpose (the form promises "later
    transactions count from here"), so a fixture that leaves the bound at now measures the BOUND
    rather than the behaviour and passes whatever the code does.

    BOTH STAMPS HAVE TO MOVE. The bound reads `balance_as_of` and falls back to `created_at` only
    while that column is NULL (#626), and creating this account through the endpoint stamps it
    with today — so backdating `created_at` alone leaves the account bounded out of its own
    history all the same, which is the thing this helper exists to prevent.
    """
    account = await db.get(Account, account_id)
    assert account is not None
    account.created_at = datetime(2024, 1, 1)
    account.balance_as_of = date(2024, 1, 1)
    await db.flush()


async def _bank_that_pays_it(db: AsyncSession, *, counterparty_iban: str) -> None:
    """A synced current account making twelve monthly payments towards `counterparty_iban`."""
    db.add(
        Account(
            id="chk_sync",
            iban=_CHECKING_IBAN,
            name="Betaalrekening",
            balance=4000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
            manual_account_kind="checking",
            balance_source="provider",
        )
    )
    await db.flush()
    for month in range(1, _MONTHS + 1):
        day = date(2025, month, 28)
        db.add(
            Transaction(
                id=f"eb_repay_{month}",
                account_id="chk_sync",
                booking_date=day,
                value_date=day,
                amount=-_MONTHLY,
                currency="EUR",
                counterparty_name="Amex",
                counterparty_iban=counterparty_iban,
                is_internal_transfer=False,
                is_manual_override=False,
            )
        )
    await db.flush()


# ── The shape the report came in, end to end ──────────────────────────────────────────────────
async def test_repayments_to_a_hand_kept_card_are_not_wealth(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE ACCEPTANCE SENTENCE. Twelve repayments, nothing typed on the card: the balance is still
    the figure the reader stated, and net worth is the money in the bank.

    Both halves are asserted because either alone passes for the wrong reason — a balance left at
    zero with net worth still inflated would mean the total is summing something else, and a
    correct total over a moved balance would mean two errors cancelling."""
    card_id = await _hand_kept(client, iban=_CARD_IBAN, kind="card")
    await _existed_before_the_transfers(db_session, card_id)
    await _bank_that_pays_it(db_session, counterparty_iban=_CARD_IBAN)

    await match_internal_transfers(db_session)
    await db_session.flush()

    card = await db_session.get(Account, card_id)
    assert card is not None
    assert card.balance == pytest.approx(0.0), "a repayment is a settlement, not money arriving"

    value, _trace = await net_worth.compute_net_worth_traced(db_session)
    assert value == pytest.approx(4000.0), "net worth is the bank balance, not the bank plus the card"


async def test_the_repayments_are_still_recognised_as_internal(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The other half of the guard, so the repair cannot be mistaken for switching the pass off.

    CLASSIFICATION AND BALANCE ANSWER DIFFERENT QUESTIONS. A transfer to an account you own is
    internal whatever its target's kind — that is what keeps the repayment out of expenses. Only
    the balance write is refused."""
    card_id = await _hand_kept(client, iban=_CARD_IBAN, kind="card")
    await _existed_before_the_transfers(db_session, card_id)
    await _bank_that_pays_it(db_session, counterparty_iban=_CARD_IBAN)

    matched = await match_internal_transfers(db_session)
    await db_session.flush()

    flagged = (
        await db_session.execute(
            select(Transaction.id).where(Transaction.is_internal_transfer.is_(True))
        )
    ).scalars().all()
    assert matched == _MONTHS
    assert len(flagged) == _MONTHS, "every repayment is still an internal transfer"


async def test_the_reconcile_endpoint_has_nothing_left_to_report(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The surface that WOULD have named the defect, had a reader been able to reach it.

    It compares the stored balance against the sum of the account's own transactions. Before the
    repair that read 30 000 against 0 on a card with no transactions at all; the reader could not
    see it, because the panel is switched off for manual accounts. Asserted here so the figure the
    endpoint hands out is right even while the screen that shows it is not."""
    card_id = await _hand_kept(client, iban=_CARD_IBAN, kind="card")
    await _existed_before_the_transfers(db_session, card_id)
    await _bank_that_pays_it(db_session, counterparty_iban=_CARD_IBAN)
    await match_internal_transfers(db_session)
    await db_session.commit()

    response = await client.get(f"/api/v1/accounts/{card_id}/reconcile")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["transaction_count"] == 0
    assert body["stored_balance"] == pytest.approx(0.0)
    assert body["difference"] == pytest.approx(0.0), "no unexplained balance left to explain"


async def test_the_issuer_route_is_refused_the_same_way(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """VIA `settlement_iban`, which is the route the app ASKS the reader to set up (#410).

    The payment leaves towards the ISSUER's collection account, and the stored settlement IBAN is
    what resolves it to the card. That made this case worse than the plain one, not better: the
    resolution fed the same balance write, and setting the IBAN also silences the one alert that
    was firing. So the refusal has to land on this route too."""
    card_id = await _hand_kept(client, iban=_CARD_IBAN, kind="card")
    await _existed_before_the_transfers(db_session, card_id)
    patched = await client.patch(
        f"/api/v1/accounts/{card_id}", json={"settlement_iban": "NL99ICSB0000000099"}
    )
    assert patched.status_code == 200, patched.text
    await _bank_that_pays_it(db_session, counterparty_iban="NL99ICSB0000000099")

    await match_internal_transfers(db_session)
    await db_session.flush()

    card = await db_session.get(Account, card_id)
    assert card is not None
    assert card.balance == pytest.approx(0.0)


# ── The twin of `test_a_card_balance_a_human_stated_is_their_own_authority` ────────────────────
async def test_the_matcher_leaves_a_card_balance_and_its_provenance_alone(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The premise, pinned as a property of the WRITERS rather than of the predicate.

    `card_balance` says a manual card is answerable because a human stated its balance. Nothing
    enforced that; this does. `balance_source` is asserted beside the balance because a silent
    write that happened to land on the same number would still have falsified the sentence."""
    card_id = await _hand_kept(client, iban=_CARD_IBAN, kind="card", balance=-750.0)
    await _existed_before_the_transfers(db_session, card_id)
    await _bank_that_pays_it(db_session, counterparty_iban=_CARD_IBAN)

    await match_internal_transfers(db_session)
    await db_session.flush()

    card = await db_session.get(Account, card_id)
    assert card is not None
    assert card.balance == pytest.approx(-750.0), "the debt the reader stated is untouched"
    assert card.balance_source == "user", "only a human has stated this card's balance"


async def test_a_hand_kept_savings_balance_still_moves_and_now_says_who_moved_it(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE OTHER DIRECTION, and the reason the repair is a kind guard and not a switch.

    Topping up a hand-kept savings account from the bank is what this pass exists for, and it must
    keep working. What changes is that the write stops calling itself `user`: nobody typed this
    number, and `balance_source` is the column that records who did."""
    savings_id = await _hand_kept(client, iban=_SAVINGS_IBAN, kind="savings", balance=1000.0)
    await _existed_before_the_transfers(db_session, savings_id)
    await _bank_that_pays_it(db_session, counterparty_iban=_SAVINGS_IBAN)

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, savings_id)
    assert savings is not None
    assert savings.balance == pytest.approx(1000.0 + _MONTHS * _MONTHLY)
    assert savings.balance_source == "transfers", "the matcher stated this, not the reader"


async def test_a_balance_the_matcher_stated_is_still_a_figure_totals_may_use(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """MEASURED, and the reason the new source is countable rather than merely honest.

    An unknown `balance_source` is withheld at every fold — that is the #412 rule, and it is right.
    A source the matcher writes that was NOT added to the countable set would therefore withhold
    every hand-kept savings, current and broker account the pass has ever touched, and net worth
    with them: the ordinary install, answered with an em-dash. So the new value earns its place in
    the set, and this is the test that fails if it is ever taken out."""
    savings_id = await _hand_kept(client, iban=_SAVINGS_IBAN, kind="savings", balance=1000.0)
    await _existed_before_the_transfers(db_session, savings_id)
    await _bank_that_pays_it(db_session, counterparty_iban=_SAVINGS_IBAN)
    await match_internal_transfers(db_session)
    await db_session.flush()

    value, _trace = await net_worth.compute_net_worth_traced(db_session)

    assert value is not None, "a matched transfer is not a reason to stop answering"
    assert value == pytest.approx(4000.0 + 1000.0 + _MONTHS * _MONTHLY)


# ── The statement, which printed a debt of minus thirty thousand ──────────────────────────────
async def test_a_card_in_credit_is_not_a_negative_debt(db_session: AsyncSession) -> None:
    """A positive card balance is money HELD, and the statement had no line for it.

    `cards_owed` negates the card total, so € 2 500 sitting on a card was filed as a liability of
    MINUS € 2 500 and `total_liabilities` summed it. The identity `assets − liabilities` still came
    out right, which is what made it survive: the existing guard asserts that identity, and no sign
    can break it. This asserts the two halves instead."""
    db_session.add_all(
        [
            Account(
                id="acc_chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking", balance_source="provider",
            ),
            Account(
                id="acc_card_credit", iban=_CARD_IBAN, name="Amex", balance=2500.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", balance_source="user",
            ),
        ]
    )
    await db_session.flush()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)
    lines = dict(sheet["asset_lines"])

    assert "Credit cards" not in sheet["liability_kinds"], "nothing is owed on a card in credit"
    assert sheet["total_liabilities"] == _eur(0.0)
    assert lines["Cards in credit"] == _eur(2500.0)
    assert lines["Cash & bank"] == _eur(1000.0), "money on a card is not money in the bank"
    assert sheet["total_assets"] == _eur(3500.0)
    assert sheet["total_assets"] - sheet["total_liabilities"] == sheet["net_worth"]


async def test_a_card_in_debt_is_still_filed_as_one(db_session: AsyncSession) -> None:
    """The regression guard on the half that was already right, so the split cannot be credited
    with an answer the old single sum gave."""
    db_session.add_all(
        [
            Account(
                id="acc_chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking", balance_source="provider",
            ),
            Account(
                id="acc_card_debt", iban=_CARD_IBAN, name="ICS Visa", balance=-250.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="card", balance_source="provider",
            ),
        ]
    )
    await db_session.flush()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)

    assert sheet["liability_kinds"]["Credit cards"] == _eur(250.0)
    assert "Cards in credit" not in dict(sheet["asset_lines"])
    assert sheet["total_assets"] - sheet["total_liabilities"] == sheet["net_worth"]


async def test_one_card_of_each_lands_on_both_sides(db_session: AsyncSession) -> None:
    """The case a single signed sum cannot express, which is why the split is per row and not a
    net total: € 250 owed on one card and € 2 500 held on another are not € 2 250 of anything."""
    db_session.add_all(
        [
            Account(
                id="acc_card_debt", iban=_CARD_IBAN, name="ICS Visa", balance=-250.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="card", balance_source="provider",
            ),
            Account(
                id="acc_card_credit", iban=_SAVINGS_IBAN, name="Amex", balance=2500.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", balance_source="user",
            ),
        ]
    )
    await db_session.flush()

    sheet = await report_planner._net_worth_breakdown_in_base(db_session)

    assert sheet["liability_kinds"]["Credit cards"] == _eur(250.0)
    assert dict(sheet["asset_lines"])["Cards in credit"] == _eur(2500.0)
    assert sheet["total_assets"] - sheet["total_liabilities"] == sheet["net_worth"]


# ── The bound that keeps this from re-anchoring history ───────────────────────────────────────
async def test_a_savings_account_added_today_does_not_swallow_last_year(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """The existing date bound, asserted here because the kind guard sits beside it.

    A hand-kept account's balance is stated as of today ("later transactions count from here"), so
    a transfer booked before it existed must not move it. Pinned so the guard cannot be added by
    moving this condition."""
    savings_id = await _hand_kept(client, iban=_SAVINGS_IBAN, kind="savings", balance=1000.0)
    await _bank_that_pays_it(db_session, counterparty_iban=_SAVINGS_IBAN)
    # TODAY, not yesterday: the bound is `booking_date >= local_date_of(created_at)` and the
    # account was created moments ago, so a transfer dated yesterday is excluded by the BOUND and
    # the test would pass without the pass ever running.
    recent = today_local()
    db_session.add(
        Transaction(
            id="eb_repay_today", account_id="chk_sync", booking_date=recent, value_date=recent,
            amount=-100.0, currency="EUR", counterparty_name="Spaarrekening",
            counterparty_iban=_SAVINGS_IBAN, is_internal_transfer=False, is_manual_override=False,
        )
    )
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.flush()

    savings = await db_session.get(Account, savings_id)
    assert savings is not None
    assert savings.balance == pytest.approx(1100.0), "only the transfer booked after it existed"
