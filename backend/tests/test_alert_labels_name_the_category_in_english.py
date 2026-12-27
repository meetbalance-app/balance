"""A server-written alert names a shipped category in English (#2003, #1920 point 2).

The shipped tree is stored under Dutch names (`data/shipped_categories.py`), and the app translates
a category by its id (`categoryNames.<id>`). The server cannot: a budget alert took its label from
the stored name, so the American demo household's alert said "Huur & Hypotheek", and every push,
mail and channel line it sends ("{label}: 105% of budget spent") is an English sentence around a
Dutch name. A row still under its shipped name is now labelled with the English the app shows an
English reader; a name the reader typed is theirs and stays.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.shipped_categories import SHIPPED_CATEGORIES, SHIPPED_ENGLISH_NAMES
from app.models.category import Category
from app.services import alerts
from tests.test_engine import _account, _txn

REPO = Path(__file__).resolve().parents[2]
# The tests travel into June, the month the overrun is read for: a recorded past month without its
# envelope row assigns 0, never the standing plan (#2260).
REFERENCE = date(2026, 6, 15)


def test_every_shipped_row_has_the_english_name_the_app_shows() -> None:
    en = json.loads((REPO / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8"))
    shown = en["categoryNames"]
    assert {cid for cid, *_rest in SHIPPED_CATEGORIES} == set(SHIPPED_ENGLISH_NAMES)
    for cid, english in SHIPPED_ENGLISH_NAMES.items():
        assert english == shown[cid], f"{cid}: the server writes “{english}”, the app shows “{shown[cid]}”"


async def _overrun_on_housing(db: AsyncSession, name: str) -> str:
    """The label of the budget overrun on `cat_housing`, stored under `name`."""
    housing = await db.get(Category, "cat_housing")
    assert housing is not None, "the test tree holds no cat_housing"
    housing.name = name
    housing.monthly_budget = 100.0
    account = _account("acc-housing", "NL00TEST0000000009")
    db.add(account)
    rent = _txn("t-rent", account.id, -125.0, date(2026, 6, 3))
    rent.category_id = "cat_housing"
    db.add(rent)
    await db.flush()
    overruns = [a for a in await alerts.budget_overrun_alerts(db, REFERENCE) if a.category_id == "cat_housing"]
    assert len(overruns) == 1, overruns
    return overruns[0].label


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_a_shipped_name_is_written_in_english(db_session: AsyncSession) -> None:
    assert await _overrun_on_housing(db_session, "Huur & Hypotheek") == "Rent & Mortgage"


@time_machine.travel("2026-06-15 12:00:00", tick=False)
async def test_a_name_the_reader_gave_stays_theirs(db_session: AsyncSession) -> None:
    assert await _overrun_on_housing(db_session, "Rent (Maple Court)") == "Rent (Maple Court)"
