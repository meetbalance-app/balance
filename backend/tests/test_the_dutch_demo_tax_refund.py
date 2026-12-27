"""The Dutch demo files its tax refund where the Dutch merchant list files the Belastingdienst (#1874).

The American household was aligned with its list in #1872; the Dutch one still filed the refund
under other income, the one row of the Dutch measurement where the demo and its list disagreed.
"""
from __future__ import annotations


async def test_the_dutch_demo_files_the_tax_refund_as_the_list_does() -> None:
    """The refund rows, with the demo's filing taken off, are filed by a fresh Dutch installation
    (`scripts/measure_us_ledger.py`: the lists, no rule of the demo's), and every one lands where
    the demo files it."""
    from scripts.measure_us_ledger import Ledger, build_ledger, score_ledger

    ledger = build_ledger("nl")
    rows = [row for row in ledger.rows if row.counterparty_name == "Belastingdienst" and row.description == "Tax refund"]
    assert rows
    score = await score_ledger(Ledger(accounts=ledger.accounts, rows=rows), country="NL")
    assert score.misses == []
