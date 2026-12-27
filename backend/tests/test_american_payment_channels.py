"""Venmo, Zelle and Cash App are payment channels (#1798), the way Tikkie, PayPal and Mollie are.

The owner's comment of 30 September 2026: they were not recognised, so a Venmo refund or a Zelle
transfer had the rail's name as its counterparty instead of the person or shop behind it. An American
statement writes that party into the line itself; the Dutch rails read exactly as before.
"""
from __future__ import annotations

import pytest

from app.services.category_memory import derive_keys
from app.services.merchant_lookup import channel_party, is_payment_channel


@pytest.mark.parametrize(
    "name",
    ["Venmo", "VENMO", "Zelle", "ZELLE PAYMENT", "Cash App", "CASH APP", "Square Cash", "VENMO PAYMENT 1023947562"],
)
def test_venmo_zelle_and_cash_app_are_payment_channels(name: str) -> None:
    assert is_payment_channel(name)


@pytest.mark.parametrize(
    ("name", "description", "party"),
    [
        ("Zelle payment to John Smith Conf# JPM99A1B2C3", None, "John Smith"),
        ("ZELLE FROM JANE DOE ON 09/12 REF # PP0R4XY7Q2", None, "JANE DOE"),
        ("Zelle", "Zelle payment to John Smith JPM99A1B2C3", "John Smith"),
        ("VENMO *JANE DOE", None, "JANE DOE"),
        ("Venmo", "Paid back for concert tickets", "Paid back for concert tickets"),
        ("Cash App*Bob Lee", "Visa Direct", "Bob Lee"),
        ("Cash App", "CASH APP*JOES PIZZA 8774174551 CA", "JOES PIZZA"),
    ],
)
def test_the_party_behind_an_american_channel_is_the_counterparty(
    name: str, description: str | None, party: str
) -> None:
    assert channel_party(name, description) == party
    # The memory keys on the party, never on the rail.
    assert derive_keys(None, name, description) == derive_keys(None, party)


@pytest.mark.parametrize(
    ("name", "description"),
    [
        ("Venmo", "VENMO PAYMENT 1023947562 WEB ID: 3264681992"),
        ("VENMO CASHOUT", "PPD ID: 5264681992"),
        ("Zelle", "Zelle payment"),
        ("Cash App", None),
    ],
)
def test_an_american_channel_without_a_party_names_none(name: str, description: str | None) -> None:
    assert is_payment_channel(name)
    assert channel_party(name, description) is None


def test_a_dutch_channel_reads_as_it_did() -> None:
    """The Dutch rails are untouched: the party comes from the description or nowhere, and a shop
    whose name starts with a rail's is a shop."""
    assert channel_party("AAB RETAIL INZ TIKKIE", "SEPA iDEAL") is None
    assert channel_party("STG MOLLIE PAYMENTS", "Thuisbezorgd.nl bestelling 4412") == "Thuisbezorgd.nl bestelling 4412"
    assert not is_payment_channel("Tikkie Bakery")
