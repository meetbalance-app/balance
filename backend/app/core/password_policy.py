"""What a new password may not be (#2027): short without the spaces around it (#2142), on the
shipped list, read from disk, or the username or a context word give or take capitals, digits and
punctuation (docs/rules/security.md)."""
from __future__ import annotations

import gzip
from functools import cache
from pathlib import Path

from app.schemas.auth import MIN_PASSWORD_LENGTH

_LIST = Path(__file__).resolve().parent.parent / "data" / "common_passwords.txt.gz"

COMMON = "password.common"
GUESSABLE = "password.guessable"
SHORT = "password.short"
SPELLED_NAME = "username.spelled_by_password"
MESSAGES = {
    COMMON: "This password is on a list of common or leaked passwords. Choose another one.",
    GUESSABLE: "This password is your username or the word \"balance\", give or take capitals, "
    "digits and punctuation. Choose another one.",
    SHORT: "Without the spaces at its start and end, this password is shorter than "
    f"{MIN_PASSWORD_LENGTH} characters. Choose a longer one.",
    SPELLED_NAME: "This account's password is this username, give or take capitals, digits and "
    "punctuation. Choose another username.",
}
CONTEXT_WORDS = frozenset({"balance"})


@cache
def _common_passwords() -> frozenset[str]:
    with gzip.open(_LIST, "rt", encoding="utf-8") as fh:
        return frozenset(line.rstrip("\n") for line in fh)


def _letters(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalpha())


def _letters_and_digits(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def spells_username(password: str, username: str) -> bool:
    """The username part of `refusal`, the one a kept password still meets (#2103)."""
    letters = _letters(password)
    if letters and letters == _letters(username):
        return True
    alnum = _letters_and_digits(password)
    return bool(alnum) and alnum == _letters_and_digits(username)


def refusal(password: str, username: str) -> str | None:
    """The code a new password is refused with, or None when it may be set."""
    core = password.strip()
    if core.casefold() in _common_passwords():
        return COMMON
    if spells_username(password, username) or _letters(password) in CONTEXT_WORDS:
        return GUESSABLE
    return SHORT if len(core) < MIN_PASSWORD_LENGTH else None
