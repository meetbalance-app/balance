"""The pill, the bell and Settings count from one tally, and a freed counter-booking is asked again
(#1586).

Three surfaces said three numbers. The pill said "{n} transactions to sort" over a count of
questions, each covering two rows or more; the bell counted the questions with impact; Settings
counted rows in a pass of its own, which took a question closed with "I don't know" for rows
Balance had sorted while the pill's share kept them unfiled. All three now read `questions.tally`.

And a leg the reader had linked by hand kept its override when the flag came off the other leg:
locked in Uncategorized, where the question screen never looks.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_UNCATEGORIZED
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import questions
from app.services.categorization_governance import sorting_overview

pytestmark = pytest.mark.asyncio


def _tx(id_: str, name: str, *, category_id: str | None = CAT_UNCATEGORIZED, day: date | None = None,
        **extra: object) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=day or date(2026, 5, 1),
        amount=-5.0,
        currency="EUR",
        counterparty_name=name,
        category_id=category_id,
        **extra,
    )


async def _ledger(db: AsyncSession) -> None:
    """Three questions with impact (a bakery of four rows, a bike shop of two with no category at all,
    and a trip), one single payment, two rows Balance filed, five filed card payments abroad that make
    the trip, and one row the reader filed by hand."""
    start = date(2026, 5, 12)
    db.add_all(
        [
            *[_tx(f"bak{i}", "Bakkerij Jansen") for i in range(4)],
            *[_tx(f"bike{i}", "Kwik Fietsen", category_id=None) for i in range(2)],
            _tx("single", "Zzyzx Trading"),
            _tx("ah1", "Albert Heijn 1234", category_id="cat_groceries"),
            _tx("ah2", "Albert Heijn 1234", category_id="cat_groceries"),
            _tx("hand", "Kado Winkel", category_id="cat_shopping", is_manual_override=True, is_locked_by_user=True),
            *[
                _tx(f"bcn{i}", f"BEA, Apple Pay | TAPAS BAR {i},PAS301 | NR:1 | BARCELONA, Land: ESP",
                    category_id="cat_dining", day=start + timedelta(days=i))
                for i in range(5)
            ],
        ]
    )
    await db.commit()


async def test_on_one_ledger_the_pill_the_bell_and_settings_say_one_thing(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    counts = await questions.open_tally(db_session)
    # Fourteen rows Balance was asked about (the hand-filed one is the reader's) and seven it filed.
    # The trip files nothing, so the rows behind the open questions are the bakery's four, the bike
    # shop's two and the single payment.
    assert counts == {"transactions": 14, "sorted_by_balance": 7, "questions": 3, "waiting": 7}

    strip = await questions.strip(db_session)
    settings = await sorting_overview(db_session)
    # The pill: the first twenty of the bell's questions, and the share its ring draws.
    assert strip["state"] == "begin"
    assert strip["questions"] == min(questions.ROUND_SIZE, counts["questions"]) == 3
    assert strip["share"] == pytest.approx(counts["sorted_by_balance"] / counts["transactions"])
    # The bell: the open questions whose answer files more than one row, the trip among them.
    assert strip["open_with_impact"] == counts["questions"]
    # Settings: the sentence and the waiting line.
    assert (settings["transactions"], settings["sorted_by_balance"], settings["waiting"]) == (14, 7, 7)
    assert settings["hand_filed"] == 1


async def test_i_dont_know_counts_the_same_way_in_all_three(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    bakery = next(q for q in await questions.build_questions(db_session) if q["party"] == "Bakkerij Jansen")

    assert await questions.close(db_session, bakery["id"], "dont_know")

    strip = await questions.strip(db_session)
    settings = await sorting_overview(db_session)
    # Waiting nowhere any more: the pill offers two questions, the bell counts two, and Settings
    # no longer counts the bakery's four rows.
    assert strip["questions"] == strip["open_with_impact"] == 2
    assert settings["waiting"] == 3
    # And sorted nowhere: Balance filed none of the four, so the pill's share and Settings' sentence
    # both stay at 7 of 14. Settings used to count them as sorted, 11 of 14.
    assert (settings["sorted_by_balance"], settings["transactions"]) == (7, 14)
    assert strip["share"] == pytest.approx(7 / 14)


async def test_whatever_the_tally_says_all_three_say(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """None of the three counts on its own: over their routes, each says the tally's figure."""
    await _ledger(db_session)
    monkeypatch.setattr(
        questions,
        "tally",
        lambda *_args: {"transactions": 90, "sorted_by_balance": 40, "questions": 27, "waiting": 31},
    )

    strip = (await client.get("/api/v1/questions/strip")).json()
    settings = (await client.get("/api/v1/categorization/metrics")).json()["overview"]

    # The pill: the first twenty of the questions, and the share of its ring.
    assert strip["state"] == "begin" and strip["questions"] == 20
    assert strip["share"] == pytest.approx(40 / 90)
    # The bell.
    assert strip["open_with_impact"] == 27
    # Settings.
    assert (settings["transactions"], settings["sorted_by_balance"], settings["waiting"]) == (90, 40, 31)


async def test_a_counter_booking_freed_by_unlinking_is_asked_again(client: AsyncClient, db_session: AsyncSession) -> None:
    """Two rows the reader linked by hand (#1075) both carry the override and the lock. Taking the
    mark off one freed the other into Uncategorized still locked, and the question screen passes over
    the reader's own rows: nothing asked about it again."""
    db_session.add_all(
        [
            Account(id="acc_1586_cur", iban="NL00TALY0000015861", name="Current", balance=1000.0, currency="EUR",
                    is_active=True, is_manual=False),
            Account(id="acc_1586_sav", iban="NL00TALY0000015862", name="Savings", balance=1000.0, currency="EUR",
                    is_active=True, is_manual=False),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(id="leg_out", account_id="acc_1586_cur", booking_date=date(2026, 7, 10),
                        value_date=date(2026, 7, 10), amount=-250.0, currency="EUR", counterparty_name="Someone",
                        description="Row out", is_internal_transfer=False, is_manual_override=False),
            Transaction(id="leg_in", account_id="acc_1586_sav", booking_date=date(2026, 7, 15),
                        value_date=date(2026, 7, 15), amount=250.0, currency="EUR", counterparty_name="Someone else",
                        description="Row in", is_internal_transfer=False, is_manual_override=False),
        ]
    )
    await db_session.commit()
    linked = await client.post("/api/v1/transactions/leg_out/transfer-partner", json={"partner_id": "leg_in"})
    assert linked.status_code == 200, linked.text

    # The reader takes the mark off the incoming leg; the outgoing one is its counter-booking.
    response = await client.patch("/api/v1/transactions/leg_in", json={"is_internal_transfer": False})
    assert response.status_code == 200, response.text

    db_session.expire_all()
    freed = await db_session.get(Transaction, "leg_out")
    assert freed is not None
    assert freed.is_internal_transfer is False and freed.matched_transfer_id is None
    assert freed.is_manual_override is False and freed.is_locked_by_user is False, "handed back to the engine"
    assert freed.category_id == CAT_UNCATEGORIZED, "which could not place it"
    asked = {row_id for q in await questions.build_questions(db_session) for row_id in q["row_ids"]}
    assert "leg_out" in asked
    # And the leg the reader touched (#1742): it keeps the override, the refusal the matcher reads,
    # but not the lock, so it is asked too instead of waiting in Uncategorized unasked.
    assert "leg_in" in asked
