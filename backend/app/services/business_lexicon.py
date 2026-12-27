"""Type-of-business words — the description stage's lexicon (#1302).

WHAT A SHOP IS, NEVER WHO IT IS. "Kapsalon Jansen", "Bakkerij De Vries", "Parking Centrum": the
merchant lists cannot carry every local business, but the word that says what kind of business it is
carries the category on its own. Brands (Albert Heijn, Shell) belong in the curated list and the
places fixture, where the n-gram matcher finds them with source trust; this layer holds only the
generic nouns and runs after the dictionary, so a brand the lists know always answers first.

THREE RULES, each with a measured reason:

* **Word boundaries, not substrings.** A substring finds "pide" inside "rapide"; this list matches
  whole words in the normalised text (lower case, accents dropped, "&" read as "en", every other
  non-alphanumeric a space), so "bar" is a bar and not the middle of "barbecue", and the longest
  matching word wins ("banketbakkerij" over "bakkerij" over "kaas").
* **Bakkerij, slagerij, slijterij are Boodschappen** (the largest correction pattern on the ledger
  of the report). The bare surname forms — "bakker", "slager" — are not in the list: on the ledger
  "bakker" split three ways between a baker and a plumber named Bakker.
* **A spending word fires on money out, an income word on money in.** The words are weak evidence
  and the direction is free: "notaris" on money IN is a house sale, not a fee, and the fallback's
  own income bucket is the honest place for it. One named exception: "bouwdepot" is money IN from
  the mortgage lender and is Bouwdepot (the owner's rule 3).

The list is data (``app/data/business_lexicon.json``) so it can be reviewed as a list; the words
that were measured ambiguous on the ledger and left out are named in the block's decision log:
"store", "shop", "winkel", "sport", "tuin", "mobiel", "premie", "tickets", "college".
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.region import categorisation_region
from app.services.merchant_lookup import (
    CAT_CASH,
    cash_taken_out,
    channel_party,
    is_cash_withdrawal,
    is_payment_channel,
    person_surname,
)

_LEXICON_PATH = Path(__file__).resolve().parents[1] / "data" / "business_lexicon.json"
# THE AMERICAN WORDS (#1798), read beside the file above where the installation's country loads them
# (`core.region.categorisation_region`), and first: a word in both files means what the American
# file says on an American installation. A Dutch installation reads the file above alone.
_REGIONAL_PATHS = {"us": _LEXICON_PATH.with_name("business_lexicon_us.json")}
# A transfer runs both ways (#1798): the card payment leaves checking and arrives on the card, and a
# cash-out leaves the Venmo balance for the bank. Their words fire on money in and on money out.
_EITHER_DIRECTION = frozenset({"cat_card_payment", "cat_transfers"})
_INCOME_CATEGORIES = frozenset({"cat_salary", "cat_income_other"})
# Words whose category is a spending one but whose money comes IN (the owner's rules of 22 September
# 2026): a mortgage lender's construction-deposit disbursement is Bouwdepot (rule 3); an insurer's
# declaratie or vergoeding is Gezondheid (rule 11). Neither is "income".
_INCOMING_WORDS = frozenset({"bouwdepot", "declaratie", "vergoeding"})
# Rule 16, the other half: money back belongs to the purchase's category when the dictionary knows
# the shop, else to NO category: the row waits rather than landing in Overige inkomsten. None of
# these is a word of the lexicon files (#1965): the description stage answers before the fallback.
_REFUND_WORDS = frozenset({"retour", "terugstorting", "refund", "terugbetaling", "teruggave", "restitutie", "creditnota", "storno"})
# The same party, the other direction (rule 11): a health insurer's payment IN is Gezondheid where
# its premium OUT is Verzekeringen.
_INCOMING_OVERRIDE = {"zorgverzekeraar": "cat_health", "zorgverzekering": "cat_health", "zorgpremie": "cat_health"}
# Rule 10: a card payment at the terminal of a school or a hospital is the canteen — Eten & Drinken —
# not tuition or care, which arrive by invoice, direct debit or through the insurer.
_INSTITUTION_WORDS = frozenset({"school", "basisschool", "scholengemeenschap", "universiteit", "hogeschool", "ziekenhuis", "kliniek"})
_CARD_TERMINAL_TOKENS = frozenset({"bea", "betaalpas", "contactloos", "apple pay", "google pay"})
# Statement text is attacker-influenced (SEPA remittance, imports); one bounded pass is enough.
_MAX_TEXT = 512


@dataclass(frozen=True)
class LexiconHit:
    category_id: str
    word: str


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = text.replace("&", " en ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return f" {text.strip()} "


def load_lexicon(path: Path = _LEXICON_PATH) -> dict[str, list[str]]:
    """``{category_id: [word, …]}`` as shipped; the ``_`` key is the file's own note."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: [str(w) for w in v] for k, v in raw.items() if k.startswith("cat_") and isinstance(v, list)}


@lru_cache(maxsize=4)
def _surname_words(region: str | None = None) -> frozenset[str]:
    """The words the files list under ``_surnames`` (#2268), normalised the way the text is."""
    paths = [_REGIONAL_PATHS[region]] if region in _REGIONAL_PATHS else []
    words: set[str] = set()
    for path in [*paths, _LEXICON_PATH]:
        for word in json.loads(path.read_text(encoding="utf-8")).get("_surnames", []):
            words.add(_normalise(str(word)).strip())
    return frozenset(words)


@lru_cache(maxsize=4)
def _compiled(region: str | None = None) -> tuple[re.Pattern[str], dict[str, str]]:
    """One alternation, longest word first, and the word → category map behind it. The words are
    normalised the way the text is, so a word written with an accent in the file still matches.
    A regional file (#1798) is read first, so its word wins where both files carry it."""
    by_word: dict[str, str] = {}
    lexicons = [load_lexicon(_REGIONAL_PATHS[region])] if region in _REGIONAL_PATHS else []
    for lexicon in [*lexicons, load_lexicon()]:
        for category_id, words in lexicon.items():
            for word in words:
                norm = _normalise(word).strip()
                if norm:
                    by_word.setdefault(norm, category_id)
    ordered = sorted(by_word, key=len, reverse=True)
    pattern = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(w) for w in ordered) + r")(?![a-z0-9])")
    return pattern, by_word


def is_refund(counterparty_name: str | None, description: str | None, amount: float | None) -> bool:
    """Money IN whose line says it is money back — a retour, a terugstorting, a refund."""
    if amount is None or amount <= 0:
        return False
    text = _normalise(" ".join(filter(None, [counterparty_name, description]))[:_MAX_TEXT])
    return any(f" {w} " in text for w in _REFUND_WORDS)


def lookup(counterparty_name: str | None, description: str | None, amount: float | None) -> LexiconHit | None:
    """The category the words in name + description say — or None when they say nothing, when the
    money runs the wrong way for what they say, or when the amount is unknown. The surname of
    "Kapper, R." and the cash marker in "Gea de Vries" say nothing: they name a person (#2024); so
    does a word the files list as a surname behind a first name, "Kees Kapper" or a rail's "Tom
    Church" (#2268). Cash is money taken out: not a deposit at the machine, nor its fee (#2268)."""
    if amount is None or amount == 0:
        return None
    text = " ".join(filter(None, [counterparty_name, description]))[:_MAX_TEXT]
    if not text.strip():
        return None
    region = categorisation_region()
    pattern, by_word = _compiled(region)
    party = channel_party(counterparty_name, description) if is_payment_channel(counterparty_name) else counterparty_name
    surname = f" {person_surname(party, first_name=False) or ''} "
    first_name_surname = f" {person_surname(party) or ''} "
    surname_words = _surname_words(region)
    cash = is_cash_withdrawal(counterparty_name, description)
    best: str | None = None
    for match in pattern.finditer(_normalise(text)):
        word = match.group(1)
        if f" {word} " in surname or (word == "gea" and not cash):
            continue
        if word in surname_words and f" {word} " in first_name_surname:
            continue
        if best is None or len(word) > len(best):
            best = word
    if best is None:
        return None
    category_id = by_word[best]
    if category_id == CAT_CASH and not cash_taken_out(counterparty_name, description, amount):
        return None
    normalised = _normalise(text)
    if amount > 0 and best in _INCOMING_OVERRIDE:
        return LexiconHit(category_id=_INCOMING_OVERRIDE[best], word=best)
    incoming = category_id in _INCOME_CATEGORIES or best in _INCOMING_WORDS
    if incoming != (amount > 0) and category_id not in _EITHER_DIRECTION:
        return None
    if best in _INSTITUTION_WORDS and any(f" {tok} " in normalised for tok in _CARD_TERMINAL_TOKENS):
        return LexiconHit(category_id="cat_dining", word=best)
    return LexiconHit(category_id=category_id, word=best)
