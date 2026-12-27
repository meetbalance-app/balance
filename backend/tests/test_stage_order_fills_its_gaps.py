"""A stage the stored policy order lacks is put in its default place (22 September 2026).

Measured on a copy of the owner's production ledger: the active policy was written on 15 June 2026
through a screen #1291 has since removed, copied the order of its day, and names no `description`
stage — the migration that added it rewrote only the row active at the time. The reader's order is
kept; what it does not name goes where the default puts it.

THE SAME FUNCTION IS ALSO THE BROOM, and that half is asserted here too since 22 September 2026:
`mcc` and `ob_hint` left `ALLOWED_STAGES` that day (neither field is on a single row, on either
ledger), and no migration touches the stored column — `normalize_stage_order` simply drops a name
the set no longer knows, on every read. So the June order below still names them, and comes back
without them."""
from __future__ import annotations

from app.services.categorization_governance import DEFAULT_STAGE_ORDER, normalize_stage_order


def test_the_production_order_of_june_gains_the_description_stage_after_dictionary() -> None:
    stored = ["internal_transfer", "memory", "mcc", "rule", "ob_hint", "dictionary", "ml", "txn_code", "fallback"]
    assert normalize_stage_order(stored) == [
        "internal_transfer", "memory", "rule", "dictionary", "description", "ml", "txn_code", "fallback",
    ]


def test_the_readers_own_order_is_kept_where_it_is_complete() -> None:
    reordered = ["internal_transfer", "dictionary", "rule", "memory", "description", "ml", "txn_code", "fallback"]
    assert normalize_stage_order(reordered) == reordered
    # …and the two retired names are dropped out of it without disturbing the rest
    with_retired = ["internal_transfer", "dictionary", "rule", "memory", "mcc", "ob_hint", "description", "ml", "txn_code", "fallback"]
    assert normalize_stage_order(with_retired) == reordered
    assert normalize_stage_order(DEFAULT_STAGE_ORDER) == DEFAULT_STAGE_ORDER
    assert normalize_stage_order(None) == DEFAULT_STAGE_ORDER


def test_a_stage_whose_default_predecessors_are_all_missing_goes_first() -> None:
    assert normalize_stage_order(["dictionary"]) == DEFAULT_STAGE_ORDER
    # each missing stage lands right after the last of its default predecessors that IS present:
    # description after dictionary, txn_code after ml — the reader's inversion of the two is kept
    assert normalize_stage_order(["ml", "dictionary"])[1:-1] == ["rule", "memory", "ml", "txn_code", "dictionary", "description"]
