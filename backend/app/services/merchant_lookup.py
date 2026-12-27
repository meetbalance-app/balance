"""
Merchant lookup — DB-based categorisation layer.

Replaces the former hardcoded merchant_dictionary.  All look-ups
go through the ``merchant_aliases`` table in SQLite, which is populated at
installation time from a built-in word list and can afterwards be enriched
with the places fixture and user data without a redeploy.

Public API
----------
lookup_merchant(db, counterparty_iban, counterparty_name, description)
    → str | None  (category_id)

learn_merchant_alias(db, counterparty_name, counterparty_iban, category_id)
    Remember a manual correction as a 'user' alias.

normalize_name(value) → str
    Shared helper for seed scripts and tests.

strip_payment_metadata(value) → str
    Cleans bank descriptions of boilerplate.
"""
from __future__ import annotations

import re
import time
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import and_, delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.write_turn import HOLD_SECONDS, give_way
from app.models.merchant import Merchant, MerchantAlias
from app.services.pseudonymise import is_name_with_initials

__all__ = [
    "MerchantMatch",
    "alias_is_hygienic",
    "channel_party",
    "is_payment_channel",
    "lookup_merchant",
    "lookup_merchant_match",
    "learn_merchant_alias",
    "forget_merchant_alias",
    "merchant_identity",
    "merchant_name_variants",
    "normalize_name",
    "payment_channel",
    "payment_channel_named",
    "prune_unhygienic_aliases",
    "prune_unsupported_user_aliases",
    "relearn_carried_aliases",
    "strip_payment_metadata",
]

# Helper functions (shared with seed scripts)

# Boilerplate prefixes: BEA/GEA/POS + optional payment method
# BOUNDED, AND THE WHITESPACE INSIDE THE OPTIONAL GROUP. `\s*(?:…)?\s*` gives the engine two ways
# to match the same run of spaces: polynomial backtracking on a line an attacker can shape (a SEPA
# remittance, an imported statement). Every quantifier in these three patterns has a ceiling.
_RE_BEA_GEA_PREFIX = re.compile(
    r"^(?:BEA|GEA|POS),?(?:\s{0,4}(?:Betaalpas|Contactloos|Apple Pay|Google Pay))?\s{0,8}$",
    re.IGNORECASE,
)
# CCV and other payment-terminal prefixes (*BRAND -> keep BRAND)
_RE_PAYMENT_PROCESSOR = re.compile(
    r"^(?:CCV|BCK|TMC|ADYEN|MOLLIE|IPAYMENT)\*",
    re.IGNORECASE,
)
# Trailing PAS-nummer "McDonald's Voorbeeldstad,PAS301"
# One digit, then the rest: `\d+.*` lets both halves claim the same digits (the same shape).
# Everything from the first digit is dropped either way.
_RE_TRAILING_PAS = re.compile(r",?\s{0,4}PAS\s{0,4}\d.*$", re.IGNORECASE)
# Trailing account number / ref
_RE_TRAILING_METADATA = re.compile(
    r",\s{0,4}(?:NR|KNR|REF|IBAN)\s{0,4}\d[\w\s]{0,64}$", re.IGNORECASE
)
_HASH_MARKERS = {"nr", "knr", "ref", "trx", "tx", "id", "hash"}
# Metadata prefixes that mark pipe segments
_META_PREFIXES = ("iban:", "bic:", "kenmerk:", "omschrijving:",
                   "bea", "gea", "pos")

# Common legal-form suffixes that carry no merchant signal.
_LEGAL_SUFFIX_TOKENS = {
    "ab",
    "ag",
    "bv",
    "bvba",
    "gmbh",
    "inc",
    "llc",
    "limited",
    "ltd",
    "nv",
    "oy",
    "oyj",
    "plc",
    "sa",
    "sarl",
}
_LEGAL_SUFFIX_PAIRS = {("b", "v"), ("n", "v"), ("s", "a")}


def _strip_trailing_legal_suffixes(tokens: list[str]) -> list[str]:
    """Remove trailing legal-form suffixes (bv/nv/llc/...) from the token list."""
    cleaned = list(tokens)
    while cleaned:
        if len(cleaned) >= 2 and tuple(cleaned[-2:]) in _LEGAL_SUFFIX_PAIRS:
            cleaned = cleaned[:-2]
            continue
        if cleaned[-1] in _LEGAL_SUFFIX_TOKENS:
            cleaned = cleaned[:-1]
            continue
        break
    return cleaned


def _is_hash_like_token(token: str) -> bool:
    cleaned = re.sub(r"[^a-zA-Z0-9]", "", token)
    if len(cleaned) < 6:
        return False

    digit_count = sum(1 for ch in cleaned if ch.isdigit())
    alpha_count = sum(1 for ch in cleaned if ch.isalpha())
    return digit_count >= 3 and alpha_count >= 1


def _strip_trailing_hash_tokens(value: str) -> str:
    tokens = value.split()
    if not tokens:
        return value

    idx = len(tokens) - 1
    changed = False

    while idx >= 0 and _is_hash_like_token(tokens[idx]):
        changed = True
        idx -= 1
        if idx >= 0:
            marker = re.sub(r"[^a-z0-9]", "", tokens[idx].lower())
            if marker in _HASH_MARKERS:
                idx -= 1

    if not changed:
        return value

    stripped = " ".join(tokens[: idx + 1]).strip(" ,;|-")
    return stripped or value


#: Legal forms a bank glues onto a merchant name. Dropped from the tail only.
TRAILING_LEGAL_SUFFIXES = {
    "AB",
    "AG",
    "BV",
    "GMBH",
    "INC",
    "LLC",
    "LTD",
    "NV",
    "OY",
    "PLC",
    "SA",
}

#: An all-caps token this long or shorter is an acronym and is left exactly as it stands.
#: Her ruling of 12 August: ABN AMRO stays ABN AMRO, ING stays ING, CNV stays CNV, DWR stays DWR.
#: Four rather than three, because DWR and ABN are the shapes that were being turned into words.
ACRONYM_MAX_LEN = 4


async def linked_bank_names(db: AsyncSession) -> dict[str, str]:
    """The register, read from the sessions table. Empty on an install with no bank linked."""
    from app.models.enable_banking_session import EnableBankingSession

    rows = await db.execute(select(EnableBankingSession.aspsp_name).distinct())
    return bank_spellings([n for n in rows.scalars().all() if n])


def bank_spellings(names: Sequence[str]) -> dict[str, str]:
    """The reader's OWN banks, keyed by their letters — a register, not a list.

    Her ruling of 12 August: "ABNAMRO" is not a random counterparty, it is a bank this app already
    knows about, and consulting what it knows beats an exceptions file somebody has to maintain.
    The register is `enable_banking_sessions.aspsp_name`: the institutions actually linked, which
    is data rather than a table of guesses, and it grows by itself when a new bank is connected.

    It settles both halves of what she objected to. The capitals — "Abnamro" was the rule working
    exactly as written on a seven-letter word that is not an acronym — and the company, because
    two spellings of one bank stop being two rows. And it does it for a lower-case brand too:
    `bunq` keeps its own spelling instead of being handed a capital by a title-caser.
    """
    return {"".join(ch for ch in n.casefold() if ch.isalnum()): n for n in names if n}


def clean_merchant_label(raw_label: str, known_banks: Mapping[str, str] | None = None) -> str:
    """The bank's counterparty string, made readable — and nothing more.

    ONE cleaner: two copies of one idea drift, and give two answers to the same name ("NS GROEP IZ
    NS REIZIGERS" against "Ns Groep Iz Ns Reizigers").

    NO CAMEL-CASE SPLITTING. A splitter is a guesser, and it breaks names in the word the reader
    recognises the party by: "PayPal Europe" becomes "Pay Pal Europe", "McDonald's" "Mc Donald's",
    "FonQ" "Fon Q". No letter boundary separates a brand from two words glued together, because that
    difference is not in the SHAPE. "AlbertHeijnVoorbeeldstad" reads as one word; ugly and true
    beats wrong.

    What stays is the de-shouting, which is where the win actually is: shouting names are the
    rule and glued ones are rare.
    """
    cleaned = strip_payment_metadata(raw_label)
    cleaned = re.sub(r"^[A-Z]{2,6}\*", "", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,-;")

    tokens = cleaned.split()
    while tokens and tokens[-1].rstrip(".").upper() in TRAILING_LEGAL_SUFFIXES:
        tokens.pop()
    cleaned = " ".join(tokens).strip(" ,-;")

    # A legal form GLUED to the end ("SpotifyAB"), which the token loop cannot see. Dropping a known
    # legal form is a different rule from guessing at a word boundary, and it is the rule
    # `_merchant_letters` already applies. Guarded by a remainder of at least four characters, so
    # "VISA" does not lose an "SA".
    for suffix in sorted(TRAILING_LEGAL_SUFFIXES, key=len, reverse=True):
        if cleaned.upper().endswith(suffix) and len(cleaned) - len(suffix) >= 4:
            head = cleaned[: -len(suffix)]
            if head[-1:].islower() and not head.endswith(" "):
                cleaned = head.strip(" ,-;")
                break

    if not cleaned:
        cleaned = raw_label.strip()

    # THE REGISTER BEFORE THE RULE. A name that IS one of the reader's banks is spelled the way
    # that bank spells itself, whatever the casing rule would have made of it.
    if known_banks:
        letters = "".join(ch for ch in cleaned.casefold() if ch.isalnum())
        own = known_banks.get(letters)
        if own:
            return own

    if cleaned.isupper():
        # PER TOKEN. `.title()` over the whole string turns every acronym a bank sends into a
        # word, and a bank sends a great many: NS, IZ, IT, AH, STG, ABN, SE.
        cleaned = " ".join(
            token if len(token) <= ACRONYM_MAX_LEN and token.isalpha() else token.title()
            for token in cleaned.split()
        )

    return cleaned or raw_label


def strip_payment_metadata(value: str) -> str:
    """
    Remove bank boilerplate from a counterparty name or description.

    Handles, among others:
      "BEA, Apple Pay | McDonald's Voorbeeldstad,PAS301" → "McDonald's Voorbeeldstad"
      "CCV*VOORBEELD WONEN WELZIJN" → "VOORBEELD WONEN WELZIJN"
      "BEA | Shell Nederland | PAS001" → "Shell Nederland"
    """
    v = value.strip()

    # Pipe-based formats: split and pick the first non-metadata segment
    if "|" in v:
        segments = [s.strip() for s in v.split("|") if s.strip()]
        merchant = ""
        for seg in segments:
            low = seg.lower()
            if any(low.startswith(p) for p in _META_PREFIXES):
                continue
            if low.startswith("naam:"):
                merchant = seg[5:].strip()
                continue
            if not merchant:
                merchant = seg
        if merchant:
            v = merchant

    # Remove BEA/GEA prefix (if there were no pipes)
    v = _RE_BEA_GEA_PREFIX.sub("", v).strip()
    # Remove CCV*/terminal prefix (keep the brand name)
    v = _RE_PAYMENT_PROCESSOR.sub("", v).strip()
    # Trailing PAS number
    v = _RE_TRAILING_PAS.sub("", v)
    # Remaining metadata suffixes
    v = _RE_TRAILING_METADATA.sub("", v)
    # Trailing transaction hashes, e.g. "TRX 8AF91D4B" or "#7F31A22C"
    v = _strip_trailing_hash_tokens(v)
    return v.strip(" ,;")


#: Bumped whenever `normalize_name` changes what a name becomes, since a seeded alias is a name as it
#: was normalised then. The places loader folds this number into the fixture's version, so a new one
#: re-seeds the places rows at the next start; the curated seed re-seeds its missing forms through its
#: gap check. 3: "&" (`alias_search_strings`); 4: ø ß ł æ (#2024); 5: ı đ ð þ œ ħ (#2173).
NORMALISER_VERSION = 5
_NO_DECOMPOSITION = str.maketrans({
    "ø": "o", "Ø": "O", "ß": "ss", "ẞ": "SS", "ł": "l", "Ł": "L", "æ": "ae", "Æ": "AE", "ı": "i", "đ": "d", "Đ": "D",
    "ð": "d", "Ð": "D", "þ": "th", "Þ": "TH", "œ": "oe", "Œ": "OE", "ħ": "h", "Ħ": "H",
})


def normalize_name(value: str | None) -> str:
    """
    Normalise to lowercase alphanumeric with spaces.

    - Unicode decomposition (è → e)
    - Keep only [a-z0-9] and spaces
    - Collapse multiple spaces
    - strip_payment_metadata first
    """
    if not value:
        return ""
    v = strip_payment_metadata(value)
    # Unicode normalisation: 'é' → 'e', 'ü' → 'u'
    v = unicodedata.normalize("NFKD", v)
    v = "".join(c for c in v if not unicodedata.combining(c)).translate(_NO_DECOMPOSITION)
    v = v.lower()
    # Remove apostrophe so "McDonald's" → "McDonalds" (not "mcdonald s")
    v = v.replace("'", "")
    # AN AMPERSAND IS A WORD, NOT PUNCTUATION (#1302): dropped, "C&A" became "c a", two letters
    # inside PayPal's legal form ("… et Cie, S.C.A."). Read as "en" on both sides — seed and
    # statement line — the brand keeps a phrase of its own ("c en a").
    v = v.replace("&", " en ")
    v = re.sub(r"[^a-z0-9 ]", " ", v)
    # A card terminal glues the store number and the town to the brand — "BLOKKER123VOORBEELDSTAD"
    # — and one glued token contains no phrase the n-gram search could find.
    # Split at every letter↔digit boundary; a pure code ("8AF91D4B") has already been stripped.
    v = re.sub(r"(?<=[a-z])(?=[0-9])|(?<=[0-9])(?=[a-z])", " ", v)
    v = re.sub(r"\s+", " ", v).strip()
    if not v:
        return ""
    # Trailing legal forms carry no categorisation signal.
    tokens = _strip_trailing_legal_suffixes(v.split())
    v = " ".join(tokens).strip()
    return v


def merchant_name_variants(value: str | None) -> list[str]:
    """Return stable name variants for matching and user learning.

    Variants help when bank feeds add branch/city codes,
    e.g. ``Netflix.com Amsterdam BV`` versus ``Netflix.com Rotterdam``.
    """
    normalized = normalize_name(value)
    if not normalized:
        return []

    tokens = normalized.split()
    variants: list[str] = [normalized]

    # For a longer merchant label, also learn more compact prefixes.
    if len(tokens) >= 3:
        variants.append(" ".join(tokens[:2]))
        variants.append(" ".join(tokens[:3]))

    # Remove a possible branch number or short suffix token at the end.
    if len(tokens) >= 3 and (tokens[-1].isdigit() or len(tokens[-1]) <= 2):
        variants.append(" ".join(tokens[:-1]))

    # Deduplicate while preserving order.
    seen: set[str] = set()
    result: list[str] = []
    for variant in variants:
        candidate = variant.strip()
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        result.append(candidate)
    return result


def phrase_windows(normalized: str, max_window: int = 5) -> list[str]:
    """
    Generate all contiguous n-gram phrases of 1 up to max_window words,
    sorted by length (longest first → most specific).
    """
    words = normalized.split()
    phrases: list[str] = []
    for window in range(min(max_window, len(words)), 0, -1):
        for start in range(len(words) - window + 1):
            phrases.append(" ".join(words[start : start + window]))
    return phrases


_phrase_windows = phrase_windows  # backwards-compat internal alias


# Match result + source trust

# Prefer a more trustworthy source when two aliases match with equal specificity:
# a user correction beats a curated seed beats the places fixture (Overture Maps + Foursquare
# chains, which replaced the OSM rows on 21 September 2026) beats the legacy builtin dump.
_SOURCE_RANK = {"user": 0, "curated": 1, "places": 2, "builtin": 3}

# A PAYMENT CHANNEL IS NOT A MERCHANT (owner, 21 September 2026). When the counterparty is the
# processor — Mollie, Adyen, PayPal, a Tikkie, a payment request — the shop is in the description,
# and a merchant alias on the channel's name would file every Tikkie as whatever the first one
# was. The name search is skipped for these and the description decides, the same fallback the
# lookup already takes when there is no name at all. Matched on the normalised name's first
# tokens, so "stg mollie payments", "aab retail inz tikkie" and "paypal europe s a r l" all count.
# The channels themselves, written once: the head below reads one after a bank's own prefixes, and
# `payment_channel_named` finds one anywhere in the name a reader gave an account (#1395).
_PAYMENT_CHANNEL_NAMES = (
    r"mollie|multisafepay|adyen|worldpay|alipay|ppro|ingenico|pay nl|paynl|buckaroo|klarna|afterpay|riverty|"
    r"in 3|sumup|zettle|izettle|payconiq|tikkie|betaalverzoek|paypal|apple pay|google pay|stripe|"
    r"online payments foundation|ideal bet|"
    # The American person-to-person rails and Canada's (#1798), read below as `_P2P_RAILS`.
    r"venmo|zelle|cash app|cashapp|square cash|interac"
)
_PAYMENT_CHANNEL_HEAD = re.compile(
    r"^(?:stg |stichting |aab |aab retail |abn amro |ing bank nv |ing )?"
    r"(?:inz |inzake |retail |retail inz |ideal |ecom )?"
    r"(?P<channel>" + _PAYMENT_CHANNEL_NAMES + r")\b"
)
_PAYMENT_CHANNEL_ANYWHERE = re.compile(r"\b(?P<channel>" + _PAYMENT_CHANNEL_NAMES + r")\b")
# What may follow the channel's name is its own tail, never a shop: "Tikkie Bakery" is a bakery.
# A set walked token by token, not a repeated regex group — CodeQL measured the regex form as
# exponential on "in3 payment payment …" (overlapping alternatives under a star).
_PAYMENT_CHANNEL_TAIL = frozenset({
    "payments", "payment", "service", "services", "bank", "ab", "europe", "s", "a", "r", "l", "et", "cie",
    "financial", "ltd", "inzake", "inz", "nl", "foundation", "b", "v", "bv", "nv", "eu", "holding", "bet",
    "betaalverzoek", "ideal",
    # "PayPal (Europe) S.a r.l. et Cie, S.C.A." normalises to "… et cie s c a", hence the "c".
    "c", "sca", "sarl", "co", "kg", "gmbh", "se", "sa", "inc", "plc", "llc", "limited", "international", "com",
})

# What a statement line says when it says nothing: the transaction type and no party. A channel
# row whose description is only this has no merchant anywhere in it.
_BOILERPLATE_DESCRIPTIONS = frozenset({
    "sepa ideal", "sepa overboeking", "sepa incasso", "sepa incasso algemeen doorlopend", "ideal", "overboeking",
    "incasso", "betaling", "payment", "sepa", "bea", "gea", "pos", "ecom",
})

# TWO-LETTER BRANDS cannot be aliases (an alias is three characters or more, and "ah" inside
# "wahoo" would match anyway), yet lines shaped like "AH 1234", "GG 1234", "NS VOORBEELDSTAD 201"
# and "LB FIL VOORBEELDSTAD" are the most frequent unmatched lines on the owner's ledger. The pattern is the brand token
# first and a store number somewhere after it; that shape is the rule, the category is curated.
_SHORT_BRANDS = {"ah": "cat_groceries", "gg": "cat_groceries", "ns": "cat_transport", "lb": "cat_home"}
_STORE_NUMBER = re.compile(r"\b\d{2,6}\b")
# A BRAND THAT IS A FIRST NAME is the shop only as the shipped groceries rule reads it: "Dirk Smith" is a person (#1925).
# Ben, Max and Zara the same (#2268): alone, behind a store number or as the brand writes itself
# ("Ben.nl", "Max.com", "Zara Home"), never before a surname ("Ben Jansen", "Max de Boer"). And a
# brand that is a common word, read in the chain's own shape: "GAP 1234" is the shop, "GAP INSURANCE" not.
_FIRST_NAME_BRANDS = {
    "dirk": re.compile(r"^dirk(?: \d| v(?:an)? ?d(?:en)? ?broek|$)"),
    "ben": re.compile(r"^ben(?: nl| nederland| \d|$)"),
    "max": re.compile(r"^max(?: com| streaming| \d|$)"),
    "zara": re.compile(r"^zara(?: com| home| nederland| \d|$)"),
    "gap": re.compile(r"^gap(?: com| outlet| factory| kids| \d|$)"),
}
_PARTICLES = frozenset({"van", "de", "der", "den", "ten", "ter", "te", "het", "t", "op", "in"})  # allow-dutch: name particles
_TITLES = frozenset({"dhr", "hr", "mw", "mevr", "fam", "heer", "mevrouw"})
_NO_FIRST_NAME = _PARTICLES | {"the", "la", "le", "les", "el", "il", "los", "las", "das", "die", "een"}  # allow-dutch: articles
# A NAME STUB is an initial or a first name with only its particles behind it ("p van", "jan de",
# "p van der"): the front half of every "Jan de Vries" and "P. van Dijk" (#2268). A correction
# never widens to one; one learned before is no answer of the reader's. Narrower than `_PARTICLES`:
# "in" and "t" end shop names too ("Drive In", "AT T").
_STUB_PARTICLES = frozenset({"van", "de", "der", "den", "ten", "ter", "te", "het"})  # allow-dutch: name particles


def _name_stub(search_string: str) -> bool:
    words = search_string.split()
    return len(words) >= 2 and all(w in _STUB_PARTICLES for w in words[1:])


def person_surname(name: str | None, *, first_name: bool = True) -> str | None:
    """The normalised surname of a name written as a person's, or None (#2024, the owner's rule 9):
    initials and a surname in either order ("M. van der Valk", "Kapper, R."), or one first name
    before it ("Jan Zeeman", "Anne-Marie Flink-de Vries"), since a chain writes its own name first.
    Without ``first_name`` (the lexicon) only initials: "[name] [trade]" names a small business."""
    raw = strip_payment_metadata(name or "")
    if is_name_with_initials(raw):
        surname = [t for t in normalize_name(raw).split() if len(t) > 1 and t not in _TITLES]
    elif first_name and all(c.isalpha() or c in " '’-" for c in raw):
        words = [w for w in (normalize_name(w) for w in raw.split()) if w]
        if len(words) < 2 or any(len(t) < 2 or t in _NO_FIRST_NAME for t in words[0].split()):
            return None
        if not all(w.split()[-1] in _PARTICLES for w in words[1:-1]):
            return None
        surname = words[1:]
    else:
        return None
    return " ".join(surname) or None


# THE AMERICAN RAILS WRITE THE PARTY INTO THE LINE (#1798). Venmo, Zelle and Cash App (and
# Canada's Interac) are payment channels like a Tikkie, but a statement names the person or shop
# right after the rail and its own words — "Zelle payment to John Smith Conf# …", "VENMO *JANE DOE",
# "Cash App*Bob Lee" — where a Dutch bank puts it in the remittance. So for these a name that starts
# with the rail is always the rail, whatever follows it, and the party is read off the line itself:
# the rail's own words skipped, the reference behind the party cut off. A line that is the reader's
# own money moving on the rail — a cash-out to the bank, money added from it — names nobody.
_P2P_RAILS = frozenset({"venmo", "zelle", "cash app", "cashapp", "square cash", "interac"})
_P2P_HEAD = re.compile(r"^[\s*]{0,4}(?:venmo|zelle|cash ?app|square cash|interac)\b", re.IGNORECASE)
_P2P_LEAD = frozenset({
    "payment", "payments", "pmt", "pymt", "transfer", "xfer", "trf", "instant", "sent", "received", "request",
    "to", "from", "e-transfer", "etransfer", "e-trf", "etrf", "debit", "credit",
})
_P2P_OWN = frozenset({"cashout", "cash", "add", "added", "withdrawal", "bank", "balance", "deposit", "funds"})
# Where the party ends: a reference, a confirmation, an ACH entry code, a date ("ON 09/12").
_P2P_STOP = frozenset({"conf", "ref", "id", "web", "ppd", "ccd", "trace", "memo", "on", "via"})
_P2P_MAX_TEXT = 256  # statement text is outside input; one bounded pass


def _p2p_read(text: str | None, *, rail: bool) -> tuple[str | None, bool]:
    """``(party, own movement)`` for one line of an American rail's row.

    ``rail`` asks for the rail's name at the head (the counterparty column); without it the head is
    optional (a description). The party is what follows the rail's own words up to the first token
    with a digit or a reference word, or None when that leaves nothing a name could be.
    """
    if not text:
        return None, False
    text = text[:_P2P_MAX_TEXT]
    head = _P2P_HEAD.match(text)
    if rail and head is None:
        return None, False
    words = text[head.end():].replace("*", " ").split() if head else text.replace("*", " ").split()
    bare = [w.lower().strip("#:.,;-") for w in words]
    i = 0
    while i < len(words) and bare[i] in _P2P_LEAD:
        i += 1
    if i < len(words) and bare[i] in _P2P_OWN:
        return None, True
    party: list[str] = []
    for word, plain in zip(words[i:], bare[i:], strict=True):
        if word.startswith("#") or plain in _P2P_STOP or any(ch.isdigit() for ch in word):
            break
        party.append(word)
    name = " ".join(party).strip(" ,;:-")
    if len(normalize_name(name).replace(" ", "")) < _MIN_ALIAS_LEN:
        return None, False
    return name, False


def payment_channel(counterparty_name: str | None) -> str | None:
    """Which payment channel the counterparty IS — "paypal", "tikkie", … — or None (#1395).

    The test `is_payment_channel` makes, keeping the name it found: the transfer matcher reads it to
    tell a bank line paid to PayPal from a Tikkie of the same amount.
    """
    normalized = normalize_name(counterparty_name)
    head = _PAYMENT_CHANNEL_HEAD.match(normalized)
    if head is None:
        return None
    if head.group("channel") in _P2P_RAILS:
        return head.group("channel")  # whatever follows is the party or the rail's own words (#1798)
    if not all(tok in _PAYMENT_CHANNEL_TAIL or tok.isdigit() for tok in normalized[head.end():].split()):
        return None
    return head.group("channel")


def is_payment_channel(counterparty_name: str | None) -> bool:
    """True when the counterparty is a payment processor or request, not a shop: the channel's
    name at the head, and after it nothing but the channel's own tail words or a number."""
    return payment_channel(counterparty_name) is not None


def payment_channel_named(name: str | None) -> str | None:
    """The payment channel a name mentions anywhere in it, or None (#1395).

    For the name a reader gave an account, which follows no bank's pattern: "PayPal (personal)"
    names PayPal as surely as the bank's "PayPal Europe S.a r.l." does. Deliberately not
    `payment_channel`, which asks whether a counterparty IS a channel — a question that matters for
    a counterparty, where "Tikkie Bakery" is a bakery, and not for an account's own name.
    """
    found = _PAYMENT_CHANNEL_ANYWHERE.search(normalize_name(name))
    return found.group("channel") if found else None


def short_brand_category(normalized: str) -> str | None:
    """The category for a two-letter brand followed by a store number, or None."""
    tokens = normalized.split()
    if len(tokens) >= 2 and tokens[0] in _SHORT_BRANDS and _STORE_NUMBER.search(" ".join(tokens[1:])):
        return _SHORT_BRANDS[tokens[0]]
    return None


def channel_party(counterparty_name: str | None, description: str | None) -> str | None:
    """For a payment-channel row, the party the description names — or None when it names none.

    THE CHANNEL IS NEVER THE PARTY (#1302). A Tikkie, a Mollie collection, a PayPal payment: the
    counterparty column holds the rail, and whoever was paid is in the remittance — "Naam: …",
    "Omschrijving: …", or the first segment that is not bank boilerplate — which
    `strip_payment_metadata` already knows how to read. Most channel rows carry nothing but "SEPA
    iDEAL" or "SEPA Overboeking" as their description: those have no party, and the honest answer is
    None, so that nothing learns on them and the engine asks instead of filing. Not a channel → None
    too; the caller then uses the name.

    An American rail (#1798) names the party in the line itself: the name first, then the
    description, read by `_p2p_read`; a cash-out or a top-up of the reader's own balance names none.
    """
    channel = payment_channel(counterparty_name)
    if channel is None:
        return None
    if channel in _P2P_RAILS:
        party, own = _p2p_read(counterparty_name, rail=True)
        if party is not None or own:
            return party
        return _p2p_read(description, rail=False)[0]
    party = strip_payment_metadata(description or "").strip(" ,;|-")
    normalized = normalize_name(party)
    if not normalized or normalized in _BOILERPLATE_DESCRIPTIONS or is_payment_channel(party):
        return None
    if len(normalized.replace(" ", "")) < _MIN_ALIAS_LEN:
        return None
    return party


def alias_search_strings(raw_name: str) -> list[str]:
    """The normalised forms a shipped name is seeded under: its own, and — when it carries an
    ampersand — the form with the ampersand dropped.

    Banks do not agree on the ampersand. "Gall & Gall" arrives as "GALL & GALL" at one bank and as
    "Gall Gall" at another; reading "&" as "en" (above) matches the first and loses the second. Both
    readings are seeded; a reading the hygiene rule refuses ("c a" for "C&A") is dropped by the
    seeders exactly as any other unhygienic form.
    """
    forms = [normalize_name(raw_name)]
    if "&" in raw_name:
        without = normalize_name(raw_name.replace("&", " "))
        if without and without not in forms:
            forms.append(without)
    return [f for f in forms if f]


def alias_is_hygienic(search_string: str, source: str) -> bool:
    """Whether a normalised name may be an alias at all (#1302).

    Two shapes match everything and mean nothing. LETTER SOUP — every token two characters or
    fewer and three letters or fewer in all ("c a", "h m", "v d", "p r", "q 8") — is a phrase that
    turns up inside legal forms and initials; "c a" alone decided 107 PayPal rows. A SINGLE
    TOKEN OF THREE CHARACTERS OR FEWER is a brand only when somebody vouched for it: the curated
    list is that whitelist (kfc, vgz, kpn, klm, ggd, …); from the places fixture "bus", "pro"
    and "ups" are words, not shops. User aliases pass through `learn_merchant_alias`, which applies
    the same rule with source "user" — a reader who files one "C&A" line teaches "c en a", never
    "c a".
    """
    tokens = search_string.split()
    if not tokens:
        return False
    if all(len(t) <= 2 for t in tokens) and sum(len(t) for t in tokens) <= 3:
        return False
    return not (len(tokens) == 1 and len(tokens[0]) <= 3 and source != "curated")


def _source_rank(source: str | None) -> int:
    return _SOURCE_RANK.get((source or "").lower(), 4)


@dataclass(frozen=True)
class MerchantMatch:
    """A dictionary-stage hit, carrying enough context to score its confidence.

    ``token_count`` is the number of words in the matched name phrase (1 for an
    IBAN match); a single generic token (e.g. "total") is a weak, reviewable
    signal, while a multi-word phrase or an IBAN match is specific.
    """

    category_id: str
    source: str
    alias_type: str  # 'name' | 'iban'
    token_count: int
    # A hit on a name written as a person's that the reader never taught (#2268): asked, not filed.
    person: bool = False


# Async look-up functions


async def lookup_merchant_match(
    db: AsyncSession,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
    *,
    cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None] | None = None,
) -> MerchantMatch | None:
    """
    Look up the merchant-dictionary match for a transaction based on IBAN or name.

    Order:
      1. Normalised name — sliding window of 1–5 words (longest match wins, ties
         broken by source trust). The name wins over the IBAN so an alias on a
         shared payment-processor collection IBAN can't overrule a branded
         counterparty.
      2. IBAN exact match (fallback; skipped for known acquirer/PSP IBANs).
      3. Normalised description — only when no name was present.
      4. A description carrying the name with more words (#1872): a phrase holding the name.

    Returns a :class:`MerchantMatch` (category + source + specificity) or ``None``.
    ``cache`` is an optional per-run memoization map keyed by the raw inputs the answer can
    depend on; when supplied, repeated counterparties within a batch reuse the first result.
    """
    # THE DESCRIPTION IS IN THE KEY ONLY WHERE IT CAN CHANGE THE ANSWER (#1378): the cash marker, in
    # place of a name that gives the search nothing (none, only digits, a payment channel), and
    # where it carries the name with more words (#1872). Elsewhere it differs on nearly every row.
    reads_description = (
        bool(_CASH_WITHDRAWAL.match(description or ""))
        or is_payment_channel(counterparty_name)
        or not merchant_name_variants(counterparty_name)
        or _named_in_description(counterparty_name, description) is not None
    )
    cache_key = (counterparty_iban, counterparty_name, description if reads_description else None)
    if cache is not None and cache_key in cache:
        return cache[cache_key]
    result = await _lookup_merchant_uncached(
        db, counterparty_iban, counterparty_name, description
    )
    if cache is not None:
        cache[cache_key] = result
    return result


async def lookup_merchant(
    db: AsyncSession,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
    *,
    cache: dict[tuple[str | None, str | None, str | None], MerchantMatch | None] | None = None,
) -> str | None:
    """Category-id convenience wrapper over :func:`lookup_merchant_match`."""
    match = await lookup_merchant_match(
        db, counterparty_iban, counterparty_name, description, cache=cache
    )
    return match.category_id if match else None


# Payment-service-provider / acquirer collection IBANs route MANY unrelated merchants through a
# single account (e.g. Adyen NL..ADYB..), so an IBAN alias on one of them is meaningless: it would
# tag every shop behind the PSP with one category. NL IBAN bank code lives at positions 4:8.
_ACQUIRER_BANK_CODES = frozenset({"ADYB"})  # Adyen


def _is_shared_acquirer_iban(iban_clean: str) -> bool:
    """True for a known payment-processor/acquirer collection IBAN."""
    return iban_clean[:2] == "NL" and iban_clean[4:8] in _ACQUIRER_BANK_CODES


# A CASH WITHDRAWAL IS NOT A SHOP (the owner's rule 14 of 22 September 2026): what follows the bank's
# "GEA, Betaalpas | <where> | …" is the machine's location, and the marker decides before any name is
# searched. GEA only as the bank books it, with a card, a pipe, "NR:", a date or nothing behind it:
# Gea is a first name (#2024).
_CASH_WITHDRAWAL = re.compile(
    r"^\s*(?:GELDAUTOMAAT|GELDMAAT|ATM)\b"
    r"|^\s*GEA(?:,?\s{0,4}(?:Betaalpas|Contactloos|Apple Pay|Google Pay)\b|,?\s{0,8}(?:\||NR\b|\d|$))",
    re.IGNORECASE,
)
CAT_CASH = "cat_cash"
# CASH IS MONEY TAKEN OUT (#2268): the marker names the machine, not the direction, so a deposit at
# it ("Geldmaat Storting", "ATM DEPOSIT") and the machine's fee ("ATM FEE") are no withdrawal.
_NOT_TAKEN_OUT = re.compile(r"\b(?:storting|stortingen|deposit|deposits|fee|fees|surcharge|kosten)\b", re.IGNORECASE)


def is_cash_withdrawal(counterparty_name: str | None, description: str | None = None) -> bool:
    return any(_CASH_WITHDRAWAL.match(v or "") for v in (counterparty_name, description))


def cash_taken_out(counterparty_name: str | None, description: str | None, amount: float | None) -> bool:
    """Whether a row the lists read as cash is money taken out of the machine: not money in, and no
    deposit or fee in its name or description. An unknown amount keeps the reading."""
    if amount is not None and amount > 0:
        return False
    return not any(_NOT_TAKEN_OUT.search(v or "") for v in (counterparty_name, description))


def _person_hit(search_string: str, source: str, full: str, surname: str | None, *, rail: bool) -> bool:
    """Whether a name hit is asked rather than filed (#2268): a name stub the reader taught before
    stubs were refused, unless it is the whole line; a places or built-in name found in a name
    written as a person's ("Albert Jansen", "Jan de Vries"), since those lists know no first names;
    and a curated one there only when an American rail names the party ("Zelle to Ann Taylor"): a
    chain writes its own name first ("Shell Amsterdam", "Jumbo Veghel"), a person sends money."""
    if source == "user":
        return search_string != full and _name_stub(search_string)
    return surname is not None and (source != "curated" or rail)


async def _lookup_merchant_uncached(
    db: AsyncSession,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
) -> MerchantMatch | None:
    # --- 0. The ATM marker: the location behind it is no merchant ------------
    if is_cash_withdrawal(counterparty_name, description):
        return MerchantMatch(CAT_CASH, "curated", "name", 1)
    # --- 1. Name search (most specific) -------------------------------------
    # The name wins over the IBAN: a branded counterparty ("Picnic") must not be
    # overruled by an alias on a shared payment-processor collection IBAN.
    # A payment channel (Mollie, a Tikkie, PayPal) is no name at all: the description holds
    # the shop, so the search falls through to step 3 exactly as with an empty name. An American
    # rail names its party in the line (#1798): that party is the name searched.
    channel = payment_channel(counterparty_name)
    if channel is None:
        party = counterparty_name
    elif channel in _P2P_RAILS:
        party = channel_party(counterparty_name, description)
    else:
        party = None
    from app.services.merchant_seed import national_name_category

    name_variants = merchant_name_variants(party)
    surname = person_surname(party)
    for name_norm in name_variants:
        hit = await _lookup_by_phrases(db, name_norm, surname=surname)
        # A NAME THE READER TAUGHT ON THE WHOLE LINE ANSWERS BEFORE THE SHIPPED RULES BELOW (#2152):
        # it is as long as they are, and the reader's beats curated where two are equally long.
        if hit is not None and hit[1] == name_norm and hit[2] == "user":
            return MerchantMatch(hit[0], "user", "name", len(name_norm.split()))
        # A brand and its store number are two words: a name of the reader's as long beats it (#2173).
        short = short_brand_category(name_norm)
        if short is not None and not (hit is not None and hit[2] == "user" and len(hit[1].split()) > 1):
            return MerchantMatch(short, "curated", "name", 1)
        if (national := national_name_category(name_norm)) is not None:
            return MerchantMatch(national, "curated", "name", len(name_norm.split()))
        if hit is not None:
            category_id, search_string, source = hit
            person = _person_hit(search_string, source, name_variants[0], surname, rail=channel in _P2P_RAILS)
            return MerchantMatch(category_id, source, "name", len(search_string.split()), person)

    # --- 2. IBAN exact match (fallback) -------------------------------------
    # Only when the name gave no hit, and never for a shared acquirer IBAN.
    if counterparty_iban:
        iban_clean = counterparty_iban.replace(" ", "").upper()
        if not _is_shared_acquirer_iban(iban_clean):
            row = await db.execute(
                select(MerchantAlias.category_id, MerchantAlias.source)
                .where(
                    MerchantAlias.alias_type == "iban",
                    MerchantAlias.search_string == iban_clean,
                )
                .limit(1)
            )
            iban_hit = row.first()
            if iban_hit is not None:
                return MerchantMatch(iban_hit.category_id, iban_hit.source, "iban", 1)

    # --- 3. Description fallback (only when no name was present) -----------
    if not name_variants:
        for desc_norm in merchant_name_variants(description):
            hit = await _lookup_by_phrases(db, desc_norm)
            if hit is not None:
                category_id, search_string, source = hit
                person = _person_hit(search_string, source, desc_norm, None, rail=False)
                return MerchantMatch(category_id, source, "name", len(search_string.split()), person)

    # --- 4. The party's fuller name in the description (#1872) ---------------
    # A bank that cleans the payee to the issuer's name ("Capital One") keeps its own line in the
    # description ("CAPITAL ONE MOBILE PMT"), and the lists know the line, not the bare name. Only
    # a phrase holding the whole name is searched there, so the description makes the name more
    # specific and never names another party.
    elif channel is None and (name := _named_in_description(counterparty_name, description)) is not None:
        text = normalize_name(description)
        hit = await _lookup_by_phrases(db, text, holding=name)
        if hit is not None:
            category_id, search_string, source = hit
            person = _person_hit(search_string, source, text, None, rail=False)
            return MerchantMatch(category_id, source, "name", len(search_string.split()), person)

    return None


def _named_in_description(counterparty_name: str | None, description: str | None) -> str | None:
    """The normalised name when the description carries it with more words beside it, else None."""
    name = normalize_name(counterparty_name)
    text = normalize_name(description)
    if not name or len(text) <= len(name) or f" {name} " not in f" {text} ":
        return None
    return name


async def _lookup_by_phrases(
    db: AsyncSession, normalized: str, *, holding: str | None = None, surname: str | None = None
) -> tuple[str, str, str] | None:
    """
    Single IN query for all possible n-gram phrases.

    Returns ``(category_id, search_string, source)`` for the best hit: the longest
    (most specific) match, ties broken by source trust (user > curated > places >
    builtin). ``None`` when nothing matches or every hit lies in ``surname`` ("J. Flink",
    never "Leen Bakker"). ``holding`` keeps only the phrases that hold that name whole.
    """
    phrases = [p for p in _phrase_windows(normalized) if p not in _FIRST_NAME_BRANDS or _FIRST_NAME_BRANDS[p].match(normalized)]
    if holding is not None:
        phrases = [p for p in phrases if f" {holding} " in f" {p} "]
    if not phrases:
        return None

    rows = (
        await db.execute(
            select(
                MerchantAlias.category_id,
                MerchantAlias.search_string,
                MerchantAlias.source,
            ).where(
                MerchantAlias.alias_type == "name",
                MerchantAlias.search_string.in_(phrases),
            )
        )
    ).all()
    if not rows or (surname is not None and all(f" {r.search_string} " in f" {surname} " for r in rows)):
        return None

    best = max(rows, key=lambda r: (len(r.search_string), -_source_rank(r.source)))
    return best.category_id, best.search_string, best.source


# Auto-learn: store manual corrections as a 'user' alias

# Internal categories we do NOT want to store as user aliases
_SKIP_CATEGORIES = frozenset({"cat_internal", "cat_uncategorized"})
# Minimum length for a usable search term (prevents "ah" or "bv")
_MIN_ALIAS_LEN = 3


def merchant_identity(counterparty_name: str | None) -> str:
    """The name as a merchant identity: its first word after normalisation, store and terminal
    numbers dropped.

    "AH 1234 VOORBEELDSTAD" and "AH 5678 DORP" are one merchant on one IBAN, and so are "Fonq" and
    "FONQ B.V." and "NS GROEP IZ NS REIZIGERS" and "NS Groep"; counting them as two would make the
    IBAN look like a collection account (R7). One IBAN has one holder, so the first word is enough
    to tell a spelling from another party; the collection accounts that really do carry many parties
    are the payment channels, which `is_payment_channel` names outright.
    """
    if is_payment_channel(counterparty_name):
        return "<payment channel>"
    for tok in normalize_name(counterparty_name).split():
        if not tok.isdigit():
            return tok
    return ""


async def distinct_merchants_on_iban(db: AsyncSession, iban_clean: str) -> int:
    """How many different merchants (by `merchant_identity`) the ledger has seen on this IBAN. A
    payment channel among the names counts as many: that IBAN is a collection account. An index
    search, through `ix_transactions_counterparty_iban_normalized` (#1530)."""
    from app.models.transaction import Transaction, normalized_counterparty_iban

    names = (await db.execute(
        select(Transaction.counterparty_name).where(
            normalized_counterparty_iban() == iban_clean,
            Transaction.counterparty_name.is_not(None),
        ).distinct()
    )).scalars().all()
    return _merchant_count(names)


def _merchant_count(names: Iterable[str | None]) -> int:
    """How many merchants the names seen on one IBAN are; a payment channel among them makes it many."""
    identities = {merchant_identity(n) for n in names} - {""}
    if "<payment channel>" in identities:
        return max(2, len(identities))
    return len(identities)


async def distinct_merchants_on_ibans(db: AsyncSession, ibans: Iterable[str]) -> dict[str, int]:
    """`distinct_merchants_on_iban` for many IBANs at once: one index search per 500 IBANs instead of
    one per IBAN (#1531). Every IBAN asked about is in the answer, 0 where the ledger
    holds no name on it; the comparison is the one-at-a-time query's, so the counts are its counts."""
    from app.models.transaction import Transaction, normalized_counterparty_iban

    column = normalized_counterparty_iban()
    names: dict[str, set[str]] = {iban: set() for iban in ibans}
    asked = sorted(names)
    for start in range(0, len(asked), 500):
        rows = (await db.execute(
            select(column, Transaction.counterparty_name).where(
                column.in_(asked[start : start + 500]),
                Transaction.counterparty_name.is_not(None),
            ).distinct()
        )).all()
        for iban, name in rows:
            names.setdefault(iban, set()).add(name)
    return {iban: _merchant_count(found) for iban, found in names.items()}


async def _iban_serves_multiple_merchants(
    db: AsyncSession, iban_clean: str, cache: dict[str, bool] | None = None
) -> bool:
    """True when this IBAN appears in the ledger under more than one merchant — the hallmark of
    a shared collection/PSP account, on which an IBAN alias would be noise rather than signal.
    Merchants, not raw names: a chain's store numbers are not other parties.

    ``cache`` is the verdict map ``category_memory._is_shared_iban`` keeps: both ask the same
    question of a normalised IBAN, so one count answers both (#1378)."""
    if cache is not None and iban_clean in cache:
        return cache[iban_clean]
    serves = await distinct_merchants_on_iban(db, iban_clean) > 1
    if cache is not None:
        cache[iban_clean] = serves
    return serves


async def learn_merchant_alias(
    db: AsyncSession,
    counterparty_name: str | None,
    counterparty_iban: str | None,
    category_id: str,
    description: str | None = None,
    shared_iban_cache: dict[str, bool] | None = None,
    *,
    only: Collection[str] | None = None,
    known: set[tuple[str, str]] | None = None,
) -> None:
    """
    Store a manual category correction as a merchant alias for
    future automatic categorisation.

    Does nothing for internal / uncategorized categories.
    Idempotent: existing aliases are updated when the category differs.

    A PAYMENT CHANNEL IS NEVER LEARNED AS A SHOP (R6, 22 September 2026). When the counterparty
    is Tikkie, Mollie, PayPal or another rail, the alias is learned on the party the description
    names (`channel_party`) — and on nothing when it names none, because an alias on "aab retail
    inz tikkie" files every later Tikkie as whatever this one was. The channel's IBAN is a
    collection account and is never learned either.

    Parameters
    ----------
    db:
        Async database session.  The caller is responsible for the commit.
    counterparty_name:
        Raw name of the counterparty.
    counterparty_iban:
        Raw IBAN of the counterparty (optional).
    category_id:
        The category chosen by the user.
    description:
        The statement line, read only when the name is a payment channel.
    shared_iban_cache:
        Shared-IBAN verdicts the caller already holds, so one correction counts an IBAN once.
    only:
        When given, only these search strings are learned: "back to automatic" learns again what
        it forgot, and nothing else (`relearn_carried_aliases`).
    known:
        The (search string, alias type) pairs this caller has filed under ``category_id`` already,
        for a bulk answer whose earlier rows learned them (#1531): they are not read again, and
        every pair this call files is added.
    """
    if category_id in _SKIP_CATEGORIES:
        return

    learned: list[tuple[str, str]] = []  # (search_string, alias_type)
    seen: set[tuple[str, str]] = set()

    if is_payment_channel(counterparty_name):
        counterparty_name = channel_party(counterparty_name, description)
        counterparty_iban = None

    variants = merchant_name_variants(counterparty_name)
    for norm in variants:
        if len(norm) < _MIN_ALIAS_LEN or not alias_is_hygienic(norm, "user"):
            continue
        # "P. van den Berg" teaches "p van den berg", never "p van" (#2268): see `_name_stub`.
        if norm != variants[0] and _name_stub(norm):
            continue
        if only is not None and norm not in only:
            continue
        key = (norm, "name")
        if key in seen:
            continue
        seen.add(key)
        learned.append(key)

    if counterparty_iban:
        iban_clean = counterparty_iban.replace(" ", "").upper()
        # Skip IBAN aliases on shared payment-processor / acquirer collection IBANs: they route
        # many unrelated shops through one account, so an alias there would mis-tag all of them.
        # Known acquirers + any IBAN already seen under >1 distinct counterparty name are shared.
        if (
            len(iban_clean) >= 8
            and (only is None or iban_clean in only)
            and not _is_shared_acquirer_iban(iban_clean)
            and not await _iban_serves_multiple_merchants(db, iban_clean, shared_iban_cache)
        ):
            key = (iban_clean, "iban")
            if key not in seen:
                seen.add(key)
                learned.append(key)

    for search_string, alias_type in learned:
        if known is not None and (search_string, alias_type) in known:
            continue
        row = await db.execute(
            select(MerchantAlias)
            .where(
                MerchantAlias.search_string == search_string,
                MerchantAlias.alias_type == alias_type,
            )
            .limit(1)
        )
        existing = row.scalar_one_or_none()

        if existing is not None:
            if existing.category_id != category_id:
                existing.category_id = category_id
                existing.source = "user"
                merchant_row = await db.execute(
                    select(Merchant).where(Merchant.id == existing.merchant_id).limit(1)
                )
                merchant = merchant_row.scalar_one_or_none()
                if merchant:
                    merchant.category_id = category_id
                    merchant.source = "user"
                await db.flush()  # visible for lookup in the same session
        else:
            clean_name = _to_clean_name(search_string, alias_type, counterparty_name)
            new_merchant = Merchant(
                clean_name=clean_name,
                category_id=category_id,
                source="user",
            )
            db.add(new_merchant)
            await db.flush()  # obtain merchant.id

            new_alias = MerchantAlias(
                merchant_id=new_merchant.id,
                category_id=category_id,
                search_string=search_string,
                alias_type=alias_type,
                source="user",
            )
            db.add(new_alias)
            await db.flush()  # visible for lookup in the same session
        if known is not None:
            known.add((search_string, alias_type))


def _user_alias_strings(
    counterparty_iban: str | None, counterparty_name: str | None, description: str | None = None
) -> list[str]:
    """The search strings a correction on this counterparty can teach, before the checks
    `learn_merchant_alias` makes of each (hygiene, a collection IBAN): its name variants of three
    characters or more, and its IBAN. For a payment channel, the party the description names and no
    IBAN (R6). What `forget_merchant_alias` forgets."""
    if is_payment_channel(counterparty_name):
        counterparty_name = channel_party(counterparty_name, description)
        counterparty_iban = None
    search_strings = [
        norm for norm in merchant_name_variants(counterparty_name) if len(norm) >= _MIN_ALIAS_LEN
    ]
    if counterparty_iban:
        iban_clean = counterparty_iban.replace(" ", "").upper()
        if len(iban_clean) >= 8:
            search_strings.append(iban_clean)
    return search_strings


async def forget_merchant_alias(
    db: AsyncSession,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
) -> int:
    """Drop the user-learned merchant aliases for this counterparty.

    Counterpart to :func:`learn_merchant_alias`, used by the "reset to automatic" flow: a
    manual override promotes a ``source='user'`` alias that makes the dictionary stage echo the
    overridden category back to every transaction of the counterparty. Removing it lets the
    engine re-derive from the remaining (curated/rule) signals. Only user aliases are deleted —
    curated/builtin aliases and the ``Merchant`` rows (which transactions reference) are left
    intact. Returns the number of aliases removed. For a payment channel the alias was learned
    on the party the description names (R6), so it is forgotten there too.
    """
    search_strings = _user_alias_strings(counterparty_iban, counterparty_name, description)
    if not search_strings:
        return 0

    result = await db.execute(
        delete(MerchantAlias).where(
            MerchantAlias.search_string.in_(search_strings),
            MerchantAlias.source == "user",
        )
    )
    await db.flush()  # so a re-run of the engine in the same session sees the removal
    return int(result.rowcount or 0)


async def relearn_carried_aliases(
    db: AsyncSession,
    reset_id: str,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
    *,
    shared_iban_cache: dict[str, bool] | None = None,
) -> None:
    """Learn again what "back to automatic" forgot and another hand-filed row still teaches (#1554).

    `forget_merchant_alias` drops every `user` alias of the reset row's counterparty, and an alias
    does not say which row taught it. Two rows of one shop filed by hand under one category both
    teach "test shop"; sending one of them back to automatic took the name with it, and the shop's
    next branch waited as a question while the other row still said where it belongs.

    So of each name and IBAN the reset forgot, this asks what `prune_unsupported_user_aliases` asks
    of an alias: does a transaction the reader filed by hand, and not with "don't remember", still
    carry it? A row carries what `learn_merchant_alias` would teach from it, and such a row teaches
    it again, under its own category and today's rules (hygiene, a collection IBAN, a payment
    channel's party). Any hand-filed row, not only the counterparty's: two branches of one shop share
    a name without sharing a raw name or an IBAN. Only the forgotten strings are written; the
    teaching row's other names stay as they are.

    A name those rows carry under two categories is a split, not a habit (R8): which one the reader
    meant is not in the rows, so it stays forgotten and the engine asks. Caller commits.
    """
    from app.models.transaction import Transaction

    forgotten = set(_user_alias_strings(counterparty_iban, counterparty_name, description))
    if not forgotten:
        return
    hand_filed = (await db.execute(
        select(
            Transaction.counterparty_name,
            Transaction.counterparty_iban,
            Transaction.description,
            Transaction.category_id,
        ).where(
            Transaction.id != reset_id,
            Transaction.is_manual_override.is_(True),
            Transaction.duplicate_of_id.is_(None),
            Transaction.category_id.is_not(None),
            Transaction.category_id.notin_(sorted(_SKIP_CATEGORIES)),
            Transaction.memory_declined.is_(False),
        )
    )).all()
    categories: dict[str, set[str]] = {}
    teacher: dict[str, tuple[str | None, str | None, str | None, str]] = {}
    for name, iban, row_description, category_id in hand_filed:
        for search_string in forgotten.intersection(_user_alias_strings(iban, name, row_description)):
            categories.setdefault(search_string, set()).add(category_id)
            teacher.setdefault(search_string, (name, iban, row_description, category_id))
    lessons: dict[tuple[str | None, str | None, str | None, str], set[str]] = {}
    for search_string, row in teacher.items():
        if len(categories[search_string]) == 1:
            lessons.setdefault(row, set()).add(search_string)
    for (name, iban, row_description, category_id), strings in lessons.items():
        await learn_merchant_alias(
            db, name, iban, category_id, description=row_description,
            shared_iban_cache=shared_iban_cache, only=strings,
        )


def _to_clean_name(
    search_string: str,
    alias_type: str,
    original_name: str | None,
) -> str:
    """Derive a readable display name."""
    if alias_type == "iban":
        return f"IBAN {search_string[:8]}…"
    if original_name:
        stripped = strip_payment_metadata(original_name)
        return stripped[:100] or search_string.title()
    return " ".join(w.capitalize() for w in search_string.split())


async def unhygienic_alias_ids(db: AsyncSession) -> list[int]:
    """The seeded aliases (never ``user``) that `alias_is_hygienic` now refuses. Letter soup is at
    most five characters with its spaces and a short single token at most three, so one indexed
    read of the short search strings is the whole scan; the rule itself runs in Python."""
    rows = (await db.execute(
        select(MerchantAlias.id, MerchantAlias.search_string, MerchantAlias.source).where(
            MerchantAlias.alias_type == "name",
            MerchantAlias.source != "user",
            func.length(MerchantAlias.search_string) <= 5,
        )
    )).all()
    return [r.id for r in rows if not alias_is_hygienic(r.search_string, r.source)]


async def prune_unhygienic_aliases(db: AsyncSession) -> int:
    """Delete the seeded aliases the hygiene rule refuses — the rows an earlier seed wrote before
    the rule existed ("c a", "h m", "bus"). By alias id, never by merchant: the merchant row may
    carry other, hygienic aliases. Caller commits. Returns rows removed."""
    ids = await unhygienic_alias_ids(db)
    if not ids:
        return 0
    await db.execute(delete(MerchantAlias).where(MerchantAlias.id.in_(ids)))
    await db.flush()
    return len(ids)


def _match_strings(name: str | None, iban: str | None, description: str | None) -> set[str]:
    """Every search string the lookup could match a row by: each phrase of its name and of its
    description, and its IBAN."""
    strings = {
        phrase
        for value in (name, description)
        for variant in merchant_name_variants(value)
        for phrase in phrase_windows(variant)
    }
    if iban:
        strings.add(iban.replace(" ", "").upper())
    return strings


#: What a correction wrote (`learn_merchant_alias`): a `user` alias on a `user` merchant of the same
#: category. The Shops screen's pencil marks the alias `user` too but never its merchant, so what it
#: re-pointed is not one. The prune, Forget and Forget's count take only these (#1354, #1967).
LEARNED_ALIAS = and_(
    MerchantAlias.source == "user",
    exists(select(Merchant.id).where(
        Merchant.id == MerchantAlias.merchant_id,
        Merchant.source == "user",
        Merchant.category_id == MerchantAlias.category_id,
    )),
)


async def prune_unsupported_user_aliases(db: AsyncSession) -> set[str]:
    """Delete the aliases a correction wrote that no hand-filed transaction carries any more, and
    return the ids of the engine's filings that may have come through one, to sort again (#1354).

    A ``user`` alias is the reader's own teaching, which the 98 % cut never holds back. A bulk
    ``reset-manual-overrides`` and a row filed again with "don't remember" leave one behind that no
    hand-filed row carries (and before #1421 "Back to automatic" wrote one for the old default of
    the row it reset); such an alias goes, and what it filed is sorted again.

    IT ASKS THE QUESTION BACKWARDS, like ``category_memory.prune_derived_memory``: an alias does not
    say which row taught it, so this asks whether a transaction the reader filed BY HAND, and not
    with "don't remember", still matches it under the alias's category. Subtractive and idempotent:
    it never adds a learned alias, and a second pass removes nothing.

    WHAT THE SHOPS SCREEN RE-POINTED STAYS, though no row carries it: only a `LEARNED_ALIAS` can go.

    A correction takes a curated alias over in place, so a removed name the shipped list carries is
    put back as curated at once: the rows sorted again after this would otherwise miss it until the
    next start's seed.

    The ids are the engine's dictionary filings (no override, no lock, not a transfer) whose name,
    description or IBAN holds a removed alias: a superset of what it filed, and a row it did not
    decide comes out of a re-sort the same. Caller commits and re-sorts.
    """
    from app.models.transaction import Transaction
    from app.services.categorization_governance import STAGE_DICTIONARY
    from app.services.merchant_seed import _placeable_entries

    hand_filed = (await db.execute(
        select(
            Transaction.counterparty_name,
            Transaction.counterparty_iban,
            Transaction.description,
            Transaction.category_id,
        ).where(
            Transaction.is_manual_override.is_(True),
            Transaction.duplicate_of_id.is_(None),
            Transaction.category_id.is_not(None),
            Transaction.memory_declined.is_(False),
        )
    )).all()
    carried = {
        (key, category_id)
        for name, iban, description, category_id in hand_filed
        for key in _match_strings(name, iban, description)
    }
    learned = (await db.execute(
        select(MerchantAlias.id, MerchantAlias.search_string, MerchantAlias.category_id).where(LEARNED_ALIAS)
    )).all()
    gone = [alias for alias in learned if (alias.search_string, alias.category_id) not in carried]
    if not gone:
        return set()
    await db.execute(delete(MerchantAlias).where(MerchantAlias.id.in_([alias.id for alias in gone])))
    strings = {alias.search_string for alias in gone}
    shipped = [entry for entry in await _placeable_entries(db) if entry[2] in strings]
    if shipped:
        await bulk_upsert_aliases(db, shipped, source="curated")
    await db.flush()

    filed = (await db.execute(
        select(
            Transaction.id,
            Transaction.counterparty_name,
            Transaction.counterparty_iban,
            Transaction.description,
        ).where(
            Transaction.is_manual_override.is_(False),
            Transaction.is_locked_by_user.is_(False),
            Transaction.is_internal_transfer.is_(False),
            Transaction.categorization_source == STAGE_DICTIONARY,
            Transaction.category_id.notin_(sorted(_SKIP_CATEGORIES)),
        )
    )).all()
    return {
        tx_id
        for tx_id, name, iban, description in filed
        if _match_strings(name, iban, description) & strings
    }


# Bulk-seed helper (used by migration + seed scripts)


_LOOKUP_CHUNK = 500  # stays under SQLite's bound-variable limit


async def bulk_upsert_aliases(
    db: AsyncSession,
    entries: Sequence[tuple[str, str, str, str]],
    source: str = "builtin",
    *,
    commit_every: int | None = None,
) -> int:
    """
    Insert a list of (clean_name, category_id, search_string, alias_type)
    tuples via an upsert strategy:
    - New aliases are inserted.
    - Existing aliases with a different category_id are updated,
      **unless** they are already marked as 'user' (manual override).

    Returns the number of newly inserted rows.
    Intended for seed scripts; the caller performs db.commit().

    ``commit_every`` opts INTO batched commits that give way to other writers (#426, #2189): one
    transaction over the curated list held SQLite's one writer for 41-66 s. A crash leaves a gap
    ``merchant_seed.curated_seed_gap`` reports and a re-run closes (the seed is an upsert). OFF by
    default: ``curated_categorisation_refresh`` deletes the unaudited dumps before re-seeding, and
    that pair must stay one unit unless a caller deliberately says otherwise.
    """
    inserted = 0
    turn = time.monotonic()
    per_entry: float | None = None  # what one entry cost in the last batch; unknown before the first
    start = 0
    while start < len(entries):
        end = len(entries)
        if commit_every:
            # A batch never crosses a commit, and ends where the turn falls due: it holds the entries
            # the last batch's pace fits in the time left, at least one. So no stretch between two
            # give-way checks runs much past HOLD_SECONDS, however slow the machine (#2189, #2314).
            end = min(end, start + commit_every - start % commit_every)
            if per_entry is None:
                fits = 1
            elif per_entry <= 0:
                fits = commit_every
            else:
                fits = int((turn + HOLD_SECONDS - time.monotonic()) / per_entry)
            end = min(end, start + max(fits, 1))
        batch = entries[start:end]
        began = time.monotonic()
        inserted += await _upsert_alias_batch(db, batch, source)
        per_entry = (time.monotonic() - began) / len(batch)
        start = end
        if commit_every:
            # Every full batch of commit_every commits; once the writer has been held HOLD_SECONDS
            # the seed gives way, inside a batch of commit_every too.
            if start % commit_every == 0:
                await db.commit()
            turn = await give_way(db, turn)

    return inserted


async def _upsert_alias_batch(
    db: AsyncSession, batch: Sequence[tuple[str, str, str, str]], source: str
) -> int:
    """One batch of `bulk_upsert_aliases`: its held aliases and the source's merchants are read in a
    few queries, not two per entry, and its new merchants and aliases are flushed together (#2314)."""
    aliases: dict[tuple[str, str], MerchantAlias] = {}
    merchants: dict[tuple[str, str], Merchant] = {}
    strings = list({e[2] for e in batch})
    names = list({e[0] for e in batch})
    for i in range(0, len(strings), _LOOKUP_CHUNK):
        rows = await db.execute(
            select(MerchantAlias).where(MerchantAlias.search_string.in_(strings[i : i + _LOOKUP_CHUNK]))
        )
        for held in rows.scalars():
            aliases[(held.search_string, held.alias_type)] = held
    for i in range(0, len(names), _LOOKUP_CHUNK):
        m_rows = await db.execute(
            select(Merchant)
            .where(Merchant.source == source, Merchant.clean_name.in_(names[i : i + _LOOKUP_CHUNK]))
            .order_by(Merchant.id)
        )
        for m in m_rows.scalars():
            merchants.setdefault((m.clean_name, m.category_id), m)

    # An alias already held stays on its own merchant (#2173); a held non-'user' alias follows a
    # moved category. A name twice in one batch is one alias: the second sees the first.
    inserted = 0
    new_merchants: list[Merchant] = []
    new_aliases: list[tuple[Merchant, MerchantAlias]] = []
    for clean_name, category_id, search_string, alias_type in batch:
        alias = aliases.get((search_string, alias_type))
        if alias is None:
            merchant = merchants.get((clean_name, category_id))
            if merchant is None:
                merchant = Merchant(clean_name=clean_name, category_id=category_id, source=source)
                merchants[(clean_name, category_id)] = merchant
                new_merchants.append(merchant)
            alias = MerchantAlias(
                category_id=category_id,
                search_string=search_string,
                alias_type=alias_type,
                source=source,
            )
            aliases[(search_string, alias_type)] = alias
            new_aliases.append((merchant, alias))
            inserted += 1
        elif alias.source != "user" and alias.category_id != category_id:
            alias.category_id = category_id

    if new_merchants:
        db.add_all(new_merchants)
        await db.flush()
    for merchant, alias in new_aliases:
        alias.merchant_id = merchant.id
    db.add_all([a for _, a in new_aliases])
    await db.flush()
    return inserted
