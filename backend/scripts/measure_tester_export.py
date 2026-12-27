"""Measure the tester export (#1562) on this install's ledger: counts, never a value.

The issue's acceptance, measured the way it is written: the anonymised export holds no full account
number, no exact amount, no day of the month, and no name that `pseudonymise` recognises as a
person anywhere in the ledger. This builds the export in memory exactly as the tester's button does
(`tester_anonymise.build_export`), holds every exported row against the ledger row it came from, and
prints how many rows still carry each kind. Never the text, the name, the number or the amount
itself. Nothing is written: the session is rolled back and no file is made.

It imports the app from the checkout it lives in, not from whatever the virtualenv points at, and
says which directory that was: a script beside a copy of the code measures that copy.

Run as the service user, from the backend directory of the checkout to measure, against the
database its settings name (`DATABASE_URL` overrides it):

    cd backend && setsid -w runuser -u balance -- .venv/bin/python -m scripts.measure_tester_export

Exits 1 when a full IBAN, an exact amount or a day of the month is left.
"""
from __future__ import annotations

import asyncio
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

# THE CHECKOUT THIS FILE LIVES IN, before anything imports `app`. Run as a file, `sys.path[0]` is
# this directory, and `import app` would fall through to the virtualenv's editable install: another
# checkout, with another `.env`.
_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND))

_COMPACT_IBAN = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}")
_IBAN_START = re.compile(r"(?=[A-Z]{2}\d{2})")
_LETTERS = re.compile(r"[A-Za-z]+")


def _valid_iban(compact: str) -> bool:
    """ISO 13616 check digits: the first four characters moved to the end, letters as numbers."""
    if not _COMPACT_IBAN.fullmatch(compact):
        return False
    moved = compact[4:] + compact[:4]
    return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1


def _amount_pattern(amount: float | str) -> re.Pattern[str]:
    """The exact amount as a bank writes it (two decimals, a comma or a point, with or without a
    thousands separator: the other mark, a space, a no-break or narrow no-break space or an
    apostrophe, #2171), standing on its own. Only ever searched for, never printed.

    The export bundle hands its amounts over as exact text since #1850 ("-37.40"), so the amount is
    read through a `Decimal`, never a float: `abs()` of that text stopped the measurement on its
    first row, before it printed a single count."""
    from app.core.money import decimal_from_json

    size = abs(decimal_from_json(amount))
    point = f"{size:.2f}"
    grouped = f"{size:,.2f}"
    forms = {point, point.replace(".", ","), grouped, grouped.translate(str.maketrans(",.", ".,"))}
    whole, cents = grouped.split(".")
    forms |= {f"{whole.replace(',', gap)}{mark}{cents}" for gap in " \u00a0\u202f'\u2019" for mark in ".,"}
    alternatives = "|".join(re.escape(form) for form in sorted(forms, key=len, reverse=True))
    return re.compile(rf"(?<![\d.,])(?:{alternatives})(?!\d)")


def _own_date_pattern(day: date) -> re.Pattern[str]:
    """The row's own booking date written without separators, the way a card terminal can."""
    forms = (f"{day:%Y%m%d}", f"{day:%d%m%Y}", f"{day:%d%m%y}")
    return re.compile(r"(?<!\d)(?:" + "|".join(forms) + r")(?!\d)")


def measure(export: Any, own_ibans: list[str]) -> Counter[str]:
    """Every count the report prints, from the export and the ledger rows beside it."""
    from app.services.model_proposals import _MONTH
    from app.services.tester_anonymise import _IBAN_LENGTHS

    def _lengths(country: str) -> list[int]:
        """The length an account number of that country has; for one not listed, every length."""
        known = _IBAN_LENGTHS.get(country)
        return [known] if known else list(range(15, 35))
    from app.services.pseudonymise import is_business, person_names, surnames

    day_of_month = re.compile(
        r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}"  # 05-09-2026, 2026-09-05, 5/9/26, 2026-09-15T14:32
        r"|\b\d{1,2}[-/]\d{1,2}\b"  # 05-09: a day and a month
        r"|(?<![A-Za-z0-9])\d{1,2}[-/.\s]{0,3}" + _MONTH + r"(?![A-Za-z])",  # 5 sep, 15-SEP-26, 15SEP26
        re.IGNORECASE,
    )
    counts: Counter[str] = Counter()
    known = {
        "".join(number.split()).upper()
        for number in [*own_ibans, *(raw["counterparty_iban"] for raw in export.raw)]
        if number
    }
    known = {number for number in known if _COMPACT_IBAN.fullmatch(number)}
    lengths = sorted({len(number) for number in known})
    names: set[str] = set()
    people: set[str] = set()
    for raw in export.raw:
        for text in (raw["counterparty_name"], raw["description"]):
            for name in person_names(text):
                names.add(name.lower())
                people.update(surnames(name))
    counts["ledger_iban_numbers"] = len(known)
    counts["ledger_person_names"] = len(names)
    counts["ledger_person_surnames"] = len(people)

    for raw, row in zip(export.raw, export.rows, strict=True):
        counts["rows"] += 1
        cells = list(row.values())
        joined = " | ".join(cells)
        # Spaces and the bar the sync joins remittance lines with are no separator of a number.
        compact = "|".join(re.sub(r"[\s|]", "", cell).upper() for cell in cells)
        if any(
            compact[start.start() : start.start() + length] in known
            for start in _IBAN_START.finditer(compact)
            for length in lengths
        ):
            counts["rows_with_a_known_iban_left"] += 1
        if any(
            _valid_iban(squeezed[start.start() : start.start() + length])
            for cell in cells
            for squeezed in [re.sub(r"[\s|]", "", cell).upper()]
            for start in _IBAN_START.finditer(squeezed)
            for length in _lengths(squeezed[start.start() : start.start() + 2])
        ):
            counts["rows_with_a_valid_iban_shape_left"] += 1
        if _amount_pattern(raw["amount"]).search(joined):
            counts["rows_with_the_exact_amount_left"] += 1
        booked = date.fromisoformat(raw["booking_date"])
        if day_of_month.search(joined) or _own_date_pattern(booked).search(joined):
            counts["rows_with_a_day_of_the_month_left"] += 1
        lowered = joined.lower()
        # As a whole name, never inside a word: "n vermeulen" also stands in "tankstation vermeulen",
        # a shop keeping a surname, which the business-line count below reports on its own.
        if any(re.search(rf"(?<!\w){re.escape(name)}(?!\w)", lowered) for name in names if name in lowered):
            counts["rows_with_a_recognised_name_left"] += 1
        for cell in (row["counterparty"], row["description"]):
            if any(word.lower() in people for word in _LETTERS.findall(cell)):
                where = "business" if is_business(cell) else "person"
                counts[f"cells_with_a_recognised_surname_left_in_a_{where}_line"] += 1
        if raw["counterparty_name"] and is_business(raw["counterparty_name"]):
            counts["business_counterparties"] += 1
            if row["counterparty"] != raw["counterparty_name"]:
                counts["business_counterparties_changed"] += 1
    return counts


async def main() -> int:
    import app

    source = Path(app.__file__).resolve().parent
    if not source.is_relative_to(_BACKEND):
        print(f"refused: `app` came from {source}, not from {_BACKEND}")
        return 2
    from sqlalchemy import select

    from app.core.database import AsyncSessionLocal
    from app.models.account import Account
    from app.services.tester_anonymise import build_export

    async with AsyncSessionLocal() as session:
        export = await build_export(session)
        own = list((await session.execute(select(Account.iban))).scalars())
        await session.rollback()

    counts = measure(export, own)
    print(f"app imported from: {source}")
    print(f"export truncated: {'yes' if export.truncated else 'no'}")
    for key, value in sorted(export.anonymiser.counts.items()):
        print(f"replaced {key}: {value}")
    print(f"replaced account numbers, different: {len(export.anonymiser.numbers)}")
    for key in (
        "rows",
        "ledger_iban_numbers",
        "ledger_person_names",
        "ledger_person_surnames",
        "rows_with_a_known_iban_left",
        "rows_with_a_valid_iban_shape_left",
        "rows_with_the_exact_amount_left",
        "rows_with_a_day_of_the_month_left",
        "rows_with_a_recognised_name_left",
        "cells_with_a_recognised_surname_left_in_a_person_line",
        "cells_with_a_recognised_surname_left_in_a_business_line",
        "business_counterparties",
        "business_counterparties_changed",
    ):
        print(f"{key}: {counts[key]}")
    left = (
        counts["rows_with_a_known_iban_left"]
        + counts["rows_with_a_valid_iban_shape_left"]
        + counts["rows_with_the_exact_amount_left"]
        + counts["rows_with_a_day_of_the_month_left"]
    )
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
