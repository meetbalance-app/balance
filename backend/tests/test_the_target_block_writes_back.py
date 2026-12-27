"""What the target block can SET, and the one thing it could never unset.

THE DEFECT THIS FILE EXISTS FOR. `clear_target` has been on `CategoryUpdate` since the eight kinds
arrived, the envelope detail has sent it since her section 7 landed — pressing the chosen kind again
removes the target, emptying the amount field removes the target — and no line of the endpoint ever
read it. `model_dump()` handed it on as though it were a column, `setattr(cat, "clear_target",
False)` put a plain Python attribute on the ORM object, and the reader saw a chip go pale and a
target that was still there on the next load. A field that is accepted and dropped is worse than
one that is refused: the screen has no way to tell.

The rest of the file is the two columns her 10 September answer put in the target block — a due day
and a one-month snooze — asked of the endpoint rather than of the schema, because "the model has a
column" and "a reader can set and unset it" are different claims.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category

pytestmark = pytest.mark.asyncio


async def _envelope_category(db: AsyncSession, cid: str, **kw: object) -> Category:
    cat = Category(id=cid, name=f"Envelope {cid}", monthly_budget=0.0, **kw)
    db.add(cat)
    await db.commit()
    return cat


async def _patch(client: AsyncClient, cid: str, body: dict[str, object]) -> dict[str, object]:
    resp = await client.patch(f"/api/v1/categories/{cid}", json=body)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_clear_target_really_removes_every_part_of_the_target(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """All five columns, because a half-cleared target is the state that reads as a bug later: a
    date left behind is restored the moment the reader picks a dated kind again, and a snooze left
    behind silently skips the first month of the target they set next."""
    await _envelope_category(
        db_session,
        "cat_tb_clear",
        target_amount=600.0,
        target_type="refill",
        target_due_day=23,
        target_snoozed_month="2026-09",
    )

    body = await _patch(client, "cat_tb_clear", {"clear_target": True})

    assert body["target_type"] is None
    assert body["target_amount"] is None
    assert body["target_date"] is None
    assert body["target_due_day"] is None
    assert body["target_snoozed_month"] is None


async def test_clearing_the_target_survives_the_round_trip_to_the_database(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The response could be right while nothing was written — the endpoint returns the ORM object,
    so an attribute set on the instance and never flushed would answer correctly exactly once."""
    await _envelope_category(db_session, "cat_tb_trip", target_amount=400.0, target_type="monthly")

    await _patch(client, "cat_tb_trip", {"clear_target": True})

    db_session.expire_all()
    cat = await db_session.get(Category, "cat_tb_trip")
    assert cat is not None
    assert cat.target_type is None
    assert cat.target_amount is None


async def test_a_date_leaves_with_the_kind_that_gave_it_meaning(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The field's own description has promised this since it was written. A December date under a
    `monthly` target is read by nothing — until the reader picks `byDate` again, and a deadline they
    never re-chose comes back with it."""
    await _envelope_category(
        db_session,
        "cat_tb_date",
        target_amount=1200.0,
        target_type="byDate",
        target_date=date(2026, 12, 1),
    )

    body = await _patch(client, "cat_tb_date", {"target_type": "monthly"})

    assert body["target_type"] == "monthly"
    assert body["target_date"] is None


async def test_a_due_day_leaves_with_a_kind_that_has_no_day_of_the_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """One cadence up, the same rule. A weekly target falls due every week, so the 23rd says nothing
    about it — and leaving the day behind would keep the envelope in the auto-assign pill's "falls
    due this month" clause on the strength of a kind that has no such month."""
    await _envelope_category(
        db_session, "cat_tb_day_gone", target_amount=900.0, target_type="monthly", target_due_day=23
    )

    body = await _patch(client, "cat_tb_day_gone", {"target_type": "weekly"})

    assert body["target_due_day"] is None


async def test_a_due_day_survives_a_move_within_the_monthly_pair(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`monthly` and `refill` are one cadence read two ways, so switching between them is a change
    of behaviour and not of calendar. Clearing the day there would make the reader retype it to say
    the same thing."""
    await _envelope_category(
        db_session, "cat_tb_day_stays", target_amount=900.0, target_type="monthly", target_due_day=1
    )

    body = await _patch(client, "cat_tb_day_stays", {"target_type": "refill"})

    assert body["target_due_day"] == 1


async def test_a_typed_null_clears_a_day_while_an_absent_one_leaves_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Null means "unchanged" on every field of this payload, so without the explicit-null case a
    due day could be set and never removed. The two halves are asserted together because either one
    alone passes on an endpoint that ignores the field completely."""
    await _envelope_category(
        db_session, "cat_tb_null", target_amount=900.0, target_type="monthly", target_due_day=23
    )

    unrelated = await _patch(client, "cat_tb_null", {"name": "Rent"})
    assert unrelated["target_due_day"] == 23

    cleared = await _patch(client, "cat_tb_null", {"target_due_day": None})
    assert cleared["target_due_day"] is None


async def test_a_snooze_goes_on_and_off_through_the_same_field(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her quiet text action has to be able to undo itself in the month it was pressed — the month
    key ends the skip by itself only once the month has turned, which is no help to somebody who
    pressed it by accident."""
    await _envelope_category(
        db_session, "cat_tb_snooze", target_amount=400.0, target_type="monthly"
    )

    on = await _patch(client, "cat_tb_snooze", {"target_snoozed_month": "2026-09"})
    assert on["target_snoozed_month"] == "2026-09"

    off = await _patch(client, "cat_tb_snooze", {"target_snoozed_month": None})
    assert off["target_snoozed_month"] is None


@pytest.mark.parametrize("day", [0, 32, -1])
async def test_a_day_outside_the_month_is_refused_on_the_way_in(
    client: AsyncClient, db_session: AsyncSession, day: int
) -> None:
    """The bound lives on the write schema and not on the read one, for the reason every other
    column here gives: a stored value outside it must stay readable rather than 500 the category
    list, which most screens start from."""
    await _envelope_category(db_session, f"cat_tb_bad_{abs(day)}", target_type="monthly")

    resp = await client.patch(
        f"/api/v1/categories/cat_tb_bad_{abs(day)}", json={"target_due_day": day}
    )

    assert resp.status_code == 422


async def test_a_snooze_that_is_not_a_month_is_refused_on_the_way_in(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A month key that nothing can compare to a month key is a skip that never ends."""
    await _envelope_category(db_session, "cat_tb_bad_month", target_type="monthly")

    for bogus in ("2026-13", "2026-9", "september", "2026-09-01"):
        resp = await client.patch(
            "/api/v1/categories/cat_tb_bad_month", json={"target_snoozed_month": bogus}
        )
        assert resp.status_code == 422, bogus
