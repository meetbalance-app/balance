"""The legal draft names both bank routes where it says who holds the bank connection (#487).

Balance reaches a bank two ways: Enable Banking in Europe and the UK, and SimpleFIN Bridge, on the
reader's own subscription, in the US and Canada (`services/simplefin.py`, #1795). The terms' "The
bank connection" named Enable Banking alone, so a reader in the US was told the wrong company holds
the bank connection. And the terms' "Not advice" named scenarios, a feature that is gone (ADR-0049).

The privacy statement named both routes too, in "Who else sees it", until the owner's decision of
6 October 2026 cut it down to the public site and the waitlist: the website touches no bank data,
so it names neither route now, and the Cloud rows come back with Cloud.

Read from the source, because the legal pages are built only while their switches are on
(`PRIVACY_ENABLED`, `CLOUD_LEGAL_ENABLED`), and a page published later would otherwise carry the
old text with every gate green.
"""
from __future__ import annotations

import re
from pathlib import Path

LEGAL_SOURCE = Path(__file__).resolve().parents[2] / "landing" / "src" / "legal.ts"


def _section(title: str) -> str:
    """The source of the one section headed `title`, up to the next section's heading."""
    text = LEGAL_SOURCE.read_text(encoding="utf-8")
    starts = [(m.start(), m.group(1)) for m in re.finditer(r"^ {6}title: '([^']+)',$", text, flags=re.M)]
    found = [i for i, (_, name) in enumerate(starts) if name == title]
    assert len(found) == 1, f"legal.ts has {len(found)} section(s) titled {title!r}"
    i = found[0]
    end = starts[i + 1][0] if i + 1 < len(starts) else len(text)
    return text[starts[i][0] : end]


def test_who_else_sees_it_names_no_bank_route_while_it_covers_only_the_website() -> None:
    section = _section("Who else sees it")
    for name in ("Enable Banking", "SimpleFIN"):
        assert name not in section, f"the privacy statement's list of who else sees it still names {name}"


def test_the_terms_bank_connection_names_both_routes() -> None:
    section = _section("The bank connection")
    for words in ("Enable Banking", "Europe and the UK", "SimpleFIN Bridge", "US and Canada", "read-only"):
        assert words in section, f"the terms' bank connection leaves out {words!r}"


def test_no_sentence_names_scenarios() -> None:
    found = re.findall(r"[^.']*\bscenarios?\b[^.']*", LEGAL_SOURCE.read_text(encoding="utf-8"), flags=re.I)
    assert found == [], f"legal.ts names scenarios, a feature that is gone: {found}"
