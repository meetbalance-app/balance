"""#2953, #2962 — a loan payment the data cannot tell from an extra repayment is asked about, and the
reader's answer settles it.

WHAT WAS WRONG. An instalment paid at its price a week early by hand, a rate reset the mandate
collected three days early, one paid by hand on the Friday before a Sunday due day, and May's paid on
1 May after April's came on the 16th, all read as an extra: the instalment stayed set aside for up to a
quarter of a step although it was paid. A payment of a reset's size read as an extra set the next
instalment aside at that size. The data carries no signal that settles either, so the safe side was
kept and nothing could correct it.

WHAT HOLDS NOW. The safe side stays the reading without an answer, and Safe to spend's instalment
names the payment in doubt, so the reader can say what it was (`PUT
/dashboard/recurring/loan-payments/{id}`). An instalment pays the plan's next step on its due day; an
extra is no payment of the plan at all.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reader_preference import ReaderPreference
from app.models.transaction import Transaction
from app.services.recurring_expenses import LOAN_PAYMENT_MARKS_KEY, loan_payment_marks
from tests.test_loan_extra_repayment_keeps_the_instalment import _at, _ledger, _monthly, _readers

pytestmark = pytest.mark.asyncio

_JUNE = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 12)]


async def _mark(client: AsyncClient, tx_id: str, mark: str | None) -> None:
    response = await client.put(f"/api/v1/dashboard/recurring/loan-payments/{tx_id}", json={"mark": mark})
    assert response.status_code == 200, response.text
    assert response.json() == {"mark": mark}


async def _asked(client: AsyncClient) -> list[dict | None]:
    return [bill["payment_in_doubt"] for bill in (await client.get("/api/v1/dashboard/safe-to-spend")).json()["bills"]]


_EARLY = [
    pytest.param(
        _JUNE + [(date(2026, 6, 21), 500.0)], True, date(2026, 6, 22), [("2026-06-28", 500.0)],
        date(2026, 7, 1), [("2026-07-28", 500.0)], id="at-its-price-by-hand-a-week-early",
    ),
    pytest.param(
        [(d, 1000.0) for d in _monthly(28, date(2025, 5, 1), 12)] + [(date(2026, 5, 25), 1100.0)], False,
        date(2026, 5, 26), [("2026-05-28", 1000.0)], date(2026, 6, 1), [("2026-06-28", 1100.0)],
        id="a-reset-by-the-mandate-three-days-early",
    ),
    pytest.param(
        _JUNE + [(date(2026, 6, 26), 550.0)], True, date(2026, 6, 27), [("2026-06-28", 500.0)],
        date(2026, 7, 1), [("2026-07-28", 550.0)], id="a-reset-by-hand-on-the-friday",
    ),
    pytest.param(
        [(d, 500.0) for d in _monthly(1, date(2025, 4, 1), 12)] + [(date(2026, 4, 16), 500.0), (date(2026, 5, 1), 500.0)],
        True, date(2026, 5, 2), [("2026-05-16", 500.0)], date(2026, 6, 2), [("2026-06-01", 500.0)],
        id="a-late-april-then-may-on-its-day",
    ),
]


@pytest.mark.parametrize(("payments", "all_by_hand", "today", "bills_then", "later", "bills_later"), _EARLY)
async def test_a_payment_the_reader_calls_the_instalment_pays_it(
    client: AsyncClient,
    db_session: AsyncSession,
    payments: list[tuple[date, float]],
    all_by_hand: bool,
    today: date,
    bills_then: list[tuple[str, float]],
    later: date,
    bills_later: list[tuple[str, float]],
) -> None:
    """#2953 items 1-3, #2962 (a late April, then May's on time): read as an extra, the instalment stays
    set aside and its row asks about the payment; called the instalment, nothing is set aside for the
    step it paid, and the next one is set aside once, on the plan's day, at the price it paid."""
    newest = f"xr_loan_{len(payments) - 1}"
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments) if all_by_hand else ())
        bills, _projected, _copilot = await _readers(client, db_session, today)
        assert bills == bills_then
        asked = await _asked(client)
        assert asked[0] is not None and asked[0]["transaction_id"] == newest
        assert asked[0]["booking_date"] == payments[-1][0].isoformat()
        assert asked[0]["amount"] == payments[-1][1]

        await _mark(client, newest, "instalment")
        bills, projected, copilot = await _readers(client, db_session, today)
        assert bills == []
        assert projected == 3000.0
        assert copilot == 0.0
        assert await _asked(client) == []
    with time_machine.travel(_at(later), tick=False):
        bills, _projected, copilot = await _readers(client, db_session, later)
        assert bills == bills_later
        assert copilot == sum(amount for _day, amount in bills_later)
        assert await _asked(client) == [None]


async def test_a_payment_the_reader_calls_an_extra_leaves_the_reading_without_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Called an extra, the instalment stays set aside once and nothing is asked any more."""
    payments = _JUNE + [(date(2026, 6, 21), 500.0)]
    today = date(2026, 6, 22)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        await _mark(client, "xr_loan_12", "extra")
        bills, _projected, copilot = await _readers(client, db_session, today)
        assert bills == [("2026-06-28", 500.0)]
        assert copilot == 500.0
        assert await _asked(client) == [None]

        # Taken back: read and asked about again.
        await _mark(client, "xr_loan_12", None)
        bills, _projected, _copilot = await _readers(client, db_session, today)
        assert bills == [("2026-06-28", 500.0)]
        assert (await _asked(client))[0]["transaction_id"] == "xr_loan_12"


async def test_a_reset_sized_extra_set_aside_at_its_size_is_asked_about(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Review of #2975: 800 by hand on Friday 26 June, then 450 by hand on 3 July, sets 28 July aside at
    800 (the 800 may have been a reset). The row asks about the 800; called an extra, 28 July is set
    aside at the plan's 500."""
    payments = _JUNE + [(date(2026, 6, 26), 800.0), (date(2026, 7, 3), 450.0)]
    today = date(2026, 7, 4)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, _copilot = await _readers(client, db_session, today)
        assert bills == [("2026-07-28", 800.0)]
        assert (await _asked(client))[0]["transaction_id"] == "xr_loan_12"

        await _mark(client, "xr_loan_12", "extra")
        bills, projected, copilot = await _readers(client, db_session, today)
        assert bills == [("2026-07-28", 500.0)]
        assert projected == 2500.0
        assert copilot == 500.0
        assert await _asked(client) == [None]


async def test_monthly_extras_called_extras_stay_a_bill_of_their_own(client: AsyncClient, db_session: AsyncSession) -> None:
    """#2962: 750 by hand on the 3rd of April, May and June beside a 500 instalment on the 28th make a bill
    of their own, set aside on 3 July: the reader may keep paying it. A mark acts in the loan's reading and
    takes no payment out of the detection, so called extras they stay that bill (the safe side), and the
    instalment on the 28th is set aside once."""
    payments = [(d, 500.0) for d in _monthly(28, date(2025, 6, 1), 13)] + [
        (d, 750.0) for d in _monthly(3, date(2026, 4, 1), 3)
    ]
    today = date(2026, 7, 1)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        bills, _projected, _copilot = await _readers(client, db_session, today)
        assert bills == [("2026-07-03", 750.0), ("2026-07-28", 500.0)]
        for i in (13, 14, 15):
            await _mark(client, f"xr_loan_{i}", "extra")
        bills, _projected, copilot = await _readers(client, db_session, today)
        assert bills == [("2026-07-03", 750.0), ("2026-07-28", 500.0)]
        assert copilot == 1250.0


async def test_an_extra_on_a_short_loan_keeps_the_loan(client: AsyncClient, db_session: AsyncSession) -> None:
    """Review: 500 on 28 March and 28 April, then 500 by hand on 21 May, called an extra: 28 May stays set
    aside. Taken out before the grouping, the extra left two payments and the loan was detected nowhere."""
    payments = [(date(2026, 3, 28), 500.0), (date(2026, 4, 28), 500.0), (date(2026, 5, 21), 500.0)]
    today = date(2026, 5, 22)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=(date(2026, 5, 21),))
        before, _projected, _copilot = await _readers(client, db_session, today)
        await _mark(client, "xr_loan_2", "extra")
        bills, projected, _copilot = await _readers(client, db_session, today)
    assert before == [("2026-05-28", 500.0)]
    assert bills == [("2026-05-28", 500.0)]
    assert projected == 2500.0


@pytest.mark.parametrize(
    ("then", "all_by_hand", "amount"),
    [
        (date(2026, 6, 28), False, 500.0),
        (date(2026, 6, 28), True, 500.0),
        (date(2026, 7, 3), False, 500.0),
        (date(2026, 7, 6), True, 500.0),
        (date(2026, 6, 28), True, 550.0),
        (date(2026, 6, 28), True, 800.0),
    ],
    ids=[
        "the-mandate-on-its-day", "by-hand-on-its-day", "the-mandate-five-days-late", "by-hand-eight-days-late",
        "a-reset-by-hand", "a-larger-reset-by-hand",
    ],
)
async def test_a_later_payment_of_the_step_overtakes_a_mark(
    client: AsyncClient, db_session: AsyncSession, then: date, all_by_hand: bool, amount: float
) -> None:
    """Review: 500 by hand on 21 June called the instalment, then June's 500 comes all the same (by the
    mandate or by hand, on its day or late). That payment is June's instalment; 28 July stays set aside,
    also after the reader calls it the instalment too: two answers never pay one step twice."""
    payments = _JUNE + [(date(2026, 6, 21), 500.0), (then, amount)]
    today = date(2026, 7, 10)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(
            db_session, payments, by_hand=tuple(d for d, _ in payments) if all_by_hand else (date(2026, 6, 21),)
        )
        unmarked = await _readers(client, db_session, today)
        assert unmarked[2] == 500.0
        # Overtaken, the first mark reads as no mark at all.
        await _mark(client, "xr_loan_12", "instalment")
        assert await _readers(client, db_session, today) == unmarked
        # The second answer pays June with the later payment: July's instalment stays set aside.
        await _mark(client, "xr_loan_13", "instalment")
        bills, projected, copilot = await _readers(client, db_session, today)
        assert bills == [("2026-07-28", 500.0)]
        assert projected == 2500.0
        assert copilot == 500.0


async def test_an_extra_far_off_the_price_is_not_asked_about(client: AsyncClient, db_session: AsyncSession) -> None:
    """An extra of three instalments can be no instalment: the instalment stays set aside, unasked."""
    payments = _JUNE + [(date(2026, 6, 3), 1500.0)]
    today = date(2026, 6, 5)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments)
        bills, _projected, _copilot = await _readers(client, db_session, today)
        assert bills == [("2026-06-28", 500.0)]
        assert await _asked(client) == [None]


async def test_the_mark_endpoint_takes_only_a_payment_and_drops_gone_ones(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A mark is written for a payment only; an unknown mark is refused; marks on rows that are gone go."""
    await _ledger(db_session, _JUNE[:3])
    db_session.add(ReaderPreference(key=LOAN_PAYMENT_MARKS_KEY, value=json.dumps({"gone": "extra", "xr_loan_0": "odd"})))
    db_session.add(Transaction(id="xr_credit", account_id="acc_xr_cur", booking_date=date(2025, 7, 1),
                               amount=10.0, currency="EUR", is_internal_transfer=False))
    await db_session.commit()

    assert (await client.put("/api/v1/dashboard/recurring/loan-payments/nope", json={"mark": "extra"})).status_code == 404
    assert (await client.put("/api/v1/dashboard/recurring/loan-payments/xr_credit", json={"mark": "extra"})).status_code == 404
    assert (await client.put("/api/v1/dashboard/recurring/loan-payments/xr_loan_1", json={"mark": "maybe"})).status_code == 422
    assert await loan_payment_marks(db_session) == {"gone": "extra"}

    await _mark(client, "xr_loan_1", "instalment")
    db_session.expire_all()
    assert await loan_payment_marks(db_session) == {"xr_loan_1": "instalment"}
    await _mark(client, "xr_loan_1", None)
    db_session.expire_all()
    assert await loan_payment_marks(db_session) == {}


@pytest.mark.parametrize(
    "value", ["not json", "[1, 2]", json.dumps({"xr_loan_12": True}), "[" * 30000 + "]" * 30000]
)
async def test_a_value_the_server_cannot_read_is_no_mark(
    client: AsyncClient, db_session: AsyncSession, value: str
) -> None:
    """The preference can also be written whole; whatever it holds that is no mark changes no reading."""
    payments = _JUNE + [(date(2026, 6, 21), 500.0)]
    today = date(2026, 6, 22)
    with time_machine.travel(_at(today), tick=False):
        await _ledger(db_session, payments, by_hand=tuple(d for d, _ in payments))
        db_session.add(ReaderPreference(key=LOAN_PAYMENT_MARKS_KEY, value=value))
        await db_session.commit()
        bills, _projected, _copilot = await _readers(client, db_session, today)
    assert bills == [("2026-06-28", 500.0)]
