"""Replace a person's name in a bank line by a code that is the same for the same person.

The owner's condition of 22 September 2026 for sending a description to an external model
(#1310): the line can carry a private person's name. So a name leaves as ``PERSON-7F3A2B``, the same name always the same code:
the model still sees that two lines are the same party, and never reads who it is.

THE SHAPE IT LOOKS FOR, stated so it can be argued with: an optional Dutch title (dhr, mw, hr,
mevr, fam), then one to four initials, then a surname with its optional tussenvoegsel (van, de,
der, den, ten, ter, van der, van den, van de), in any alphabet's letters ("Ö. Yılmaz"). The mirror
form, a surname followed by initials, must be the whole field ("Jansen, J.", "Van Dijk J", "Klap
M") — unless the tussenvoegsel stands between them: "Berg van den J etentje" is coded anywhere in a
line (#1987). It may also mean "from" ("Huur van J. Jansen"), so when a surname follows the
initials, each reading gets a code: that name its own, the word in front the reversed name's. What
it deliberately does NOT catch: a bare first name, which is indistinguishable from a brand without
a name list, and a company named after its founder — a name with a legal form directly behind it
("J. Jansen B.V."), which is a business and should stay readable.

EACH NAME IS DECIDED ON ITS OWN (#1468): in "Tikkie J. Jansen Bakkerij Stroop" the shop must not
let the person ride along. Only a legal form directly behind a name keeps it; a trade word
elsewhere keeps nothing but itself. Whether a line is a business at all is still asked of the
whole line (`is_business`), for the question screen's standing payment to a person.

THE SALT never leaves the machine: it is derived from ``SECRET_KEY``, so the codes of one install
say nothing about another, and nobody holding the model's input can rebuild the table.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

_TITLE = r"(?:dhr|dhr\.|hr|hr\.|mw|mw\.|mevr|mevr\.|de\s+heer|mevrouw|fam|fam\.)"
_TUSSEN = r"(?:van\s+der|van\s+den|van\s+de|van\s+'t|van|de|der|den|ten|ter|te|het|op\s+den|in\s+'t)"  # allow-dutch: name particles, data
_CAP = "[" + "".join(c for c in map(chr, range(0x2000)) if c.isupper()) + "]"
_LETTER = r"(?:[^\W\d_]|['’-])"
# AN INITIAL IS A CAPITAL THAT STANDS ALONE — "J.", "I.M.", "M " — and the dot or the space is what
# makes it one: a bank line is often all capitals, and there every letter looks like an initial.
_INIT = rf"(?:{_CAP}\.\s*|{_CAP}\s+){{1,4}}"
# At the end of the field nothing follows the last initial, so there it needs no dot ("Klap M").
_INIT_LAST = rf"(?:{_CAP}\.\s*|{_CAP}\s+){{0,3}}{_CAP}\.?\s*"
_SURNAME = rf"{_CAP}{_LETTER}{{2,}}"
_FORWARD = re.compile(rf"\b(?i:{_TITLE}\s+)?{_INIT}(?:(?i:{_TUSSEN})\s+)?{_SURNAME}\b")  # allow-dutch: pattern name
# The mirror form ("Klap M.") must be the WHOLE field: "TOPGESCHENKEN NEDERLAND B." otherwise
# reads as a surname with an initial, because a truncated "B.V." looks exactly like one.
_MIRROR = re.compile(
    rf"^(?P<title>(?i:{_TITLE}\s+))?(?:(?i:{_TUSSEN})\s+)?{_SURNAME}(?:\s+(?i:{_TUSSEN}))?"  # allow-dutch: pattern name
    rf"(?:,\s*|\s+)(?P<init>{_INIT_LAST})$"
)
# Tried at every word, so a surname starts only where a run of letters does, never after its hyphen.
# The last initial ends at a dot, a space, a comma or the end: "Hotel de L'Europe" holds none.
_REVERSED = re.compile(
    rf"(?<![\w'’-])(?P<title>(?i:{_TITLE}\s+))?(?P<surname>{_SURNAME})\s+(?i:{_TUSSEN})\s+"  # allow-dutch: pattern name
    rf"(?P<init>(?:{_CAP}\.\s*|{_CAP}\s+){{0,3}}{_CAP}(?:\.|(?=[\s,;]|$)))"
)
# Words that are not part of the name itself and must not enter the code, or "M. Klap" and
# "Klap M." — the same person at two banks — would get two codes.
_NOISE = frozenset({"dhr", "hr", "mw", "mevr", "fam", "de", "heer", "mevrouw", "van", "der", "den",
                    "ten", "ter", "te", "het", "op", "in", "t"})  # allow-dutch: name particles, data
# A line that is plainly a business: a legal form or a trade word anywhere in it (`is_business`).
_BUSINESS = re.compile(r"\b(?:b\.?v\.?|n\.?v\.?|v\.?o\.?f\.?|c\.?v\.?|bvba|gmbh|ltd|inc|s\.?a\.?|"
                       r"stichting|vereniging|gemeente|ziekenhuis|apotheek|tandarts|kliniek|"
                       r"bakkerij|slagerij|slijterij|kapsalon|garage|autobedrijf|installatie|"
                       r"advocaten|notaris|makelaar|verzekeringen|holding|groep|winkel|shop|store|"
                       r"slu|srl|s\.?l\.?|oy|aps|a\/s|sagl|sprl|hijos)\b",
                       re.IGNORECASE)
# A legal form DIRECTLY behind a name makes it a company named after its founder ("J. Jansen
# B.V."), and that name stays readable. Directly: at most a comma and a few spaces in between.
_LEGAL_FORM = re.compile(r"[\s,]{0,4}(?:b\.?v\.?|n\.?v\.?|v\.?o\.?f\.?|c\.?v\.?|bvba|gmbh|ltd|inc|s\.?a\.?|"
                         r"holding|groep|slu|srl|s\.?l\.?|oy|aps|a\/s|sagl|sprl|hijos)(?![A-Za-z])",
                         re.IGNORECASE)


_COMPANY_INITIALS = re.compile(r"(?:b\.?\s?v|n\.?\s?v)\.?", re.IGNORECASE)


def _kept(match: re.Match[str]) -> bool:
    """A company, not a person: a legal form directly behind the name ("J. Jansen B.V."), or B.V. or
    N.V. where the mirror form expects the initials ("Coolblue B.V.", #1562) with no title in front:
    two capitals with a dot each, which is what initials look like. Narrow on purpose, because this
    also decides what leaves the machine (#1310): S.A., C.V. or S.L. are a person's initials as
    often as a company's, and "Mw Jansen B.V." has a title, so those stay coded as a person."""
    groups = match.groupdict()
    init, title = groups.get("init"), groups.get("title")
    behind = _LEGAL_FORM.match(match.string, match.end())
    return bool(behind or (init and not title and _COMPANY_INITIALS.fullmatch(init.strip())))


def _spans(text: str) -> list[tuple[int, int, str | None]]:
    """Each name in the line as (start, end, None): the usual order, the reversed form, else the
    mirror; the word in front of a "from" as (start, end, the reversed name it is coded as)."""
    spans: list[tuple[int, int, str | None]] = [
        (*m.span(), None) for m in _FORWARD.finditer(text) if not _kept(m)
    ]
    taken = bytearray(len(text))
    for start, end, _ in spans:
        taken[start:end] = b"\1" * (end - start)
    for found in _REVERSED.finditer(text):
        after = _FORWARD.match(text, found.start("init"))
        if _kept(after or found):
            continue
        front = (found.start(), found.end("surname"), found[0])
        for start, end, name in ((*(after or found).span(), None), front):
            if not any(taken[start:end]):
                taken[start:end] = b"\1" * (end - start)
                spans.append((start, end, name))
    return sorted(spans) or [(*m.span(), None) for m in _MIRROR.finditer(text) if not _kept(m)]


def canonical(name: str) -> str:
    """The name reduced to what identifies the person however a bank writes it: the surname, then
    the initials in alphabetical order. "M. Klap", "Klap M." and "Mw M Klap" all give "klap|m"."""
    tokens = [t for t in re.split(r"[\W\d_]+", name.lower()) if t and t not in _NOISE]
    initials = sorted(t for t in tokens if len(t) == 1)
    surname = [t for t in tokens if len(t) > 1]
    return "|".join(["".join(surname), "".join(initials)])


def code_for(name: str, salt: str) -> str:
    digest = hashlib.sha256(f"{salt}|{canonical(name)}".encode()).hexdigest()
    return f"PERSON-{digest[:6].upper()}"


def pseudonymise(text: str | None, salt: str) -> tuple[str, int]:
    """The line with every person's name replaced by its code, and how many were replaced."""
    if not text:
        return "", 0
    text = unicodedata.normalize("NFC", text)
    spans = _spans(text)
    out, at = [], 0
    for start, end, name in spans:
        out += [text[at:start], code_for(name or text[start:end], salt)]
        at = end
    return "".join([*out, text[at:]]), len(spans)


def person_names(text: str | None) -> list[str]:
    """Every name `pseudonymise` replaces in the line, as the line writes it, but not a word coded
    only in case it is a surname before its particle: the tester export (#1562) replaces a surname
    found here wherever else the ledger writes it, and "Huur oktober" keeps its word. Never for
    sending — a line that leaves goes through `pseudonymise`."""
    if not text:
        return []
    text = unicodedata.normalize("NFC", text)
    return [text[start:end] for start, end, name in _spans(text) if not name]


def surnames(name: str) -> list[str]:
    """The words of a name that identify the person, lower case once split ("İ" lowers to two
    characters): `canonical`'s surname half, word by word. "Mw M. van der Klap" gives ["klap"]."""
    return [t.lower() for t in re.split(r"[\W\d_]+", name) if len(t) > 1 and t.lower() not in _NOISE]


def is_name_with_initials(text: str | None) -> bool:
    """Whether the whole field is one person's name with initials (#2024): "J. Flink", or "Kapper, R."
    with its comma or dot, since a bare letter behind a word is as often a cut-off shop name."""
    text = unicodedata.normalize("NFC", (text or "").strip())
    found = _FORWARD.fullmatch(text) or (_MIRROR.match(text) if "," in text or "." in text else None)
    return found is not None and not _kept(found)


def is_business(text: str | None) -> bool:
    """Whether the line is plainly a business: a legal form or a trade word anywhere in it. The
    question screen asks it before it treats a line with a coded name as a person to pay."""
    return bool(text and _BUSINESS.search(unicodedata.normalize("NFC", text)))


def install_salt(secret_key: str) -> str:
    """A salt that lives with this install and is useless anywhere else."""
    return hashlib.sha256(f"balance-pseudonym-salt|{secret_key}".encode()).hexdigest()
