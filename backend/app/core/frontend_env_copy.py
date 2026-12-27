"""How a `.env` value reaches `backend/.env.frontend` as the app reads it (#2260).

Bare when systemd, python-dotenv and `proxy-headers.mjs` read the text as one string, else quoted
and escaped as systemd reads it back; `TRUSTED_PROXY_IPS` only bare. A refused value never becomes
a laxer one (`REFUSED_AS`). Why: `docs/rules/security.md`, "The copy holds the app's value".
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from io import StringIO
from typing import NamedTuple

from dotenv import dotenv_values

from app.core.config import Settings

# Printable ASCII without `"`, `'`, `\` and `$`; inner blanks only, and none of them before a `#`.
_WRITABLE = re.compile(r"(?:[!#%-&(-\[\]-~](?:[ !#%-&(-\[\]-~]*[!#%-&(-\[\]-~])?)?")
_BLANK_HASH = re.compile(r" #")
# C0, DEL, C1, the BOM, U+FDD0..U+FDEF and the surrogates; plane-end ones: `quotable_value`.
_UNQUOTABLE = re.compile("[\x00-\x1f\x7f-\x9f\ufeff\ufdd0-\ufdef\ud800-\udfff]")
_ESCAPED = re.compile(r'([\\"`$])')

TRUST_KEY = "TRUSTED_PROXY_IPS"
TRUST_DEFAULT: str = Settings.model_fields[TRUST_KEY].default
#: What a refused value becomes in the copy; a refused key not named here is left out.
REFUSED_AS: dict[str, str] = {
    TRUST_KEY: "",
    "EXPOSE_HOST": "192.0.2.1",  # TEST-NET-1: no box holds it, and binding it asks no resolver
    "TLS_CERT_FILE": "/nonexistent/TLS_CERT_FILE-refused-see-the-backend-log",
    "TLS_KEY_FILE": "/nonexistent/TLS_KEY_FILE-refused-see-the-backend-log",
    "TLS_CA_FILE": "/nonexistent/TLS_CA_FILE-refused-see-the-backend-log",
}


class FrontendCopy(NamedTuple):
    """`values`: what the frontend reads per key; `lines`: the copy's lines; `refused`: the keys."""

    values: dict[str, str]
    lines: tuple[str, ...]
    refused: tuple[str, ...]


def app_env_values(
    env_text: str, keys: tuple[str, ...], environ: Mapping[str, str] | None = None
) -> dict[str, str]:
    """`keys` (upper-case) as the app reads them: `environ` (default: the process environment)
    over `env_text`, names lower-cased in python-dotenv's order as pydantic-settings does (#2226).
    """
    read: dict[str, str | None] = {}
    for name, value in dotenv_values(stream=StringIO(env_text), interpolate=False).items():
        read[name.lower()] = value  # `lower()` as pydantic-settings: `K` (U+212A) is a `k` there
    process = {name.lower(): value for name, value in (os.environ if environ is None else environ).items()}
    values: dict[str, str] = {}
    for key in keys:
        value = process.get(key.lower(), read.get(key.lower()))
        if value is not None:
            values[key] = value
    return values


def writable_line_value(value: str) -> bool:
    """True when `KEY=value` gives python-dotenv, systemd and the proxy this same string."""
    return _WRITABLE.fullmatch(value) is not None and _BLANK_HASH.search(value) is None


def quotable_value(value: str) -> bool:
    """True when `KEY="value"`, escaped, gives systemd this same string."""
    return _UNQUOTABLE.search(value) is None and not any(ord(c) & 0xFFFE == 0xFFFE for c in value)


def _line(key: str, value: str) -> str:
    if writable_line_value(value):
        return f"{key}={value}"
    escaped = _ESCAPED.sub(r"\\\1", value)
    return f'{key}="{escaped}"'


def frontend_copy(
    env_text: str, keys: tuple[str, ...], environ: Mapping[str, str] | None = None
) -> FrontendCopy:
    """The frontend's copy of `keys` as the app reads them, in the order of `keys`."""
    read = app_env_values(env_text, keys, environ)
    in_process = {name.lower() for name in (os.environ if environ is None else environ)}
    values: dict[str, str] = {}
    refused: list[str] = []
    for key in keys:
        if key == TRUST_KEY and key.lower() in in_process:
            continue  # the proxy reads the environment's list itself, as the backend does
        if key == TRUST_KEY:
            value = read.get(key, TRUST_DEFAULT).strip()
            ok = writable_line_value(value)
        elif key in read:
            value = read[key]
            ok = quotable_value(value)
        else:
            continue
        if not ok:
            refused.append(key)
            if key not in REFUSED_AS:
                continue
            value = REFUSED_AS[key]
        values[key] = value
    return FrontendCopy(values, tuple(_line(key, value) for key, value in values.items()), tuple(refused))
