"""A fresh demo fills the screens built on its rows (#1588).

The completeness gate counted tables, every table had rows, and still several screens were empty and
every net-worth screen was wrong. The demo filed every row it booked, so the question screen opened
on its closing card and the pill never showed. Its net-worth moments summed five cash accounts while
the live figure summed everything, so "this month" and the twelve months each read a jump of some
two hundred thousand euros, and its newest moment was the month's last day, days after today. It had
no duplicate, no trip, no booking left out of income and no goal with a pace, and its checking
account was never skimmed, so Safe to spend started from some forty thousand euros.

Seeded on three days that each put something else at the edge: in January the house takes its new
valuation between the last two moments; on the first of a month the running month's moment is that
day; on the last of a month the month's end is today.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.dashboard import get_summary
from app.services import business_lexicon, demo_data, exact_figures, questions
from app.services.buffer import compute_buffer_in_base
from app.services.duplicate_suspects import offered_pairs
from app.services.merchant_fixture import iter_fixture_records
from app.services.merchant_lookup import alias_search_strings, normalize_name, phrase_windows
from app.services.merchant_seed import _curated_entries
from app.services.trips import trips_between
from scripts import check_demo_completeness as gate
from tests.schema_template import create_schema

#: The demo's monthly salary, near enough. Three months of it is a generous ceiling for what a
#: household on this income keeps on its payment accounts; the demo left some forty thousand there.
_SALARY = Decimal("3850")


@pytest.mark.asyncio
@pytest.mark.parametrize("day", ["2026-01-20", "2026-03-01", "2026-07-31"])
async def test_a_fresh_demo_fills_the_screens_built_on_its_rows(day: str) -> None:
    today = date.fromisoformat(day)
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        with time_machine.travel(f"{day} 12:00:00", tick=False):
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
            async with maker() as session:
                await session.run_sync(demo_data._build_dataset)
                await session.commit()

                derived = await gate.measure_derived(session)
                summary = await get_summary(db=session)
                strip = await questions.strip(session)
                asked = await questions.build_questions(session)
                trips = await trips_between(session, derived.moments[0][0], today)
                pairs = await offered_pairs(session)
                buffer, _trace = await compute_buffer_in_base(session, *await exact_figures.conversion(session))
    finally:
        await engine.dispose()

    # The gate's own reading: no moment after today, the last one within a month's movement of the
    # live figure, no jump between the last two, a question, a duplicate and a goal with a pace.
    assert gate.judge_derived(derived) == []
    assert derived.moments[-1][0] == today, "the running month's moment is today"
    # "This month" on the dashboard: the live figure against last month's moment.
    assert summary.net_worth is not None and summary.net_worth_delta_month is not None
    assert abs(summary.net_worth_delta_month.amount) <= Decimal(repr(gate.JUMP_SHARE)) * abs(
        summary.net_worth.amount
    )
    # The pill offers a round, and the screen asks about a shop, a standing payment and a trip.
    assert strip["state"] == "begin", strip
    assert {"category", "pattern", "trip"} <= {q["kind"] for q in asked}
    # Each shop's question offers the engine's held answer first, from the decision the seed wrote.
    assert all(q["reason"].get("category_id") for q in asked if q["kind"] == "category"), asked
    # The same week is a trip on Insights, and the payment listed twice is on the duplicates screen.
    assert [trip["country3"] for trip in trips] == ["PRT"]
    assert ("demo-duplicate-booked", "demo-duplicate-pending") in pairs
    # The eye on this month's Income figure counts a booking left out of it.
    assert summary.left_out_bookings >= 1
    # Safe to spend starts from the payment accounts, which the month-end sweep keeps to a working size.
    assert buffer is not None
    assert buffer.amount < 3 * _SALARY


def test_the_held_rows_name_parties_no_trusted_stage_knows() -> None:
    """A held row is a state the product reaches only when no stage the cut trusts answers first.

    The dictionary and the business lexicon file what they know without asking
    (`automatic_filing.TRUSTED_PAIRS`), and the demo loads the curated list and the places fixture
    at start. A held row for a name either list knows is filed the first time a visitor presses
    Re-sort, and its decision names a stage that never answered. Action, Gamma, Q-Park and Pets
    Place are in both lists, and "Parking" is a lexicon word (#1588).
    """
    phrases = {
        party: {phrase for phrase in phrase_windows(normalize_name(party)) if len(phrase) >= 3}
        for party, *_rest in demo_data._HELD
    }
    wanted = set().union(*phrases.values())
    known = {entry[2] for entry in _curated_entries()} & wanted
    records = 0
    for record in iter_fixture_records():
        records += 1
        for raw in (record.get("clean_name") or "", *(record.get("aliases") or [])):
            # Normalised only where it could hold one of the phrases: the fixture has 220,000 names.
            if not raw.isascii() or any(phrase in raw.lower() for phrase in wanted):
                known.update(set(alias_search_strings(raw)) & wanted)
    assert records, "no places fixture to compare with, so nothing was measured"
    for party, _iban, text, *_rest in demo_data._HELD:
        assert not phrases[party] & known, f"{party} is a dictionary name, which files itself"
        assert business_lexicon.lookup(party, text, -1.0) is None, f"{party} holds a lexicon word"
