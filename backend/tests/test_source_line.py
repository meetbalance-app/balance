"""The re-import key reads the source line, not the parser's view of it (#794)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.services.source_line import (
    camt_entry_source,
    csv_row_source,
    mt940_entry_source,
    normalize_source_line,
    source_line_hashes,
)

DAY = date(2019, 12, 27)
LINE = "27-12  TRIBUUT BELASTINGCENTRUM   Omschrijving: aanslag   Valutadatum: 27-12-2019"


def test_the_same_line_hashes_the_same_whatever_the_whitespace() -> None:
    a = source_line_hashes("acc", [(DAY, Decimal("-161.32"), LINE)])
    b = source_line_hashes("acc", [(DAY, Decimal("-161.32"), " ".join(LINE.split()) + "\n")])
    assert a == b
    assert a[0] is not None and len(a[0]) == 64


def test_account_date_and_amount_are_part_of_the_key() -> None:
    base = source_line_hashes("acc", [(DAY, Decimal("-161.32"), LINE)])[0]
    assert source_line_hashes("other", [(DAY, Decimal("-161.32"), LINE)])[0] != base
    assert source_line_hashes("acc", [(date(2019, 12, 28), Decimal("-161.32"), LINE)])[0] != base
    assert source_line_hashes("acc", [(DAY, Decimal("-161.33"), LINE)])[0] != base
    # Two decimals, as the existing ids format it: a float that prints the same is the same key.
    assert source_line_hashes("acc", [(DAY, Decimal("-161.3"), LINE)])[0] == source_line_hashes("acc", [(DAY, Decimal("-161.30"), LINE)])[0]


def test_two_identical_lines_in_one_file_are_two_keys_and_re_import_reproduces_both() -> None:
    """One statement that lists a payment twice stays two rows — and importing that
    statement again produces the same two keys, so both are refused."""
    first = source_line_hashes("acc", [(DAY, Decimal("-10.0"), LINE), (DAY, Decimal("-10.0"), LINE)])
    second = source_line_hashes("acc", [(DAY, Decimal("-10.0"), LINE), (DAY, Decimal("-10.0"), LINE)])
    assert first[0] != first[1]
    assert first == second


def test_a_row_without_a_source_line_gets_no_key() -> None:
    assert source_line_hashes("acc", [(DAY, Decimal("-1.0"), ""), (DAY, Decimal("-1.0"), "   \n")]) == [None, None]


def test_normalize_collapses_runs_and_trims() -> None:
    assert normalize_source_line("  a \t b\n\nc  ") == "a b c"


def test_route_sources_carry_the_raw_content_not_the_mapping() -> None:
    assert csv_row_source(["20230328", "Shop", "", "Af", "109,90"]) == "20230328\x1fShop\x1f\x1fAf\x1f109,90"
    entry = {"transaction_details": "/NAME/AH/REMI/boodschappen", "amount": "-12.34", "date": "2023-03-28"}
    assert mt940_entry_source(entry) == mt940_entry_source(dict(entry))
    assert "/NAME/AH" in mt940_entry_source(entry)
    assert camt_entry_source("REF-1", "<Ntry/>") == "REF-1"
    assert camt_entry_source("  ", "<Ntry/>") == "<Ntry/>"


def test_the_keyer_hands_out_the_same_keys_as_the_list_form() -> None:
    from app.services.source_line import SourceLineKeyer

    rows = [(DAY, Decimal("-10.0"), LINE), (DAY, Decimal("-10.0"), LINE), (DAY, Decimal("-161.32"), "other line")]
    keyer = SourceLineKeyer("acc")
    one_at_a_time = [keyer.key(d, a, r) for d, a, r in rows]
    assert one_at_a_time == source_line_hashes("acc", rows)
    assert keyer.key(DAY, Decimal("-1.0"), "") is None
