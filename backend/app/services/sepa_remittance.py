"""Recover clean counterparty names from the structured text Dutch banks pack into the
description — SEPA transfer/direct-debit remittance AND BEA/GEA card-terminal lines.

Dutch banks deliver the remittance as a list of ~32-char lines encoding labelled fields
(``Naam:`` / ``Omschrijving:`` / ``IBAN:`` / …) whose long values are WRAPPED across lines
at a fixed column width. Meanwhile the Enable Banking creditor/debtor ``name`` is often
truncated, or — for iDEAL/Wero person-to-person "Betaalverzoek" payments — garbled
(``J. Jansen via Rabo Beta`` + ``alverzoek``).

Reassembling the labelled fields recovers the full, clean counterparty name (and the real
payment purpose), which is the single biggest lever on the uncategorised tail: cleaner
names feed the rule engine, the ML classifier and the merchant dictionary.
"""
from __future__ import annotations

import re

# SEPA remittance field labels as Dutch banks emit them, kept verbatim to match the bank text.
_FIELD_KEYS = (
    "IBAN", "BIC", "Naam", "Omschrijving",  # allow-dutch: SEPA remittance field labels
    "Kenmerk", "Machtiging", "Incassant", "Voor",  # allow-dutch: SEPA remittance field labels
)
_FIELD_RE = re.compile(r"^\s*(" + "|".join(_FIELD_KEYS) + r")\s*:\s*(.*)$", re.IGNORECASE)
_SEPARATOR_RE = re.compile(r" ?\| ?")  # " | " joins lines: its spaces are the separator's own

# "<counterparty> via <payment rail>" — the rail (a P2P request like "Rabo Betaalverzoek"
# or "Tikkie", or a PSP like Mollie / MultiSafepay / CM.com / Takeaway.com) is not the
# counterparty; keep the part before it (the real person or merchant). Requires a lower-case
# " via " with surrounding spaces, so a name that simply STARTS with "Via" (e.g. "Via Appia
# Pizzeria") is left intact. allow-dutch: NL iDEAL/Wero "via … Betaalverzoek" payment tag.
_VIA_RAIL_RE = re.compile(r"\s++via\s++\S.*$", re.IGNORECASE)  # possessive: no space-run backtracking

# Dutch card-payment (BEA = Betaalautomaat) / ATM (GEA = Geldautomaat) terminal line:
# "BEA, <method> | <merchant>,PAS<digits> | NR:<ref>, <date>/<time> | <CITY>". The merchant
# is the segment right before ",PAS<digits>". allow-dutch: NL POS-terminal "PAS" (card) marker.
_BEA_MERCHANT_RE = re.compile(r"(?:^|\|)\s*+([^|]+?)\s*+,\s*+PAS\d+", re.IGNORECASE)  # possessive whitespace
# Acquirer/PSP prefix on the merchant ("BCK*Supermarkt", "CCV*Winkel", "BNG*Gemeente") — strip it.
_ACQUIRER_PREFIX_RE = re.compile(r"^[A-Za-z0-9]{2,5}\*\s*")

# The remittance text is attacker-influenceable and the BEA/via patterns above are super-linear
# on pathological input (long runs of spaces). Bound the text each regex sees so a crafted value
# cannot cause catastrophic backtracking. Real remittance lines are far shorter than this.
_MAX_MATCH_LEN = 256


def parse_structured_remittance(remittance: list | str | None) -> dict[str, str]:
    """Reassemble the labelled SEPA fields from the bank remittance.

    Accepts the raw ``remittance_information`` list (preferred) or the ``" | "``-joined
    description string. Returns a lower-cased ``{field: value}`` map. Values wrapped across
    lines are rejoined by `rejoin_wrapped`'s rule: the bank cuts mid-string at a fixed column
    width, so a continuation gets no space of its own (``"Beta" + "alverzoek" → "Betaalverzoek"``),
    and keeps one either line has at the cut (``"J." + " Jansen" → "J. Jansen"``, #2119, #2153;
    stripped before, which glued the name a bank-synced row is stored under, #2825 FUNC-3).
    """
    if isinstance(remittance, str):
        lines = _SEPARATOR_RE.split(remittance)
    elif isinstance(remittance, list):
        lines = []
        for item in remittance:
            lines.extend(_SEPARATOR_RE.split(str(item)))
    else:
        return {}

    fields: dict[str, str] = {}
    current: str | None = None
    for line in lines:
        if not line.strip():
            continue
        match = _FIELD_RE.match(line)
        if match:
            current = match.group(1).lower()
            fields[current] = match.group(2)
        elif current is not None:
            # Wrap-continuation of the previous field: no space of its own, one space at the cut.
            fields[current] += line.lstrip() if fields[current].endswith(" ") else line
    return {field: value.strip() for field, value in fields.items()}


def rejoin_wrapped(remittance: list | str | None) -> str:
    """The same repair `parse_structured_remittance` does, over the WHOLE text rather than per field.

    WHY BOTH SHAPES EXIST. The field map is what a counterparty name needs. A rule needs the line:
    a reader writes a pattern against what they can see, and what they see is the repaired text —
    the interface glues the continuation lines back at render time. `Transaction.description` keeps
    the bank's wrapped form, so "Streamco Monthly Subscription" on screen is
    "Streamco Monthly Su | bscription" in the column the rule engine searches, and a pattern copied
    from the screen matched nothing with no hint as to why.

    The rule is the one this module already states: a segment that does not open with a known field
    label is a continuation of the one before it, joined WITHOUT a space of its own (the bank cut at a
    fixed column), keeping one either line has at the cut (#2119, #2153). Unwrapped text is unchanged.

    It repairs; it does not strip. The labels stay, so a pattern written against `Omschrijving:`
    still matches.
    """
    if isinstance(remittance, list):
        parts: list[str] = []
        for item in remittance:
            parts.extend(_SEPARATOR_RE.split(str(item)))
    elif isinstance(remittance, str):
        parts = _SEPARATOR_RE.split(remittance)
    else:
        return ""

    segments: list[str] = []
    for line in parts:
        if not line.strip():
            continue
        if segments and not _FIELD_RE.match(line):
            segments[-1] += line
        else:
            segments.append(line.lstrip())
    return " | ".join(segment.rstrip() for segment in segments)


def clean_counterparty_name(name: str | None) -> str | None:
    """Strip the ``via <payment rail>`` suffix so the counterparty is the real person or
    merchant, not the payment processor: ``J. Jansen via Rabo Betaalverzoek`` → ``J.
    Jansen``, ``Voorbeeldwinkel via MultiSafepay`` → ``Voorbeeldwinkel``. Returns the input unchanged
    when there is no such suffix (and leaves a leading ``Via …`` name intact)."""
    if not name:
        return name
    cleaned = _VIA_RAIL_RE.sub("", name[:_MAX_MATCH_LEN]).strip()
    return cleaned or name


def clean_bea_merchant(text: list | str | None) -> str | None:
    """Extract the merchant from a BEA/GEA card-terminal line — the segment before
    ``,PAS<digits>`` — with the acquirer prefix stripped: ``"BEA, Apple Pay | BCK*Supermarkt
    Voorbeeldst,PAS301 | NR:…"`` → ``"Supermarkt Voorbeeldst"``. Returns None when the text is
    not a card-terminal line (no ``,PAS<digits>``), so non-card text is left untouched."""
    if isinstance(text, list):
        text = " | ".join(str(x) for x in text)
    if not isinstance(text, str):
        return None
    match = _BEA_MERCHANT_RE.search(text[:_MAX_MATCH_LEN])
    if not match:
        return None
    merchant = _ACQUIRER_PREFIX_RE.sub("", match.group(1).strip()).strip()
    return merchant or None


def refine_counterparty_name(current: str | None, *sources: list | str | None) -> str | None:
    """Best counterparty name: prefer the reassembled, de-tagged ``Naam:`` from the
    structured remittance (full + clean) over the bank's truncated creditor name. Tries
    each source in order (e.g. the ``remittance_information`` list, then the description),
    falling back to ``current`` when none yields a structured ``Naam:``."""
    for source in sources:
        naam = parse_structured_remittance(source).get("naam")  # allow-dutch: SEPA "Naam:" field
        if naam:
            cleaned = clean_counterparty_name(naam)
            if cleaned:
                return cleaned
    # BEA/GEA card-terminal line → the merchant before ",PAS" (try the name itself, then the
    # other sources, since some banks put only "BEA, Apple Pay" in the name + the merchant in
    # the description).
    for source in (current, *sources):
        merchant = clean_bea_merchant(source)
        if merchant:
            return merchant
    # No structured Naam (or it was empty) — still strip a "via <rail>" tag from the
    # existing name, which is often the truncated creditor name (e.g. "Jansen via Tikkie").
    return clean_counterparty_name(current)
