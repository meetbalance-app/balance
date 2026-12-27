"""A relay that refuses every mail stops the launch mail after a few batches (#2225, item 2).

Since #2174 the launch mail goes on past a batch it gave back, so fifty refused rows at the head
hold no later row back. But a relay answering 554 to every mail then got a new connection for every
fifty rows, through the whole confirmed list, in one click. A run now stops once
`_REFUSED_BATCHES` batches in a row came back with no mail taken and rows given back: every row
it did not reach waits, counted as remaining, for the next run. A batch the server took a mail
from starts the count again, so refused rows between deliverable ones hold none of them back.
"""

from __future__ import annotations

from collections.abc import Sequence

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

RELAY_DENIED = (554, b"5.7.1 Relay access denied")
WORDS = dict.fromkeys(waitlist.LOCALES, ("Balance Cloud is open", "It is open."))


async def _confirmed(db: AsyncSession, emails: list[str]) -> None:
    now = now_utc()
    db.add_all(WaitlistSignup(email=e, locale="en", confirmation_sent_at=now, confirmed_at=now) for e in emails)
    await db.commit()


def _count_connections(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """One entry per call of `send`, which opens one connection to the mail server per batch."""
    calls: list[int] = []
    real = waitlist.send

    async def counted(batch: Sequence[waitlist.Outgoing]) -> list[bool | None]:
        calls.append(len(batch))
        return await real(batch)

    monkeypatch.setattr(waitlist, "send", counted)
    return calls


@pytest.mark.parametrize("rows", [200, 400])
async def test_a_relay_refusing_every_mail_gets_a_bounded_number_of_connections(
    db_session: AsyncSession, wire_server: type[WireSMTP], monkeypatch: pytest.MonkeyPatch, rows: int
) -> None:
    emails = [f"signup-{i:03}@example.com" for i in range(rows)]
    await _confirmed(db_session, emails)
    wire_server.rcpt_replies = dict.fromkeys(emails, RELAY_DENIED)
    calls = _count_connections(monkeypatch)

    result = await waitlist.send_launch_mail(db_session, WORDS)

    assert len(calls) == waitlist._REFUSED_BATCHES, "the run stopped; it did not grow with the list"
    assert (result.sent, result.failed) == (0, 0)
    assert result.deferred == waitlist._REFUSED_BATCHES * waitlist._BATCH, "the refused rows are counted"
    assert result.remaining == rows, "every row waits for the next run"
    db_session.expire_all()
    stamped = (await db_session.execute(
        select(WaitlistSignup.id).where(WaitlistSignup.launch_mailed_at.is_not(None)))).all()
    assert stamped == [], "every refused row was given back"


async def test_a_batch_the_server_took_a_mail_from_starts_the_count_again(
    db_session: AsyncSession, wire_server: type[WireSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = waitlist._BATCH * (waitlist._REFUSED_BATCHES - 1)
    stuck = [f"a-stuck-{i:03}@example.com" for i in range(refused)]
    later = [f"b-later-{i:03}@example.com" for i in range(waitlist._BATCH)]
    again = [f"c-stuck-{i:03}@example.com" for i in range(refused)]
    last = [f"d-last-{i:03}@example.com" for i in range(10)]
    await _confirmed(db_session, stuck + later + again + last)
    wire_server.rcpt_replies = dict.fromkeys(stuck + again, RELAY_DENIED)

    result = await waitlist.send_launch_mail(db_session, WORDS)

    assert sorted(wire_server.delivered) == sorted(later + last)
    assert (result.sent, result.deferred, result.remaining) == (len(later + last), 2 * refused, 2 * refused)
