"""The sign an English sentence writes before an amount, per currency (#1875).

A sign stands for one currency only where an English reader takes it that way; any other currency
is written as its code and a space, so a Canadian dollar never reads as an American one.
"""

_SIGN = {"EUR": "€", "USD": "$", "GBP": "£"}


def sign_of(currency: str) -> str:
    return _SIGN.get(currency, f"{currency} ")
