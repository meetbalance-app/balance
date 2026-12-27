"""What happened to this envelope, in one column — the designer's ruling of 10 September 2026.

    "De linkerkolom van §7 beantwoordt één vraag: wat is er met deze envelop gebeurd? Een uitgave
     en een verplaatsing zijn allebei een antwoord daarop. Ze horen in dezelfde kolom, op
     tijdvolgorde door elkaar, niet in twee stapeltjes."

WHAT IS EASY TO GET WRONG here is not the reading but the FILTER. The postings table is an audit
log of everything that ever touched an envelope: the spend a transaction booked, the rollover legs
a close wrote, and the changes a reader made. Only the third kind answers her question. A column
that showed the first would print every transaction twice -- once under its own name and once as a
posting -- and one that showed the second would have the engine narrating its own bookkeeping.

The second trap is the counterpart. A move is TWO postings under one `source_id`, so the name on
the other side is only knowable by looking at the sibling; without that the row can say how much
moved but not where it went, which is most of what the reader wants to know.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import envelope_movements

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


async def _envelope(db: AsyncSession, category_id: str, name: str) -> str:
    """One envelope, and the category under it.

    THE CATEGORY IS CREATED HERE rather than taken from the seed, and both halves of that were
    learned the hard way. Taking `cat_clothing` from the seed died on a FOREIGN KEY -- it is not one
    of the twenty the test database ships. Taking `cat_groceries` from the seed passed the insert
    and then failed the assertion with `Boodschappen`, because the seed is Dutch. So the ids are
    `cat_tl_*` and the names are this file's own, and the counterpart assertions are then about the
    reading rather than about the fixture.
    """
    if await db.get(Category, category_id) is None:
        db.add(Category(id=category_id, name=name, monthly_budget=0.0))
        await db.flush()
    envelope = BudgetEnvelope(
        id=f"env_tl_{category_id}",
        month_key=_MONTH,
        category_id=category_id,
        opening_balance=0.0,
        budgeted_amount=0.0,
        spent_amount=0.0,
        rollover_in=0.0,
        rollover_out=0.0,
        closing_balance=0.0,
        status="open",
    )
    db.add(envelope)
    await db.flush()
    return envelope.id


def _posting(
    pid: str,
    envelope_id: str,
    *,
    kind: str,
    amount: float,
    source_type: str = "manual",
    source_id: str | None = None,
    notes: str | None = None,
    at: datetime | None = None,
) -> BudgetEnvelopePosting:
    return BudgetEnvelopePosting(
        id=pid,
        envelope_id=envelope_id,
        posting_type=kind,
        amount=amount,
        source_type=source_type,
        source_id=source_id,
        notes=notes,
        posted_at=at or datetime(2026, 6, 18, 12, 0, 0),
    )


async def test_a_move_names_the_envelope_on_the_other_side(db_session: AsyncSession) -> None:
    """Her example row: `18 aug · EUR 40 uit Boodschappen · "vakantie komt eraan"`.

    The name is not on the posting -- it is on the SIBLING posting's envelope, found through the
    `source_id` the two share. Without that hop the row can say 40 arrived and not where from.
    """
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    groceries = await _envelope(db_session, "cat_tl_groceries", "Groceries")
    db_session.add(
        _posting("p_in", clothing, kind="adjust", amount=40.0, source_id="mv_1", notes="holiday")
    )
    db_session.add(_posting("p_out", groceries, kind="adjust", amount=-40.0, source_id="mv_1"))
    await db_session.commit()

    moves = await envelope_movements(db_session, month_key=_MONTH, category_id="cat_tl_clothing")

    assert len(moves) == 1
    assert float(moves[0].amount.amount) == pytest.approx(40.0)
    assert moves[0].counterpart_name == "Groceries"
    assert moves[0].notes == "holiday"


async def test_the_other_half_of_the_same_move_reads_the_other_way(
    db_session: AsyncSession,
) -> None:
    """One handling, two rows, and each names the other -- which is what makes the pair legible
    from either envelope rather than only from the one that gained."""
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    groceries = await _envelope(db_session, "cat_tl_groceries", "Groceries")
    db_session.add(_posting("p_in", clothing, kind="adjust", amount=40.0, source_id="mv_1"))
    db_session.add(_posting("p_out", groceries, kind="adjust", amount=-40.0, source_id="mv_1"))
    await db_session.commit()

    moves = await envelope_movements(db_session, month_key=_MONTH, category_id="cat_tl_groceries")

    assert len(moves) == 1
    assert float(moves[0].amount.amount) == pytest.approx(-40.0)
    assert moves[0].counterpart_name == "Clothing"


async def test_an_allocation_has_no_counterpart_and_says_so_with_none(
    db_session: AsyncSession,
) -> None:
    """The other side is Ready to assign, and the layer does not spell it: the pool's name is a
    translated string and the screen owns it."""
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    db_session.add(_posting("p_alloc", clothing, kind="allocate", amount=100.0))
    await db_session.commit()

    moves = await envelope_movements(db_session, month_key=_MONTH, category_id="cat_tl_clothing")

    assert len(moves) == 1
    assert moves[0].counterpart_name is None


async def test_a_spend_is_not_a_movement(db_session: AsyncSession) -> None:
    """It is already in this column under its own name. Showing it as a posting too would print
    every transaction twice -- which is the defect a naive "show the audit log" would ship."""
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    db_session.add(
        _posting("p_spend", clothing, kind="spend", amount=-62.4, source_type="transaction")
    )
    await db_session.commit()

    assert await envelope_movements(db_session, month_key=_MONTH, category_id="cat_tl_clothing") == []


async def test_the_engines_own_bookkeeping_is_not_a_movement(db_session: AsyncSession) -> None:
    """A rollover leg and a close leg are things the machine did, not things the reader did. Her
    question is what happened to the envelope, and a reader did not write these."""
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    for pid, kind in (("p_ri", "rollover_in"), ("p_ro", "rollover_out"), ("p_cl", "close")):
        db_session.add(
            _posting(pid, clothing, kind=kind, amount=25.0, source_type="month_close")
        )
    await db_session.commit()

    assert await envelope_movements(db_session, month_key=_MONTH, category_id="cat_tl_clothing") == []


async def test_they_come_back_oldest_first_so_the_column_can_interleave(
    db_session: AsyncSession,
) -> None:
    """The screen sorts the merged column itself, but a reader-visible order that arrived scrambled
    would make that sort the only thing holding the timeline together."""
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    base = datetime(2026, 6, 3, 9, 0, 0)
    db_session.add(_posting("p_c", clothing, kind="adjust", amount=3.0, at=base + timedelta(days=8)))
    db_session.add(_posting("p_a", clothing, kind="adjust", amount=1.0, at=base))
    db_session.add(_posting("p_b", clothing, kind="adjust", amount=2.0, at=base + timedelta(days=4)))
    await db_session.commit()

    moves = await envelope_movements(db_session, month_key=_MONTH, category_id="cat_tl_clothing")

    assert [float(m.amount.amount) for m in moves] == [1.0, 2.0, 3.0]


async def test_a_month_with_no_envelope_row_answers_with_nothing(
    db_session: AsyncSession,
) -> None:
    """Not an error and not a guess: an envelope that was never opened has no history."""
    assert await envelope_movements(db_session, month_key="2020-01", category_id="cat_tl_clothing") == []


async def test_the_endpoint_hands_the_column_what_it_needs(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Through the wire, because the schema is where a field goes missing silently."""
    db_session.add(
        Account(
            id="acc_tl", iban="NL91SPNTL00000001", name="Timeline",
            balance=0.0, currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            balance_source="user",
        )
    )
    clothing = await _envelope(db_session, "cat_tl_clothing", "Clothing")
    groceries = await _envelope(db_session, "cat_tl_groceries", "Groceries")
    db_session.add(
        _posting("p_in", clothing, kind="adjust", amount=40.0, source_id="mv_1", notes="holiday")
    )
    db_session.add(_posting("p_out", groceries, kind="adjust", amount=-40.0, source_id="mv_1"))
    db_session.add(
        Transaction(
            id="txn_tl", account_id="acc_tl", booking_date=date(2026, 6, 20),
            value_date=date(2026, 6, 20), amount=-62.4, currency="EUR",
            category_id="cat_tl_clothing", counterparty_name="Albert Heijn",
        )
    )
    await db_session.commit()

    response = await client.get(
        "/api/v1/budgets/envelopes/movements",
        params={"month_key": _MONTH, "category_id": "cat_tl_clothing"},
    )

    assert response.status_code == 200, response.text
    rows = response.json()
    assert len(rows) == 1, "the transaction is in the column already, not here"
    assert rows[0]["counterpart_name"] == "Groceries"
    assert rows[0]["notes"] == "holiday"
    assert rows[0]["amount"] == pytest.approx(40.0)
    assert rows[0]["on"] == "2026-06-18"


@pytest.mark.parametrize("month_key", ["abc", "2026-13", "2026-06€"])
async def test_a_month_key_that_is_not_a_month_is_refused_with_a_422(
    client: AsyncClient, month_key: str
) -> None:
    """The route reads the month the same way the board does, and refuses one it cannot read at
    the door (#1751) rather than letting the service's error surface as a server error."""
    response = await client.get(
        "/api/v1/budgets/envelopes/movements",
        params={"month_key": month_key, "category_id": "cat_tl_clothing"},
    )

    assert response.status_code == 422, response.text
