"""Rows refused with a reply that is not final hold back no later row of the same run (#2174, item 3).

Since #2143 a relay's, a policy's or a full mailbox's refusal gives a row back for the next run
rather than deleting it. Both runs read their rows in id order, and both stopped at the first batch
that gave a row back. So fifty such rows at the lowest ids took the one batch of every run, and no
later signup was ever mailed: not by the daily confirmation run, not by the launch mail. A run now
goes on past the rows it gave back, and those still wait for the next run.
"""

from __future__ import annotations

from collections import Counter

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc
from app.models.waitlist_signup import WaitlistSignup
from app.services import waitlist
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    WireSMTP,
    landing_on_fixture,
    wire_server_fixture,
)

pytestmark = pytest.mark.asyncio

STUCK = [f"stuck-{i:03}@example.com" for i in range(50)]
LATER = [f"later-{i:03}@example.com" for i in range(70)]
RELAY_DENIED = (554, b"5.7.1 Relay access denied")
WORDS = dict.fromkeys(waitlist.LOCALES, ("Balance Cloud is open", "It is open."))


async def _stamps(db: AsyncSession, column: str) -> dict[str, bool]:
    db.expire_all()
    rows = (await db.execute(select(WaitlistSignup))).scalars()
    return {row.email: getattr(row, column) is not None for row in rows}


async def test_the_launch_mail_reaches_every_row_behind_fifty_it_gave_back(
    db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    now = now_utc()
    db_session.add_all(
        WaitlistSignup(email=e, locale="en", confirmation_sent_at=now, confirmed_at=now) for e in STUCK + LATER
    )
    await db_session.commit()
    wire_server.rcpt_replies = dict.fromkeys(STUCK, RELAY_DENIED)

    result = await waitlist.send_launch_mail(db_session, WORDS)

    assert sorted(wire_server.delivered) == LATER
    assert (result.sent, result.failed, result.deferred, result.remaining) == (70, 0, 50, 50)
    stamped = await _stamps(db_session, "launch_mailed_at")
    assert {e for e, done in stamped.items() if not done} == set(STUCK), "a given-back row kept its stamp"

    wire_server.rcpt_replies = {}
    again = await waitlist.send_launch_mail(db_session, WORDS)
    assert (again.sent, again.deferred, again.remaining) == (50, 0, 0)
    assert Counter(wire_server.delivered) == dict.fromkeys(STUCK + LATER, 1), "an address was mailed twice"


async def test_the_daily_confirmation_run_reaches_every_row_behind_fifty_it_gave_back(
    db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    db_session.add_all(WaitlistSignup(email=e, locale="en", created_at=now_utc()) for e in STUCK + LATER)
    await db_session.commit()
    wire_server.rcpt_replies = dict.fromkeys(STUCK, RELAY_DENIED)

    assert await waitlist.mail_the_unconfirmed(db_session) == 70

    assert sorted(wire_server.delivered) == LATER
    stamped = await _stamps(db_session, "confirmation_sent_at")
    assert {e for e, done in stamped.items() if not done} == set(STUCK), "a given-back row kept its stamp"

    wire_server.rcpt_replies = {}
    assert await waitlist.mail_the_unconfirmed(db_session) == 50
    assert Counter(wire_server.delivered) == dict.fromkeys(STUCK + LATER, 1), "an address was mailed twice"
