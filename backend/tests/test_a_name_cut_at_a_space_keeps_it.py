"""Audit 13 (functional), #2825 FUNC-3: a counterparty name the bank cut at a space keeps the space.

The bank cuts its remittance lines at a fixed column; when the cut lands on a space, one of the two
lines carries it (#2119, #2153 measured it on MT940). `rejoin_wrapped` keeps that space, but
`parse_structured_remittance` stripped every line before it glued, so `refine_counterparty_name` -
the name a bank-synced row is stored under - read "J. " + "Jansen" as "J.Jansen" and "Stichting
Voorbeeld " + "Fonds" as "Stichting VoorbeeldFonds", while the description beside it read right.
The field map now follows `rejoin_wrapped`'s rule.
"""
from __future__ import annotations

import pytest

from app.services.sepa_remittance import (
    parse_structured_remittance,
    refine_counterparty_name,
    rejoin_wrapped,
)


@pytest.mark.parametrize(
    ("remittance", "name"),
    [
        pytest.param(["SEPA Overboeking", "Naam: Stichting Voorbeeld ", "Fonds", "Omschrijving: gift"],
                     "Stichting Voorbeeld Fonds", id="space-ends-the-line"),
        pytest.param(["SEPA Overboeking", "Naam: J.", " Jansen", "Omschrijving: lunch"],
                     "J. Jansen", id="space-opens-the-line"),
        pytest.param("SEPA Overboeking | Naam: Stichting Voorbeeld  | Fonds | Omschrijving: gift",
                     "Stichting Voorbeeld Fonds", id="joined-description"),
    ],
)
def test_a_name_cut_at_a_space_keeps_it(remittance: list[str] | str, name: str) -> None:
    assert f"Naam: {name}" in rejoin_wrapped(remittance), "the module's own rejoin keeps the space"
    assert parse_structured_remittance(remittance)["naam"] == name, (
        f"the stored counterparty reads {parse_structured_remittance(remittance)['naam']!r}; the bank wrote {name!r}"
    )
    assert refine_counterparty_name(None, remittance) == name


@pytest.mark.parametrize(
    ("remittance", "name"),
    [
        pytest.param(["Naam: Streamco Monthly Su", "bscription", "Omschrijving: x"],
                     "Streamco Monthly Subscription", id="a-cut-mid-word-stays-glued"),
        pytest.param(["Naam: Stichting Voorbeeld ", " Fonds", "Omschrijving: gift"],
                     "Stichting Voorbeeld Fonds", id="both-lines-carry-the-space"),
        pytest.param(["Naam: J. Jansen   ", "Omschrijving: lunch"], "J. Jansen", id="padding-is-no-name"),
    ],
)
def test_the_field_map_joins_as_rejoin_wrapped_does(remittance: list[str], name: str) -> None:
    assert parse_structured_remittance(remittance)["naam"] == name
    assert parse_structured_remittance(remittance)["omschrijving"] in ("x", "gift", "lunch")
