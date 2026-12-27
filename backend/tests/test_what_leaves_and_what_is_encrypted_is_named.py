"""The landing names everything kept encrypted, and the AI provider's row names everything it gets (#2003).

TWO LISTS THAT FELL BEHIND THE CODE. The SimpleFIN access, the bank secret of the US and Canada
route, is an encrypted row (`simplefin_sync`, `security.encrypt_secret`), while the landing's Cloud
privacy sentences, three per language, named only the two-factor secret, the notification channels
and the backup download. And the copilot sends a short summary of the month and up to thirty facts
it remembers (`assistant_store.memory_block`, the brief), which the chat panel says
(`privacyNoteAsked`, #1723) and the row under Settings → External services and its copy in the help
did not.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.services.integrations_catalog import _CATALOG

REPO = Path(__file__).resolve().parents[2]

#: The word each language uses for the two-factor secret in the sentences that say what is encrypted.
_TWO_FACTOR = {"en": "two-factor secret", "nl": "tweestapscode", "de": "Zwei-Schritt-Geheimnis"}
_ENCRYPTED = re.compile(r"\b(encrypted|versleuteld|verschlüsselt)\b")
#: Each file, and how many such sentences it holds: three per language in the copy, one per head.
_FILES = {
    "landing/src/copy.ts": 9,
    "landing/founding/index.html": 1,
    "landing/founding/nl/index.html": 1,
    "landing/founding/de/index.html": 1,
}


def _sentences(text: str, word: str) -> list[str]:
    """Every sentence of `text` that holds `word` and an encryption word."""
    found = []
    for m in re.finditer(re.escape(word), text):
        start = max(text.rfind(c, 0, m.start()) for c in ".!?\n") + 1
        ends = [i for i in (text.find(c, m.end()) for c in ".!?\n") if i != -1]
        sentence = text[start : min(ends, default=len(text))]
        if _ENCRYPTED.search(sentence):
            found.append(sentence.strip())
    return found


@pytest.mark.parametrize(("rel", "expected"), _FILES.items())
def test_every_sentence_that_says_what_is_encrypted_names_the_simplefin_access(rel: str, expected: int) -> None:
    text = (REPO / rel).read_text(encoding="utf-8")
    sentences = [s for word in _TWO_FACTOR.values() for s in _sentences(text, word)]
    assert len(sentences) == expected, f"{rel}: {len(sentences)} such sentence(s), expected {expected}"
    missing = [s for s in sentences if "SimpleFIN" not in s]
    assert missing == [], f"{rel}: a list of what is encrypted leaves out the SimpleFIN access: {missing}"


_MONTH = "a short summary of this month"
_FACTS = "up to 30 facts it remembers"


def test_the_chat_panel_names_the_month_and_the_facts() -> None:
    en = json.loads((REPO / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8"))
    note = en["settings"]["assistant"]["privacyNoteAsked"]
    assert _MONTH in note and _FACTS in note, note


def test_the_ai_providers_row_names_the_month_and_the_facts() -> None:
    row = next(row for row in _CATALOG if row.key == "assistant_ai")
    assert _MONTH in row.data_sent and _FACTS in row.data_sent, row.data_sent


def test_the_helps_copy_of_the_row_names_them_too() -> None:
    page = (REPO / "docs/help/security.md").read_text(encoding="utf-8")
    row = next(line for line in page.splitlines() if line.startswith("| **AI provider (assistant)**"))
    assert _MONTH in row and _FACTS in row, row
