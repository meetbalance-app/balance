"""A relay that refuses every mail stops the daily confirmation run after a few batches (#2243, item 2).

Since #2225 the launch mail ends once `_REFUSED_BATCHES` batches in a row came back with no mail
taken and rows given back. The daily run that mails a confirmation to the rows from before #2080
did not: with a relay answering 554 to every mail it opened a new connection for every fifty of its
up to two hundred rows, every day. It now ends the same way, and every row it claimed but did not
mail is given back for the next run. A batch the server took a mail from starts the count again.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.waitlist_signup import WaitlistSignup
from app.services import waitlist
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    WireSMTP,
    landing_on_fixture,
    wire_server_fixture,
)

pytestmark = pytest.mark.asyncio

RELAY_DENIED = (554, b"5.7.1 Relay access denied")


async def _unconfirmed(db: AsyncSession, emails: list[str]) -> None:
    db.add_all(WaitlistSignup(email=e, locale="en") for e in emails)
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


async def test_a_relay_refusing_every_mail_gets_a_bounded_number_of_connections(
    db_session: AsyncSession, wire_server: type[WireSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    emails = [f"signup-{i:03}@example.com" for i in range(waitlist.FIRST_MAILS_PER_RUN)]
    await _unconfirmed(db_session, emails)
    wire_server.rcpt_replies = dict.fromkeys(emails, RELAY_DENIED)
    calls = _count_connections(monkeypatch)

    assert await waitlist.mail_the_unconfirmed(db_session) == 0

    assert len(calls) == waitlist._REFUSED_BATCHES, "the run stopped; it did not try every batch"
    assert wire_server.delivered == []
    db_session.expire_all()
    rows = (await db_session.execute(select(WaitlistSignup.email, WaitlistSignup.confirmation_sent_at))).all()
    assert sorted(email for email, _ in rows) == sorted(emails), "a refused row was deleted"
    assert all(stamp is None for _, stamp in rows), "every row it claimed was given back"


async def test_a_batch_the_server_took_a_mail_from_starts_the_count_again(
    db_session: AsyncSession, wire_server: type[WireSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = waitlist._BATCH * (waitlist._REFUSED_BATCHES - 1)
    stuck = [f"a-stuck-{i:03}@example.com" for i in range(refused)]
    later = [f"b-later-{i:03}@example.com" for i in range(waitlist._BATCH)]
    last = [f"c-last-{i:03}@example.com" for i in range(waitlist.FIRST_MAILS_PER_RUN - refused - waitlist._BATCH)]
    await _unconfirmed(db_session, stuck + later + last)
    wire_server.rcpt_replies = dict.fromkeys(stuck + last, RELAY_DENIED)
    calls = _count_connections(monkeypatch)

    assert await waitlist.mail_the_unconfirmed(db_session) == len(later)

    assert len(calls) == -(-waitlist.FIRST_MAILS_PER_RUN // waitlist._BATCH), "a delivered batch reset the count"
    assert sorted(wire_server.delivered) == later
