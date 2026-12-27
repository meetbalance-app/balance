"""The bank_transaction_code lookup — the txn_code stage."""
from __future__ import annotations

from app.services.transaction_code import lookup_by_transaction_code


def test_none_payload_returns_none() -> None:
    assert lookup_by_transaction_code(None) is None
    assert lookup_by_transaction_code({}) is None


def test_missing_bank_transaction_code_returns_none() -> None:
    assert lookup_by_transaction_code({"foo": "bar"}) is None


def test_btc_not_dict_returns_none() -> None:
    assert lookup_by_transaction_code({"bank_transaction_code": "x"}) is None


def test_a_direct_debit_or_standing_order_names_no_category() -> None:
    """The owner's rule 2 (22 September 2026): how the money moved says nothing about what for. The
    old map answered cat_fixed_costs here and was wrong on every sampled row (13/13 DEV, 9/9 prod)."""
    for description in ("PERIODICAL TRANSFER", "SDD-CREDITOR", "  periodical transfer  ", "DIRECT DEBIT"):
        assert lookup_by_transaction_code({"bank_transaction_code": {"code": "411", "description": description}}) is None


def test_a_synthetic_iso_subfamily_sala_still_maps_to_salary() -> None:
    """SYNTHETIC SHAPE: no ledger carries it. The ISO `subfamily` key was found on 0 rows of the
    development and the production ledger (#1311); the real object is `{code, sub_code,
    description}`, and the real codes are the cases around this one, every one answering None.
    This pins the one branch that still reads `subfamily` for as long as the branch stays —
    whether it stays is the owner's decision, and the day it goes this test goes with it."""
    payload = {
        "bank_transaction_code": {
            "domain": "PMNT",
            "family": "RCDT",
            "subfamily": "SALA",
        }
    }
    assert lookup_by_transaction_code(payload) == "cat_salary"


def test_unknown_code_returns_none() -> None:
    payload = {
        "bank_transaction_code": {
            "description": "POS NATIONAL",
            "code": "426",
        }
    }
    assert lookup_by_transaction_code(payload) is None
