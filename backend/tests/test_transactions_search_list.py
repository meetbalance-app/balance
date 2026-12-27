"""The search box on the list route, with the issue's own cases (#1389).

The owner reported that searching the transactions gives poor results, for instance for an
amount. Measured on DEV with 12,828 rows: "12,50" found four rows and none of the seventeen at
12.50; "ijn" found fourteen words that start with it and none of the 291 rows holding "Heijn",
because the index knew the term and the fragment search was then dropped; a word that stood only
in a note never met a second word; and "12" found 1,449 rows through the transaction id alone.
The ids below carry none of the words searched for: a fixture named after its own search term
measures the fixture.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from tests.test_transactions_summary import (
    fts_index,  # noqa: F401 — the index a real install searches with, shared
)

pytestmark = pytest.mark.asyncio

_ACCOUNT = "acc_search"


def _row(tid: str, booking: date, amount: float, **over: object) -> Transaction:
    fields: dict[str, object] = {
        "id": tid,
        "account_id": _ACCOUNT,
        "booking_date": booking,
        "amount": amount,
        "currency": "EUR",
        "is_manual_override": False,
        "is_internal_transfer": False,
    }
    fields.update(over)
    return Transaction(**fields)


async def _seed(db: AsyncSession, rows: list[Transaction]) -> None:
    db.add(
        Account(
            id=_ACCOUNT,
            iban="NL22ABNA0555000888",
            name="Betaal",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db.add_all(rows)
    await db.commit()


async def _listed(client: AsyncClient, search: str, **extra: str) -> list[str]:
    response = await client.get(
        "/api/v1/transactions",
        params={"account_id": _ACCOUNT, "exclude_internal": "false", "search": search, **extra},
    )
    assert response.status_code == 200, response.text
    return [row["id"] for row in response.json()["items"]]


@pytest.mark.usefixtures("fts_index")
async def test_the_search_box_finds_what_the_issue_names(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The acceptance of #1389, on the index a real install searches with."""
    day = date(2026, 9, 1)
    await _seed(
        db_session,
        [
            # 12.50 out, and no "12" anywhere in its text.
            _row("txn_s_a", day, -12.5, counterparty_name="Parkeergarage", description="Parkeren"),
            # "Heijn" in the counterparty.
            _row("txn_s_b", day, -23.4, counterparty_name="Albert Heijn", description="Betaling"),
            # A word the index knows that STARTS with "ijn": what used to switch the fragments off.
            _row("txn_s_c", day, -5.0, counterparty_name="Ijzeren Sport", description="Contributie"),
            # A word that stands only in the note.
            _row(
                "txn_s_d",
                day,
                -31.95,
                counterparty_name="Bakkerij Jansen",
                description="Betaling",
                notes="verjaardagstaart",
            ),
            # "12" in the id and nowhere else.
            _row("1200450012", day, -45.0, counterparty_name="Tango", description="Tanken"),
        ],
    )

    for typed in ("12,50", "-12,50", "€ 12,50"):
        assert "txn_s_a" in await _listed(client, typed), typed
    assert "txn_s_b" in await _listed(client, "ijn")
    assert "txn_s_d" in await _listed(client, "jansen verjaardagstaart")
    assert "1200450012" not in await _listed(client, "12")


async def test_best_match_is_a_choice_and_the_date_stays_the_default(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her answer of 25 September 2026: the list stays on the date, and best match is a choice in
    the sort. Under it an amount hit and a counterparty-name hit come first."""
    await _seed(
        db_session,
        [
            _row("txn_r_a", date(2026, 6, 1), -12.5, counterparty_name="Garage Smit"),
            _row("txn_r_b", date(2026, 6, 2), -3.1, counterparty_name="Bakkerij Jansen"),
            _row(
                "txn_r_c",
                date(2026, 6, 3),
                -80.0,
                counterparty_name="Webshop",
                description="Retour 12,50 korting",
            ),
            _row(
                "txn_r_d",
                date(2026, 6, 4),
                -25.0,
                counterparty_name="Bol",
                description="Cadeau voor Jansen",
            ),
        ],
    )

    # The date, search or not, until the reader picks best match.
    assert await _listed(client, "12,50") == ["txn_r_c", "txn_r_a"]
    assert await _listed(client, "jansen") == ["txn_r_d", "txn_r_b"]
    # Under best match the amount comes first, and the counterparty's name.
    assert await _listed(client, "12,50", sort_by="best_match") == ["txn_r_a", "txn_r_c"]
    assert await _listed(client, "jansen", sort_by="best_match") == ["txn_r_b", "txn_r_d"]
    # Without a search there is nothing to match: the date's order.
    assert await _listed(client, "", sort_by="best_match") == [
        "txn_r_d",
        "txn_r_c",
        "txn_r_b",
        "txn_r_a",
    ]


async def test_the_palette_puts_a_figures_amount_hits_first_and_the_list_does_not(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Her answer of 26 September 2026 (#1557): only in the command palette, and only when the
    search is a figure, the rows whose amount it is or starts come first, then the rest by date.
    The palette shows five rows, and by date 45,67 fell out of them behind newer rows with "45" in
    their text. The list does not change: the date, and best match as it was."""
    await _seed(
        db_session,
        [
            # 45,67 out, the oldest, and no "45" in its text.
            _row("txn_p_a", date(2026, 6, 1), -45.67, counterparty_name="Garage Smit"),
            _row("txn_p_b", date(2026, 6, 2), 45.0, counterparty_name="Tango"),
            # "45" in the text alone, and newer.
            _row(
                "txn_p_c",
                date(2026, 6, 3),
                -9.99,
                counterparty_name="Webshop",
                description="Order 45",
            ),
            _row(
                "txn_p_d",
                date(2026, 6, 4),
                -3.1,
                counterparty_name="Bakkerij",
                description="Bon 145",
            ),
        ],
    )

    by_date = ["txn_p_d", "txn_p_c", "txn_p_b", "txn_p_a"]
    for typed in ("45", "€ 45"):
        assert await _listed(client, typed, sort_by="amount_first") == [
            "txn_p_b",
            "txn_p_a",
            "txn_p_d",
            "txn_p_c",
        ], typed
    # The list's own orders do not move: the date, and best match, where only 45,00 ranks.
    assert await _listed(client, "45") == by_date
    assert await _listed(client, "45", sort_by="best_match") == [
        "txn_p_b",
        "txn_p_d",
        "txn_p_c",
        "txn_p_a",
    ]
    # A search that is not a figure keeps the date, a figure beside a word included.
    assert await _listed(client, "betaal 45", sort_by="amount_first") == by_date
