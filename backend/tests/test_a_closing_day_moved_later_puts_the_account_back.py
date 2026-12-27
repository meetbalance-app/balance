"""A closing day moved later puts the account back on the stored days it now counts on (#2164,
item 3).

Closing an account takes it out of today's figures at once, so every nightly snapshot written after
the close leaves it out, the one of the closing day itself included (a day's snapshot is written at
23:55). Those days were after it counted, until the reader moved the closing day later: then they
fall on or before the closing day, where the account counts in every figure, and the history read
them as written, without it. The stored rows stay as they are; the history adds the account back on
them at read time, as the late entry adds a part entered later, and up to the new closing day only.

One open account of 1,000 and one of 300 that is closed on 10 September, with snapshots of 9 to 13
and 16 September; on 18 September the closing day moves to 15 September. Neither account has a
booking, so each stands at its balance on every day.
"""
from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import net_worth_history

pytestmark = pytest.mark.asyncio

OPEN = "acc_2164_open"
CLOSED = "acc_2164_closed"
FIRST_CLOSE = date(2026, 9, 10)
MOVED_TO = date(2026, 9, 15)
#: 12:00 in Amsterdam on the day of the close, and on the day the closing day is moved.
CLOSING = datetime(2026, 9, 10, 10, 0, tzinfo=UTC)
MOVING = datetime(2026, 9, 18, 10, 0, tzinfo=UTC)


def _account(account_id: str, balance: float) -> Account:
    return Account(
        id=account_id, iban=f"NL00MOVE{account_id[-6:].upper():0>10}", name=account_id,
        balance=balance, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind="checking", balance_source="provider",
        created_at=datetime(2026, 7, 1, 9, 0),
    )


def _value(day: net_worth_history.NetWorthDay) -> float | None:
    return None if day.figure is None else float(day.figure.amount)


async def _closed_then_moved(client: AsyncClient, db: AsyncSession) -> None:
    db.add_all([_account(OPEN, 1000.0), _account(CLOSED, 300.0)])
    await db.commit()
    with time_machine.travel(CLOSING, tick=False):
        response = await client.patch(
            f"/api/v1/accounts/{CLOSED}", json={"closed_on": FIRST_CLOSE.isoformat()}
        )
        assert response.status_code == 200, response.text
    # The day before the close held both; every day from the close on held the open one alone.
    db.add(NetWorthSnapshot(snapshot_date=date(2026, 9, 9), total_balance=1300.0))
    db.add_all(
        NetWorthSnapshot(snapshot_date=date(2026, 9, day), total_balance=1000.0)
        for day in (10, 11, 12, 13, 16)
    )
    await db.commit()
    with time_machine.travel(MOVING, tick=False):
        response = await client.patch(
            f"/api/v1/accounts/{CLOSED}", json={"closed_on": MOVED_TO.isoformat()}
        )
        assert response.status_code == 200, response.text


async def test_a_day_up_to_the_new_closing_day_holds_it_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _closed_then_moved(client, db_session)

    with time_machine.travel(MOVING, tick=False):
        days = {
            day: await net_worth_history.net_worth_on(db_session, date(2026, 9, day))
            for day in (9, 10, 12, 16)
        }

    # Before: 1,000 on the 10th and the 12th, the stored figure without the account.
    assert _value(days[12]) == pytest.approx(1300.0) and days[12].late_entry
    assert _value(days[10]) == pytest.approx(1300.0)
    # Held on the 9th already: not added twice. Closed by the 16th: still without it.
    assert _value(days[9]) == pytest.approx(1300.0) and not days[9].late_entry
    assert _value(days[16]) == pytest.approx(1000.0) and not days[16].late_entry


async def test_the_series_draws_it_up_to_the_new_closing_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _closed_then_moved(client, db_session)

    with time_machine.travel(MOVING, tick=False):
        series = await net_worth_history.net_worth_series(
            db_session, from_date=date(2026, 9, 9), to_date=date(2026, 9, 17), today=MOVING.date()
        )
    points = {point.day: _value(point) for point in series}

    assert points == {
        date(2026, 9, 9): pytest.approx(1300.0),
        date(2026, 9, 10): pytest.approx(1300.0),
        date(2026, 9, 11): pytest.approx(1300.0),
        date(2026, 9, 12): pytest.approx(1300.0),
        date(2026, 9, 13): pytest.approx(1300.0),
        date(2026, 9, 16): pytest.approx(1000.0),
    }


async def test_a_closing_day_moved_back_takes_it_off_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _closed_then_moved(client, db_session)
    with time_machine.travel(MOVING, tick=False):
        response = await client.patch(
            f"/api/v1/accounts/{CLOSED}", json={"closed_on": FIRST_CLOSE.isoformat()}
        )
        assert response.status_code == 200, response.text
        on_the_day = await net_worth_history.net_worth_on(db_session, FIRST_CLOSE)
        after = await net_worth_history.net_worth_on(db_session, date(2026, 9, 12))

    # Its closing day counts it; the 12th, after it again, is the stored figure as written.
    assert _value(on_the_day) == pytest.approx(1300.0)
    assert _value(after) == pytest.approx(1000.0) and not after.late_entry


@pytest.mark.parametrize(
    ("taken_out", "put_back"),
    [
        ({"hidden_by_user": True}, {"hidden_by_user": False}),
        ({"counts_in": False}, {"counts_in": True}),
        ({"closed_on": "2026-08-05"}, {"closed_on": None}),
    ],
    ids=["hidden", "left-out", "closed-and-reopened"],
)
async def test_a_day_of_an_earlier_period_out_reads_as_written(
    client: AsyncClient,
    db_session: AsyncSession,
    taken_out: dict[str, object],
    put_back: dict[str, object],
) -> None:
    """Only the period out the close opened gives the account back. Hidden, left out or closed from
    5 to 10 August and counted again since, the account was not on the 7 August snapshot, and that
    day reads as written whether it is closed later or not (the review of #2164)."""
    db_session.add_all([_account(OPEN, 1000.0), _account(CLOSED, 300.0)])
    await db_session.commit()
    for at, body in (
        (datetime(2026, 8, 5, 10, 0, tzinfo=UTC), taken_out),
        (datetime(2026, 8, 10, 10, 0, tzinfo=UTC), put_back),
    ):
        with time_machine.travel(at, tick=False):
            response = await client.patch(f"/api/v1/accounts/{CLOSED}", json=body)
            assert response.status_code == 200, response.text
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 8, 7), total_balance=1000.0))
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 8, 20), total_balance=1300.0))
    await db_session.commit()

    with time_machine.travel(MOVING, tick=False):
        still_open = await net_worth_history.net_worth_on(db_session, date(2026, 8, 7))
        response = await client.patch(
            f"/api/v1/accounts/{CLOSED}", json={"closed_on": "2026-09-01"}
        )
        assert response.status_code == 200, response.text
        closed =await net_worth_history.net_worth_on(db_session, date(2026, 8, 7))

    # Before the review's fix the close gave it back on the 7th: 1,300, as a late entry.
    assert _value(still_open) == pytest.approx(1000.0) and not still_open.late_entry
    assert _value(closed) == pytest.approx(1000.0) and not closed.late_entry
