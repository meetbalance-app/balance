"""A filled honeypot stores nothing, and says nothing about having noticed (#129, step 1).

A bot walking the landing form fills every input it finds, including one no reader can see. The
confirmation step that followed (#2080) changes none of this: a trapped request sends no mail and
stores no pending row, and answers as a clean one does.

THE TWO RESPONSES MUST BE INDISTINGUISHABLE. A trap that answers differently is a tutorial: a
bot that can tell rejection from acceptance learns to leave the field empty, and the next run
gets through. That is why the assertions below compare the trapped response to the clean one
rather than checking it for a rejection.
"""

from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.api.v1.endpoints.waitlist import _signup_history, _signup_hour
from app.models.waitlist_signup import WaitlistSignup
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    RecordingSMTP,
    landing_on_fixture,
    mail_server_fixture,
)


@pytest.fixture(autouse=True)
def _landing_and_mail(mail_server: type[RecordingSMTP]) -> Iterator[None]:
    """The landing on (#2019) and a mail server that records: without one, every signup is a 503."""
    yield


@pytest.fixture(autouse=True)
def _fresh_rate_bucket() -> None:
    """The throttle is a module-level dict keyed on client IP, and every test here is one IP.

    Five signups per minute is the product's limit; without this the third test spends the
    budget the first two left and reads a 429 as a row that was not stored. Note what this does
    NOT change: a trapped request is still counted before it is discarded, so a bot filling the
    honeypot spends its own quota. That is deliberate and is asserted nowhere else.
    """
    _signup_history.clear()
    _signup_hour.clear()


async def _count(session) -> int:
    return int((await session.execute(select(func.count()).select_from(WaitlistSignup))).scalar_one())


@pytest.mark.asyncio
async def test_filled_honeypot_stores_no_row(client: AsyncClient, db_session) -> None:
    before = await _count(db_session)

    trapped = await client.post(
        "/api/v1/waitlist/signups",
        json={"email": "bot@example.com", "source": "landing", "company": "Acme Ltd"},
    )

    assert trapped.status_code == 202
    assert await _count(db_session) == before, "a filled honeypot must leave the table untouched"
    assert RecordingSMTP.sent == [], "a filled honeypot mailed the address it carried"


@pytest.mark.asyncio
async def test_the_trap_is_silent(client: AsyncClient, db_session) -> None:
    """The trapped answer is byte-for-byte the clean one — status and body both."""
    clean = await client.post(
        "/api/v1/waitlist/signups",
        json={"email": "reader@example.com", "source": "landing"},
    )
    trapped = await client.post(
        "/api/v1/waitlist/signups",
        json={"email": "other-bot@example.com", "source": "landing", "company": "x"},
    )

    assert (trapped.status_code, trapped.json()) == (clean.status_code, clean.json())


@pytest.mark.asyncio
async def test_an_empty_honeypot_is_a_reader(client: AsyncClient, db_session) -> None:
    """Whitespace is not a fill. A browser that submits an untouched field sends "" or nothing."""
    before = await _count(db_session)

    for payload in (
        {"email": "a@example.com", "source": "landing"},
        {"email": "b@example.com", "source": "landing", "company": ""},
        {"email": "c@example.com", "source": "landing", "company": "   "},
        {"email": "d@example.com", "source": "landing", "company": None},
    ):
        res = await client.post("/api/v1/waitlist/signups", json=payload)
        assert res.status_code == 202

    assert await _count(db_session) == before + 4, "every one of these is a reader signing up"
