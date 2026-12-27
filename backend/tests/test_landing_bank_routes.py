"""A sentence that ties the bank sync to Europe names the other route too, or it is refused (#1858).

`scripts/check_landing_render.mjs` refuses a landing sentence that names the bank sync and Europe
and no other route (#1898). Until #1858 the other route had to be named SimpleFIN; the owner's
tagline of 1 October 2026 names the countries instead ("in Europe, the UK, the US and Canada"), so
the rule took the countries as well. Its first form took either country ANYWHERE in the sentence,
which let a sentence through that ties the sync to Europe and names the US or Canada for something
else. The rule lives in `scripts/landing_bank_routes.mjs`; these tests drive it through node, as
test_check_landing_claims.py drives the claims gate.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RULE = Path(__file__).resolve().parents[2] / "scripts" / "landing_bank_routes.mjs"

PROBE = """
const { namesTheOtherRoute } = await import(process.env.RULE_URL);
const cases = JSON.parse(process.env.CASES);
console.log(JSON.stringify(cases.map(([locale, sentence]) => namesTheOtherRoute(locale, sentence))));
"""


def _names_the_other_route(*cases: tuple[str, str]) -> list[bool]:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    env = {**os.environ, "RULE_URL": RULE.as_uri(), "CASES": json.dumps(cases)}
    out = subprocess.run([node, "--input-type=module", "-e", PROBE], env=env, capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout)


NAMES_BOTH = [
    # The tagline, in the owner's English and Dutch and the designer's German, whole and short.
    ("en", "Private budgeting with bank sync in Europe, the UK, the US and Canada — self-hosted or in the Cloud."),
    ("nl", "Privacy-first begroten met banksync in Europa, het VK, de VS en Canada — self-hosted of in de Cloud."),
    ("de", "Datenschutzfreundliches Budgetieren mit Bankabgleich in Europa, Großbritannien, den USA und Kanada — selbst gehostet oder in der Cloud."),
    ("de", "Datenschutzfreundliches Budgetieren mit Bankabgleich in Europa, Großbritannien, den USA und Kanada."),
    # The route by its name, as the rest of the page says it.
    ("en", "Bank sync on your own key — Enable Banking in Europe and the UK, SimpleFIN in the US and Canada."),
    ("nl", "Banksync met je eigen sleutel — Enable Banking in Europa en het VK, SimpleFIN in de VS en Canada."),
]

TIED_TO_EUROPE = [
    # A country named for something else than the sync, or one of the two only.
    ("en", "Bank sync with 2,700+ banks across Europe; statement import in Canada."),
    ("en", "Bank sync in Europe — the US version follows."),
    ("en", "Automatic bank sync across Europe, and OFX import from banks in the US and Canada."),
    ("en", "Bank sync in Europe, the UK and Canada."),
    ("nl", "Automatische banksync in heel Europa, en OFX-import voor banken in de VS en Canada."),
    ("nl", "Banksync in Europa; in Canada importeer je afschriften."),
    ("de", "Automatischer Bankabgleich in ganz Europa, und OFX-Import für Banken in den USA und Kanada."),
    ("de", "Bankabgleich in Europa — die Version für die USA folgt."),
]


def test_a_sentence_that_names_both_countries_or_simplefin_names_the_other_route() -> None:
    assert _names_the_other_route(*NAMES_BOTH) == [True] * len(NAMES_BOTH)


@pytest.mark.parametrize(("locale", "sentence"), TIED_TO_EUROPE)
def test_a_country_named_for_something_else_is_no_route(locale: str, sentence: str) -> None:
    assert _names_the_other_route((locale, sentence)) == [False], f"{locale}: “{sentence}” passes as naming the other route"
