"""Amounts on their way out of Balance, as text (#1850, ADR-0045 decision 3).

The owner's choice 2 on plan #1811 (30 September 2026): the app's API keeps JSON numbers, and what
is meant for another program — the data export, the CSV exports, an accounting link — writes each
amount as text with exactly its currency's decimals ("12.30", "1234", "-1.234"), so no float sits
anywhere on the way. `amount_text` is that one rule for a stored amount; `money_text`, the
`MoneyText` serializer's own function, writes it.

THE MINOR-UNIT TWIN IS THE AMOUNT. A money column's `<column>_minor` twin (#1847) holds it in whole
minor units of its currency, written by the triggers on every write; the converted paths sum it
(`money_agg`), and an export states the same figure. The currency is the one the trigger read: the
row's own, upper-cased, or the base where the row has none or the column is in the base. A twin
is missing only past what a double holds exactly, or under a code that is no ISO 4217 code; such
an amount is written as the float stored, in plain decimals, rather than left out of a file that
is evidence.

THE CSV EXPORTS' OWN HEADERS are here too, so the importers recognise a file Balance wrote and read
its amounts as the plain decimals they are (`is_own_csv_export_as_written`): every other CSV is
read by the shared rule, which refuses "1.234" as ambiguous, and a dinar amount with its three
decimals would not come back. The header alone does not make a file Balance's own: a spreadsheet
that saves it again keeps the header and writes the amounts its own way.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from app.core.money import decimal_from_json, decimal_from_text, from_minor, minor_exponent
from app.schemas.money import money_text

#: `GET /transactions/export`.
TRANSACTIONS_CSV_HEADER: tuple[str, ...] = (
    "id", "booking_date", "amount", "currency",
    "counterparty_name", "counterparty_iban",
    "description", "category_id",
    "is_internal_transfer", "is_manual_override",
    "notes", "tags", "splits",
)
#: `GET /dashboard/export/csv`.
REPORTS_CSV_HEADER: tuple[str, ...] = (
    "date", "booking_date", "amount", "currency", "description",
    "counterparty_name", "counterparty_iban", "category_id",
    "account_name", "account_iban", "is_internal_transfer",
)


def amount_text(row: object, column: str, currency: str) -> str | None:
    """The amount in `row.<column>` as text with exactly `currency`'s decimals, read from its
    minor-unit twin; None where the column holds none (see the module docstring)."""
    value = getattr(row, column)
    if value is None:
        return None
    minor = getattr(row, f"{column}_minor")
    code = currency.upper()
    try:
        minor_exponent(code)
    except ValueError:
        minor = None
    if minor is None:
        return format(decimal_from_json(value), "f")
    return money_text(from_minor(minor, code))


def is_own_csv_export_as_written(header: Sequence[str], amounts: Iterable[str | None]) -> bool:
    """Whether a CSV is a Balance CSV export as Balance wrote it: its header row is one of theirs
    (`is_own_csv_export`) and every amount cell that is not blank reads by `decimal_from_text`.

    THE HEADER ALONE DOES NOT SAY IT. A spreadsheet in a comma-decimal locale that saves the
    export again keeps the header and writes "-12,50", and perhaps "1.234" for a thousand. Read
    as written, every such row was refused as no plain decimal and the thousand came in as 1.234;
    the shared rule reads the one and refuses the other as ambiguous, so such a file goes to it.
    """
    if not is_own_csv_export(header):
        return False
    try:
        for amount in amounts:
            if amount is not None:
                decimal_from_text(amount)
    except ValueError:
        return False
    return True


def is_own_csv_export(header: Sequence[str]) -> bool:
    """Whether a CSV's header row is the one a Balance CSV export writes."""
    names = tuple(cell.strip().lower().lstrip("﻿") for cell in header)
    return names in (TRANSACTIONS_CSV_HEADER, REPORTS_CSV_HEADER)
