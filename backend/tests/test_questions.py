"""The question screen (#1310): one question per counterparty, ranked by rows, with numbers that are
computed and a round that says the measured share at the end — not the promised one.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import today_local
from app.models.category import Category
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services import model_answers, questions
from app.services.categorization import apply_categorization
from app.services.category_memory import question_key


def _tx(id_: str, name: str, *, amount: float = -5.0, code: str | None = None, day: date | None = None,
        description: str | None = None, **extra: object) -> Transaction:
    return Transaction(
        id=id_,
        account_id=None,
        booking_date=day or date(2026, 5, 1),
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        description=description,
        raw_payload={"bank_transaction_code": {"description": code}} if code else None,
        **extra,
    )


async def _ledger(db: AsyncSession) -> list[Transaction]:
    """Four bakery payments the cut holds back (a code outside it), one unknown shop, two rows a
    rule files, and one the reader filed by hand."""
    db.add(Rule(pattern=r"albert heijn", match_field="counterparty_name", category_id="cat_groceries", priority=1))
    rows = [
        *[_tx(f"bak{i}", "Bakkerij Jansen", code="SEPA IDEAL TRANSFERS") for i in range(4)],
        _tx("unknown", "Zzyzx Trading"),
        _tx("ah1", "Albert Heijn 1234"),
        _tx("ah2", "Albert Heijn 1234"),
        _tx("hand", "Kado Winkel", is_manual_override=True, category_id="cat_shopping"),
    ]
    db.add_all(rows)
    await db.flush()
    await apply_categorization(db, [r for r in rows if not r.is_manual_override])
    await db.commit()
    return rows


@pytest.mark.asyncio
async def test_one_question_per_counterparty_ranked_by_rows_with_the_engines_guess(db_session: AsyncSession) -> None:
    await _ledger(db_session)

    view = await questions.overview(db_session)

    first = view["questions"][0]
    assert first["party"] == "Bakkerij Jansen"
    assert first["rows"] == 4
    assert first["candidates"][0] == "cat_groceries"  # the held guess is the proposal
    assert len(first["candidates"]) == 3  # and two more, never an empty row (her brief, 25 Sep)
    assert first["certain"] is False  # without the model there are only doubt questions
    assert first["reason"]["source"] == "engine"
    assert money_number(first["amount_total"]) == 20.0
    # 8 rows; the one filed by hand is the reader's, not Balance's (#1338) -> two by the rule of 7
    assert view["share"] == pytest.approx(2 / 7)


@pytest.mark.asyncio
async def test_the_round_promises_what_its_questions_cover_and_ends_on_the_measured_share(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)

    strip = await questions.strip(db_session)
    assert strip["state"] == "begin"
    assert strip["questions"] == 1  # only the bakery has more than one row
    # Answering the bakery files its four rows by hand: they leave the base, 2 of the 3 left (#1338).
    assert strip["goal"] == pytest.approx(2 / 3)

    started = await questions.start_round(db_session)
    assert started["round"]["size"] == 1
    assert (await questions.strip(db_session))["state"] == "resume"

    # "I don't know" closes the only question: the round is over, and the share is measured —
    # 2/7, not the 2/3 it promised: the four rows stay unfiled and stay Balance's to file.
    qid = started["round"]["ids"][0]
    assert await questions.close(db_session, qid, "dont_know")
    done = await questions.strip(db_session)
    assert done["state"] == "done"
    assert done["share"] == pytest.approx(2 / 7)

    await questions.strip_seen(db_session)
    assert (await questions.strip(db_session))["state"] == "none"


@pytest.mark.asyncio
async def test_a_later_from_before_the_pill_no_longer_hides_it(db_session: AsyncSession) -> None:
    """The pill has no cross (the designer's brief of 23 September 2026): it is there while there
    is something to ask, and a "Later" stored by the strip it replaced does not keep it away."""
    await _ledger(db_session)
    state = await questions.load_state(db_session)
    state["strip_dismissed"] = {
        "at": "2026-09-20T08:00:00+00:00",
        "ids": [q["id"] for q in await questions.build_questions(db_session)],
    }
    await questions.save_state(db_session, state)

    assert (await questions.strip(db_session))["state"] == "begin"


@pytest.mark.asyncio
async def test_i_dont_know_does_not_come_back_and_undo_brings_it_back(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    qid = (await questions.overview(db_session))["questions"][0]["id"]

    assert await questions.close(db_session, qid, "dont_know")
    assert qid not in {q["id"] for q in (await questions.overview(db_session))["questions"]}

    assert await questions.reopen(db_session, qid)
    assert qid in {q["id"] for q in (await questions.overview(db_session))["questions"]}


@pytest.mark.asyncio
async def test_a_certain_model_answer_is_one_proposal_with_its_own_reason(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _ledger(db_session)
    key = question_key(None, "Zzyzx Trading")
    monkeypatch.setattr(get_settings(), "CATEGORY_PROPOSALS_ENABLED", True)
    monkeypatch.setattr(model_answers, "load_answers", lambda: {
        key: {"category_id": "cat_shopping", "certainty": "certain", "alternatives": [], "reason": "Een groothandel."}
    })

    zzyzx = next(q for q in (await questions.overview(db_session))["questions"] if q["party"] == "Zzyzx Trading")

    assert zzyzx["certain"] is True
    assert zzyzx["candidates"][0] == "cat_shopping"  # the model's proposal goes first
    assert len(zzyzx["candidates"]) == 3
    assert zzyzx["reason"] == {"source": "model", "text": "Een groothandel."}


@pytest.mark.asyncio
async def test_the_same_amount_to_a_person_every_month_is_a_pattern(db_session: AsyncSession) -> None:
    # The card's bars are the twelve months ending with today's, so the payments sit in the three
    # months before this one: on fixed 2026 dates they left that window a year later and read empty.
    month = today_local().replace(day=1)
    days: list[date] = []
    for _ in range(3):
        month = (month - timedelta(days=1)).replace(day=1)
        days.append(month.replace(day=5))
    rows = [_tx(f"p{i}", "J. Pouw", amount=-25.0, day=day) for i, day in enumerate(days)]
    db_session.add_all(rows)
    await db_session.flush()
    await apply_categorization(db_session, rows)
    await db_session.commit()

    pattern = next(q for q in (await questions.overview(db_session))["questions"] if q["kind"] == "pattern")

    assert pattern["pattern"]["count"] == 3
    assert money_number(pattern["pattern"]["amount"]) == 25.0
    assert sum(pattern["pattern"]["months"]) == 3


@pytest.mark.asyncio
async def test_a_business_with_a_persons_name_in_it_is_not_a_standing_payment_to_a_person(
    db_session: AsyncSession,
) -> None:
    # Since #1468 the pseudonymiser codes each name on its own, so this line now has a coded name
    # in it; the pattern still asks only about a person, and an estate agent's practice is not one.
    rows = [_tx(f"k{i}", "Makelaar M. Klap", amount=-25.0, day=date(2026, 3 + i, 5)) for i in range(3)]
    db_session.add_all(rows)
    await db_session.flush()
    await apply_categorization(db_session, rows)
    await db_session.commit()

    question = next(q for q in (await questions.overview(db_session))["questions"] if q["party"] == "Makelaar M. Klap")
    assert question["kind"] == "category"


@pytest.mark.asyncio
async def test_card_payments_abroad_close_together_are_a_trip_that_can_be_declined(db_session: AsyncSession) -> None:
    start = date(2026, 5, 12)
    db_session.add_all(
        [
            _tx(f"bcn{i}", f"BEA, Apple Pay | TAPAS BAR {i},PAS301 | NR:1 | BARCELONA, Land: ESP",
                amount=-10.0, day=start + timedelta(days=i))
            for i in range(5)
        ]
    )
    await db_session.commit()

    trip = next(q for q in (await questions.overview(db_session))["questions"] if q["kind"] == "trip")
    assert trip["party"] == "Barcelona"
    assert trip["trip"] == {"country": "ESP", "start": "2026-05-12", "end": "2026-05-16"}
    assert money_number(trip["amount_total"]) == 50.0

    assert await questions.close(db_session, trip["id"], "no_trip")
    assert all(q["kind"] != "trip" for q in (await questions.overview(db_session))["questions"])


@pytest.mark.asyncio
async def test_the_routes_answer_and_an_unknown_id_is_a_404(client: AsyncClient, db_session: AsyncSession) -> None:
    await _ledger(db_session)

    overview = (await client.get("/api/v1/questions")).json()
    assert overview["questions"][0]["party"] == "Bakkerij Jansen"
    assert (await client.get("/api/v1/questions/strip")).json()["state"] == "begin"
    assert (await client.post("/api/v1/questions/round")).status_code == 200
    missing = await client.post("/api/v1/questions/nope/close", json={"kind": "dont_know"})
    assert missing.status_code == 404


def _remember(monkeypatch: pytest.MonkeyPatch) -> None:
    """The memo is off under pytest, like the rates memo in `fx` (#1527); these tests are about it."""
    monkeypatch.setattr(questions, "_MEMO_ENABLED", True)
    monkeypatch.setattr(questions, "_memo", None)


@pytest.mark.asyncio
async def test_a_second_read_of_the_same_ledger_derives_no_key_again(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every read derived the key of every waiting row again: 0.3-0.9 s on 26,000 rows (#1527). A
    second read of an unchanged ledger, by the strip or by the screen, derives none."""
    _remember(monkeypatch)
    await _ledger(db_session)
    first = await questions.strip(db_session)

    derived = 0
    real = questions.question_key

    def counting(*args: str | None) -> str | None:
        nonlocal derived
        derived += 1
        return real(*args)

    monkeypatch.setattr(questions, "question_key", counting)

    assert await questions.strip(db_session) == first
    assert (await questions.overview(db_session))["questions"][0]["party"] == "Bakkerij Jansen"
    assert derived == 0


@pytest.mark.asyncio
async def test_after_an_answer_the_strip_is_right_at_once(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The answer's commit starts a new ledger version, so the strip read straight after it counts the
    answered rows as answered: the pill's own path, over the routes."""
    _remember(monkeypatch)
    await _ledger(db_session)
    assert (await client.get("/api/v1/questions/strip")).json()["open_with_impact"] == 1
    bakery = (await client.get("/api/v1/questions")).json()["questions"][0]
    assert bakery["party"] == "Bakkerij Jansen"

    answer = await client.post(
        "/api/v1/transactions/bulk-categorize",
        json={"transaction_ids": bakery["row_ids"], "category_id": "cat_groceries", "remember": True},
    )
    assert answer.status_code == 200, answer.text

    strip = (await client.get("/api/v1/questions/strip")).json()
    assert strip["state"] == "none"
    assert strip["open_with_impact"] == 0
    # Filed by hand, the four rows leave the base: Balance filed 2 of the 3 rows left.
    assert strip["share"] == pytest.approx(2 / 3)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "filing",
    [
        update(Transaction)
        .where(Transaction.id.in_([f"bak{i}" for i in range(4)]))
        .values(category_id="cat_groceries"),
        text("UPDATE transactions SET category_id = 'cat_groceries' WHERE id IN ('bak0', 'bak1', 'bak2', 'bak3')"),
    ],
    ids=["update-statement", "raw-sql"],
)
async def test_a_filing_past_the_unit_of_work_starts_a_new_version_too(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, filing: Any
) -> None:
    """Not every writer changes objects: the categorisation reset and the import runs write UPDATE
    statements, and the decisions' prune is raw SQL. Both start a new ledger version."""
    _remember(monkeypatch)
    await _ledger(db_session)
    assert (await questions.strip(db_session))["state"] == "begin"

    await db_session.execute(filing)
    await db_session.commit()

    strip = await questions.strip(db_session)
    assert strip["state"] == "none"
    assert strip["share"] == pytest.approx(6 / 7)


@pytest.mark.asyncio
async def test_i_dont_know_and_its_undo_show_at_once(db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A close is the reader's state, not a row, and it starts a new ledger version all the same."""
    _remember(monkeypatch)
    await _ledger(db_session)
    qid = (await questions.overview(db_session))["questions"][0]["id"]

    assert await questions.close(db_session, qid, "dont_know")
    assert qid not in {q["id"] for q in (await questions.overview(db_session))["questions"]}
    assert await questions.reopen(db_session, qid)
    assert qid in {q["id"] for q in (await questions.overview(db_session))["questions"]}


@pytest.mark.asyncio
async def test_a_write_not_yet_committed_is_never_remembered(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A session that wrote to the ledger reads rows the next request may never see: it neither reads
    the memo nor fills it, so a rollback leaves nothing behind."""
    _remember(monkeypatch)
    await _ledger(db_session)
    assert (await questions.overview(db_session))["questions"][0]["rows"] == 4

    db_session.add(_tx("bak4", "Bakkerij Jansen", code="SEPA IDEAL TRANSFERS"))
    await db_session.flush()
    assert (await questions.overview(db_session))["questions"][0]["rows"] == 5

    await db_session.rollback()
    assert (await questions.overview(db_session))["questions"][0]["rows"] == 4


@pytest.mark.asyncio
async def test_a_known_party_is_offered_three_categories_and_no_income_for_money_out(
    db_session: AsyncSession,
) -> None:
    """Her brief of 25 September 2026: three chips on a question. After the model and the engine
    come the categories the reader files most for money in the same direction and an amount of the
    same size; a payment out is never offered an income category. A party nothing knows is offered
    none at all (#1890): the fill is usage, and usage alone is no reason to propose a category."""
    await _ledger(db_session)
    income = {
        cid for cid, kind in (await db_session.execute(select(Category.id, Category.kind))).all() if kind == "income"
    }

    view = await questions.overview(db_session)

    known = [q for q in view["questions"] if q["party"] != "Zzyzx Trading"]
    assert known
    for q in known:
        assert len(q["candidates"]) == 3, q["party"]
        assert len(set(q["candidates"])) == 3, q["party"]
        assert not income & set(q["candidates"]), q["party"]
    zzyzx = next(q for q in view["questions"] if q["party"] == "Zzyzx Trading")
    # Nothing guessed it: the rule's two Albert Heijn rows and the reader's one gift no longer lead.
    assert zzyzx["candidates"] == []


@pytest.mark.asyncio
async def test_a_card_lists_the_last_three_payments_newest_first_and_says_money_came_in(
    db_session: AsyncSession,
) -> None:
    db_session.add_all([
        _tx(f"ref{i}", "Attent Wonen", amount=3.85 + i / 10, day=date(2026, 5 + i, 12),
            description=f"Terugbetaling servicekosten {i}")
        for i in range(4)
    ])
    await db_session.commit()

    card = next(q for q in (await questions.overview(db_session))["questions"] if q["party"] == "Attent Wonen")

    assert card["direction"] == "in"
    assert [p["booking_date"] for p in card["recent"]] == ["2026-08-12", "2026-07-12", "2026-06-12"]
    assert card["recent"][0]["description"] == "Terugbetaling servicekosten 3"
    assert money_number(card["recent"][0]["amount"]) == 4.15
    assert card["recent"][0]["currency"] == "EUR"


@pytest.mark.asyncio
async def test_a_ledger_of_single_payments_counts_them_and_lists_every_row(
    db_session: AsyncSession,
) -> None:
    """The owner's decision of 25 September 2026: no bulk modal, and the screen reaches every row
    that waits. A question that files one row is in no round and moves no promise, so the end of
    the rounds opens them one by one: they are counted, and their rows are in the list."""
    db_session.add_all(
        [_tx("s1", "Zzyzx Trading"), _tx("s2", "Kwik Fietsen"), _tx("s3", "Plonk Stores")]
    )
    await db_session.commit()

    view = await questions.overview(db_session)

    assert view["remaining_with_impact"] == 0
    assert view["remaining_single"] == 3
    assert sorted(r for q in view["questions"] for r in q["row_ids"]) == ["s1", "s2", "s3"]

    # A question closed with "I don't know" is not waiting any more.
    assert await questions.close(db_session, view["questions"][0]["id"], "dont_know")
    assert (await questions.overview(db_session))["remaining_single"] == 2


@pytest.mark.asyncio
async def test_single_payments_rank_after_the_round_and_are_what_is_left_when_it_ends(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)

    started = await questions.start_round(db_session)
    assert [q["party"] for q in started["questions"]] == ["Bakkerij Jansen", "Zzyzx Trading"]
    assert started["remaining_single"] == 1

    assert await questions.close(db_session, started["round"]["ids"][0], "dont_know")
    ended = await questions.overview(db_session)
    assert ended["round"]["finished"] is True
    assert ended["remaining_with_impact"] == 0
    assert [q["party"] for q in ended["questions"]] == ["Zzyzx Trading"]
    assert ended["remaining_single"] == 1


@pytest.mark.asyncio
async def test_past_two_hundred_the_list_stops_and_the_count_is_all_of_them(
    db_session: AsyncSession,
) -> None:
    """The list stays capped at 200; the next single payments arrive as the first are answered."""
    db_session.add_all(
        [_tx(f"s{i}", f"Winkel {chr(97 + i // 26)}{chr(97 + i % 26)}") for i in range(205)]
    )
    await db_session.commit()

    view = await questions.overview(db_session)

    assert len(view["questions"]) == 200
    assert view["remaining_single"] == 205


@pytest.mark.asyncio
async def test_single_payments_come_largest_amount_first(db_session: AsyncSession) -> None:
    """Her answer of 25 September 2026 (evening): what moves the most euros leads."""
    db_session.add_all(
        [
            _tx("s1", "Zzyzx Trading", amount=-12.0),
            _tx("s2", "Kwik Fietsen", amount=-480.0),
            _tx("s3", "Plonk Stores", amount=-75.5),
        ]
    )
    await db_session.commit()

    view = await questions.overview(db_session)

    assert [q["party"] for q in view["questions"]] == ["Kwik Fietsen", "Plonk Stores", "Zzyzx Trading"]
