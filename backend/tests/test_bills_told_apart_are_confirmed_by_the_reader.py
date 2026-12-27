"""#2991, flaw 1 — bills told apart under one payee that may be one plan read twice are asked about.

WHAT WAS WRONG. A plan whose day walks over the month (every four weeks, or after a rise, a cut or a
purchase beside it) is cut into bills on days of their own, and Safe to spend set each aside: 67.48 and
29.99 for one plan of 67.48. Six review rounds showed that no rule on dates and amounts tells such a
plan from a real second bill to the same payee; every rule that merged dropped a real bill somewhere.

WHAT HOLDS NOW (the owner, 22 November 2026: the user confirms a detected duplicate before it is
merged). Nothing is merged or dropped on a guess. The group is marked ``suspected`` and every bill stays
set aside as before, the safe side, while Safe to spend's first row of the payee asks. "Same bill"
sets aside the one bill that sets the most aside, never two; "different bills" keeps both; null asks
again. The answer holds only for the bills it was given about: a bill that comes or goes asks again.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.reader_preference import ReaderPreference
from app.services.recurring_expenses import (
    DUPLICATE_CHOICES_KEY,
    bills_due,
    bills_told_apart,
    detect_recurring_expenses,
    duplicate_choices,
    duplicate_streams,
    invalidate_recurring_cache,
    projected_bill,
    with_duplicate_choice,
)
from tests.test_engine import _account, _txn
from tests.test_loan_extra_repayment_keeps_the_instalment import _at, _readers

pytestmark = pytest.mark.asyncio

# One plan of 29.99 every four weeks from 5 May 2025 that rose to 67.48 on 6 April 2026, with a cut and
# a purchase beside it: read as two bills, 67.48 and 29.99.
_WALKS = "NL11PLAN2991101"
_WALKING = [(date(2025, 5, 5) + timedelta(days=28 * n), "29.99") for n in range(12)] + [
    (date(2026, 4, 6), "67.48"), (date(2026, 4, 20), "22.49"), (date(2026, 4, 27), "12.00"),
]
# Two real bills: 7.99 on the 5th for a year, and since February a second plan of 12.99 on the 25th.
_TWO = "NL11PLAN2991102"
_TWO_BILLS = (
    [(date(2025, m, 5), "7.99") for m in range(5, 13)]
    + [(date(2026, m, 5), "7.99") for m in range(1, 5)]
    + [(date(2026, 2, 25), "12.99"), (date(2026, 3, 25), "12.99"), (date(2026, 4, 24), "12.99")]
)
_ONE = "NL11PLAN2991103"
_ONE_BILL = [(date(2025, m, 12), "9.99") for m in range(5, 13)] + [(date(2026, m, 12), "9.99") for m in range(1, 5)]

_TODAY = date(2026, 4, 28)


async def _series(db: AsyncSession, tag: str, iban: str, rows: list[tuple[date, str]]) -> None:
    account = _account(f"acc_2991c_{tag}", f"NL00TEST2991C{tag}")
    db.add(account)
    await db.flush()
    for i, (booked, amount) in enumerate(rows):
        db.add(_txn(
            f"{tag}_2991c_{i}", account.id, amount=-float(amount), booking_date=booked,
            counterparty_iban=iban, counterparty_name="Netflix",
        ))
    await db.flush()


async def _group(db: AsyncSession, iban: str, today: date = _TODAY):
    invalidate_recurring_cache()
    found = [g for g in await detect_recurring_expenses(db, reference=today, active_only=True) if g.key_value == iban]
    assert len(found) == 1
    return found[0]


def _due(group, today: date, until: date) -> list[tuple[date, Decimal]]:
    out = []
    for bill, day in bills_due(group, today=today, until=until):
        price = projected_bill(bill, has_profile=False)
        assert price is not None
        out.append((day, price.amount))
    return sorted(out)


async def _answer(client: AsyncClient, group, choice: str | None, streams: str | None = None) -> None:
    body = {"key_kind": group.key_kind, "key_value": group.key_value,
            "streams": streams or duplicate_streams(group), "choice": choice}
    response = await client.put("/api/v1/dashboard/recurring/duplicates", json=body)
    assert response.status_code == 200, response.text
    assert response.json() == body


_BOTH = [
    (date(2026, 5, 4), Decimal("67.48")), (date(2026, 5, 25), Decimal("29.99")),
    (date(2026, 6, 1), Decimal("67.48")), (date(2026, 6, 22), Decimal("29.99")), (date(2026, 6, 29), Decimal("67.48")),
]
_ONCE = [(date(2026, 5, 4), Decimal("67.48")), (date(2026, 6, 1), Decimal("67.48")), (date(2026, 6, 29), Decimal("67.48"))]


async def test_a_suspected_duplicate_is_marked_and_each_bill_stays_set_aside(db_session: AsyncSession) -> None:
    """Detection: two bills under one payee are suspected, and nothing is merged or dropped on the guess."""
    await _series(db_session, "a", _WALKS, _WALKING)
    group = await _group(db_session, _WALKS)
    assert group.duplicate == "suspected"
    assert len(bills_told_apart(group)) == 2
    assert _due(group, _TODAY, date(2026, 6, 30)) == _BOTH


async def test_one_bill_is_no_question(db_session: AsyncSession) -> None:
    await _series(db_session, "o", _ONE, _ONE_BILL)
    group = await _group(db_session, _ONE)
    assert group.duplicate is None
    assert _due(group, _TODAY, date(2026, 5, 31)) == [(date(2026, 5, 12), Decimal("9.99"))]


async def test_same_bill_sets_it_aside_once_and_undo_sets_both_aside_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _series(db_session, "s", _WALKS, _WALKING)
    group = await _group(db_session, _WALKS)

    await _answer(client, group, "same")
    merged = await _group(db_session, _WALKS)
    assert merged.duplicate == "same"
    # The one bill that sets the most aside, every four weeks at 67.48: never 67.48 and 29.99 beside it.
    assert _due(merged, _TODAY, date(2026, 6, 30)) == _ONCE

    await _answer(client, group, None)
    again = await _group(db_session, _WALKS)
    assert again.duplicate == "suspected"
    assert _due(again, _TODAY, date(2026, 6, 30)) == _BOTH


async def test_different_bills_keep_both(client: AsyncClient, db_session: AsyncSession) -> None:
    await _series(db_session, "d", _TWO, _TWO_BILLS)
    group = await _group(db_session, _TWO)
    assert group.duplicate == "suspected"
    both = [(date(2026, 5, 5), Decimal("7.99")), (date(2026, 5, 25), Decimal("12.99"))]
    assert _due(group, _TODAY, date(2026, 5, 31)) == both

    await _answer(client, group, "separate")
    kept = await _group(db_session, _TWO)
    assert kept.duplicate == "separate"
    assert _due(kept, _TODAY, date(2026, 5, 31)) == both


async def test_same_bill_never_sets_aside_less_than_its_dearest_bill(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Called one by mistake, two real bills still keep the dearer of them set aside, never the cheaper."""
    await _series(db_session, "m", _TWO, _TWO_BILLS)
    group = await _group(db_session, _TWO)
    await _answer(client, group, "same")
    assert _due(await _group(db_session, _TWO), _TODAY, date(2026, 5, 31)) == [(date(2026, 5, 25), Decimal("12.99"))]


async def test_an_answer_about_other_bills_asks_again(client: AsyncClient, db_session: AsyncSession) -> None:
    """A bill that came or went since the answer: the answer is not about these bills, so each is set aside."""
    await _series(db_session, "x", _WALKS, _WALKING)
    group = await _group(db_session, _WALKS)
    await _answer(client, group, "same", streams="monthly:4:0::6748,monthly:20:0::2249,monthly:27:0::1200")
    stale = await _group(db_session, _WALKS)
    assert stale.duplicate == "suspected"
    assert _due(stale, _TODAY, date(2026, 6, 30)) == _BOTH


async def test_the_answer_is_stored_for_later_runs_and_another_payees_stays(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _series(db_session, "l", _WALKS, _WALKING)
    await _series(db_session, "k", _TWO, _TWO_BILLS)
    walks, two = await _group(db_session, _WALKS), await _group(db_session, _TWO)
    await _answer(client, walks, "same")
    await _answer(client, two, "separate")
    await _answer(client, two, "separate")

    stored = json.loads((await db_session.get(ReaderPreference, DUPLICATE_CHOICES_KEY)).value)
    assert sorted(entry[1] for entry in stored) == [_WALKS, _TWO]
    answers = await duplicate_choices(db_session)
    assert {key: answer[:2] for key, answer in answers.items()} == {
        ("iban", _WALKS): (duplicate_streams(walks), "same"),
        ("iban", _TWO): (duplicate_streams(two), "separate"),
    }
    # A later day reads the same answer.
    later = await _group(db_session, _WALKS, date(2026, 5, 1))
    assert later.duplicate == "same"


@pytest.mark.parametrize(
    "raw",
    [
        "not json", '{"a": 1}', '[["iban", "x", "s"]]', '[["iban", "x", "s", "same"]]',
        '[["iban", "x", "s", "merge", "2026-04-28"]]', '[["iban", 1, "s", "same", "2026-04-28"]]',
        '[["iban", "x", "s", "same", "not a day"]]', "[" * 5000,
    ],
)
async def test_a_value_that_is_no_answer_is_ignored(db_session: AsyncSession, raw: str) -> None:
    db_session.add(ReaderPreference(key=DUPLICATE_CHOICES_KEY, value=raw))
    await db_session.flush()
    assert await duplicate_choices(db_session) == {}


async def test_a_choice_outside_the_two_is_refused(client: AsyncClient) -> None:
    body = {"key_kind": "iban", "key_value": _WALKS, "streams": "monthly:0:0:", "choice": "merge"}
    response = await client.put("/api/v1/dashboard/recurring/duplicates", json=body)
    assert response.status_code == 422


async def test_same_bill_marks_the_whole_read_as_one_too(db_session: AsyncSession) -> None:
    """Safe to spend weighs a ranked group's days reading beside it (#2664): called one, that reading
    answers as one bill as well, so neither of the two sets two bills aside."""
    await _series(db_session, "r", _WALKS, _WALKING)
    group = await _group(db_session, _WALKS)
    leaf = bills_told_apart(group)[0]
    whole = replace(group, duplicate=None)
    ranked = replace(group, duplicate=None, ranked=True, as_one=whole)
    answers = {(group.key_kind, group.key_value): (duplicate_streams(group), "same", _TODAY)}

    marked = with_duplicate_choice(ranked, answers)
    assert marked.duplicate == "same"
    assert marked.as_one is not None and marked.as_one.duplicate == "same"
    assert _due(marked.as_one, _TODAY, date(2026, 6, 30)) == _ONCE
    # A bill of one is left as it is.
    assert with_duplicate_choice(leaf, answers) is leaf


async def test_safe_to_spend_asks_on_the_payees_first_row_and_reads_the_answer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    today = date(2026, 5, 1)
    with time_machine.travel(_at(today), tick=False):
        await _series(db_session, "t", _WALKS, _WALKING)
        invalidate_recurring_cache()
        bills = (await client.get("/api/v1/dashboard/safe-to-spend")).json()["bills"]
        assert [(b["expected_date"], b["amount"]) for b in bills] == [("2026-05-04", 67.48), ("2026-05-25", 29.99)]
        asked = [b["duplicate"] for b in bills]
        assert asked[1] is None
        assert asked[0] is not None and asked[0]["state"] == "suspected"
        assert asked[0]["key_value"] == _WALKS
        _bills, _projected, copilot = await _readers(client, db_session, today)
        assert copilot == 97.47

        response = await client.put("/api/v1/dashboard/recurring/duplicates", json={
            "key_kind": asked[0]["key_kind"], "key_value": asked[0]["key_value"],
            "streams": asked[0]["streams"], "choice": "same",
        })
        assert response.status_code == 200, response.text
        bills = (await client.get("/api/v1/dashboard/safe-to-spend")).json()["bills"]
        assert [(b["expected_date"], b["amount"]) for b in bills] == [("2026-05-04", 67.48)]
        assert bills[0]["duplicate"]["state"] == "same"
        # Every reader that sets the bill aside reads the answer: the copilot's bills too.
        _bills, _projected, copilot = await _readers(client, db_session, today)
        assert copilot == 67.48


# Review of #2991: the walking plan is called one bill on 28 April, rightly; from 12 August a real second
# plan of 15.99 every four weeks starts at the same payee. A walking plan's bills have no day and no step,
# so the bills' shape alone stayed the same, and the old answer set 67.48 aside where 83.47 is due.
_PLAN = [(date(2026, 5, 4) + timedelta(days=28 * n), "67.48") for n in range(12)]
_SECOND = [(date(2026, 8, 12) + timedelta(days=28 * n), "15.99") for n in range(8)]


@pytest.mark.parametrize("today", [date(2026, 9, 1), date(2026, 9, 4), date(2026, 10, 2)])
async def test_a_bill_that_starts_after_the_answer_is_set_aside_and_asked_about(
    client: AsyncClient, db_session: AsyncSession, today: date
) -> None:
    await _series(db_session, "n", _WALKS, _WALKING)
    with time_machine.travel(_at(_TODAY), tick=False):
        await _answer(client, await _group(db_session, _WALKS), "same")
    await _series(db_session, "np", _WALKS, [row for row in _PLAN if row[0] < today])
    await _series(db_session, "ns", _WALKS, [row for row in _SECOND if row[0] < today])
    group = await _group(db_session, _WALKS, today)
    end = date(today.year + today.month // 12, today.month % 12 + 1, 1) - timedelta(days=1)
    due = sum((amount for _day, amount in _due(group, today, end)), Decimal(0))
    truth = sum((Decimal(amount) for day, amount in _PLAN + _SECOND if today <= day <= end), Decimal(0))
    assert group.duplicate == "suspected"
    assert due >= truth


@pytest.mark.parametrize("today", [date(2026, 6, 2), date(2026, 9, 1), date(2026, 10, 2)])
async def test_the_plan_going_on_alone_keeps_its_answer(
    client: AsyncClient, db_session: AsyncSession, today: date
) -> None:
    """The plan called one bill goes on paying 67.48 every four weeks: the answer stands, once a step, and
    never sets aside less than the plan's own bills."""
    await _series(db_session, "g", _WALKS, _WALKING)
    with time_machine.travel(_at(_TODAY), tick=False):
        await _answer(client, await _group(db_session, _WALKS), "same")
    await _series(db_session, "gp", _WALKS, [row for row in _PLAN if row[0] < today])
    group = await _group(db_session, _WALKS, today)
    end = date(today.year + today.month // 12, today.month % 12 + 1, 1) - timedelta(days=1)
    due = _due(group, today, end)
    if today == date(2026, 6, 2):
        # Two payments of the plan since the answer, one per four weeks: it stands, once a step.
        assert group.duplicate == "same"
        assert due == [(date(2026, 6, 29), Decimal("67.48"))]
    else:
        # Later the 29.99 reading stops and one bill is left: no question, the plan set aside.
        assert group.duplicate is None
    truth = [(day, Decimal(amount)) for day, amount in _PLAN if today <= day <= end]
    assert sum((a for _d, a in due), Decimal(0)) >= sum((a for _d, a in truth), Decimal(0))


async def test_an_answer_is_about_the_prices_it_was_given_at(client: AsyncClient, db_session: AsyncSession) -> None:
    """A price that moved is another reading of the bills: asked again, each set aside meanwhile."""
    await _series(db_session, "q", _WALKS, _WALKING)
    group = await _group(db_session, _WALKS)
    streams = duplicate_streams(group)
    assert "6748" in streams and "2999" in streams
    await _answer(client, group, "same", streams=streams.replace("2999", "3499"))
    stale = await _group(db_session, _WALKS)
    assert stale.duplicate == "suspected"
    assert _due(stale, _TODAY, date(2026, 6, 30)) == _BOTH
