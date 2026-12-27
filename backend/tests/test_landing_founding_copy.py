"""The founding page says what the owner decided (#1282, #2604), in all three languages.

The landing has no test runner of its own: its copy is a TypeScript object and its heads are static
HTML. The gates that read them (`scripts/check_landing_*.mjs`, `scripts/check_i18n_terms.py`) parse
`landing/src/copy.ts` by its literal text, one locale block at a time, and so do these tests.

Held here, each because a sentence in a review would not keep it:
- the page names no amount and asks for no pledge (the owner's choice A, 27 October 2026, #2604):
  the founding checkout went, and the one-time amounts of #1282 and the sponsorship with it, so no
  money figure stands in the founding copy or the page's head, in any sign or currency name, and
  none of a pledge's words does; what it offers today is the live demo and the install;
- the retired perks, the thank-you in the credits and the stop rule do not come back;
- the founding sub carries the landing's hero line, not the retired "Your money, finally clear.";
- "Who is Balance for?" names four readers, and the page renders them;
- the JSON-LD FAQ is the visible FAQ word for word, which its own comment claimed while it said "I"
  where the page said "we";
- what launches is Balance Cloud (#1899).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

LANDING = Path(__file__).resolve().parents[2] / "landing"
COPY = (LANDING / "src" / "copy.ts").read_text(encoding="utf-8")
LOCALES = ("en", "nl", "de")
HEADS = {"en": "founding/index.html", "nl": "founding/nl/index.html", "de": "founding/de/index.html"}
LITERAL = r"'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\""
FAQ_ITEM = re.compile(rf"q: (?P<q>{LITERAL}),\s*a: (?P<a>{LITERAL}),")
# What the page no longer offers (owner, 24 September 2026): the perks, the lasting founder rate,
# and the rule that the project stops under 10 backers in 8 weeks.
RETIRED = {
    "en": ("perk", "discord", "badge", "roadmap", "founder rate", "founders page", "fewer than 10"),
    "nl": ("perk", "discord", "badge", "roadmap", "founder-tarief", "founders-pagina", "minder dan 10"),
    "de": ("perk", "discord", "badge", "roadmap", "gründer-tarif", "founders-seite", "weniger als 10"),
}
# The words a pledge is made of (#2604). "Steun" and "Unterstützung" stay: the page asks for
# backing, which today is trying Balance and running it, and those words carry no payment.
PLEDGE = {
    "en": r"\b(?:sponsor\w*|pledg\w*|contribut\w*|donat\w*|one-time|your own amount|in the credits|pre-order)",
    "nl": r"\b(?:sponsor\w*|bijdrage\w*|bijdragen|doneer\w*|donati\w*|eenmalig\w*|eigen bedrag|in de credits|pre-order)",
    "de": r"\b(?:sponsor\w*|beitr[aä]g\w*|spende\w*|spenden|einmalig\w*|eigenen betrag|in den credits|vorverkauf)",
}
RETIRED_HERO = {"en": "finally clear", "nl": "eindelijk helder", "de": "endlich klar"}


def _block(locale: str) -> str:
    """The `const <locale>: Copy = {…}` object of copy.ts."""
    start = COPY.index(f"const {locale}: Copy = {{")
    return COPY[start : COPY.index("\n};", start)]


def _founding(locale: str) -> str:
    """That locale's `founding: {…}` object."""
    block = _block(locale)
    return block[block.index("\n  founding: {") : block.index("\n  cards: {")]


def _part(locale: str, key: str, next_key: str | None = None) -> str:
    """One member of the founding object, up to a member that follows it (or to its end)."""
    founding = _founding(locale)
    end = founding.index(f"\n    {next_key}: {{") if next_key else len(founding)
    return founding[founding.index(f"\n    {key}: {{") : end]


def _head(locale: str) -> str:
    return (LANDING / HEADS[locale]).read_text(encoding="utf-8")


def _text(literal: str) -> str:
    return re.sub(r"\\u([0-9a-fA-F]{4})|\\(.)", lambda m: chr(int(m[1], 16)) if m[1] else m[2], literal[1:-1])


# A money figure in any shape a sentence could write one: a sign, or a currency's code or name, before
# or after the number. The amounts were written "€25" in English and Dutch and "25 €" in German, but a
# "(about $27)" or a "30 Euro" in a sentence is a figure too.
MONEY = re.compile(
    r"(?:[€$£]|\b(?:EUR|USD|GBP)\b)\s?\d+(?:[.,]\d+)?"
    r"|\d+(?:[.,]\d+)?\s?(?:[€$£]|\b(?:EUR|USD|GBP|euros?|dollars?|pounds?|pfund)\b)",
    re.I,
)


@pytest.mark.parametrize("locale", LOCALES)
def test_the_page_and_its_head_name_no_amount(locale: str) -> None:
    """No money figure anywhere in the founding copy or the page's head (#2604): an amount on a page
    that takes no payment is a promise it cannot keep."""
    for where, text in (("copy", _founding(locale)), ("head", _head(locale))):
        figures = [m.group(0) for m in MONEY.finditer(text)]
        assert not figures, f"{locale} {where}: {figures}"


@pytest.mark.parametrize("locale", LOCALES)
def test_no_pledge_no_retired_perk_and_no_stop_rule(locale: str) -> None:
    page, head = _founding(locale).lower(), _head(locale).lower()
    for word in RETIRED[locale]:
        pattern = rf"\b{re.escape(word)}"
        assert not re.search(pattern, page), f"{locale}: the founding copy still offers “{word}”"
        assert not re.search(pattern, head), f"{locale}: the founding page's head still offers “{word}”"
    for where, text in (("copy", page), ("head", head)):
        pledge = re.search(PLEDGE[locale], text)
        assert not pledge, f"{locale} {where}: “{pledge and pledge.group(0)}” asks for a pledge nobody can make"


@pytest.mark.parametrize("locale", LOCALES)
def test_what_it_offers_today_is_the_demo_and_the_install(locale: str) -> None:
    today = _part(locale, "today", "faq")
    for key in ("head", "intro"):
        assert re.search(rf"\n      {key}: (?:{LITERAL})", today), f"{locale}: today.{key}"
    for door in ("demo", "install"):
        assert re.search(rf"\n      {door}: \{{\s*head: (?:{LITERAL}),\s*body: (?:{LITERAL}),\s*link: (?:{LITERAL})", today), f"{locale}: today.{door}"


# The hero head, both halves: the main benefit of the core sentences (#1821, `about.benefit`).
HERO_LINE = rf"\n  hero: \{{\s*badge: (?:{LITERAL}),\s*head1: (?P<head>{LITERAL}),\s*headItalic: (?P<italic>{LITERAL})"


@pytest.mark.parametrize("locale", LOCALES)
def test_the_founding_sub_carries_the_hero_line(locale: str) -> None:
    line = re.search(HERO_LINE, _block(locale))
    sub = re.search(rf"\n      sub: (?P<sub>{LITERAL})", _part(locale, "hero", "privacy"))
    assert line and sub
    assert _text(sub["sub"]).startswith(f"{_text(line['head'])} {_text(line['italic'])}")
    assert RETIRED_HERO[locale] not in _founding(locale).lower()


@pytest.mark.parametrize("locale", LOCALES)
def test_who_is_balance_for_names_four_readers(locale: str) -> None:
    readers = re.findall(r"\{ who: '[^']+', what: '[^']+' \}", _part(locale, "forWhom", "privacy"))
    assert len(readers) == 4


def test_the_founding_page_renders_who_is_balance_for() -> None:
    page = (LANDING / "src" / "components" / "Founding.tsx").read_text(encoding="utf-8")
    assert "t.forWhom?.items.map(" in page


@pytest.mark.parametrize("locale", LOCALES)
def test_the_json_ld_faq_is_the_visible_faq_word_for_word(locale: str) -> None:
    visible = [(_text(m["q"]), _text(m["a"])) for m in FAQ_ITEM.finditer(_part(locale, "faq"))]
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', _head(locale), re.S)
    assert ld
    faq = next(node for node in json.loads(ld.group(1))["@graph"] if node["@type"] == "FAQPage")
    indexed = [(q["name"], q["acceptedAnswer"]["text"]) for q in faq["mainEntity"]]
    assert visible and indexed == visible


# WHAT LAUNCHES IS BALANCE CLOUD (the owner, 2 October 2026, #1899). Balance itself is out: anyone
# can install it today. "Back Balance before it launches" and "What if it never launches?" read as if
# it were not, while what the page asks backing for is the hosted version; the meta description
# already said "before Balance Cloud launches". So the head, its title in the page's head, the link
# that leads to the page and the question about it never launching name Balance Cloud. The head and
# the link hold the name together with a no-break space (the designer, 5 October 2026, #2129: A9,
# A11), so no line ends on "Balance"; the titles a browser or a share shows keep a plain one.
CLOUD = "Balance Cloud"
CLOUD_WHOLE = "Balance\u00a0Cloud"
NEVER = {"en": r"\bnever\b", "nl": r"\bnooit\b", "de": r"\bnie\b"}
HEAD_TITLES = (
    r"<title>(?P<v>[^<]*)</title>",
    r'<meta property="og:title" content="(?P<v>[^"]*)"',
    r'<meta name="twitter:title" content="(?P<v>[^"]*)"',
)


@pytest.mark.parametrize("locale", LOCALES)
def test_what_the_page_says_launches_is_balance_cloud(locale: str) -> None:
    hero = re.search(rf"\n      head: (?P<head>{LITERAL}),\s*headItalic: (?P<italic>{LITERAL})", _part(locale, "hero", "forWhom"))
    assert hero, f"{locale}: the founding copy has no hero head"
    assert CLOUD_WHOLE in f"{_text(hero['head'])} {_text(hero['italic'])}", (locale, _text(hero["italic"]))
    title = re.search(rf"\n      title: (?P<v>{LITERAL})", _part(locale, "meta", "hero"))
    link = re.search(rf"\n    founding: (?P<v>{LITERAL}),\n  \}},", _block(locale))
    assert title and link, f"{locale}: no founding title or no link to the founding page"
    assert CLOUD in _text(title["v"]), f"{locale} meta.title: “{_text(title['v'])}”"
    assert CLOUD_WHOLE in _text(link["v"]), f"{locale} waitlist.founding: “{_text(link['v'])}”"
    for pattern in HEAD_TITLES:
        found = re.search(pattern, _head(locale))
        assert found and CLOUD in found["v"], f"{locale}: {HEADS[locale]} {pattern}: {found and found['v']}"
    never = [_text(m["q"]) for m in FAQ_ITEM.finditer(_part(locale, "faq")) if re.search(NEVER[locale], _text(m["q"]))]
    assert never, f"{locale}: the FAQ no longer asks what happens if it never launches"
    assert all(CLOUD in q for q in never), (locale, never)
