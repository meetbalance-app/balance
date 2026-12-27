"""The waitlist's double opt-in and one-click unsubscribe (#2080, with #129's confirmation step).

A signup is a pending row and one confirmation mail; only the request the confirmation page sends
puts the address on the list, and opening a link (what a mail scanner does) changes nothing. Every
mail can be left in one click, and an unsubscribe leaves only a keyed fingerprint and a date. The
acceptance points of #2080 are named on the tests that measure them.
"""

from __future__ import annotations

import ast
import asyncio
import re
from collections.abc import Iterator
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import cast

import pytest
from fastapi import HTTPException, Request
from httpx import AsyncClient
from sqlalchemy import func, inspect, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import waitlist as waitlist_ep
from app.core.config import get_settings
from app.core.timezone import now_utc
from app.models.waitlist_signup import WaitlistSignup, WaitlistUnsubscribe
from app.services import waitlist, waitlist_key
from tests.waitlist_harness import (  # noqa: F401 — fixtures, asked for by name
    RecordingSMTP,
    landing_on_fixture,
    link_in,
    mail_server_fixture,
    text_of,
)

SIGNUPS = "/api/v1/waitlist/signups"
pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _fresh_limits() -> Iterator[None]:
    for history in (waitlist_ep._signup_history, waitlist_ep._unsub_history, waitlist_ep._unsub_misses, waitlist_ep._confirm_history):
        history.clear()
    waitlist_ep._signup_hour.clear()
    yield


async def _row(db: AsyncSession, email: str) -> WaitlistSignup | None:
    db.expire_all()
    return (await db.execute(select(WaitlistSignup).where(WaitlistSignup.email == email))).scalar_one_or_none()


async def _count(db: AsyncSession, model: type) -> int:
    return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


async def _signed_up(client: AsyncClient, email: str, locale: str = "en") -> None:
    response = await client.post(SIGNUPS, json={"email": email, "locale": locale})
    assert response.status_code == 202, response.text


# ── Acceptance 1 and 2: pending until the page's own request ────────────────


async def test_a_signup_waits_for_its_click_and_sends_one_mail(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """Acceptance 1: a row without `confirmed_at` and one mail; not on the list, not in the export."""
    await _signed_up(client, "reader@example.com", "nl")

    row = await _row(db_session, "reader@example.com")
    assert row is not None and row.confirmed_at is None
    assert row.locale == "nl" and row.confirmation_sent_at is not None
    assert row.source is None, "source is no longer written (#2080)"
    assert len(mail_server.to("reader@example.com")) == 1
    assert mail_server.opened == [("203.0.113.25", 587)]

    listed = (await client.get("/api/v1/system/waitlist")).json()
    assert listed["items"] == [] and listed["total"] == 0 and listed["pending"] == 1
    export = await client.get("/api/v1/system/waitlist/export.csv")
    assert "reader@example.com" not in export.text


async def test_opening_the_confirmation_link_changes_nothing(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """Acceptance 2, first half: a GET (a mail scanner's) draws a page with one button that sends
    the request, and leaves the row waiting."""
    await _signed_up(client, "scanned@example.com", "de")
    path, token = link_in(mail_server.to("scanned@example.com")[0], "confirm")

    page = await client.get(path)
    assert page.status_code == 200
    assert '<html lang="de">' in page.text
    assert 'method="post"' in page.text and token in page.text and "<button" in page.text
    style = re.search(r"<style>(.*?)</style>", page.text, re.S)
    assert style is not None
    csp = page.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "form-action 'self'" in csp
    import base64
    import hashlib

    digest = base64.b64encode(hashlib.sha256(style.group(1).encode()).digest()).decode()
    assert f"style-src 'sha256-{digest}'" in csp, "the page's own style is not the one its CSP allows"

    row = await _row(db_session, "scanned@example.com")
    assert row is not None and row.confirmed_at is None


async def test_the_request_the_page_sends_confirms(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """Acceptance 2, second half: the POST sets `confirmed_at`, and the address is on the list."""
    await _signed_up(client, "clicker@example.com", "nl")
    path, _token = link_in(mail_server.to("clicker@example.com")[0], "confirm")

    done = await client.post(path)
    assert done.status_code == 200
    assert '<html lang="nl">' in done.text and "Je staat op de lijst" in done.text

    row = await _row(db_session, "clicker@example.com")
    assert row is not None and row.confirmed_at is not None
    listed = (await client.get("/api/v1/system/waitlist")).json()
    assert [i["email"] for i in listed["items"]] == ["clicker@example.com"]


@pytest.mark.parametrize("token", ["1.é", "².deadbeef", "1" * 4301 + ".deadbeef", "", "x.y"])
async def test_a_token_that_names_no_row_confirms_nothing_and_is_never_a_500(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], token: str
) -> None:
    await _signed_up(client, "safe@example.com")
    for method in ("GET", "POST"):
        response = await client.request(method, "/api/v1/waitlist/confirm", params={"token": token})
        assert response.status_code == 200, (method, response.text)
    row = await _row(db_session, "safe@example.com")
    assert row is not None and row.confirmed_at is None


async def test_one_rows_link_does_not_confirm_another(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "one@example.com")
    await _signed_up(client, "two@example.com")
    one = await _row(db_session, "one@example.com")
    two = await _row(db_session, "two@example.com")
    assert one is not None and two is not None
    _path, token = link_in(mail_server.to("one@example.com")[0], "confirm")
    forged = f"{two.id}.{token.split('.', 1)[1]}"
    unsubscribe_token = link_in(mail_server.to("two@example.com")[0], "unsubscribe")[1]

    for wrong in (forged, unsubscribe_token):
        await client.post("/api/v1/waitlist/confirm", params={"token": wrong})
    two = await _row(db_session, "two@example.com")
    assert two is not None and two.confirmed_at is None


# ── Acceptance 3 and point 7: one mail a day per address ─────────────────────


async def test_two_signups_within_a_day_send_one_mail_and_the_same_answer(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    first = await client.post(SIGNUPS, json={"email": "twice@example.com"})
    second = await client.post(SIGNUPS, json={"email": "twice@example.com"})
    assert (first.status_code, first.json()) == (second.status_code, second.json()) == (202, {"status": "ok"})
    assert len(mail_server.to("twice@example.com")) == 1
    assert await _count(db_session, WaitlistSignup) == 1

    # A day later the reader may ask again, and gets a second mail.
    await db_session.execute(
        update(WaitlistSignup).values(confirmation_sent_at=now_utc() - timedelta(hours=25))
    )
    await db_session.commit()
    await _signed_up(client, "twice@example.com")
    assert len(mail_server.to("twice@example.com")) == 2


async def test_a_confirmed_address_gets_no_mail_and_the_same_answer(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "member@example.com")
    await client.post(link_in(mail_server.to("member@example.com")[0], "confirm")[0])
    await db_session.execute(update(WaitlistSignup).values(confirmation_sent_at=now_utc() - timedelta(days=3)))
    await db_session.commit()

    again = await client.post(SIGNUPS, json={"email": "member@example.com"})
    new = await client.post(SIGNUPS, json={"email": "newcomer@example.com"})
    assert (again.status_code, again.json()) == (new.status_code, new.json())
    assert len(mail_server.to("member@example.com")) == 1


# ── Acceptance 4: no mail server, no signup ──────────────────────────────────


async def test_without_a_mail_server_a_signup_is_refused_and_nothing_is_stored(
    client: AsyncClient, db_session: AsyncSession, landing_on: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SMTP_HOST", "")
    get_settings.cache_clear()
    clean = await client.post(SIGNUPS, json={"email": "nomail@example.com"})
    trapped = await client.post(SIGNUPS, json={"email": "bot@example.com", "company": "Acme"})

    assert clean.status_code == 503
    assert (trapped.status_code, trapped.json()["detail"]) == (clean.status_code, clean.json()["detail"]), (
        "the trap answers apart"
    )
    assert await _count(db_session, WaitlistSignup) == 0


async def test_a_mail_that_cannot_be_sent_says_so_and_stores_nothing(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    mail_server.down = True
    response = await client.post(SIGNUPS, json={"email": "unlucky@example.com"})
    assert response.status_code == 502
    assert "could not be sent" in response.json()["detail"]
    assert await _count(db_session, WaitlistSignup) == 0

    mail_server.down = False
    await _signed_up(client, "unlucky@example.com")
    assert len(mail_server.to("unlucky@example.com")) == 1


async def test_an_address_past_ascii_is_refused_before_anything_is_stored(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """The mail goes out without SMTPUTF8, so `jöe@` could never get its confirmation mail: the
    signup is a 422, as any address the waitlist cannot use, and nothing is stored or sent."""
    response = await client.post(SIGNUPS, json={"email": "jöe@example.com", "locale": "de"})
    assert response.status_code == 422, response.text
    assert await _count(db_session, WaitlistSignup) == 0
    assert mail_server.sent == []


async def test_the_mail_server_is_judged_when_the_mail_is_sent(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1779: the rule of every destination, at the moment of sending; this app's own port refused."""
    monkeypatch.setenv("SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("SMTP_PORT", "8000")
    get_settings.cache_clear()
    response = await client.post(SIGNUPS, json={"email": "judged@example.com"})
    assert response.status_code == 502
    assert mail_server.opened == []
    assert await _count(db_session, WaitlistSignup) == 0


# ── Acceptance 5: the headers, and only a POST unsubscribes ──────────────────


async def test_every_mail_carries_the_one_click_unsubscribe_headers(
    client: AsyncClient, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "headers@example.com")
    mail = mail_server.to("headers@example.com")[0]
    header = mail["List-Unsubscribe"]
    assert re.fullmatch(r"<https://meetbalance\.app/api/v1/waitlist/unsubscribe\?token=[0-9]+\.[0-9a-f]{32}&lang=en>", header)
    assert mail["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert link_in(mail, "unsubscribe")[1] in header, "the link in the text is not the header's"
    assert "example.test" in mail["Message-ID"], "the message id names this machine"


async def test_a_one_click_post_removes_the_row_without_a_login(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """RFC 8058: the mail program posts `List-Unsubscribe=One-Click` to the header's address."""
    await _signed_up(client, "leaver@example.com")
    await _signed_up(client, "stayer@example.com")
    target = mail_server.to("leaver@example.com")[0]["List-Unsubscribe"].strip("<>")
    path = target.split("meetbalance.app", 1)[1]

    response = await client.post(path, data={"List-Unsubscribe": "One-Click"})
    assert response.status_code == 200
    assert await _row(db_session, "leaver@example.com") is None
    assert await _row(db_session, "stayer@example.com") is not None


async def test_the_two_posts_need_no_session_once_the_instance_has_an_owner(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """Acceptance 5 on a real installation: setup done, no cookie, no CSRF token — a mail program
    and a reader's browser hold neither."""
    from tests.test_auth_flow import _complete_setup

    await _complete_setup(client)
    client.cookies.clear()
    await _signed_up(client, "stays@example.com")
    await _signed_up(client, "goes@example.com")
    confirmed = await client.post(link_in(mail_server.to("stays@example.com")[0], "confirm")[0])
    gone = await client.post(
        link_in(mail_server.to("goes@example.com")[0], "unsubscribe")[0],
        data={"List-Unsubscribe": "One-Click"},
    )

    assert (confirmed.status_code, gone.status_code) == (200, 200)
    row = await _row(db_session, "stays@example.com")
    assert row is not None and row.confirmed_at is not None
    assert await _row(db_session, "goes@example.com") is None


async def test_opening_the_unsubscribe_link_removes_nothing(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "kept@example.com", "nl")
    path, token = link_in(mail_server.to("kept@example.com")[0], "unsubscribe")

    page = await client.get(path)
    assert page.status_code == 200 and '<html lang="nl">' in page.text
    assert 'method="post"' in page.text and token in page.text
    assert await _row(db_session, "kept@example.com") is not None
    assert await _count(db_session, WaitlistUnsubscribe) == 0

    done = await client.post(path)
    assert "Je bent afgemeld" in done.text
    assert await _row(db_session, "kept@example.com") is None


async def test_a_forged_unsubscribe_removes_nothing_and_answers_the_same(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "safe@example.com")
    path, token = link_in(mail_server.to("safe@example.com")[0], "unsubscribe")
    real_id = token.split(".", 1)[0]

    forged = await client.post("/api/v1/waitlist/unsubscribe", params={"token": f"{real_id}.{'0' * 32}"})
    nobody = await client.post("/api/v1/waitlist/unsubscribe", params={"token": "999999.deadbeef"})
    assert forged.status_code == nobody.status_code == 200
    assert forged.text == nobody.text
    assert await _row(db_session, "safe@example.com") is not None


# ── The owner's decision of 5 October 2026: one button, and nothing happens without it ──
# Some mail providers and virus scanners open a link in a browser that RUNS script. A page that
# posts itself is then confirmed or unsubscribed with nobody's click, so the page holds nothing to run.


class _Page(HTMLParser):
    """What a browser finds on a page: its forms, the buttons in them, and all it could run."""

    def __init__(self, html: str) -> None:
        super().__init__()
        self.forms: list[tuple[str, str]] = []
        self.buttons: list[tuple[int, str]] = []
        self.runnable: list[str] = []
        self._button: list[str] | None = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        named = dict(attrs)
        self.runnable += [f"<{tag} {name}>" for name, _ in attrs if name.startswith("on")]
        self.runnable += [
            f"<{tag} {name}>" for name, value in attrs if (value or "").strip().lower().startswith("javascript:")
        ]
        if tag in ("script", "iframe", "object", "embed") or (tag == "meta" and "http-equiv" in named):
            self.runnable.append(f"<{tag}>")
        if tag == "form":
            self.forms.append(((named.get("method") or "get").lower(), named.get("action") or ""))
        if tag == "button":
            self._button = []

    def handle_data(self, data: str) -> None:
        if self._button is not None:
            self._button.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "button" and self._button is not None:
            self.buttons.append((len(self.forms) - 1, "".join(self._button).strip()))
            self._button = None


def _directives(csp: str) -> dict[str, str]:
    return {name: rest.strip() for name, _, rest in (part.strip().partition(" ") for part in csp.split(";"))}


async def _opened_by_a_script_runner(client: AsyncClient, path: str) -> _Page:
    """Open a link as a scanner that runs script: draw the page, then run all it can run. Any
    script or handler may send the page's forms (the old page's script did), so each one is sent."""
    response = await client.get(path)
    assert response.status_code == 200
    page = _Page(response.text)
    if page.runnable:
        for method, action in page.forms:
            await client.request(method, action)
    return page


@pytest.mark.parametrize(
    ("locale", "button"),
    [("en", "Confirm my signup"), ("nl", "Bevestig mijn aanmelding"), ("de", "Anmeldung bestätigen")],
)
async def test_the_confirmation_link_opens_one_button_that_posts_the_confirmation(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], locale: str, button: str
) -> None:
    await _signed_up(client, f"button-{locale}@example.com", locale)
    path, _token = link_in(mail_server.to(f"button-{locale}@example.com")[0], "confirm")

    response = await client.get(path)
    page = _Page(response.text)
    assert "<script" not in response.text.lower() and page.runnable == []
    assert page.forms == [("post", path)], "the form does not post to this link's confirmation"
    assert page.buttons == [(0, button)]
    csp = _directives(response.headers["content-security-policy"])
    assert "script-src" not in csp and csp["default-src"] == "'none'", "the CSP still allows a script"
    assert csp["form-action"] == "'self'" and csp["frame-ancestors"] == "'none'" and csp["base-uri"] == "'none'"
    assert set(csp) == {"default-src", "style-src", "form-action", "frame-ancestors", "base-uri"}


@pytest.mark.parametrize(("locale", "button"), [("en", "Unsubscribe"), ("nl", "Afmelden"), ("de", "Abmelden")])
async def test_the_unsubscribe_link_opens_one_button_that_posts_the_unsubscribe(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], locale: str, button: str
) -> None:
    await _signed_up(client, f"leave-{locale}@example.com", locale)
    path, _token = link_in(mail_server.to(f"leave-{locale}@example.com")[0], "unsubscribe")

    response = await client.get(path)
    page = _Page(response.text)
    assert "<script" not in response.text.lower() and page.runnable == []
    assert page.forms == [("post", path)], "the form does not post to this link's unsubscribe"
    assert page.buttons == [(0, button)]
    assert "script-src" not in _directives(response.headers["content-security-policy"])


async def test_a_scanner_that_runs_script_confirms_nobody(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "sandboxed@example.com", "nl")
    path, _token = link_in(mail_server.to("sandboxed@example.com")[0], "confirm")

    page = await _opened_by_a_script_runner(client, path)
    row = await _row(db_session, "sandboxed@example.com")
    assert row is not None and row.confirmed_at is None, "opening the link confirmed it"
    assert page.runnable == []


async def test_a_scanner_that_runs_script_unsubscribes_nobody(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "scanned-out@example.com", "de")
    path, _token = link_in(mail_server.to("scanned-out@example.com")[0], "unsubscribe")

    page = await _opened_by_a_script_runner(client, path)
    assert await _row(db_session, "scanned-out@example.com") is not None, "opening the link unsubscribed it"
    assert await _count(db_session, WaitlistUnsubscribe) == 0
    assert page.runnable == []


# ── Acceptance 11 and 12: a fingerprint, and only the own click brings it back ──


async def test_unsubscribing_leaves_only_a_fingerprint_and_a_date(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "gone@example.com")
    await client.post(link_in(mail_server.to("gone@example.com")[0], "unsubscribe")[0])

    assert await _row(db_session, "gone@example.com") is None
    columns = {c.key for c in inspect(WaitlistUnsubscribe).columns}
    assert columns == {"id", "fingerprint", "unsubscribed_at"}
    left = (await db_session.execute(select(WaitlistUnsubscribe))).scalars().all()
    assert len(left) == 1
    assert re.fullmatch(r"[0-9a-f]{64}", left[0].fingerprint)
    assert "gone" not in left[0].fingerprint and left[0].unsubscribed_at is not None


async def test_signing_up_again_waits_for_the_own_click_before_the_fingerprint_goes(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "back@example.com")
    await client.post(link_in(mail_server.to("back@example.com")[0], "unsubscribe")[0])

    await _signed_up(client, "back@example.com", "de")
    row = await _row(db_session, "back@example.com")
    assert row is not None and row.confirmed_at is None
    assert len(mail_server.to("back@example.com")) == 2, "the new signup's one confirmation mail"
    assert await _count(db_session, WaitlistUnsubscribe) == 1, "the fingerprint went before the click"

    await client.post(link_in(mail_server.to("back@example.com")[1], "confirm")[0])
    row = await _row(db_session, "back@example.com")
    assert row is not None and row.confirmed_at is not None
    assert await _count(db_session, WaitlistUnsubscribe) == 0


async def _unsubscribed(client: AsyncClient, mail_server: type[RecordingSMTP], email: str) -> None:
    await _signed_up(client, email)
    await client.post(link_in(mail_server.to(email)[-1], "unsubscribe")[0])


async def test_a_fingerprinted_address_that_cannot_be_mailed_is_not_stored(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    await _unsubscribed(client, mail_server, "again@example.com")
    mail_server.down = True
    response = await client.post(SIGNUPS, json={"email": "again@example.com"})
    assert response.status_code == 502
    assert await _row(db_session, "again@example.com") is None


def test_the_waitlist_service_is_the_one_writer_of_signups() -> None:
    """Acceptance 12, for every path there is: no module outside the service makes a row or sets
    a confirmation. A new writer elsewhere is a path around the own click."""
    app_dir = Path(__file__).resolve().parents[1] / "app"
    writers: list[str] = []
    for source in app_dir.rglob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            makes_row = (
                isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "WaitlistSignup"
            )
            # `.values(confirmed_at=...)` on an UPDATE; a response model carrying the field writes nothing.
            sets_confirmed = (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "values"
                and any(k.arg == "confirmed_at" for k in node.keywords)
            )
            assigns_confirmed = isinstance(node, ast.Attribute) and node.attr == "confirmed_at" and isinstance(
                node.ctx, ast.Store
            )
            if makes_row or sets_confirmed or assigns_confirmed:
                writers.append(f"{source.relative_to(app_dir)}:{node.lineno}")
    assert writers, "the scan found not even the service's own writer"
    assert {w.split(":")[0] for w in writers} == {"services/waitlist.py"}, writers


# ── Point 12: the limits ──────────────────────────────────────────────────────


async def test_an_ipv6_client_is_counted_per_64(client: AsyncClient, mail_server: type[RecordingSMTP]) -> None:
    """The test client is a trusted proxy (loopback), so the forwarded address is the client's."""
    limit = waitlist_ep._SIGNUP_RATE_LIMIT
    for i in range(limit):
        ok = await client.post(
            SIGNUPS, json={"email": f"v6-{i}@example.com"}, headers={"x-forwarded-for": f"2001:db8:1:2::{i + 1}"}
        )
        assert ok.status_code == 202
    same_64 = await client.post(
        SIGNUPS, json={"email": "v6-next@example.com"}, headers={"x-forwarded-for": "2001:db8:1:2:ffff::9"}
    )
    other_64 = await client.post(
        SIGNUPS, json={"email": "v6-other@example.com"}, headers={"x-forwarded-for": "2001:db8:1:3::1"}
    )
    assert (same_64.status_code, other_64.status_code) == (429, 202)


async def test_an_hourly_cap_holds_over_every_client_together(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(waitlist_ep, "_SIGNUP_HOURLY_CAP", 3)
    answers = [
        (
            await client.post(SIGNUPS, json={"email": f"many-{i}@example.com"}, headers={"x-forwarded-for": f"198.51.100.{i + 1}"})
        ).status_code
        for i in range(4)
    ]
    assert answers == [202, 202, 202, 429]
    assert await _count(db_session, WaitlistSignup) == 3


async def test_the_link_routes_are_rate_limited(client: AsyncClient, mail_server: type[RecordingSMTP]) -> None:
    for path, limit in (
        ("/api/v1/waitlist/unsubscribe", waitlist_ep._UNSUB_RATE_LIMIT),
        ("/api/v1/waitlist/confirm", waitlist_ep._CONFIRM_RATE_LIMIT),
    ):
        for _ in range(limit):
            assert (await client.get(path, params={"token": "1.deadbeef"})).status_code == 200
        assert (await client.get(path, params={"token": "1.deadbeef"})).status_code == 429
    assert (await client.post("/api/v1/waitlist/confirm", params={"token": "1.deadbeef"})).status_code == 429


async def test_one_click_unsubscribes_from_one_mail_provider_are_not_braked(
    client: AsyncClient, db_session: AsyncSession, mail_server: type[RecordingSMTP]
) -> None:
    """#2145, item 4: RFC 8058 one-click unsubscribes come from the mail provider's own servers, many
    readers behind one client, and its link scanners open the pages from there too. They shared the
    page's ten a minute, so after a launch mail the eleventh was a 429 and lost. Only a link that
    removes nothing counts against the client now; the page keeps its own limit."""
    limit = waitlist_ep._UNSUB_RATE_LIMIT
    key = await waitlist_key.ensure_key(db_session)
    # The rows from before #2080 carry no language: their unsubscribe must count as one that removed a row.
    rows = [WaitlistSignup(email=f"leaver-{i}@example.com", locale=None) for i in range(limit + 1)]
    rows.append(WaitlistSignup(email="reader@example.com", locale="nl", confirmed_at=now_utc()))
    db_session.add_all(rows)
    await db_session.commit()
    tokens = [waitlist_key.token(key, "unsubscribe", row.id, row.email) for row in rows]
    one_click = {"List-Unsubscribe": "One-Click"}

    answers = [
        (await client.post("/api/v1/waitlist/unsubscribe", params={"token": t}, data=one_click)).status_code
        for t in tokens[:-1]
    ]
    assert answers == [200] * (limit + 1), "a one-click unsubscribe was refused"
    for _ in range(limit):
        assert (await client.get("/api/v1/waitlist/unsubscribe", params={"token": "1.deadbeef"})).status_code == 200
    assert (await client.get("/api/v1/waitlist/unsubscribe", params={"token": "1.deadbeef"})).status_code == 429
    last = await client.post("/api/v1/waitlist/unsubscribe", params={"token": tokens[-1]}, data=one_click)
    assert last.status_code == 200, "the scanners' page views braked a one-click unsubscribe"
    assert await _count(db_session, WaitlistSignup) == 0
    assert await _count(db_session, WaitlistUnsubscribe) == len(tokens)

    for _ in range(limit):
        assert (await client.post("/api/v1/waitlist/unsubscribe", params={"token": "1.deadbeef"})).status_code == 200
    assert (await client.post("/api/v1/waitlist/unsubscribe", params={"token": "1.deadbeef"})).status_code == 429


async def test_one_click_unsubscribes_in_flight_together_are_counted_before_they_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2145, item 4: the count and the check are one step, before the token's lookup awaits. Twenty
    requests that remove nothing, all in flight at once, get no more than the ten a minute; ten at a
    time that each remove their row are given back, round after round."""
    limit = waitlist_ep._UNSUB_RATE_LIMIT
    removes = False

    async def unsubscribe(_db: object, _raw: str) -> str | None:
        await asyncio.sleep(0.01)
        return "en" if removes else None

    monkeypatch.setattr(waitlist, "unsubscribe", unsubscribe)
    scope = {"type": "http", "method": "POST", "path": "/api/v1/waitlist/unsubscribe", "headers": [],
             "client": ("198.51.100.7", 4711)}

    async def post() -> int:
        try:
            page = await waitlist_ep.unsubscribe_waitlist(
                Request(scope), token="1." + "0" * 32, lang="en", db=cast(AsyncSession, None)  # the lookup is faked
            )
        except HTTPException as exc:
            return exc.status_code
        return page.status_code

    assert sorted(await asyncio.gather(*(post() for _ in range(2 * limit)))) == [200] * limit + [429] * limit
    waitlist_ep._unsub_misses.clear()
    removes = True
    for _ in range(3):
        assert await asyncio.gather(*(post() for _ in range(limit))) == [200] * limit


async def test_the_mail_speaks_the_signups_language(
    client: AsyncClient, mail_server: type[RecordingSMTP]
) -> None:
    await _signed_up(client, "taal@example.com", "nl")
    mail = mail_server.to("taal@example.com")[0]
    assert mail["Subject"] == "Bevestig je plek op de wachtlijst van Balance"
    assert "Bevestig het hier:" in text_of(mail)
    html = mail.get_body(preferencelist=("html",))
    assert html is not None and "Bevestig mijn aanmelding" in str(html.get_content())
    assert "lang=nl" in mail["List-Unsubscribe"]
