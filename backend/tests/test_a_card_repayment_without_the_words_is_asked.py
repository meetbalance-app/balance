"""A card repayment that fits on everything but the words is asked about, never guessed (#1843).

The transfer matcher links two own accounts without an IBAN (SimpleFIN, #1795) only when everything
fits: the amount to the cent in one currency, the days within the window (four towards a card),
both rows booked, no counterparty IBAN, exactly one candidate on each side, and payment words on
both rows. Without the words the pair stayed apart, and the payment from checking counted as
spending while the purchases on the card counted too. The owner's ruling of 30 September 2026: such
a pair becomes one question, "Is this a credit card repayment?", with both rows on it; one click
links it through the manual link (`POST /transactions/{id}/transfer-partner`); "No" is remembered
and can be undone; two candidates on one side ask nothing. The pair between two other own accounts
is asked since #1873 with the designer's sentence, "Is this a transfer from {from} to {to}?"
(`test_a_transfer_between_two_own_accounts_without_the_words_is_asked.py`).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services import questions, sync_service
from app.services.recurring_expenses import invalidate_recurring_cache
from app.services.simplefin_sync import local_account_id
from app.services.transfer_matcher import match_internal_transfers
from tests.simplefin_bridge import SETUP_TOKEN, FakeBridge, epoch, install

pytestmark = pytest.mark.asyncio

_CHK, _CARD, _SAV, _CARD2 = "acc-1843-checking", "acc-1843-card", "acc-1843-savings", "acc-1843-card-2"


def _account(account_id: str, name: str, kind: str | None = None, **extra: Any) -> Account:
    # A SimpleFIN account carries its own id where an IBAN would be: no IBAN's shape.
    values: dict[str, Any] = {
        "id": account_id, "iban": f"sfin-{account_id}", "name": name, "balance": 0.0, "currency": "USD",
        "is_active": True, "is_manual": False, "is_own_account": True, "manual_account_kind": kind,
    }
    return Account(**(values | extra))


def _row(row_id: str, account_id: str, days_ago: int, amount: float, text: str, **extra: Any) -> Transaction:
    values: dict[str, Any] = {
        "id": row_id, "account_id": account_id, "booking_date": today_local() - timedelta(days=days_ago),
        "amount": amount, "currency": "USD", "counterparty_name": text, "description": text,
        "is_internal_transfer": False, "is_manual_override": False,
    }
    return Transaction(**(values | extra))


async def _ledger(db: AsyncSession, *rows: Transaction, accounts: tuple[Account, ...] = ()) -> None:
    db.add_all([
        _account(_CHK, "Everyday Checking", "checking"),
        _account(_CARD, "Rewards Visa", "card"),
        _account(_SAV, "High-Yield Savings", "savings"),
        *accounts,
    ])
    await db.flush()
    db.add_all(rows)
    await db.commit()


def _pair() -> tuple[Transaction, Transaction]:
    """The payment from checking and the card's row of it, two days apart, in neither bank's words."""
    return (
        _row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE 8812"),
        _row("pay-in", _CARD, 10, 240.0, "CREDIT RECEIVED"),
    )


async def _card_questions(db: AsyncSession) -> list[dict[str, Any]]:
    return [q for q in await questions.build_questions(db) if q["kind"] == "card_payment"]


async def test_a_pair_that_fits_but_for_the_words_is_one_question_with_both_rows(db_session: AsyncSession) -> None:
    await _ledger(db_session, *_pair(), _row("shop", _CARD, 11, -45.12, "TARGET T-1234"))
    await match_internal_transfers(db_session)
    await db_session.commit()

    asked = await _card_questions(db_session)
    assert len(asked) == 1, asked
    q = asked[0]
    assert (q["party"], q["rows"], q["row_ids"]) == ("Rewards Visa", 2, ["pay-out", "pay-in"])
    assert (money_number(q["amount_total"]), q["currency"], q["candidates"]) == (240.0, "USD", [])
    day = today_local()
    legs = [(leg["account_name"], leg["booking_date"], money_number(leg["amount"]), leg["description"]) for leg in q["legs"]]
    assert legs == [
        ("Everyday Checking", (day - timedelta(days=12)).isoformat(), -240.0, "CAPITAL ONE 8812"),
        ("Rewards Visa", (day - timedelta(days=10)).isoformat(), 240.0, "CREDIT RECEIVED"),
    ]
    # Its two rows are asked about once: no category question holds them as well.
    others = [row for q in await questions.build_questions(db_session) if q["kind"] != "card_payment"
              for row in q["row_ids"]]
    assert "pay-out" not in others and "pay-in" not in others
    # And the screen's wire shape carries it.
    view = await questions.overview(db_session)
    from app.schemas.questions import QuestionsOverview

    wired = QuestionsOverview.model_validate(view).questions
    assert [q.legs[1].account_id for q in wired if q.kind == "card_payment"] == [_CARD]


async def test_one_click_links_the_pair_through_the_manual_link(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session, *_pair())
    (q,) = await _card_questions(db_session)

    debit, credit = (leg["id"] for leg in q["legs"])
    linked = await client.post(f"/api/v1/transactions/{debit}/transfer-partner", json={"partner_id": credit})
    assert linked.status_code == 200, linked.text

    db_session.expire_all()
    out, got = (await db_session.get(Transaction, "pay-out")), (await db_session.get(Transaction, "pay-in"))
    assert out is not None and got is not None
    # Internal both ways: neither counts as spending or as income anywhere.
    assert (out.is_internal_transfer, out.matched_transfer_id) == (True, "pay-in")
    assert (got.is_internal_transfer, got.matched_transfer_id) == (True, "pay-out")
    assert await _card_questions(db_session) == []


async def test_no_leaves_the_pair_apart_and_it_does_not_come_back_until_undone(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _ledger(db_session, *_pair())
    (q,) = await _card_questions(db_session)

    closed = await client.post(f"/api/v1/questions/{q['id']}/close", json={"kind": "no_card_payment"})
    assert closed.status_code == 204, closed.text
    assert await _card_questions(db_session) == []
    # The next sync runs the matcher again: the pair stays apart and the question stays answered.
    await match_internal_transfers(db_session)
    await db_session.commit()
    db_session.expire_all()
    out = await db_session.get(Transaction, "pay-out")
    assert out is not None and not out.is_internal_transfer and out.matched_transfer_id is None
    assert await _card_questions(db_session) == []
    # Its rows are what they were before the question: asked about on their own again.
    assert {"pay-out", "pay-in"} <= {row for q in await questions.build_questions(db_session) for row in q["row_ids"]}

    undone = await client.delete(f"/api/v1/questions/{q['id']}/close")
    assert undone.status_code == 204, undone.text
    assert [q["id"] for q in await _card_questions(db_session)] == [q["id"]]


@pytest.mark.parametrize(
    "extra",
    [
        # A second card row of the same amount within the window: which one was paid is a guess.
        (_row("pay-in-2", _CARD, 9, 240.0, "CREDIT RECEIVED"),),
        # The same amount arriving on savings the same days: a second candidate, wherever it lands.
        (_row("sav-in", _SAV, 11, 240.0, "DEPOSIT"),),
        # A second payment of the same amount from checking: the card's row has two candidates.
        (_row("pay-out-2", _CHK, 11, -240.0, "CAPITAL ONE 8813"),),
    ],
)
async def test_two_candidates_on_one_side_ask_nothing(db_session: AsyncSession, extra: tuple[Transaction, ...]) -> None:
    await _ledger(db_session, *_pair(), *extra)
    await match_internal_transfers(db_session)
    await db_session.commit()
    assert await _card_questions(db_session) == []


@pytest.mark.parametrize(
    ("pair", "accounts"),
    [
        # A cent apart: two payments.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE"), _row("pay-in", _CARD, 10, 240.01, "CREDIT")), ()),
        # Five days apart: past the card's four.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE"), _row("pay-in", _CARD, 7, 240.0, "CREDIT")), ()),
        # The card's row still pending: its booking pairs when it arrives.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE"),
          _row("pay-in", _CARD, 10, 240.0, "CREDIT", raw_payload={"status": "PDNG"})), ()),
        # Another currency.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE"), _row("pay-in", _CARD, 10, 240.0, "CREDIT", currency="CAD")),
         ()),
        # A counterparty IBAN on the payment: the matcher's IBAN path decides that one.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE", counterparty_iban="NL91ABNA0417164300"),
          _row("pay-in", _CARD, 10, 240.0, "CREDIT")), ()),
        # The reader already filed the payment by hand.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE", is_manual_override=True, is_locked_by_user=True,
               category_id="cat_shopping"), _row("pay-in", _CARD, 10, 240.0, "CREDIT")), ()),
        # A card kept by hand, not synced: the matcher's pass leaves it alone, so does the question.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE"), _row("pay-in", _CARD2, 10, 240.0, "CREDIT")),
         (_account(_CARD2, "Hand-kept card", "card", is_manual=True),)),
        # A card with an IBAN: the pair path with an IBAN decides that one.
        ((_row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE"), _row("pay-in", _CARD2, 10, 240.0, "CREDIT")),
         (_account(_CARD2, "IBAN card", "card", iban="NL91ABNA0417164300"),)),
    ],
)
async def test_a_pair_that_does_not_fit_asks_nothing(
    db_session: AsyncSession, pair: tuple[Transaction, Transaction], accounts: tuple[Account, ...]
) -> None:
    await _ledger(db_session, *pair, accounts=accounts)
    assert await _card_questions(db_session) == []


async def test_with_the_words_the_matcher_links_what_the_question_would_ask(db_session: AsyncSession) -> None:
    """The question is the matcher's rule without the words: the same pair WITH them is linked."""
    await _ledger(
        db_session,
        _row("pay-out", _CHK, 12, -240.0, "CAPITAL ONE MOBILE PMT"),
        _row("pay-in", _CARD, 10, 240.0, "PAYMENT RECEIVED - THANK YOU"),
    )
    assert await _card_questions(db_session) == [], "the matcher's own pair is no question"
    await match_internal_transfers(db_session)
    await db_session.commit()
    db_session.expire_all()
    out = await db_session.get(Transaction, "pay-out")
    assert out is not None and out.is_internal_transfer and out.matched_transfer_id == "pay-in"
    assert await _card_questions(db_session) == []


# ── Through the SimpleFIN sync, with Safe to spend (the issue's acceptance, with #1824 and #1839) ──

_ZONE = ZoneInfo("Europe/Amsterdam")
_NOW = datetime(2026, 8, 25, 12, 0, tzinfo=_ZONE)
_SF_CHK, _SF_CARD = "ACT-chk-1843", "ACT-card-1843"
_RATE = 0.8  # EUR per USD, as `fx.refresh_rates` stores a rate: the inverse of the quote 1.25
_MONTHS = ((5, "850.00"), (6, "900.00"), (7, "875.00"))


def _on(month: int, day: int) -> int:
    return epoch(datetime(2026, month, day, 9, 0, tzinfo=_ZONE))


def _sf(txn_id: str, posted: int, amount: str, description: str) -> dict[str, Any]:
    return {"id": txn_id, "posted": posted, "amount": amount, "description": description}


async def _safe_to_spend(client: AsyncClient) -> dict[str, Any]:
    invalidate_recurring_cache()
    response = await client.get("/api/v1/dashboard/safe-to-spend")
    assert response.status_code == 200, response.text
    return response.json()


async def test_answered_yes_the_payment_counts_once_in_safe_to_spend(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1839's ledger with the bank's words taken off both legs: the matcher pairs nothing, the
    question screen asks once a month, and after three answers Safe to spend is the figure #1839
    measures with the words: the card's balance goes off once and the payment is no bill."""
    checking = [_sf(f"T-rent-{m}", _on(m, 28), "-1000.00", "RENT OAK PROPERTIES") for m in (5, 6, 7)]
    checking += [_sf(f"T-card-{m}", _on(m, 25), f"-{amount}", "CHASE CARD 4521") for m, amount in _MONTHS]
    card = [_sf(f"T-got-{m}", _on(m, 25), amount, "CREDIT RECEIVED") for m, amount in _MONTHS]
    card += [_sf(f"T-shop-{m}", _on(m, 12), "-310.00", "AMAZON.COM*2K4") for m in (5, 6, 7, 8)]
    bridge = FakeBridge(
        connections=[{"conn_id": "CON-chase", "name": "Chase Bank", "org_id": "chase",
                      "sfin_url": "https://bridge.test/simplefin"}],
        accounts=[
            {"id": _SF_CHK, "name": "TOTAL CHECKING", "conn_id": "CON-chase", "currency": "USD",
             "balance": "3000.00", "balance-date": epoch(_NOW), "transactions": checking},
            {"id": _SF_CARD, "name": "Freedom Unlimited credit card", "conn_id": "CON-chase", "currency": "USD",
             "balance": "-900.00", "balance-date": epoch(_NOW), "transactions": card},
        ],
    )
    install(monkeypatch, bridge)
    sync_service._last_sync_at = None
    sync_service._last_error = None
    db_session.add(ExchangeRate(currency="USD", rate=_RATE, source="test"))
    await db_session.commit()

    with time_machine.travel(_NOW, tick=False):
        connected = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
        assert connected.status_code == 201, connected.text
        screen = await client.get("/api/v1/questions")
        assert screen.status_code == 200, screen.text
        # Unanswered, the card is set aside twice: its balance, and its payment as a monthly bill.
        before = await _safe_to_spend(client)
        assert [bill["label"].upper() for bill in before["bills"]] == ["CHASE CARD 4521", "RENT OAK PROPERTIES"]
        assert before["safe_to_spend"] < (3000.0 - 1000.0 - 900.0) * _RATE - MONEY_EPSILON
        asked = [q for q in screen.json()["questions"] if q["kind"] == "card_payment"]
        assert sorted(q["legs"][0]["id"] for q in asked) == [f"sfin_T-card-{m}" for m, _amount in _MONTHS]
        assert {q["party"] for q in asked} == {"Freedom Unlimited credit card"}
        for q in asked:
            debit, credit = (leg["id"] for leg in q["legs"])
            linked = await client.post(f"/api/v1/transactions/{debit}/transfer-partner", json={"partner_id": credit})
            assert linked.status_code == 200, linked.text
        after = await _safe_to_spend(client)
        screen = await client.get("/api/v1/questions")
        assert [q for q in screen.json()["questions"] if q["kind"] == "card_payment"] == []

    assert after["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert [bill["label"].upper() for bill in after["bills"]] == ["RENT OAK PROPERTIES"]
    assert after["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0) * _RATE, abs=MONEY_EPSILON)
    assert local_account_id(_SF_CARD) in {card["account_id"] for card in after["cards"]}
