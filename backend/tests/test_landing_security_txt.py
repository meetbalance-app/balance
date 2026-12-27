"""The landing site says where to report a security problem, at `/.well-known/security.txt` (#1791).

RFC 9116: a `Contact` only for a route SECURITY.md names (the mail address, and GitHub private
vulnerability reporting at the same advisory address the issue form links), one `Expires`, and the
languages a report may be written in. Which routes, and in which order, follows the repository-public
switch (#1991, test_landing_security_contact.py): while the repository is private only the mail
address answers. Vite copies `landing/public/` into the dist whole, dotted directories included, and
the landing server serves the file as `text/plain; charset=utf-8`, the type the RFC asks for.
"""

from __future__ import annotations

import re
from pathlib import Path

from httpx import ASGITransport, AsyncClient

from app import landing_static

REPO_ROOT = Path(__file__).resolve().parents[2]
SECURITY_TXT = REPO_ROOT / "landing" / "public" / ".well-known" / "security.txt"
ADVISORY = "https://github.com/meetbalance-app/balance/security/advisories/new"
POLICY = "https://github.com/meetbalance-app/balance/blob/main/SECURITY.md"


def _fields(text: str) -> list[tuple[str, str]]:
    """Every `Name: value` line, in order; comments and blank lines skipped."""
    pairs = []
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, value = line.partition(":")
            pairs.append((name.strip().lower(), value.strip()))
    return pairs


def test_it_names_the_routes_security_md_names() -> None:
    fields = _fields(SECURITY_TXT.read_text(encoding="utf-8"))
    policy = (REPO_ROOT / "SECURITY.md").read_text(encoding="utf-8")
    contacts = [value for name, value in fields if name == "contact"]

    assert all(value.removeprefix("mailto:") in policy for value in contacts)
    assert ADVISORY in policy
    assert ADVISORY in (REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / "config.yml").read_text(encoding="utf-8")
    mail = [value.removeprefix("mailto:") for value in contacts if value.startswith("mailto:")]
    assert mail and mail[0] in policy
    assert all(value == POLICY for name, value in fields if name == "policy")
    assert ("preferred-languages", "en, nl") in fields


def test_it_expires_once_in_the_form_the_rfc_asks() -> None:
    expires = [value for name, value in _fields(SECURITY_TXT.read_text(encoding="utf-8")) if name == "expires"]
    assert len(expires) == 1
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z", expires[0])


async def test_the_landing_serves_it_as_plain_utf8_text(tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / ".well-known").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>Balance</title>", encoding="utf-8")
    body = SECURITY_TXT.read_bytes()
    (dist / ".well-known" / "security.txt").write_bytes(body)
    app = landing_static._build_app(str(dist))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://landing") as http:
        resp = await http.get("/.well-known/security.txt")

    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/plain; charset=utf-8"
    assert resp.content == body
