"""A test starts without the recurring tab overrides of the test before it (#2151, item 3).

`_reset_database`, which `db_session` runs before every test, empties `subscription_profiles` and
the other tables a test writes, but not `recurring_tab_overrides`: a pin or a tab move one test made
(`force_detect` pins a counterparty into the recurring list) stood in the next test on the same
worker, and changed what the detector found there. The reset is called here as `db_session` calls
it, after a test's own commit, so the case does not depend on which test runs next.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.recurring_tab_override import RecurringTabOverride
from tests.conftest import _reset_database

pytestmark = pytest.mark.asyncio


async def test_the_reset_leaves_no_recurring_tab_override(db_session: AsyncSession) -> None:
    db_session.add(
        RecurringTabOverride(
            key_kind="name", key_value="odido", tab="subscriptions", force_detect=True, label="Odido"
        )
    )
    await db_session.commit()

    await _reset_database(db_session)

    left = await db_session.scalar(select(func.count()).select_from(RecurringTabOverride))
    # Before: 1, the pin of the test before.
    assert left == 0
