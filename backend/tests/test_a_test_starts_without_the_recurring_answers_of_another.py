"""Every test starts without the recurring detector's answers of the tests before it.

WHAT WAS WRONG. `recurring_expenses._recurring_cache` is a module-level memo keyed on the day, the
window and the scope, not on the database, and only `db_session` emptied it (`_reset_database`). A
test with a database of its own read whatever an earlier test in the same worker had left for its
day: `test_the_american_demo_names_no_euro_on_any_screen[2026-10-01]` went red once in three full
runs on 1 October 2026, its Safe to spend withheld for another ledger's bill that had no rate ("No
EUR rate for USD"). In one process after `test_recurring_expenses_parity.py` it was red every time
("No EUR rate for GBP"), and only on the day the suite ran, because the leaked entry is keyed on
the real date and the demo's clock stands still at noon of it.

WHAT HOLDS NOW. An autouse fixture in `conftest.py` empties the memo before every test. The answer
below is planted by a module-scoped fixture, which pytest sets up before any function-scoped one,
so it stands exactly where an earlier test's would: it must be gone when the test begins.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest

from app.services import recurring_expenses

_THE_DAY = date(2026, 10, 1)


@pytest.fixture(scope="module")
def _an_answer_left_by_an_earlier_test() -> Iterator[None]:
    recurring_expenses._recurring_cache[(_THE_DAY, 400, "")] = recurring_expenses._CacheEntry(
        result=[], expires_at=datetime.now(UTC) + timedelta(days=1), rates=({}, {})
    )
    yield
    # Never left for the next module, whatever this test found.
    recurring_expenses.invalidate_recurring_cache()


@pytest.mark.usefixtures("_an_answer_left_by_an_earlier_test")
def test_a_test_starts_without_the_recurring_answers_of_another() -> None:
    assert (_THE_DAY, 400, "") not in recurring_expenses._recurring_cache
    assert len(recurring_expenses._recurring_cache) == 0
