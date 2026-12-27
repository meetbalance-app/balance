"""The waitlist's terms (#2080, the owner's decisions of 5 October 2026, point 15 and answer 2a).

A pending row goes seven days after its confirmation mail, a confirmed one 24 months after its
click, and every row 30 days after the launch mail; a fingerprint goes 24 months after its
unsubscribe, or with the rows after the launch. The rows from before the double opt-in each get one
confirmation mail, and the seven days run from it.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.timezone import now_utc
from app.models.app_setting import AppSetting
from app.models.waitlist_signup import WaitlistSignup, WaitlistUnsubscribe
from app.services import waitlist
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    RecordingSMTP,
    WireSMTP,
    landing_on_fixture,
    mail_server_fixture,
    wire_server_fixture,
)

pytestmark = pytest.mark.asyncio
DAY = timedelta(days=1)


async def _left(db: AsyncSession) -> set[str]:
    db.expire_all()
    return set((await db.execute(select(WaitlistSignup.email))).scalars())


def _row(email: str, **stamps: datetime | None) -> WaitlistSignup:
    created = stamps.pop("created_at", None) or now_utc()
    return WaitlistSignup(email=email, locale="en", created_at=created, **stamps)


async def test_the_terms_remove_each_row_on_its_own_day(db_session: AsyncSession) -> None:
    """Acceptance 9, the first two terms, each with a row a day inside it that stays."""
    now = now_utc()
    db_session.add_all([
        _row("pending-gone@example.com", confirmation_sent_at=now - 7 * DAY - DAY / 24),
        _row("pending-kept@example.com", confirmation_sent_at=now - 6 * DAY),
        _row("confirmed-gone@example.com", confirmed_at=now - waitlist.CONFIRMED_KEPT - DAY),
        _row("confirmed-kept@example.com", confirmed_at=now - waitlist.CONFIRMED_KEPT + DAY),
        # A row from before the double opt-in that no mail ever reached: not the seven days, which
        # run from a mail, but at most the 24 months.
        _row("never-mailed-kept@example.com", created_at=now - 300 * DAY),
        _row("never-mailed-gone@example.com", created_at=now - waitlist.CONFIRMED_KEPT - DAY),
    ])
    await db_session.commit()

    gone = await waitlist.apply_terms(db_session, now)
    assert await _left(db_session) == {
        "pending-kept@example.com", "confirmed-kept@example.com", "never-mailed-kept@example.com"
    }
    assert gone["rows"] == 3


async def test_every_row_goes_thirty_days_after_the_launch_mail(db_session: AsyncSession) -> None:
    """Acceptance 9, the third term: confirmed, pending and launch-mailed alike."""
    now = now_utc()
    launch = now - 31 * DAY
    db_session.add_all([
        _row("mailed@example.com", confirmed_at=launch - DAY, launch_mailed_at=launch),
        _row("confirmed-after@example.com", confirmed_at=launch + DAY, created_at=launch + DAY / 2),
        _row("pending@example.com", confirmation_sent_at=now - DAY, created_at=launch + 2 * DAY),
        # Signed up after the thirty days: the launch has nothing to say about it.
        _row("later@example.com", confirmation_sent_at=now - DAY, created_at=now - DAY / 2),
    ])
    db_session.add(AppSetting(key=waitlist.LAUNCH_SETTING, value=launch.isoformat()))
    await db_session.commit()

    await waitlist.apply_terms(db_session, now - 2 * DAY)
    assert len(await _left(db_session)) == 4, "29 days after the launch mail a row went"
    await waitlist.apply_terms(db_session, now)
    assert await _left(db_session) == {"later@example.com"}


async def test_a_fingerprint_goes_after_24_months_or_with_the_rows_after_the_launch(db_session: AsyncSession) -> None:
    now = now_utc()
    db_session.add_all([
        WaitlistUnsubscribe(fingerprint="a" * 64, unsubscribed_at=now - waitlist.UNSUBSCRIBED_KEPT - DAY),
        WaitlistUnsubscribe(fingerprint="b" * 64, unsubscribed_at=now - 400 * DAY),
    ])
    await db_session.commit()
    assert (await waitlist.apply_terms(db_session, now))["fingerprints"] == 1

    db_session.add(AppSetting(key=waitlist.LAUNCH_SETTING, value=(now - 31 * DAY).isoformat()))
    await db_session.commit()
    await waitlist.apply_terms(db_session, now)
    db_session.expire_all()
    assert (await db_session.execute(select(WaitlistUnsubscribe))).scalars().all() == []


async def test_the_rows_from_before_get_one_confirmation_mail_each(
    db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """The owner's answer 2a: once a mail server is set, each row that never confirmed gets one
    mail, and only one; the seven days run from it; a mailbox that does not exist goes at once."""
    db_session.add_all([_row("old-1@example.com"), _row("old-2@example.com"), _row("nobody@example.com")])
    await db_session.commit()
    mail_server.refused = {"nobody@example.com"}

    assert await waitlist.mail_the_unconfirmed(db_session) == 2
    assert await waitlist.mail_the_unconfirmed(db_session) == 0, "a second run mailed again"
    assert {m["To"] for m in mail_server.sent} == {"old-1@example.com", "old-2@example.com"}
    assert await _left(db_session) == {"old-1@example.com", "old-2@example.com"}
    stamped = (await db_session.execute(select(WaitlistSignup.confirmation_sent_at))).scalars().all()
    assert all(stamped)
    assert all(row.confirmed_at is None for row in (await db_session.execute(select(WaitlistSignup))).scalars())

    eight_days = now_utc() + 8 * DAY
    await waitlist.apply_terms(db_session, eight_days)
    assert await _left(db_session) == set(), "an old row nobody clicked stayed past its seven days"


async def test_without_a_mail_server_the_rows_from_before_wait_and_stay(
    db_session: AsyncSession, landing_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()
    db_session.add(_row("old@example.com"))
    await db_session.commit()

    assert await waitlist.mail_the_unconfirmed(db_session) == 0
    await waitlist.apply_terms(db_session, now_utc() + 30 * DAY)
    assert await _left(db_session) == {"old@example.com"}


async def test_a_server_that_does_not_answer_leaves_the_rows_for_the_next_run(
    db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    db_session.add(_row("patient@example.com"))
    await db_session.commit()
    mail_server.down = True
    assert await waitlist.mail_the_unconfirmed(db_session) == 0
    db_session.expire_all()
    row = (await db_session.execute(select(WaitlistSignup))).scalar_one()
    assert row.confirmation_sent_at is None, "the seven days started without a mail"
    mail_server.down = False
    assert await waitlist.mail_the_unconfirmed(db_session) == 1


async def test_a_server_that_drops_mid_run_keeps_the_mails_it_took(
    db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    db_session.add_all([_row("one@example.com"), _row("two@example.com")])
    await db_session.commit()
    mail_server.drops_after = 1
    assert await waitlist.mail_the_unconfirmed(db_session) == 1
    mail_server.drops_after = None
    assert await waitlist.mail_the_unconfirmed(db_session) == 1
    assert sorted(m["To"] for m in mail_server.sent) == ["one@example.com", "two@example.com"]


async def _stamped(db: AsyncSession) -> dict[str, bool]:
    db.expire_all()
    rows = (await db.execute(select(WaitlistSignup))).scalars()
    return {row.email: row.confirmation_sent_at is not None for row in rows}


async def test_an_address_no_mail_can_reach_goes_and_the_rows_around_it_are_mailed_once(
    db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    """Answer 2a past an address the client cannot send to (smtplib speaks ASCII on the wire): the
    rows before and after it each get one mail over three daily runs, are stamped, and it goes."""
    db_session.add_all([_row("ann@example.com"), _row("jöe@example.com"), _row("zoe@example.com")])
    await db_session.commit()

    for _ in range(3):
        await waitlist.mail_the_unconfirmed(db_session)
    assert Counter(wire_server.delivered) == {"ann@example.com": 1, "zoe@example.com": 1}
    assert await _stamped(db_session) == {"ann@example.com": True, "zoe@example.com": True}


@pytest.mark.parametrize(
    ("stage", "reply"),
    [
        ("rcpt", (450, b"4.2.0 greylisted, try again later")),
        ("rcpt", (451, b"4.7.1 rate limited, try again later")),
        ("rcpt", (452, b"4.2.2 mailbox full")),
        ("rcpt", (421, b"4.7.0 too many connections, closing")),
        ("data", (451, b"4.7.0 submission quota exceeded, try again later")),
        ("data", (421, b"4.4.2 timeout, closing")),
        ("data", (554, b"5.7.1 message refused")),
        # A 5xx at RCPT that is not the mailbox's (#2143): a relay's, a policy's or the sender's.
        ("rcpt", (554, b"5.7.1 <bob@example.com>: Relay access denied")),
        ("rcpt", (550, b"5.7.1 Unable to relay")),
        ("rcpt", (553, b"sorry, that domain isn't in my list of allowed rcpthosts (#5.7.1)")),
        ("rcpt", (550, b"relay not permitted")),
        ("rcpt", (550, b"5.1.8 <waitlist@example.test>: Sender address rejected: Domain not found")),
        ("rcpt", (550, b"Verification failed for <waitlist@example.test>\nSender verify failed")),
        ("rcpt", (552, b"5.2.2 mailbox full")),
        # A bare 5xx that names no mailbox gone (#2165, item 4): a blocklist, a policy, a login, and
        # RFC 5321's own 550 text, which it gives for "no access" and "policy reasons" too.
        ("rcpt", (550, b"Client host [192.0.2.1] blocked using zen.spamhaus.org")),
        ("rcpt", (550, b"Access denied")),
        ("rcpt", (550, b"Administrative prohibition")),
        ("rcpt", (553, b"Authentication is required to send mail as <waitlist@example.test>")),
        ("rcpt", (550, b"Requested action not taken: mailbox unavailable")),
    ],
)
async def test_a_refusal_that_is_not_the_mailboxs_final_word_keeps_the_row_for_the_next_run(
    db_session: AsyncSession, wire_server: type[WireSMTP], stage: str, reply: tuple[int, bytes]
) -> None:
    """Answer 2a: only a mailbox refused for good (an address code at RCPT) loses its one mail. A
    "try later", a refusal of the message itself, or a relay's, a policy's or the sender's refusal
    leaves the row unstamped, and the next run mails it once."""
    db_session.add_all([_row("ann@example.com"), _row("bob@example.com"), _row("zoe@example.com")])
    await db_session.commit()
    (wire_server.rcpt_replies if stage == "rcpt" else wire_server.data_replies)["bob@example.com"] = reply

    await waitlist.mail_the_unconfirmed(db_session)
    first = await _stamped(db_session)
    assert first["ann@example.com"] and first.get("bob@example.com") is False, first

    wire_server.rcpt_replies, wire_server.data_replies = {}, {}
    await waitlist.mail_the_unconfirmed(db_session)
    await waitlist.mail_the_unconfirmed(db_session)
    assert Counter(wire_server.delivered) == {"ann@example.com": 1, "bob@example.com": 1, "zoe@example.com": 1}
    assert all((await _stamped(db_session)).values())


async def test_a_relay_that_refuses_to_relay_deletes_no_one(
    db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    """A mail server that refuses every recipient on policy (#2143): the run deleted each row as a
    mailbox gone for good. Every row stays, unstamped, and each is mailed once when it relays."""
    addresses = ["ann@example.com", "bob@example.com", "zoe@example.com"]
    db_session.add_all([_row(address) for address in addresses])
    await db_session.commit()
    wire_server.rcpt_replies = dict.fromkeys(addresses, (554, b"5.7.1 Relay access denied"))

    assert await waitlist.mail_the_unconfirmed(db_session) == 0
    assert await _stamped(db_session) == dict.fromkeys(addresses, False)

    wire_server.rcpt_replies = {}
    assert await waitlist.mail_the_unconfirmed(db_session) == 3
    assert Counter(wire_server.delivered) == dict.fromkeys(addresses, 1)


@pytest.mark.parametrize(
    "reply",
    [
        (550, b"5.1.1 no such mailbox"),
        (550, b"5.1.10 RESOLVER.ADR.RecipientNotFound; Recipient not found by SMTP address lookup"),
        (553, b"5.1.3 bad recipient address syntax"),
        (550, b"Unrouteable address"),
        (551, b"User not local; please try <nobody@example.net>"),
        # Without an enhanced code, a reply that says the mailbox is not there (#2165, item 4).
        (550, b"<nobody@example.com>... User unknown"),
        (550, b"No such user here"),
        (550, b"Mailbox does not exist"),
        (550, b"Recipient address rejected: unknown user"),
        (553, b"Invalid recipient <nobody@example.com>"),
    ],
)
async def test_a_mailbox_refused_for_good_goes_at_once(
    db_session: AsyncSession, wire_server: type[WireSMTP], reply: tuple[int, bytes]
) -> None:
    db_session.add_all([_row("ann@example.com"), _row("nobody@example.com")])
    await db_session.commit()
    wire_server.rcpt_replies["nobody@example.com"] = reply

    assert await waitlist.mail_the_unconfirmed(db_session) == 1
    assert await _stamped(db_session) == {"ann@example.com": True}


async def test_an_odd_answer_to_quit_keeps_the_mails_that_went(
    db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    """The server took both mails, then answered QUIT with something other than 221: that changes
    nothing about the mails, so both rows stay stamped and no run mails them again."""
    db_session.add_all([_row("one@example.com"), _row("two@example.com")])
    await db_session.commit()
    wire_server.quit_reply = (500, b"5.5.1 what")

    assert await waitlist.mail_the_unconfirmed(db_session) == 2
    assert await waitlist.mail_the_unconfirmed(db_session) == 0
    assert Counter(wire_server.delivered) == {"one@example.com": 1, "two@example.com": 1}


async def test_the_daily_job_mails_the_rows_from_before_only_once_the_waitlist_is_switched_on(
    db_session: AsyncSession, own_session: None, mail_server: type[RecordingSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#2145, item 2: a landing install with a mail server set for its alerts mailed every row from
    before the double opt-in on its first daily run, with no waitlist switch and the privacy page
    still a draft. With the switch off no mail goes and the terms still run; on, each gets its one."""
    from app.main import _scheduled_waitlist_terms

    monkeypatch.delenv("WAITLIST_MAIL_OLD_SIGNUPS", raising=False)
    get_settings.cache_clear()
    db_session.add_all([
        _row("old@example.com"),
        _row("past-its-term@example.com", created_at=now_utc() - waitlist.CONFIRMED_KEPT - DAY),
    ])
    await db_session.commit()

    await _scheduled_waitlist_terms()
    assert mail_server.sent == [], "the daily job mailed a row from before with the switch off"
    assert await _left(db_session) == {"old@example.com"}, "the terms did not run with the switch off"

    monkeypatch.setenv("WAITLIST_MAIL_OLD_SIGNUPS", "true")
    get_settings.cache_clear()
    await _scheduled_waitlist_terms()
    assert [m["To"] for m in mail_server.sent] == ["old@example.com"]
