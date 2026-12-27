"""Settings → External services names every host Balance or the browser reaches (#919).

The catalogue is kept by hand, so this holds it to the code in two ways. Every web address written
into the product's own source — `backend/app` and `frontend/src`, tests aside — is a host a row
lists, or is named below as not a call, with the reason. And every setting that names a server is a
row's host, or is named below as one Balance does not call out to. A call added later fails here
until it has a row or a reason.

What it cannot see: an address with no literal in the code. Those come from a setting (the last
test) or from what the owner or the browser hands over — a notification channel, a push
subscription, the off-site remote — which is why those rows stand for a kind rather than a host.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import Settings
from app.services.integrations_catalog import _CATALOG

REPO = Path(__file__).resolve().parents[2]
#: The product's own code; tests are left out, their addresses are fixtures.
SOURCES = ((REPO / "backend" / "app", ("*.py",)), (REPO / "frontend" / "src", ("*.ts", "*.tsx")))
#: A web address. A label holding a template's `{…}` or `${…}` is the variable part of one.
URL = re.compile(r"https?://((?:[\w${}-]+\.)+[a-z]{2,})")

#: Addresses the code holds that neither Balance nor the browser calls on its own, and why.
NOT_A_CALL: dict[str, str] = {
    "balance.example.com": "an example origin, in schemas and a settings hint",
    "bank.example": "an example bank address, in a schema",
    "www.chase.com": "an example institution address, in the SimpleFIN schema",
    "www.simplefin.org": "SimpleFIN's documentation: the protocol a docstring cites and the catalogue row's link",
    "meetbalance.app": "the project's website: a link on the waitlist page, and the origin the waitlist's mails link to",
    "www.ecb.int": "an XML namespace inside the ECB's rates file, never fetched",
    "www.gesmes.org": "an XML namespace inside the ECB's rates file, never fetched",
    "www.google.com": "a link that opens a place on Google Maps, followed only when clicked",
    "www.openstreetmap.org": "the map's attribution link",
    "carto.com": "the map's attribution link",
    "console.anthropic.com": "a link to where an Anthropic key is made",
    "platform.openai.com": "a link to where an OpenAI key is made",
    "ollama.com": "a link to Ollama's download page",
    **dict.fromkeys(
        ("www.shell.nl", "www.aldi.nl", "www.thuisbezorgd.nl", "www.bol.com", "www.coolblue.nl",
         "www.netflix.com", "www.spotify.com", "www.vattenfall.nl"),
        "a demo merchant's website, stored as data and shown as a link",
    ),
}

#: Settings that name an address Balance does not call out to, and why.
NOT_CALLED_OUT: dict[str, str] = {
    "DATABASE_URL": "the database, a file on this box",
    "ENABLE_BANKING_REDIRECT_URL": "where the bank sends the browser back to: this install",
    "REPORT_PDF_RENDER_URL": "this install's own frontend, which the PDF renderer opens",
    "FOUNDING_REDIRECT_BASE": "the public landing origin the waitlist's mails link to",
    "LANDING_HOST": "the address this install's own landing server listens on",
    "FORGOT_PASSWORD_URL": "the hosting side's page the sign-in screen links to, opened only when clicked",
}


def _listed() -> set[str]:
    return {host for integration in _CATALOG for host in integration.hosts}


def _hosts_in_code() -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for root, patterns in SOURCES:
        for pattern in patterns:
            for path in root.rglob(pattern):
                if ".test." in path.name:
                    continue
                for match in URL.finditer(path.read_text(encoding="utf-8")):
                    labels = match.group(1).lower().split(".")
                    while labels and any(char in labels[0] for char in "${}"):
                        labels.pop(0)
                    if len(labels) > 1:
                        found.setdefault(".".join(labels), set()).add(path.relative_to(REPO).as_posix())
    return found


def test_every_address_in_the_code_is_listed_or_is_not_a_call() -> None:
    found = _hosts_in_code()
    # Both spellings are read: a plain address, and a template whose first label is a variable.
    # A set comparison, not `host in found`: code scanning reads a host name before `in` as a URL check.
    assert {"api.enablebanking.com", "basemaps.cartocdn.com"} <= set(found), "the scan read nothing"
    listed = _listed()
    unlisted = {host: sorted(paths) for host, paths in found.items() if host not in listed and host not in NOT_A_CALL}
    assert unlisted == {}, f"hosts the code reaches that Settings → External services does not list: {unlisted}"


def test_every_exception_is_still_in_the_code_and_is_not_also_a_row() -> None:
    """An exception nothing needs any more reads as a decision; one that is also a row is two answers."""
    found = _hosts_in_code()
    assert sorted(set(NOT_A_CALL) - set(found)) == []
    assert sorted(set(NOT_A_CALL) & _listed()) == []


def test_every_setting_that_names_a_server_is_a_row() -> None:
    listed = _listed()
    hosts_text = " ".join(sorted(listed))
    names = [name for name in Settings.model_fields if re.search(r"_(URL|HOST|BASE)$", name)]
    assert "SMTP_HOST" in names and "ASSISTANT_OLLAMA_URL" in names, "the settings scan read nothing"
    unplaced = [
        name
        for name in names
        if name not in NOT_CALLED_OUT
        and name not in hosts_text
        and urlparse(str(Settings.model_fields[name].default)).hostname not in listed
    ]
    assert unplaced == [], f"settings that name a server no row lists: {unplaced}"
    assert sorted(set(NOT_CALLED_OUT) - set(names)) == [], "an exception names a setting that is gone"
