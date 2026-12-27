"""The measurement of the tester export reads the export's amounts as the text they are (#1562).

`build_export` hands the measurement the export bundle's own transaction rows, and the bundle writes
each amount as exact text since #1850 ("-37.40"). `scripts/measure_tester_export.py` still took it
for a float: `abs()` of the text raised on the first row, so the owner's privacy measurement ended
in a traceback, with the exit status that says an amount was left, and printed none of its counts.

Every figure here is made up.
"""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.tester_anonymise import build_export
from scripts.measure_tester_export import _amount_pattern, measure

OWN_IBAN = "NL91ABNA0417164300"
MINUS = "−"


def test_an_amount_written_as_text_is_looked_for_in_each_form_a_bank_writes() -> None:
    pattern = _amount_pattern("-1234.50")

    for written in ("rent 1234.50", "rent 1234,50", "rent 1,234.50", "rent 1.234,50"):
        assert pattern.search(written), written
    # Standing on its own: never inside a longer number, and never another figure.
    for other in ("rent 11234.50", "rent 1234.501", "rent 1234.5", "rent AMOUNT"):
        assert not pattern.search(other), other
    assert _amount_pattern("-37.40").search("Tikkie 37,40")
    # The float the bundle wrote before #1850 is read the same way.
    assert _amount_pattern(-37.4).search("Tikkie 37,40")


def test_an_amount_left_in_space_or_apostrophe_groups_is_counted() -> None:
    """#2171, item 11: the forms were the point and the comma, plain or grouped by the other mark, so
    an amount left as "1 234,56" or "1'234.56" was not counted: the measurement meant to prove #2144
    on a real ledger could not fail on the very shape #2144 is about."""
    pattern = _amount_pattern("1234.56")

    assert pattern.search("Betaald 1 234,56 EUR")
    assert pattern.search("Huur 1'234.56")
    for separator in (" ", "\N{NO-BREAK SPACE}", "\N{NARROW NO-BREAK SPACE}", "'", "\N{RIGHT SINGLE QUOTATION MARK}"):
        for mark in (".", ","):
            assert pattern.search(f"paid 1{separator}234{mark}56"), (separator, mark)
    # Still standing on its own, and under a thousand there is no group to look for.
    assert not pattern.search("paid 11 234,56")
    assert not pattern.search("paid 1 234,567")
    assert _amount_pattern("-37.40").search("Tikkie 37,40")


def _row(description: str) -> dict[str, str]:
    """An anonymised row in the shape `build_export` makes it."""
    return {
        "account": "ACCOUNT-01",
        "month_and_weekday": "2026-09 · Tue",
        "amount_range": f"{MINUS}25 to {MINUS}50",
        "currency": "EUR",
        "counterparty": "Albert Heijn 1234",
        "counterparty_account": "",
        "description": description,
        "category": "Groceries",
    }


def test_an_exact_amount_left_in_a_row_is_counted_against_its_text_amount() -> None:
    raw = {
        "amount": "-37.40",
        "booking_date": "2026-09-08",
        "counterparty_name": "Albert Heijn 1234",
        "counterparty_iban": None,
        "description": "weekly shop",
    }
    export = SimpleNamespace(raw=[raw, raw], rows=[_row("weekly shop 37,40"), _row("weekly shop")])

    counts = measure(export, [])

    assert counts["rows"] == 2
    assert counts["rows_with_the_exact_amount_left"] == 1


@pytest.mark.asyncio
async def test_the_measurement_reads_the_export_the_button_builds(db_session: AsyncSession) -> None:
    db_session.add(
        Account(
            id="acc_own", iban=OWN_IBAN, name="Checking", balance=100.0, currency="EUR",
            is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.flush()
    db_session.add_all([
        Transaction(
            id="dinner", account_id="acc_own", booking_date=date(2026, 9, 5), amount=-12.5,
            currency="EUR", counterparty_name="Webshop B.V.", description="Tikkie dinner 12,50",
        ),
        Transaction(
            id="shop", account_id="acc_own", booking_date=date(2026, 9, 8), amount=-37.4,
            currency="EUR", counterparty_name="Albert Heijn 1234", description="weekly shop",
        ),
    ])
    await db_session.commit()

    export = await build_export(db_session)
    # The bundle's own rows, each amount the exact text the bundle writes since #1850.
    assert sorted(raw["amount"] for raw in export.raw) == ["-12.50", "-37.40"]

    counts = measure(export, [OWN_IBAN])

    assert counts["rows"] == 2
    # The description's "12,50" became AMOUNT and each amount a range: no exact amount is left.
    assert counts["rows_with_the_exact_amount_left"] == 0
