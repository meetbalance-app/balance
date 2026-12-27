"""The `:61:` amount guard, pinned across the mt-940 4.30 -> 5.0 major (#118).

WHY THIS FILE EXISTS AHEAD OF THE BUMP. mt-940 5.0 widens its own statement pattern between the
value date and the entry date, and `_is_nonconformant_entry_amount` is the thing standing between a
statement line and a booked amount. A guard that cannot read a line the PARSER accepts is a guard
with a hole in it: the amount reaches a reader that truncates `10.50` to `10`, the row imports fifty
cents lighter, and it looks entirely ordinary. The owner's ruling on #100 is that such an entry is
rejected and surfaced, never repaired — recovering the intended value would be a guess about
someone's money.

So these tests do not check the library. They check OUR guard against the line shapes the library
may now hand it, and they must hold identically on both sides of the bump. Run them before bumping
and after; a difference IS the money risk materialising.
"""
from __future__ import annotations

import pytest

from app.services.statement_formats import (
    drop_dot_decimal_entries as _drop_dot_decimal_entries,
)
from app.services.statement_formats import (
    is_nonconformant_entry_amount as _is_nonconformant_entry_amount,
)


@pytest.mark.parametrize(
    "line",
    [
        ":61:2508170817D10,50NTRFNONREF",
        ":61:250817D10,50NTRFNONREF",  # no entry date — the short form
        ":61:2508170817C123456789012,99NTRF",  # 15 characters, the comma included: the SWIFT maximum
        ":61:2508170817D10,NTRFNONREF",  # a trailing comma with no fraction is legal SWIFT
        ":61:250817 0817D10,50NTRFNONREF",  # the space 5.0 widened its pattern to accept
    ],
)
def test_a_conformant_comma_amount_is_accepted(line: str) -> None:
    assert _is_nonconformant_entry_amount(line) is False, line


@pytest.mark.parametrize(
    "line",
    [
        ":61:2508170817D10.50NTRFNONREF",  # THE ONE THAT COSTS MONEY: dot decimal
        ":61:2508170817D10.5NTRFNONREF",
        ":61:2508170817D1.234,56NTRFNONREF",  # thousands separator — ambiguous, so refused
        ":61:2508170817D10,505NTRFNONREF",  # three fraction digits: not a SWIFT amount
        # 18 characters: the library reads the first 15 and books 123456789012345, the cents lost (#2947).
        ":61:2508170817C123456789012345,99NTRF",
        ":61A:2508170817D10.50NTRFNONREF",  # the library reads a sub-tag as `:61:` (#2947)
    ],
)
def test_a_nonconformant_amount_is_refused(line: str) -> None:
    assert _is_nonconformant_entry_amount(line) is True, line


def test_an_unreadable_entry_line_fails_closed() -> None:
    """THE RULE THAT SURVIVES A LIBRARY CHANGE. Whatever shape a future parser starts accepting, an
    entry line this guard cannot READ must be refused rather than waved through — `True` here means
    "reject and report". A single `return False` on no-match once meant the exact opposite, and the
    promise then held for every shape already anticipated, which is every shape except the ones it
    was written for."""
    assert _is_nonconformant_entry_amount(":61:this-is-not-an-entry-line-at-all") is True


def test_a_non_entry_line_is_not_judged() -> None:
    """A `:86:` detail line or a balance tag has no amount to judge; calling it nonconformant would
    drop every statement."""
    assert _is_nonconformant_entry_amount(":86:/EREF/NOTPROVIDED") is False
    assert _is_nonconformant_entry_amount(":60F:C250817EUR1000,00") is False


def test_a_dot_decimal_entry_is_removed_and_reported_by_line_number() -> None:
    """The caller turns these line numbers into skipped-row messages for a human. Dropping the entry
    without reporting it would be the same silent loss in a different place."""
    text = "\n".join(
        [
            ":20:STATEMENT",
            ":61:2508170817D10,50NTRFNONREF",
            ":86:Good row",
            ":61:2508170817D99.99NTRFNONREF",
            ":86:Bad row",
        ]
    )

    cleaned, dropped = _drop_dot_decimal_entries(text)

    assert dropped == [4], dropped
    assert "99.99" not in cleaned
    assert "10,50" in cleaned
    assert "Good row" in cleaned
    # The `:86:` belongs to the entry above it and goes with it.
    assert "Bad row" not in cleaned
