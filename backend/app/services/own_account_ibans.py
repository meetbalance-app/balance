"""Which IBANs reach an account the household holds — one definition, several readers.

WHY THIS IS ITS OWN MODULE: readers that each built the same union by hand drift apart.

A SETTLEMENT IBAN IS NOT ON THE LIST (#1553, ADR-0037; the owner's decision (a) of 25 September
2026): the payment to a card's issuer is a transfer only beside the card's own row, which is the
matcher's pairing, and every reader of this list already leaves out a row flagged internal.

`transfer_matcher` is deliberately NOT a caller: it needs the IBAN mapped to its account id rather
than a flat set, and it is the one reader of the settlement IBAN (#416: a fact about a CARD only).
"""

from __future__ import annotations

from sqlalchemy import Select, select

from app.models.account import Account


def own_iban_select() -> Select[tuple[str]]:
    """Every IBAN of an account the household holds, as a SELECT of one column.

    Usable both as a subquery (``counterparty_iban.notin_(own_iban_select())``) and directly
    (``await db.execute(own_iban_select())``). Every caller asks membership; none of them counts.

    An account's OWN iban counts whatever its kind. A card's settlement IBAN does not (#1553).
    """
    return select(Account.iban).where(
        Account.is_own_account.is_(True),
        Account.iban.is_not(None),
    )
