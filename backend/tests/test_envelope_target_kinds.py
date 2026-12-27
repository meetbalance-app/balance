"""The six envelope target kinds, and the three places that have to agree about what they are.

An envelope's target is two columns that only mean something together: `target_amount` holds the X
and `target_type` says how to read it. 500 is "assign 500 every month" under `monthly` and "top the
balance up to 500" under `refill`, and no value can tell those apart on its own.

Three lists of six therefore exist — the model's `TARGET_TYPES`, the schema's `TargetType` literal,
and a CHECK constraint written out inside the migration — and a list spelled three times is a list
that drifts. Each test below binds one pair, and none of them compares a constant to itself: the
constraint is asked what it ACCEPTS by writing to it.
"""
from __future__ import annotations

import typing
from datetime import date

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import TARGET_TYPES, Category
from app.schemas.category import CategoryCreate, CategoryRead, TargetType
from app.schemas.money import base_context


def test_the_schema_literal_matches_the_model() -> None:
    """The API accepts exactly the kinds the model knows about — a kind added to one and not the
    other is unwritable through the API or unstorable through the model, and both fail silently.

    THE COUNT IS PART OF THE ASSERTION and it has moved twice: six to seven on 9 September 2026 when
    `weeklyRefill` arrived, and seven to eight on 10 September when `yearlySetAside` completed the
    third pair. It is spelled out rather than derived so that ADDING a kind is a deliberate edit
    here too: the set comparison above would pass just as happily on a kind nobody meant to ship,
    and this line is what makes somebody say the number out loud.

    THE THREE PAIRS ARE THE WHOLE SHAPE now, and that is why eight is a resting point rather than a
    step to nine: every cadence carries both behaviours. `monthly`/`refill` for the month,
    `weekly`/`weeklyRefill` for the week, `yearly`/`yearlySetAside` for the year — set aside X
    again, or top the balance up TO X. `byDate` is the one-off with a deadline and `balance` the
    one with none."""
    assert set(typing.get_args(TargetType)) == set(TARGET_TYPES)
    assert len(TARGET_TYPES) == 8


@pytest.mark.asyncio
async def test_the_database_accepts_the_six_and_refuses_a_seventh(
    db_session: AsyncSession,
) -> None:
    """Asked of the constraint by WRITING to it, not by reading the tuple it was built from. The
    model builds its CHECK from `TARGET_TYPES`, so a comparison of the two would be a constant
    against itself."""
    db_session.add_all(
        [
            Category(id=f"c_t_{kind}", name=f"Envelope {kind}", target_type=kind)
            for kind in TARGET_TYPES
        ]
    )
    await db_session.flush()

    db_session.add(Category(id="c_t_bogus", name="Not a kind", target_type="fortnightly"))
    with pytest.raises(IntegrityError):
        await db_session.flush()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_a_target_survives_a_round_trip(db_session: AsyncSession) -> None:
    """Amount, kind, date and note come back as they went in — and the amount stays a float
    (ADR-0003), which is the one thing the designer's handoff asked to change and withdrew."""
    db_session.add(
        Category(
            id="c_t_trip",
            name="Holiday",
            target_amount=1200.0,
            target_type="byDate",
            target_date=date(2026, 12, 1),
            note="Ski trip is booked, only the lift pass left.",
        )
    )
    await db_session.flush()

    stored = await db_session.get(Category, "c_t_trip")
    assert stored is not None
    assert stored.target_amount == pytest.approx(1200.0)
    assert isinstance(stored.target_amount, float)
    assert stored.target_type == "byDate"
    assert stored.target_date == date(2026, 12, 1)
    assert stored.note == "Ski trip is booked, only the lift pass left."


def test_the_reader_states_what_it_found_and_the_writer_what_it_accepts() -> None:
    """THE POISON-CLASS GUARD. A bound on a READ model refuses a value the reader merely found, and
    one such row 500s the whole category list — the surface most screens start from. So the six are
    enforced where a value ARRIVES and nowhere else.

    This is not hypothetical for this column: the six live in a CHECK that one migration adds, so a
    database restored from a backup taken on an install running ahead of this code can hold a kind
    this code has never heard of."""
    tolerated = CategoryRead.model_validate(
        {
            "id": "c_t_future",
            "name": "From a newer install",
            "target_type": "fortnightly",
            "is_system": False,
            "monthly_budget": 0.0,
            "base_currency": "EUR",
            "created_at": "2026-09-08T08:00:00Z",
            "updated_at": "2026-09-08T08:00:00Z",
        },
        context=base_context("EUR"),
    )
    assert tolerated.target_type == "fortnightly"

    with pytest.raises(ValueError):
        CategoryCreate(name="Rejected on the way in", target_type="fortnightly")


def test_a_note_longer_than_the_column_is_refused_on_the_way_in() -> None:
    """200 characters is the column, so it is also the bound on the writer. Without it the write
    reaches the database and fails there, which reads to the user as a server error rather than as
    a note that is too long."""
    with pytest.raises(ValueError):
        CategoryCreate(name="Chatty", note="x" * 201)


def test_an_amount_without_a_kind_is_a_real_state() -> None:
    """Every install that set a target before the six kinds existed has exactly this row. It must
    round-trip rather than be rejected or quietly backfilled: guessing `refill` — which is what the
    column used to mean — would apply a rule to someone's money that they never chose."""
    kept = CategoryCreate(name="Older install", target_amount=600.0)
    assert kept.target_amount == pytest.approx(600.0)
    assert kept.target_type is None
