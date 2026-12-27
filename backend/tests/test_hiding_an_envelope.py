"""Hiding an envelope is a Budgets-screen fact, not an archive (designer's V5).

WHAT THESE ASK. Not "does the column exist" -- a column that exists and means nothing would pass
that. They ask the two questions the design rests on: does hiding keep the category usable
everywhere else, and is the default the one every existing row already has.

The scope half is asserted against the DATABASE and the model rather than against a screen, because
that is where the promise has to hold: a later reader of this column must not be able to mistake it
for `is_archived`, and the two are separate flags precisely so that one can be true without the
other.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category


@pytest.mark.asyncio
async def test_an_existing_category_is_not_hidden(db_session: AsyncSession) -> None:
    """The server default is false, which is what lets the column be added to a live table without
    a backfill: every row that existed before this migration reads as visible."""
    seeded = (await db_session.execute(select(Category).limit(1))).scalar_one_or_none()
    assert seeded is not None, "the fixture seeds categories; without one this measures nothing"
    assert seeded.is_hidden_from_budgets is False


@pytest.mark.asyncio
async def test_hidden_and_archived_are_two_different_facts(db_session: AsyncSession) -> None:
    """HER CASE, AND IT IS WHY THIS IS NOT `is_archived`: a wedding envelope is over, its balance is
    not empty, and a late invoice can still land on it. Hiding takes it off one screen; archiving
    would take it out of every picker and make that invoice unfileable."""
    db_session.add(
        Category(
            id="cat_wedding",
            name="Wedding",
            monthly_budget=0.0,
            is_hidden_from_budgets=True,
        )
    )
    await db_session.commit()

    wedding = await db_session.get(Category, "cat_wedding")
    assert wedding is not None
    assert wedding.is_hidden_from_budgets is True
    assert wedding.is_archived is False, "hiding an envelope may never archive its category"
