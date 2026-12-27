"""The landing says only what Balance really files on, and asks about (#1282 (a), #2129).

`automatic_filing.py` files a row by itself for a rule, a remembered correction or an internal
transfer, and for an engine answer in its measured trusted pairs; it asks about every other. No
model files a transaction. The page says it in one tile, and its example statement holds one row
Balance asks about. This holds the tile to that module, so a way of filing the code drops fails here
instead of staying on the page, and the row to a person whom no list of shops knows.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import ModuleType

import pytest

from app.services import automatic_filing, demo_data, demo_household_us
from app.services.categorization_governance import STAGE_FALLBACK, STAGE_MEMORY, STAGE_RULE
from app.services.merchant_lookup import normalize_name, person_surname

LANDING = Path(__file__).resolve().parents[2] / "landing" / "src"
DATA = Path(__file__).resolve().parents[1] / "app" / "data"
COPY = (LANDING / "copy.ts").read_text(encoding="utf-8")
STORY = (LANDING / "story.ts").read_text(encoding="utf-8")

# The categorization tile's name in each language, and how its text names the two ways it gives.
TILE = {"en": "Smart categorization", "nl": "Slimme categorisatie", "de": "Intelligente Kategorisierung"}
NAMES = {
    STAGE_RULE: {"en": r"\brules?\b", "nl": r"\bregels?\b", "de": r"\bRegeln?\b"},
    STAGE_MEMORY: {"en": r"\bcorrection", "nl": r"\bcorrectie", "de": r"\bKorrektur"},
}
# What no sentence may say: a model did not file the row.
MODEL = re.compile(r"machine learning|maschinell\w* Lernen|zelflerend|selbstlernend", re.I)


def _block(source: str, locale: str, kind: str) -> str:
    start = source.index(f"const {locale}: {kind} = {{")
    return source[start : source.index("\n};", start)]


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_the_tile_names_ways_balance_files_by_itself(locale: str) -> None:
    m = re.search(rf"name: '{TILE[locale]}', body: '((?:[^'\\]|\\.)*)'", _block(COPY, locale, "Copy"))
    assert m, f"{locale}: no tile named “{TILE[locale]}”"
    for stage, words in NAMES.items():
        assert automatic_filing.reader_taught(stage, None), f"automatic_filing.py no longer files a {stage} answer by itself"
        assert re.search(words[locale], m.group(1), re.I), f"{locale}: the tile leaves out the {stage} stage: “{m.group(1)}”"


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_no_sentence_says_a_model_files_a_transaction(locale: str) -> None:
    said = _block(COPY, locale, "Copy") + _block(STORY, locale, "Story")
    assert not MODEL.search(said), f"{locale}: {MODEL.search(said)}"


def _asked(locale: str) -> str:
    rows = re.findall(r"party: '([^']+)', amount: -?[\d.]+, kind: 'held'", _block(COPY, locale, "Copy"))
    assert len(rows) == 1, f"{locale}: the example statement holds {len(rows)} rows Balance asks about, not one"
    return rows[0]


def _curated(*files: str) -> set[str]:
    lists = [json.loads((DATA / f).read_text(encoding="utf-8")) for f in files]
    return {normalize_name(n) for d in lists for key, names in d.items() if key != "_meta" for n in names}


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_the_row_balance_asks_about_is_a_person_no_list_knows(locale: str) -> None:
    name = _asked(locale)
    lists = ("curated_merchants.json", "curated_merchants_us.json") if locale == "en" else ("curated_merchants.json",)
    assert normalize_name(name) not in _curated(*lists), f"{locale}: “{name}” is a shop Balance files itself"
    assert person_surname(name) is not None, f"{locale}: “{name}” is not written as a person's name"


# The person each demo household asks about, so the page and the demo tell one story (A6c).
@pytest.mark.parametrize(("locale", "household"), [("nl", demo_data), ("en", demo_household_us)])
def test_the_row_is_the_person_the_households_demo_asks_about(locale: str, household: ModuleType) -> None:
    asked = [held[0] for held in household._HELD if held[3] == STAGE_FALLBACK]
    assert _asked(locale) in asked, f"{locale}: the row names “{_asked(locale)}”, not the person the demo asks about: {asked}"
