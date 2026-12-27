from __future__ import annotations

import re

# Central redaction policy for log/event payloads.
# Keep tokens stable because tests and operators rely on them.
REDACTION_TOKENS = {
    "email": "[EMAIL_REDACTED]",
    "iban": "[IBAN_REDACTED]",
    "bearer": "[REDACTED]",
    "name": "[NAME_REDACTED]",
    "amount": "[AMOUNT_REDACTED]",
    "card": "[CARD_REDACTED]",
    "phone": "[PHONE_REDACTED]",
}

# The local part at most RFC 5321's 64: unbounded, a long run of letters read in quadratic time (#2171).
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
# IBAN in either the compact form (NL91ABNA0417164300) or the printed form grouped in blocks
# with single spaces (NL91 ABNA 0417 1643 00), in any case: a lowercased one in a bank error body
# too. The grouped alternative requires a space before each block, so it stops at a word boundary
# and does not swallow a following word. Anchored on "no letter or digit beside it" rather than
# ``\b`` (#1616): ``\b`` counts ``_`` as a word character, so an IBAN glued to one
# (``export_NL91ABNA0417164300.csv``) was never matched. An id whose hex opens letter-letter-digit-
# digit after an ``_`` is masked as well — the accepted safe direction for a filter.
_IBAN_RE = re.compile(
    r"(?i)(?<![A-Z0-9])[A-Z]{2}[0-9]{2}(?:[A-Z0-9]{10,30}|(?: [A-Z0-9]{4}){2,7}(?: [A-Z0-9]{1,3})?)(?![A-Z0-9])"
)
_BEARER_RE = re.compile(r"(?i)(authorization\s*:\s*bearer\s+)[A-Za-z0-9._~+\-/]+")
# A bare "Bearer <token>" anywhere (not only in an Authorization header).
_BEARER_TOKEN_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+\-/=]{8,}")
# Credentials in a URL's userinfo (postgresql://user:pass@host), the scheme read to 32 characters (#2171).
_URL_CREDS_RE = re.compile(r"(?P<scheme>[a-z][a-z0-9+.\-]{0,31}://)[^/\s:@]+:[^/\s@]+@")
# A credential as a key/value pair or a URL query parameter (#1616). httpx puts the whole request
# URL in its error text, so an Etherscan ``…&apikey=KEY`` reached a wallet's ``last_error``, the
# API and a WARNING. Prefix-tolerant like the name fields below (``access_token``,
# ``client_secret``, ``x-api-key``). A quoted value is taken whole, or to the end of the text when
# the length cap cut its closing quote. A value that is already the marker is left alone: the
# logpack and the text console run this over text the filter already redacted, and a second pass
# must change nothing.
_SECRET_KV_RE = re.compile(
    r"(?i)\b(?P<field>[A-Za-z_]*(?:api[_-]?key|secret(?:[_-]?key)?|token|password))(?P<quote>['\"]?)"
    r"\s*(?P<sep>[:=])\s*(?!['\"]?\[REDACTED\])(?P<value>\"[^\"]*\"?|'[^']*'?|[^\s&'\",;)}\]]+)"
)
# SQLAlchemy's error text carries a statement's bound values as ``[parameters: (…)]`` — the
# amount, the shop and the counterparty of the row it failed on (#1616). The engine hides them
# now (``hide_parameters`` in ``core/database.py``); this still catches a line written before
# that, or by another engine. All of it goes, up to the "(Background on this error …)" link that
# follows it, or to the end of the text.
_SQL_PARAMS_RE = re.compile(r"\[parameters: .*?(?:\](?= \(Background on this error)|$)")
# A session's id, in a sentence or in a provider's path (``/sessions/<id>``): its first eight characters
# stay, enough to follow one session through the log and not enough to name it to the provider.
_SESSION_ID_RE = re.compile(
    r"(?i)(?P<lead>session(?:s/|[ _]?id)?['\"]?[\s:=]{0,3}['\"]?)"
    r"(?P<head>[0-9a-f]{8})(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b"
)
# Any JSON/KV field whose key ends in ``name`` (name, full_name, owner_name,
# counterparty_name, creditor_name, creditorName, firstName, …). ``[A-Za-z_]*`` lets the
# key carry an underscore- or camelCase prefix, which the old fixed list + ``\b`` anchor
# missed (``owner_name`` has no word boundary before ``name``). Over-masks a stray
# ``filename``/``hostname`` in a log line — the accepted safe direction for a filter.
# A Python repr (``{'counterparty_name': 'Jane Doe'}``, a dict in an f-string) quotes with ``'``,
# so both forms take either quote (#1616).
_NAME_JSON_RE = re.compile(
    r"(?i)(?P<quote>[\"'])(?P<field>[A-Za-z_]*name)(?P=quote)\s*:\s*(?:\"[^\"]+\"|'[^']+')"
)
_NAME_KV_RE = re.compile(
    r"(?i)\b(?P<field>[A-Za-z_]*name)\s*(?P<sep>[:=])\s*(?P<value>\"[^\"]+\"|'[^']+'|[A-Za-z][A-Za-z' -]{1,80})"
)
# A money field's key, prefix-tolerant like the name fields (``new_balance=``, #1616);
# ``rolled_over`` is the month close's total, ``breakdown`` a trace's sum (#1722).
_MONEY_FIELD = r"[A-Za-z_]*(?:amount|balance|saldo|bedrag|rolled_over|breakdown)"  # allow-dutch: NL money field names we redact
# A number: its minus ASCII or Unicode, its thousands grouped by a space or an apostrophe between
# digits (``1 234,56``, ``1'234.56``, #2105); six such groups at most, so a long run reads in time.
_NUMBER = (
    r"[-\N{MINUS SIGN}]?\d[\d.,]*"
    r"(?:(?<=\d)[\s'\N{RIGHT SINGLE QUOTATION MARK}](?=\d{3}(?!\d))[\d.,]*){0,6}"
)
# Bare monetary values beside a known money field, never counts, durations, status codes or
# request ids; a space alone may follow the field (``amount -45.00``, #1722).
_AMOUNT_KV_RE = re.compile(
    rf"(?i)\b(?P<field>{_MONEY_FIELD})(?:\s*(?P<sep>[:=])|(?P<space>\s))\s*['\"]?€?\s*{_NUMBER}"
)
# A number beside a currency, before or after it: ``EUR 1234.56``, ``(€1234.56)`` (#1722), ``kr
# 1.234,56`` (#1916). The codes the app holds a rate for (the ECB's, EUR, BTC, ETH), the signs Intl
# writes for them in the app's languages and their countries, ``TL``, ``Rs``; case-sensitive, so
# ``12 OSM`` or ``try 3`` stays. A digit glued to a letter is an id, and so is ``R2``: a lone ``R``
# (rand) or ``L`` (leu) needs a space or a sign. Hebrew puts a right-to-left mark before ``₪``. A
# plus or minus on either side of the currency goes with the number (#2154), and a currency between
# two numbers masks both (``3 Kč 120``): read after a number, the currency stays for the next.
_CURRENCY = (
    r"(?:EUR|USD|JPY|BGN|CZK|DKK|GBP|HUF|PLN|RON|SEK|CHF|ISK|NOK|TRY|AUD|BRL|CAD|CNY|HKD|IDR|ILS"
    r"|INR|KRW|MXN|MYR|NZD|PHP|SGD|THB|ZAR|BTC|ETH)"
)
_SIGN = r"[€$£¥￥₹₩￦₺₪₱฿₿]"
_ABBREVIATION = r"(?:[Kk]r\.?|[DNI]kr|NKr|zł|zl|Kč|Ft|le[ij]|лв\.?|щ\.д\.|Rp|RM|TL|Rs\.?|NIS)"
_MARKS = r"\N{LEFT-TO-RIGHT MARK}\N{RIGHT-TO-LEFT MARK}\N{ARABIC LETTER MARK}"
_GAP = rf"[\s{_MARKS}]*"
_PLUS_MINUS = r"[-\N{MINUS SIGN}+]"
_AMOUNT_CURRENCY_RE = re.compile(
    rf"(?:(?<!\w){_PLUS_MINUS})?(?P<before>(?:\b(?:{_CURRENCY}|{_ABBREVIATION}"
    rf"|[LR](?=\s|{_PLUS_MINUS}\d))|(?:\b[A-Z]{{1,3}})?{_SIGN}){_GAP})\+?{_NUMBER}"
    rf"|(?<![\w.,])\+?{_NUMBER}"
    rf"(?={_GAP}(?:{_CURRENCY}\b|{_ABBREVIATION}(?!\w)|[A-Z]{{0,3}}{_SIGN})|[\s{_MARKS}]+[LR](?!\w))"
)
# The same money fields as a JSON key/value pair (``"amount":"1234.56"`` or
# ``"amount":1234.56``) or a Python repr (``'amount': '-42.50'``). A nested object like
# ``{"balance":{"amount":"…"}}`` separates the ``balance`` key from its number, which
# ``_AMOUNT_KV_RE`` needs beside it, so the leaf amount survived. Mirrors ``_NAME_JSON_RE``.
_AMOUNT_JSON_RE = re.compile(
    rf"(?i)(?P<quote>[\"'])(?P<field>{_MONEY_FIELD})(?P=quote)\s*:\s*[\"']?{_NUMBER}[\"']?"
)
# Payment card numbers (13-19 digits, optionally space/dash separated). Luhn-gated in
# ``_redact_cards`` so unrelated long digit runs (ids, references) are left untouched.
_CARD_CANDIDATE_RE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
# E.164 phone numbers (leading ``+`` and 8-15 digits). Conservative: requires the ``+``
# so it never touches amounts, counts, dates or IBANs (which begin with two letters).
_PHONE_RE = re.compile(r"(?<![\w+])\+\d{8,15}(?!\d)")
# How far past ``max_length`` the patterns still read (#1616). Cut first, an IBAN across the cap
# lost its tail and no longer looked like one, so its first ten characters survived. A window this
# much wider keeps a value that starts inside the cap whole while the patterns run; the result is
# cut to the cap after them, and the work stays bounded.
_TRUNCATION_MARGIN = 256


def _luhn_ok(digits: str) -> bool:
    total = 0
    parity = len(digits) % 2
    for i, ch in enumerate(digits):
        d = ord(ch) - 48
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _redact_cards(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        digits = re.sub(r"[ -]", "", match.group(0))
        if 13 <= len(digits) <= 19 and _luhn_ok(digits):
            return REDACTION_TOKENS["card"]
        return match.group(0)

    return _CARD_CANDIDATE_RE.sub(_repl, text)


def _keyed(match: re.Match[str], token: str) -> str:
    """``"field":"token"`` in the quote the match was written in: JSON's ``"`` or a repr's ``'``."""
    quote = match.group("quote")
    return f"{quote}{match.group('field')}{quote}:{quote}{token}{quote}"


def redact_sensitive_text(raw: str, *, max_length: int | None = None) -> str:
    """Redact sensitive values from free-text log payloads.

    Redacts emails, IBAN-like values, bearer tokens, credentials in key/value pairs and
    URL query parameters, all but the start of a session's id, SQL bound parameters, Luhn-valid payment-card numbers, E.164
    phone numbers, and values for known name fields (``name``, ``counterparty_name``,
    ``full_name``) and money fields, in JSON, Python-repr and ``key=value`` form, and an
    amount beside a currency code or sign.
    """
    text = " ".join(str(raw).split())
    # Bound the text before running the substitutions below, not after: the cap must bound
    # the work the regexes do on pathological input, not just the final output size.
    # The window reaches _TRUNCATION_MARGIN past the cap, so a value across it is still whole
    # when the patterns run, and the result is cut to the cap at the end (#1616).
    was_truncated = max_length is not None and len(text) > max_length
    if max_length is not None and was_truncated:
        text = text[: max_length + _TRUNCATION_MARGIN]

    text = _SQL_PARAMS_RE.sub(f"[parameters: {REDACTION_TOKENS['bearer']}]", text)
    text = _URL_CREDS_RE.sub(rf"\g<scheme>{REDACTION_TOKENS['bearer']}@", text)
    text = _BEARER_RE.sub(rf"\1{REDACTION_TOKENS['bearer']}", text)
    text = _BEARER_TOKEN_RE.sub(f"Bearer {REDACTION_TOKENS['bearer']}", text)
    text = _SECRET_KV_RE.sub(
        lambda match: (
            f"{match.group('field')}{match.group('quote')}{match.group('sep')}"
            f"{REDACTION_TOKENS['bearer']}"
        ),
        text,
    )
    text = _SESSION_ID_RE.sub(r"\g<lead>\g<head>…", text)
    text = _EMAIL_RE.sub(REDACTION_TOKENS["email"], text)
    text = _IBAN_RE.sub(REDACTION_TOKENS["iban"], text)
    text = _PHONE_RE.sub(REDACTION_TOKENS["phone"], text)
    text = _redact_cards(text)

    text = _NAME_JSON_RE.sub(lambda match: _keyed(match, REDACTION_TOKENS["name"]), text)
    text = _NAME_KV_RE.sub(
        lambda match: f"{match.group('field')}{match.group('sep')}{REDACTION_TOKENS['name']}",
        text,
    )
    text = _AMOUNT_KV_RE.sub(
        lambda match: (
            f"{match.group('field')}{match.group('sep') or match.group('space')}"
            f"{REDACTION_TOKENS['amount']}"
        ),
        text,
    )
    text = _AMOUNT_JSON_RE.sub(lambda match: _keyed(match, REDACTION_TOKENS["amount"]), text)
    text = _AMOUNT_CURRENCY_RE.sub(
        lambda match: f"{match.group('before') or ''}{REDACTION_TOKENS['amount']}", text
    )

    if was_truncated:
        return f"{text[:max_length]}…"
    return text
