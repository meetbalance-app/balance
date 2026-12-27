"""The reader says which account pays the card, and the double count stops — issue #410, block 2.

WHY A FIELD AND NOT A HEURISTIC. The settlement leaves the current account towards the ISSUER's
collection account, which the household does not hold, so nothing in the data connects it to the
card. Measured first, and it is why this shape and no other:

  * Enable Banking never sends it. `_extract_iban_from_account_payload` already reads all four
    places an IBAN can sit on a card's own AccountResource, so a card on a UUID fallback means EB
    supplied none — and the issuer's collection account could never be among the card's OWN
    identifiers anyway.
  * Matching on the amount was built and reverted: `test_card_settlement_double_count.py` shows it
    marrying a card refund to an unrelated payment of the same size, deleting a real expense and a
    real refund at once.
  * It cannot live in `Account.iban`: that column is unique, two cards from one issuer share a
    collection IBAN, and the sync MERGES accounts by it.

So `settlement_iban` is the one fact only a human has, stated once. Everything downstream then
falls out of machinery that already existed: the matcher resolves the debit to the card and links
both legs, and every figure leaves a flagged pair out. Since #1553 (ADR-0037) that is the only way
in: without the card's own row of the payment, the payment is spending.

AND WHEN IT IS EMPTY, IT SAYS SO. An unset settlement IBAN is exactly the pre-#410 behaviour —
the spend counts twice — so it raises `card_settlement_unknown`. Degrading silently into a wrong
figure is the one outcome this issue exists to prevent.
"""

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import alerts, budget_envelopes
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000001"
_ISSUER_IBAN = "NL99ICSB0000000099"
_CARD_UUID_IBAN = "1c1c1c1c-1111-2222-3333-444444444444"


async def _month(db: AsyncSession, *, settlement_iban: str | None) -> None:
    """€ 250 of purchases on the card, settled off the current account a month later.

    The card's own payment leg names NOBODY — the shape the existing cross-reference cannot pair,
    and the only shape block 2 is about.
    """
    db.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban=_CARD_UUID_IBAN, name="ICS Visa", balance=-250.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="card", settlement_iban=settlement_iban,
            ),
        ]
    )
    await db.flush()
    rows = [
        ("buy_1", "card", -150.0, date(2026, 7, 3), "Albert Heijn", None),
        ("buy_2", "card", -100.0, date(2026, 7, 18), "NS", None),
        ("settle_debit", "chk", -250.0, date(2026, 8, 5),
         "INTERNATIONAL CARD SERVICES", _ISSUER_IBAN),
        ("settle_credit", "card", 250.0, date(2026, 8, 5), "Betaling ontvangen", None),
    ]
    for txn_id, account_id, amount, day, name, iban in rows:
        db.add(
            Transaction(
                id=txn_id, account_id=account_id, booking_date=day, value_date=day,
                amount=amount, currency="EUR", counterparty_name=name,
                counterparty_iban=iban, is_internal_transfer=False,
            )
        )
    await db.flush()


async def _expenses_eur(db: AsyncSession) -> float:
    filters = _external_cashflow_filter(
        await _eb_account_ids(db), await _own_ibans(db),
        await _cashflow_excluded_category_ids(db),
    )
    total = (
        await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                *filters, Transaction.amount < 0
            )
        )
    ).scalar_one()
    return abs(float(total))


async def _envelope_spend_eur(db: AsyncSession) -> float:
    """The OTHER definition of spend — the one that deliberately drops the account restriction, so
    it must reach the same answer by the same fact rather than by a second rule."""
    total = (
        await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                *budget_envelopes._cashflow_spend_filters(), Transaction.amount < 0
            )
        )
    ).scalar_one()
    return abs(float(total))


async def test_the_spend_is_subtracted_once(db_session: AsyncSession) -> None:
    """THE MONEY ASSERTION. € 250 left the household — once. Without the IBAN this is € 500.

    Through the matcher since #1553: the IBAN no longer keeps the payment out of the figures on its
    own; the pair with the card's row does."""
    await _month(db_session, settlement_iban=_ISSUER_IBAN)
    await match_internal_transfers(db_session)

    assert await _expenses_eur(db_session) == pytest.approx(250.0)


async def test_the_envelope_reaches_the_same_number(db_session: AsyncSession) -> None:
    """One fact, two filters. `_cashflow_spend_filters` drops the account restriction on purpose,
    so a cure applied only to the dashboard scope would have left an envelope charged twice for
    one spend — which is why the fix is the flag on the pair (#1553), not the account list."""
    await _month(db_session, settlement_iban=_ISSUER_IBAN)
    await match_internal_transfers(db_session)

    assert await _envelope_spend_eur(db_session) == pytest.approx(250.0)


async def test_the_matcher_links_both_legs(db_session: AsyncSession) -> None:
    """Excluding the debit would have been enough for the totals, but not for the reader: the two
    legs are one movement, and the app already has a way to say so. With the issuer resolving to
    the card, the ordinary pairing path does the work — no new matching rule exists."""
    await _month(db_session, settlement_iban=_ISSUER_IBAN)

    await match_internal_transfers(db_session)

    rows = dict(
        (await db_session.execute(
            select(Transaction.id, Transaction.is_internal_transfer)
        )).all()
    )
    assert rows["settle_debit"] is True
    assert rows["settle_credit"] is True
    assert rows["buy_1"] is False, "a purchase is not a transfer"
    assert rows["buy_2"] is False

    linked = (
        await db_session.execute(
            select(Transaction.matched_transfer_id).where(Transaction.id == "settle_debit")
        )
    ).scalar_one()
    assert linked == "settle_credit"


async def test_a_purchase_is_never_compared_against_the_issuer(
    db_session: AsyncSession,
) -> None:
    """The settlement IBAN says who to PAY the card, not what the card IS. Registering it as the
    card's own cross-reference would make every purchase on the card compare against the issuer,
    so it stays out of `account_ibans` — pinned here because nothing else would notice."""
    await _month(db_session, settlement_iban=_ISSUER_IBAN)

    await match_internal_transfers(db_session)

    card_purchases = (
        await db_session.execute(
            select(Transaction.id).where(
                Transaction.account_id == "card",
                Transaction.amount < 0,
                Transaction.is_internal_transfer.is_(True),
            )
        )
    ).scalars().all()
    assert card_purchases == []


async def test_without_the_iban_the_spend_still_counts_twice(db_session: AsyncSession) -> None:
    """The fallback, stated as a number so nobody has to trust prose about it: unset means exactly
    the behaviour that was there before, and the alert below is what stops that being silent."""
    await _month(db_session, settlement_iban=None)

    assert await _expenses_eur(db_session) == pytest.approx(500.0)


# ── The empty state has to say so ─────────────────────────────────────────────────────────────
async def test_an_unset_settlement_iban_raises_an_alert(db_session: AsyncSession) -> None:
    """Not a silent degradation. The card is named, and the alert carries no amount on purpose:
    the figures are overstated by a number nobody can state until the reader answers."""
    await _month(db_session, settlement_iban=None)

    fired = await alerts._card_settlement_unknown_alerts(db_session)

    assert [a.account_id for a in fired] == ["card"]
    assert fired[0].kind == "card_settlement_unknown"
    assert fired[0].severity == "warning"
    assert fired[0].label == "ICS Visa"
    assert fired[0].amount is None


async def test_the_alert_stops_once_the_reader_has_answered(db_session: AsyncSession) -> None:
    await _month(db_session, settlement_iban=_ISSUER_IBAN)

    assert await alerts._card_settlement_unknown_alerts(db_session) == []


async def test_a_hand_kept_card_is_never_told_its_spending_counts_twice(
    db_session: AsyncSession,
) -> None:
    """#600. "An active card THE SYNC TYPED" was in the docstring and not in the query.

    On a hand-kept card the double count this alert exists to announce cannot occur, and both halves
    are missing: the purchases never arrive, because nothing syncs such a card, and the rows the
    reader types on it sit outside `_eb_account_ids` and therefore outside every cashflow figure --
    so they are not counted once, let alone twice.

    Measured on the review instance before this guard: the warning stood directly above the clause
    from #594 saying no spending was ever recorded on that card. Two sentences about one figure,
    contradicting each other, and the reader is sent to answer a question that changes nothing.

    Twelve typed repayments, the shape the tester reported, is exactly the state that used to fire.
    """
    db_session.add(
        Account(
            id="hand_card", iban="NL18AMEX0000123456", name="Amex (handmatig)", balance=30000.0,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            manual_account_kind="card", balance_source="user", settlement_iban=None,
        )
    )
    await db_session.flush()
    for month in range(1, 13):
        day = date(2025, month, 28)
        db_session.add(
            Transaction(
                id=f"hand_repay_{month}", account_id="hand_card", booking_date=day, value_date=day,
                amount=2500.0, currency="EUR", counterparty_name="Betaalrekening",
                is_internal_transfer=False, is_manual_override=True, is_locked_by_user=True,
            )
        )
    await db_session.flush()

    assert await alerts._card_settlement_unknown_alerts(db_session) == []


async def test_a_synced_card_beside_it_still_speaks(db_session: AsyncSession) -> None:
    """The other half of the same guard, so the fix cannot be credited with switching the alert off.

    A hand-kept card and a synced one in the same install: only the synced one has a double count to
    announce, and it still does. Without this, `is_manual.is_(False)` could be inverted and the
    test above would stay green."""
    await _month(db_session, settlement_iban=None)
    db_session.add(
        Account(
            id="hand_card", iban="NL18AMEX0000123456", name="Amex (handmatig)", balance=30000.0,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            manual_account_kind="card", balance_source="user", settlement_iban=None,
        )
    )
    await db_session.flush()
    db_session.add(
        Transaction(
            id="hand_repay", account_id="hand_card", booking_date=date(2026, 8, 1),
            value_date=date(2026, 8, 1), amount=2500.0, currency="EUR",
            counterparty_name="Betaalrekening", is_internal_transfer=False,
            is_manual_override=True, is_locked_by_user=True,
        )
    )
    await db_session.flush()

    fired = await alerts._card_settlement_unknown_alerts(db_session)

    assert [a.account_id for a in fired] == ["card"], "the synced card, and only the synced card"


async def test_a_card_with_nothing_on_it_does_not_nag(db_session: AsyncSession) -> None:
    """An empty card has no spend to count twice, so there is nothing to tell the reader yet.
    An alert that fires before it is true is an alert that gets dismissed by reflex."""
    db_session.add(
        Account(
            id="fresh_card", iban="2c2c2c2c-1111-2222-3333-444444444444", name="Nieuwe kaart",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="card",
        )
    )
    await db_session.flush()

    assert await alerts._card_settlement_unknown_alerts(db_session) == []


# ── The reader's way in ───────────────────────────────────────────────────────────────────────
async def test_the_iban_is_settable_and_normalised(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """A reader types an IBAN the way a bank prints it, in groups of four. The matcher compares
    against a stripped, upper-cased string, so the two would never meet unless the write side
    normalises exactly as the read side does."""
    await _month(db_session, settlement_iban=None)
    await db_session.commit()

    response = await client.patch(
        "/api/v1/accounts/card", json={"settlement_iban": "nl99 icsb 0000 0000 99"}
    )

    assert response.status_code == 200, response.text
    assert response.json()["settlement_iban"] == _ISSUER_IBAN


async def test_withdrawing_the_answer_makes_the_card_speak_for_itself_again(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """THE WHOLE POINT OF BEING ABLE TO TAKE IT BACK. A reader who pointed at the wrong payment and
    does not know the right one would otherwise leave the app in the WORST of the three states: no
    alert, and figures quietly too high. That is worse than unanswered, because unanswered
    announces itself — so withdrawing must restore the announcement, not just blank a field."""
    await _month(db_session, settlement_iban=_ISSUER_IBAN)
    await db_session.commit()
    assert await alerts._card_settlement_unknown_alerts(db_session) == [], "answered: silent"

    response = await client.patch("/api/v1/accounts/card", json={"settlement_iban": ""})

    assert response.status_code == 200, response.text
    fired = await alerts._card_settlement_unknown_alerts(db_session)
    assert [a.account_id for a in fired] == ["card"], "withdrawn: it announces itself again"


async def test_clearing_it_puts_the_card_back_in_the_unknown_state(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """Reversible, and visibly so: an empty string clears the field and the alert returns, rather
    than the app quietly keeping a value the reader believes they removed."""
    await _month(db_session, settlement_iban=_ISSUER_IBAN)
    await db_session.commit()

    response = await client.patch("/api/v1/accounts/card", json={"settlement_iban": ""})

    assert response.status_code == 200, response.text
    assert response.json()["settlement_iban"] is None


async def _hand_kept_card_month(db: AsyncSession, *, settlement_iban: str | None) -> None:
    """The shape from #595: a HAND-KEPT card whose counter-row the reader typed themselves.

    Different from `_month` in the one way that matters. There the card's payment leg is ordinary
    data and the matcher is free to pair it; here the reader has marked that leg
    `is_manual_override=True, is_internal_transfer=False`, which `transfer_matcher` indexes as a
    BLOCK (`manual_block_by_key`). A hand mark is untouchable, so the one-sided pass skips the leg —
    correct behaviour, and the reason the debit is never flagged as an internal transfer.
    """
    db.add_all(
        [
            Account(
                id="chk2", iban=_CHECKING_IBAN, name="Betaalrekening", balance=5000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                # A hand-kept card still needs an iban (NOT NULL); a manual account gets a
                # synthetic one, and it is NOT the issuer's collection IBAN — that is the whole
                # distinction `settlement_iban` exists to carry.
                id="card2", iban="MANUAL-CARD-2", name="Creditcard (handmatig)", balance=-2500.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", settlement_iban=settlement_iban,
            ),
        ]
    )
    await db.flush()
    db.add(
        Transaction(
            id="settle_debit", account_id="chk2", booking_date=date(2026, 8, 5),
            value_date=date(2026, 8, 5), amount=-2500.0, currency="EUR",
            counterparty_name="INTERNATIONAL CARD SERVICES", counterparty_iban=_ISSUER_IBAN,
            is_internal_transfer=False,
        )
    )
    db.add(
        Transaction(
            id="settle_credit_typed", account_id="card2", booking_date=date(2026, 8, 5),
            value_date=date(2026, 8, 5), amount=2500.0, currency="EUR",
            counterparty_name="Aflossing", counterparty_iban=None,
            is_internal_transfer=False, is_manual_override=True,
        )
    )
    await db.flush()


async def test_a_counter_row_the_reader_marked_leaves_the_payment_as_spending(
    db_session: AsyncSession,
) -> None:
    """#595's tripwire, fired on purpose by #1553 (ADR-0037).

    Two mechanisms used to keep a card settlement out of the expenses: the `is_internal_transfer`
    flag, and the settlement IBAN on the cashflow filters' own-IBAN list. On a hand-kept card with a
    typed counter-row the flag never fires — the reader's manual mark blocks the matcher — so the
    list carried it alone, and this test was written to go red the day the list was narrowed.

    The owner narrowed it (option (a), 25 September 2026): the payment is a transfer only beside
    the card's own row of it, and a row the reader marked is not one the matcher may pair. So the
    payment is spending — and on a hand-kept card, whose rows are outside the dashboard's scope, it
    is the one place that month's card spending shows.
    """
    await _hand_kept_card_month(db_session, settlement_iban=_ISSUER_IBAN)
    await match_internal_transfers(db_session)

    settle_debit = await db_session.get(Transaction, "settle_debit")
    assert settle_debit is not None
    assert settle_debit.is_internal_transfer is False
    assert await _expenses_eur(db_session) == pytest.approx(2500.0)


async def test_without_the_settlement_iban_the_same_month_is_an_expense(
    db_session: AsyncSession,
) -> None:
    """The mirror: the same month and the same typed counter-row, `settlement_iban` unset.

    Before #1553 this was € 2.500 against € 0 above, and the difference was the settlement IBAN on
    the own-IBAN list. Since then the IBAN moves a figure only through a pair, and this month has
    none, so both read € 2.500.
    """
    await _hand_kept_card_month(db_session, settlement_iban=None)
    await match_internal_transfers(db_session)

    settle_debit = await db_session.get(Transaction, "settle_debit")
    assert settle_debit is not None
    assert settle_debit.is_internal_transfer is False
    assert await _expenses_eur(db_session) == pytest.approx(2500.0)
