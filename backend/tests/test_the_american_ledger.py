"""The American sample ledger, categorised with a measured score (#1798).

The ledger is `scripts/measure_us_ledger.py`'s, synthetic and not independent of the American lists
it is scored against (the script's "WHERE IT COMES FROM"), so the lists know its names. Its floors
keep the engine from going back; they say nothing about a real American ledger (#1910). The figure
it measures today is in `docs/rules/backend-architecture.md`, "The American variant".
"""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from scripts.measure_us_ledger import Score

_SCORED: dict[str, Score] = {}


async def _american_score() -> Score:
    """The ledger filed by a fresh American installation without places, scored once per process."""
    from scripts.measure_us_ledger import build_ledger, score_ledger

    if "us" not in _SCORED:
        _SCORED["us"] = await score_ledger(build_ledger(), country="US")
    return _SCORED["us"]


async def test_the_american_ledger_is_filed_with_a_measured_score() -> None:
    """The owner's acceptance: an American sample ledger, categorised with a measured score, the
    card payment read as a transfer and the purchases on the card as expenses. On the code before
    #1798 the same ledger scored 47.9 % (precision 91.2 %, no card payment of an issuer's own line
    read as a transfer)."""
    from scripts.measure_us_ledger import report

    score = await _american_score()
    print(report(score))
    assert score.accuracy >= 0.92, report(score)
    assert score.precision >= 0.97, report(score)
    # Every card payment, the cleaned payee ("Capital One") with the bank's line in the description
    # among them (#1872): the dictionary reads a description that names the party more fully.
    assert score.card_payments_transfer == score.card_payments, report(score)
    assert score.card_purchases_expense >= 0.99 * score.card_purchases, report(score)
    assert score.by_case["card fees"] == (5, 5) and score.by_case["person to person"] == (13, 13)


async def test_the_pass_without_an_iban_and_the_rails_keep_their_floor() -> None:
    """#2002: two synced own accounts without an IBAN pair on the amount, the days and the words
    (#1795), and Venmo, Zelle, Cash App and Interac are read as payment channels (#1798); neither
    was measured. Measured on 5 October 2026: 8 of the 10 pairs linked leg to leg — the two left
    are the card's credit six days on and a debit with two candidates (R1) — and no link to a wrong
    row in the whole ledger. Per rail, right of rows: Cash App 2 of 2, Interac 5 of 6 (its debit
    purchase "Interac purchase - 4321 SHOPPERS DRUG M" is asked), Venmo 4 of 5 (the household's
    friend paying back), Zelle 6 of 6."""
    from scripts.measure_us_ledger import report

    score = await _american_score()
    assert score.pairs == 10, report(score)
    assert score.pairs_linked >= 8, report(score)
    assert score.links_wrong == 0, report(score)
    assert score.by_case["pair without an IBAN"] == (21, 21), report(score)
    floors = {"cash app": (2, 2), "interac": (5, 6), "venmo": (4, 5), "zelle": (6, 6)}
    assert score.by_rail.keys() == floors.keys(), report(score)
    for rail, (right, rows) in floors.items():
        assert score.by_rail[rail][1] == rows and score.by_rail[rail][0] >= right, (rail, report(score))


async def test_an_american_installation_with_the_places_scores_at_least_as_without() -> None:
    """#1871: the places follow the installation's country. With the European places an American
    installation loaded, the same ledger scored 91.0 % against 95.5 % without (precision 94.8 %
    against 99.9 %, on the 1,895 rows the ledger had when #1871 was built): "Maple Court Apartments"
    filed as travel and "Charlotte Water" as dining, 40 rows each, on European place names. An
    American installation loads only American places."""
    from scripts.measure_us_ledger import build_ledger, report, score_ledger

    without = await _american_score()
    with_places = await score_ledger(build_ledger(), country="US", places=True)
    print(report(with_places))
    assert with_places.accuracy >= without.accuracy, report(with_places)
    assert with_places.precision >= without.precision, report(with_places)
