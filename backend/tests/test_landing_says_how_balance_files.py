"""The landing's categorization section says only what Balance really files on (#1282 (a)).

The card on the landing shows rows Balance filed by itself, each with the reason it gives, and one
it asks about. Until the owner's addendum of 25 September 2026 one reason was "learned from you",
a model that files nothing: `automatic_filing.py` files a row by itself for a rule (the reader's
own, or one of the ten Balance ships), a remembered correction or an internal transfer, and for an
engine stage in its measured trusted pairs (a known shop in the dictionary, a type-of-business word
in the description), and asks about every other. This holds the card's reasons and the section's
body to that module, so a reason the code stops or starts filing on fails here instead of staying
on, or staying off, the page.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from types import ModuleType

import pytest

from app.services import automatic_filing, demo_data, demo_household_us
from app.services.categorization_governance import (
    DEFAULT_STAGE_ORDER,
    STAGE_DESCRIPTION,
    STAGE_DICTIONARY,
    STAGE_FALLBACK,
    STAGE_INTERNAL_TRANSFER,
    STAGE_MEMORY,
    STAGE_RULE,
)
from app.services.merchant_lookup import normalize_name, person_surname
from app.services.shipped_rules import SHIPPED_RULES

LANDING = Path(__file__).resolve().parents[2] / "landing" / "src"
DATA = Path(__file__).resolve().parents[1] / "app" / "data"
APP = (LANDING / "App.tsx").read_text(encoding="utf-8")
COPY = (LANDING / "copy.ts").read_text(encoding="utf-8")

# Each reason the card may give for a row Balance filed, and the stage of the engine it stands for.
REASONS = {"mlRule": STAGE_RULE, "mlMemory": STAGE_MEMORY, "mlShop": STAGE_DICTIONARY}
# What a reason may not say: Balance did not learn the row, a model did not file it.
LEARNED = re.compile(r"learn|geleerd|gelernt|model|machine|maschinell", re.I)


def _card() -> str:
    start = APP.index("function MlCard(")
    return APP[start : APP.index("\n}\n", start)]


def test_every_filed_row_gives_a_reason_balance_files_on() -> None:
    used = re.findall(r"how: c\.(\w+)", _card())
    assert used, "the card's filed rows no longer read their reason from the copy"
    assert set(used) <= set(REASONS), f"the card files rows for {sorted(set(used) - set(REASONS))}"
    for key in set(used):
        stage = REASONS[key]
        # A code of None is the case every statement import has: the bucket the card's shops are in.
        assert automatic_filing.reader_taught(stage, None) or (stage, None) in automatic_filing.TRUSTED_PAIRS, (
            f"{key}: automatic_filing.py no longer files a {stage} answer by itself"
        )


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_no_reason_says_balance_learned_it(locale: str) -> None:
    block = COPY[COPY.index(f"const {locale}: Copy = {{") :]
    cards = block[block.index("\n  cards: {") :]
    for key in REASONS:
        m = re.search(rf"\b{key}: '([^']*)'", cards)
        assert m, f"{locale}: no cards.{key}"
        assert not LEARNED.search(m.group(1)), f"{locale}: cards.{key} says “{m.group(1)}”"
    assert not re.search(r"\bmlModel\b", block[: block.index("\n};")]), f"{locale}: cards.mlModel is still there"


# How the section's body names each stage Balance files on by itself, per language. The body says
# "only when" and then lists them, so a stage it leaves out makes the list untrue; a stage the
# module starts filing on has no entry here, and the test below fails until the body names it.
BODY_NAMES = {
    STAGE_INTERNAL_TRANSFER: {
        "en": r"\btransfers? between your own accounts\b",
        "nl": r"\boverboeking(en)? tussen je eigen rekeningen\b",
        "de": r"\bUmbuchung(en)? zwischen deinen eigenen Konten\b",
    },
    STAGE_RULE: {"en": r"\brules?\b", "nl": r"\bregels?\b", "de": r"\bRegeln?\b"},
    STAGE_MEMORY: {"en": r"\bcorrection", "nl": r"\bcorrectie", "de": r"\bKorrektur"},
    STAGE_DICTIONARY: {"en": r"\bshops?\b", "nl": r"\bwinkels?\b", "de": r"\bGeschäft"},
    STAGE_DESCRIPTION: {"en": r"\bkind of business\b", "nl": r"\bsoort zaak\b", "de": r"\bBranche\b"},
}


# The categorization section's badge in each language: the body is the first one under it.
BADGE = {"en": "Categorization", "nl": "Indelen", "de": "Kategorisierung"}


def _body(locale: str) -> str:
    block = COPY[COPY.index(f"const {locale}: Copy = {{") :]
    section = block[block.index(f"badge: '{BADGE[locale]}'") :]
    m = re.search(r"\n      body: '((?:[^'\\]|\\.)*)'", section)
    assert m, f"{locale}: no body under the categorization section"
    return m.group(1)


def _filed_by_itself() -> set[str]:
    return {
        stage
        for stage in DEFAULT_STAGE_ORDER
        if automatic_filing.reader_taught(stage, None)
        or any(pair_stage == stage for pair_stage, _code in automatic_filing.TRUSTED_PAIRS)
    }


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_the_body_names_every_kind_of_answer_balance_files_by_itself(locale: str) -> None:
    body = _body(locale)
    for stage in sorted(_filed_by_itself()):
        assert stage in BODY_NAMES, f"automatic_filing.py files a {stage} answer by itself; say how the body names it"
        assert re.search(BODY_NAMES[stage][locale], body), f"{locale}: the body leaves out the {stage} stage: “{body}”"


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_the_body_does_not_call_every_rule_the_readers_own(locale: str) -> None:
    # Balance ships rules that file by themselves on a fresh installation (salary, rent, the tax
    # office); "your own rule" as the reason it files on leaves them out.
    assert SHIPPED_RULES, "Balance ships no rules any more: this test can go"
    own = {"en": r"\byour own rules?\b", "nl": r"\bje eigen regels?\b", "de": r"\bdeine eigenen? Regeln?\b"}[locale]
    assert not re.search(own, _body(locale)), f"{locale}: the body calls the rule the reader's own: “{_body(locale)}”"


# THE ROW BALANCE ASKS ABOUT IS A PERSON (#2129, the designer's answer of 5 October 2026, A6c and A8).
# It named a shop: Bol.com, which the curated list files, and Otto, which is no person. A payment to
# a person is one Balance never knows, so the card's question is one Balance really asks.
def _asked() -> dict[str, str]:
    m = re.search(r"const asked = us \? '([^']+)' : de \? '([^']+)' : '([^']+)';", _card())
    assert m, "the card no longer names the row it asks about on one line"
    return {"en": m.group(1), "de": m.group(2), "nl": m.group(3)}


def _curated(*files: str) -> set[str]:
    lists = [json.loads((DATA / f).read_text(encoding="utf-8")) for f in files]
    return {normalize_name(n) for d in lists for key, names in d.items() if key != "_meta" for n in names}


@pytest.mark.parametrize("locale", ["en", "nl", "de"])
def test_the_row_balance_asks_about_is_a_person_no_list_knows(locale: str) -> None:
    name = _asked()[locale]
    lists = ("curated_merchants.json", "curated_merchants_us.json") if locale == "en" else ("curated_merchants.json",)
    assert normalize_name(name) not in _curated(*lists), f"{locale}: “{name}” is a shop Balance files itself"
    assert person_surname(name) is not None, f"{locale}: “{name}” is not written as a person's name"


# The English row is the American household's, as the Dutch row is the Dutch household's (A6c): the
# person its demo asks about, not the Venmo refund, which names a service and which Balance files.
@pytest.mark.parametrize(("locale", "household"), [("nl", demo_data), ("en", demo_household_us)])
def test_the_row_is_the_person_the_households_demo_asks_about(locale: str, household: ModuleType) -> None:
    asked = [held[0] for held in household._HELD if held[3] == STAGE_FALLBACK]
    assert _asked()[locale] in asked, f"{locale}: the row names “{_asked()[locale]}”, not the person the demo asks about: {asked}"
