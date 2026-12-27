"""The owner's waitlist screen behind the login (#2080): list, search, export, erase, the
unsubscribes and the launch mail — never reachable from the public landing, and every read of the
addresses logged without an address.
"""

from __future__ import annotations

import csv
import io
import logging
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
from fastapi.routing import iter_route_contexts
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import landing_static
from app.api import later_routers
from app.api.v1.endpoints import waitlist as waitlist_ep
from app.core.config import get_settings
from app.core.timezone import now_utc
from app.main import app
from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.models.waitlist_signup import WaitlistSignup, WaitlistUnsubscribe
from app.services import waitlist
from tests.test_auth_flow import _complete_setup
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    RecordingSMTP,
    WireSMTP,
    landing_on_fixture,
    link_in,
    mail_server_fixture,
    text_of,
    wire_server_fixture,
)

ADMIN = "/api/v1/system/waitlist"
pytestmark = pytest.mark.asyncio

WORDS = {
    "en": {"subject": "Balance Cloud is open", "body": "It is open.\n\nCome and see."},
    "nl": {"subject": "Balance Cloud is open", "body": "Hij is open.\n\nKom kijken."},
    "de": {"subject": "Balance Cloud ist offen", "body": "Sie ist offen.\n\nKomm vorbei."},
}


@pytest.fixture(autouse=True)
def _fresh_limits() -> Iterator[None]:
    for history in (waitlist_ep._signup_history, waitlist_ep._unsub_history, waitlist_ep._unsub_misses, waitlist_ep._confirm_history):
        history.clear()
    waitlist_ep._signup_hour.clear()
    yield


async def _add(db: AsyncSession, email: str, *, confirmed: bool = True, locale: str = "en") -> WaitlistSignup:
    """A row as the flow leaves it, written straight to the table."""
    now = now_utc()
    row = WaitlistSignup(
        email=email, locale=locale, confirmation_sent_at=now, confirmed_at=now if confirmed else None
    )
    db.add(row)
    await db.commit()
    return row


def _admin_routes() -> list[tuple[str, str]]:
    later_routers.include_the_rest()  # the screen's router waits until a request needs it
    found = sorted(
        (method, context.path)
        for context in iter_route_contexts(app.routes)
        if getattr(context, "path", "").startswith(ADMIN)
        for method in getattr(context, "methods", set())
    )
    assert len(found) >= 6, f"the walk found too few of the screen's routes: {found}"
    return found


def _concrete(path: str) -> str:
    return path.replace("{signup_id}", "1")


# ── Acceptance 6: no way in from the landing, none without a session ─────────


class _Upstream:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def request(self, method: str, url: str, **_kwargs: object) -> httpx.Response:
        self.calls.append(url)
        return httpx.Response(200, json={"items": ["leaked@example.com"]})


async def test_every_admin_route_is_a_404_through_the_landing(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>Balance landing</title>")
    landing = landing_static._build_app(str(dist))
    upstream = _Upstream()
    landing.state.upstream_client = upstream
    async with AsyncClient(transport=ASGITransport(app=landing), base_url="http://landing") as http:
        for method, path in _admin_routes():
            response = await http.request(method, _concrete(path))
            assert response.status_code == 404, (method, path, response.status_code)
            assert "json" not in response.headers.get("content-type", ""), (method, path)
            assert "leaked" not in response.text
    assert upstream.calls == []


async def test_every_admin_route_is_a_401_without_a_session(
    client: AsyncClient, db_session: AsyncSession, landing_on: None
) -> None:
    await _complete_setup(client)
    client.cookies.clear()
    for method, path in _admin_routes():
        response = await client.request(method, _concrete(path))
        assert response.status_code == 401, (method, path, response.status_code)


async def test_without_the_landing_the_screen_is_not_there(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LANDING_PAGE", "false")
    get_settings.cache_clear()
    for method, path in _admin_routes():
        assert (await client.request(method, _concrete(path))).status_code == 404, (method, path)


# ── Points 1 and 2: the list and the search ─────────────────────────────────


async def test_the_list_holds_the_confirmed_with_their_language_and_consent(
    client: AsyncClient, db_session: AsyncSession, landing_on: None
) -> None:
    await _add(db_session, "anna@example.com", locale="nl")
    await _add(db_session, "bert@example.org", locale="de")
    await _add(db_session, "waiting@example.com", confirmed=False)

    whole = (await client.get(ADMIN)).json()
    assert [(i["email"], i["locale"]) for i in whole["items"]] == [("anna@example.com", "nl"), ("bert@example.org", "de")]
    assert all(i["confirmed_at"] for i in whole["items"])
    assert (whole["total"], whole["pending"]) == (2, 1)

    found = (await client.get(ADMIN, params={"q": "EXAMPLE.ORG"})).json()
    assert [i["email"] for i in found["items"]] == ["bert@example.org"] and found["total"] == 1
    assert (await client.get(ADMIN, params={"q": "waiting"})).json()["items"] == []


# ── Acceptance 7: the export ──────────────────────────────────────────────────


async def test_the_export_holds_only_confirmed_rows_in_three_columns_and_no_formula(
    client: AsyncClient, db_session: AsyncSession, landing_on: None
) -> None:
    await _add(db_session, "plain@example.com", locale="nl")
    await _add(db_session, "=1+2@example.com")
    await _add(db_session, "@sum@example.com")
    await _add(db_session, "pending@example.com", confirmed=False)

    response = await client.get(f"{ADMIN}/export.csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == ["email", "locale", "confirmed_at"]
    assert all(len(r) == 3 for r in rows)
    emails = [r[0] for r in rows[1:]]
    assert "pending@example.com" not in emails and len(emails) == 3
    assert "'=1+2@example.com" in emails and "'@sum@example.com" in emails
    assert not any(e.startswith(("=", "+", "-", "@")) for e in emails)


# ── Point 4: erase on request ────────────────────────────────────────────────


async def test_an_erasure_removes_the_row_and_leaves_no_fingerprint(
    client: AsyncClient, db_session: AsyncSession, landing_on: None
) -> None:
    row = await _add(db_session, "erase-me@example.com")
    assert (await client.delete(f"{ADMIN}/{row.id}")).status_code == 204
    assert (await client.delete(f"{ADMIN}/{row.id}")).status_code == 404
    db_session.expire_all()
    assert (await db_session.execute(select(func.count(WaitlistSignup.id)))).scalar_one() == 0
    assert (await db_session.execute(select(func.count(WaitlistUnsubscribe.id)))).scalar_one() == 0


# ── Point 5: who unsubscribed, and when ──────────────────────────────────────


async def test_the_unsubscribes_by_month_and_one_address_looked_up(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await client.post("/api/v1/waitlist/signups", json={"email": "left@example.com"})
    await client.post(link_in(mail_server.to("left@example.com")[0], "unsubscribe")[0])

    stats = (await client.get(f"{ADMIN}/unsubscribes")).json()
    assert stats["total"] == 1 and sum(m["count"] for m in stats["months"]) == 1
    assert "left@example.com" not in str(stats)

    yes = (await client.post(f"{ADMIN}/unsubscribes/lookup", json={"email": " Left@Example.com "})).json()
    no = (await client.post(f"{ADMIN}/unsubscribes/lookup", json={"email": "other@example.com"})).json()
    assert yes["unsubscribed"] is True and yes["unsubscribed_at"]
    assert no == {"unsubscribed": False, "unsubscribed_at": None}


# ── Acceptance 8: every read logged, never with the address ──────────────────


async def test_opening_searching_exporting_and_erasing_each_log_one_row_without_an_address(
    client: AsyncClient, db_session: AsyncSession, landing_on: None, caplog: pytest.LogCaptureFixture
) -> None:
    first_id = (await _add(db_session, "logged@example.com")).id
    await _add(db_session, "second@example.com")

    async def events() -> list[ActivityEvent]:
        db_session.expire_all()
        return list((await db_session.execute(select(ActivityEvent).order_by(ActivityEvent.id))).scalars())

    steps = [
        ("waitlist.viewed", lambda: client.get(ADMIN), 2),
        ("waitlist.searched", lambda: client.get(ADMIN, params={"q": "logged"}), 1),
        ("waitlist.exported", lambda: client.get(f"{ADMIN}/export.csv"), 2),
        ("waitlist.searched", lambda: client.post(f"{ADMIN}/unsubscribes/lookup", json={"email": "logged@example.com"}), 0),
        ("waitlist.deleted", lambda: client.delete(f"{ADMIN}/{first_id}"), 1),
    ]
    with caplog.at_level(logging.INFO, logger="app.security"):
        for event, call, rows in steps:
            before = len(await events())
            response = await call()
            assert response.status_code < 300, (event, response.text)
            after = await events()
            assert len(after) == before + 1, f"{event}: {len(after) - before} rows"
            row = after[-1]
            assert (row.kind, row.event, row.detail_json.get("rows")) == ("waitlist", event, rows)
            assert "@" not in str(row.detail_json)

    lines = [r.getMessage() for r in caplog.records if r.name == "app.security"]
    assert len(lines) == len(steps), lines
    assert all("waitlist" in line and "@" not in line for line in lines), lines
    assert (await client.get("/api/v1/activity", params={"kind": "waitlist"})).status_code == 200


# ── Point 16: the launch mail ────────────────────────────────────────────────


async def test_the_launch_mail_goes_once_to_every_confirmed_address_in_its_language(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _add(db_session, "en@example.com", locale="en")
    await _add(db_session, "nl@example.com", locale="nl")
    await _add(db_session, "pending@example.com", confirmed=False, locale="de")

    first = await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})
    assert first.status_code == 200, first.text
    assert first.json() == {"sent": 2, "failed": 0, "deferred": 0, "remaining": 0}
    dutch = mail_server.to("nl@example.com")
    assert len(dutch) == 1 and "Kom kijken." in text_of(dutch[0])
    assert dutch[0]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert dutch[0]["List-Unsubscribe"].startswith("<https://meetbalance.app/api/v1/waitlist/unsubscribe?token=")
    assert mail_server.to("pending@example.com") == []

    second = await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})
    assert second.json() == {"sent": 0, "failed": 0, "deferred": 0, "remaining": 0}
    assert len(mail_server.sent) == 2, "a second run mailed somebody twice"
    db_session.expire_all()
    stamped = (await db_session.execute(select(WaitlistSignup.launch_mailed_at).where(
        WaitlistSignup.confirmed_at.is_not(None)))).scalars().all()
    assert all(stamped) and await db_session.get(AppSetting, waitlist.LAUNCH_SETTING) is not None


async def test_a_mailbox_refused_for_good_is_not_given_back_to_the_launch(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """A mailbox that is gone stays gone (#2145): its row keeps its stamp, so no later run tries it."""
    await _add(db_session, "fine@example.com")
    await _add(db_session, "bounces@example.com")
    mail_server.refused = {"bounces@example.com"}

    result = (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).json()
    assert result == {"sent": 1, "failed": 1, "deferred": 0, "remaining": 0}
    mail_server.refused = set()
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).json() == {
        "sent": 0, "failed": 0, "deferred": 0, "remaining": 0
    }
    assert mail_server.to("bounces@example.com") == []


@pytest.mark.parametrize("dead", [1, 50], ids=["one-dead", "a-whole-batch-dead"])
async def test_dead_addresses_at_the_head_hold_back_no_later_batch(
    db_session: AsyncSession, mail_server: type[RecordingSMTP], dead: int
) -> None:
    """#2145, item 1: the refused row was given back and the run stopped after its batch, so the
    next run claimed it first again: 49 mails a click, and a head of 50 dead addresses held back
    every later row for good. One click now mails every live address once."""
    emails = [f"reader-{i:03}@example.com" for i in range(120)]
    db_session.add_all(
        WaitlistSignup(email=e, locale="en", confirmation_sent_at=now_utc(), confirmed_at=now_utc()) for e in emails
    )
    await db_session.commit()
    mail_server.refused = set(emails[:dead])

    result = await waitlist.send_launch_mail(db_session, {k: (v["subject"], v["body"]) for k, v in WORDS.items()})
    assert (result.sent, result.failed, result.remaining) == (120 - dead, dead, 0)
    assert sorted(m["To"] for m in mail_server.sent) == emails[dead:]


async def test_a_relay_refusal_at_the_launch_gives_every_row_back_and_refuses_no_address(
    client: AsyncClient, db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    """A server that will not relay refuses no mailbox (#2143): no address counts as refused, both
    rows wait, and the next run mails them. The result counts them apart (#2174, item 4): it said
    "refused 0", as after a run with nothing wrong, so a misconfigured mail server showed no sign."""
    await _add(db_session, "first@example.com")
    await _add(db_session, "second@example.com")
    wire_server.rcpt_replies = dict.fromkeys(("first@example.com", "second@example.com"), (554, b"5.7.1 Relay access denied"))

    first = await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})
    assert first.json() == {"sent": 0, "failed": 0, "deferred": 2, "remaining": 2}, first.text
    wire_server.rcpt_replies = {}
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).json()["sent"] == 2


async def test_a_launch_batch_the_server_took_stays_sent_whatever_it_answers_to_quit(
    client: AsyncClient, db_session: AsyncSession, wire_server: type[WireSMTP]
) -> None:
    """Both mails went; a QUIT answered with something other than 221 gives neither row back, so a
    second click mails nobody twice."""
    await _add(db_session, "first@example.com")
    await _add(db_session, "second@example.com")
    wire_server.quit_reply = (500, b"5.5.1 what")

    first = await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})
    assert first.json() == {"sent": 2, "failed": 0, "deferred": 0, "remaining": 0}, first.text
    second = await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})
    assert second.json() == {"sent": 0, "failed": 0, "deferred": 0, "remaining": 0}
    assert sorted(wire_server.delivered) == ["first@example.com", "second@example.com"]


async def test_the_launch_mail_needs_every_language_and_a_mail_server(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    await _add(db_session, "someone@example.com")
    partial = {"en": WORDS["en"], "nl": WORDS["nl"]}
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": partial})).status_code == 422
    blank = {**WORDS, "de": {"subject": " ", "body": "x"}}
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": blank})).status_code == 422

    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).status_code == 503
    assert mail_server.sent == []


async def test_a_subject_with_a_line_break_stays_one_header(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _add(db_session, "inject@example.com")
    words = {**WORDS, "en": {"subject": "Open\r\nBcc: victim@example.net", "body": "Hi"}}
    await client.post(f"{ADMIN}/launch-mail", json={"texts": words})
    mail = mail_server.to("inject@example.com")[0]
    assert mail["Bcc"] is None and "victim@example.net" in mail["Subject"]


async def test_nothing_older_than_a_launch_run_is_needed_to_send(
    db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """The run claims before it sends: a row stamped by a run a moment ago is not mailed again."""
    row = await _add(db_session, "claimed@example.com")
    row.launch_mailed_at = now_utc() - timedelta(seconds=1)
    await db_session.commit()
    result = await waitlist.send_launch_mail(db_session, {k: (v["subject"], v["body"]) for k, v in WORDS.items()})
    assert (result.sent, mail_server.sent) == (0, [])


async def test_a_launch_run_the_server_cannot_take_starts_no_thirty_days(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """Every row goes 30 days after the launch mail: a run that sent nothing must not start them."""
    await _add(db_session, "waiting@example.com")
    mail_server.down = True
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).status_code == 502
    db_session.expire_all()
    assert await db_session.get(AppSetting, waitlist.LAUNCH_SETTING) is None
    assert (await db_session.execute(select(WaitlistSignup.launch_mailed_at))).scalars().all() == [None]


async def test_a_connection_that_drops_mid_run_keeps_what_went_and_gives_back_the_rest(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """Mails the server took stay stamped: giving them back would mail them twice on the next run."""
    for name in ("first", "second", "third"):
        await _add(db_session, f"{name}@example.com")
    mail_server.drops_after = 1

    result = (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).json()
    assert result == {"sent": 1, "failed": 0, "deferred": 2, "remaining": 2}
    mail_server.drops_after = None
    assert (await client.post(f"{ADMIN}/launch-mail", json={"texts": WORDS})).json()["sent"] == 2
    assert sorted(m["To"] for m in mail_server.sent) == [
        "first@example.com", "second@example.com", "third@example.com"
    ], "an address was mailed twice, or not at all"
