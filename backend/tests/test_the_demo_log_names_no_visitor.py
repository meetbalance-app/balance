"""The demo's activity log names no visitor and reads no host journal (#1978).

Every visitor of the public demo signs in as the one demo user, so the demo's `login_audit` holds
strangers' sign-ins: the activity log showed each one's address and browser as an access row, and a
search over them answered whether an address had been there. The kind `journal` read the service's
journal, which is the host's and not the demo's. In the demo subprocess an access row now says what
happened and when, without the address or the browser, the search does not reach them, and the
journal reads no lines. The operator's own backend, which carries the demo flag too, keeps all
three (the last test).

The demo is detected the way the routes detect it, `deps._is_demo_subprocess()`: the
`DEMO_INSTANCE` setting and the `BALANCE_DEMO_SUBPROCESS` marker, both set in the environment here.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import activity as activity_endpoint
from app.core.config import get_settings
from app.core.timezone import now_utc
from app.models.auth import LoginAudit

pytestmark = pytest.mark.asyncio

ADDRESS = "198.51.100.23"
BROWSER = "visitor-browser/1.0"


@contextmanager
def _process(*, marker: bool) -> Iterator[None]:
    """The demo flag set, with or without the marker `main.py` hands the process it spawns."""
    try:
        with pytest.MonkeyPatch.context() as mp:
            mp.setenv("DEMO_INSTANCE", "true")
            if marker:
                mp.setenv("BALANCE_DEMO_SUBPROCESS", "true")
            else:
                mp.delenv("BALANCE_DEMO_SUBPROCESS", raising=False)
            get_settings.cache_clear()
            yield
    finally:
        get_settings.cache_clear()


async def _a_visitor_and_a_journal(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A stranger's sign-in in `login_audit`, and a journal with one line; the list says whether
    the journal was read."""
    db.add(
        LoginAudit(
            username="demo", event="login", success=True, ip_address=ADDRESS,
            user_agent=BROWSER, created_at=now_utc() - timedelta(minutes=5),
        )
    )
    await db.commit()
    read: list[str] = []

    async def journal(unit: str, **_kw: object) -> list[dict[str, str]]:
        read.append(unit)
        stamp = (now_utc() - timedelta(minutes=1)).isoformat()
        return [{"timestamp": stamp, "level": "INFO", "logger": "app.main", "message": "host line"}]

    monkeypatch.setattr(activity_endpoint, "_read_journal_entries", journal)
    monkeypatch.setattr(activity_endpoint, "_read_log_file_entries", lambda _path, *, lines: [])
    return read


async def test_the_demo_shows_a_sign_in_without_its_address_or_browser(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _a_visitor_and_a_journal(db_session, monkeypatch)
    with _process(marker=True):
        page = await client.get("/api/v1/activity", params={"kind": "access"})
        by_address = await client.get("/api/v1/activity", params={"q": ADDRESS})
        by_browser = await client.get("/api/v1/activity", params={"q": "visitor-browser"})

    assert page.status_code == 200, page.text
    (row,) = page.json()["items"]
    assert row["event"] == "access.login"
    assert row["detail"] == {"method": "login"}
    assert ADDRESS not in page.text and BROWSER not in page.text
    assert by_address.json()["total"] == 0, "a search must not say an address was there"
    assert by_browser.json()["total"] == 0


async def test_the_demo_reads_no_journal(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = await _a_visitor_and_a_journal(db_session, monkeypatch)
    with _process(marker=True):
        page = await client.get("/api/v1/activity", params={"kind": "journal"})

    assert page.status_code == 200, page.text
    assert page.json()["items"] == [] and page.json()["total"] == 0
    assert read == [], "the host's journal is not opened"


async def test_the_operators_backend_keeps_address_browser_and_journal(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    read = await _a_visitor_and_a_journal(db_session, monkeypatch)
    with _process(marker=False):
        access = await client.get("/api/v1/activity", params={"q": ADDRESS})
        journal = await client.get("/api/v1/activity", params={"kind": "journal"})

    (row,) = access.json()["items"]
    assert row["detail"] == {"method": "login", "ip": ADDRESS, "agent": BROWSER}
    assert [item["detail"]["message"] for item in journal.json()["items"]] == ["host line"]
    assert read != []
