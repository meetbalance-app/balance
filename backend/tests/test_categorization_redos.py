"""Regression tests for the counterparty/merchant-name ReDoS caps (#24).

The BEA/via/trailing-digit extractors run super-linearly on pathological input (long runs of
spaces), and the text reaching them is attacker-influenceable via SEPA remittance / imported
statements. Each test asserts an adversarial input returns well within a time budget AND that
realistic extraction is unchanged.

The budget is CPU time, so a box busy with other work does not count, and it is generous: the
capped extractors read the 200,000 spaces in well under a millisecond, while without the cap the
possessive trailing-digit, internal-id and via patterns took 30 to 123 s on them (measured on
16 October 2026). The possessive BEA patterns are linear even uncapped; their two tests hold the
patterns before #24, which did not finish in seven minutes uncapped. A slower runner moves both
sides the same way.
"""

from __future__ import annotations

import time

from app.services import categorization_ml as cml
from app.services import sepa_remittance as sr

_BUDGET_SECONDS = 5.0
_RUN = 200_000


def _elapsed(fn, arg) -> float:
    start = time.process_time()
    fn(arg)
    return time.process_time() - start


def test_normalize_counterparty_bounded_on_space_run() -> None:
    # Non-strippable: the internal space run survives .strip() and drives the quadratic
    # backtracking of `\s+\d{3,}$` — a pure-space string would strip to "" and prove nothing.
    assert _elapsed(cml._normalize_counterparty, "x" + " " * _RUN + "y") < _BUDGET_SECONDS


def test_extract_bea_merchant_bounded_on_pathological_input() -> None:
    # Trailing "x" keeps the space run after .strip(), so the O(n^3) BEA regex is exercised.
    assert _elapsed(cml.extract_bea_merchant, "BEA, |" + " " * _RUN + "x") < _BUDGET_SECONDS


def test_clean_bea_merchant_bounded_on_pathological_input() -> None:
    assert _elapsed(sr.clean_bea_merchant, "BEA, |" + " " * _RUN) < _BUDGET_SECONDS


def test_clean_counterparty_name_bounded_on_space_run() -> None:
    assert _elapsed(sr.clean_counterparty_name, "x via " + " " * _RUN) < _BUDGET_SECONDS


def test_realistic_extraction_is_unchanged() -> None:
    # The cap must not alter extraction for real (short) bank text.
    assert (
        cml.extract_bea_merchant(
            "BEA, Betaalpas | ALBERT HEIJN 1387,PAS402 | NR:1234, 12.06.24/14:32 | UTRECHT"
        )
        == "ALBERT HEIJN 1387"
    )
    assert cml._normalize_counterparty("ALBERT HEIJN 1234") == "ALBERT HEIJN"
    assert (
        sr.clean_bea_merchant("BEA, Apple Pay | BCK*Jumbo Bouma Zutphe,PAS301 | NR:99")
        == "Jumbo Bouma Zutphe"
    )
    assert sr.clean_counterparty_name("J.P. Bakker via Rabo Betaalverzoek") == "J.P. Bakker"
