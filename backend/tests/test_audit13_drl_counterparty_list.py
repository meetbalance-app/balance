"""Audit 13, area h6 (DRL): the counterparty page's figures and the list it mounts under them.

`GET /counterparties/{name}` counts the rows whose stored `counterparty_name` IS the name (any case),
transfers between own accounts left out (`counterparty_conditions`). The page mounts the ordinary
list under those figures as `<TransactionTable drilldownSearch={name} />`
(counterparty-page.tsx:80), which asks `GET /transactions?search=<name>` with the table's
`exclude_internal: false` (transaction-table.tsx:364, 757). The search finds every row with each
word ANYWHERE in it (a piece of a word is enough: another shop's name, a description, a note), so
the list under "2 payments · € 50 paid" is not those two payments.

Since #2825 (DRL-3) the page asks `counterparty=<name>`, the page's own rule, and this holds it.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


def _row(id_: str, when: date, amount: float, name: str, *, description: str | None = None,
         internal: bool = False, category: str = "cat_groceries") -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=when, value_date=when, amount=amount, currency="EUR",
        counterparty_name=name, description=description, category_id=category,
        categorization_source="dictionary", is_internal_transfer=internal, is_manual_override=False,
    )


async def test_the_list_under_a_counterparty_page_holds_only_that_counterpartys_rows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([
        _row("drl_j1", date(2026, 3, 1), -30.0, "Jumbo"),
        _row("drl_j2", date(2026, 4, 1), -20.0, "Jumbo"),
        # Another shop of the chain, stored under its own name: a counterparty page of its own.
        _row("drl_f1", date(2026, 4, 3), -50.0, "Jumbo Foodmarkt Utrecht"),
        # A friend paid back for the shopping; the bank's text names the shop.
        _row("drl_t1", date(2026, 4, 4), 12.0, "Tikkie", description="Jumbo boodschappen"),
    ])
    await db_session.commit()

    page = await client.get("/api/v1/counterparties/Jumbo")
    assert page.status_code == 200, page.text
    figures = page.json()
    assert figures["transaction_count"] == 2
    assert figures["paid_total"] == pytest.approx(50.0)
    assert figures["received_total"] == pytest.approx(0.0)

    # The list the page mounts under the figures (drilldownCounterparty → counterparty; the table's
    # exclude_internal false).
    listed = await client.get(
        "/api/v1/transactions",
        params={"counterparty": "Jumbo", "exclude_internal": "false", "page_size": 50},
    )
    assert listed.status_code == 200, listed.text
    ids = sorted(item["id"] for item in listed.json()["items"])
    assert ids == ["drl_j1", "drl_j2"], (
        f"The page for 'Jumbo' says {figures['transaction_count']} payments, € "
        f"{figures['paid_total']:.2f} paid and € {figures['received_total']:.2f} received; the list "
        f"under it holds {ids}: another counterparty's € 50 and a Tikkie's € 12 received, which "
        "those figures do not count, are drawn as this counterparty's payments"
    )


async def test_a_short_name_lists_the_whole_account_it_is_paid_from(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The bank's own fees carry the bank's name; the account the reader keeps there carries it too,
    and the search looks in the account's name and in a piece of any word ("Booking", "parking")."""
    from app.models.account import Account

    db_session.add(
        Account(
            id="acc_drl_ing", iban="NL91INGB0000000001", name="ING Betaalrekening", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.flush()
    rows = [
        _row("drl_fee", date(2026, 5, 1), -2.50, "ING"),
        _row("drl_shop", date(2026, 5, 2), -30.0, "Jumbo"),
        _row("drl_salary", date(2026, 5, 25), 2500.0, "Werkgever BV", category="cat_salary"),
        _row("drl_hotel", date(2026, 5, 27), -180.0, "Booking.com", category="cat_travel"),
    ]
    for row in rows:
        row.account_id = "acc_drl_ing"
    db_session.add_all(rows)
    await db_session.commit()

    page = await client.get("/api/v1/counterparties/ING")
    assert page.status_code == 200, page.text
    figures = page.json()
    assert figures["transaction_count"] == 1
    assert figures["paid_total"] == pytest.approx(2.5)

    listed = await client.get(
        "/api/v1/transactions", params={"counterparty": "ING", "exclude_internal": "false", "page_size": 50}
    )
    assert listed.status_code == 200, listed.text
    ids = sorted(item["id"] for item in listed.json()["items"])
    assert ids == ["drl_fee"], (
        f"The page for 'ING' says 1 payment, € {figures['paid_total']:.2f} paid; the list under it "
        f"holds {ids}: the shopping, the salary and the hotel on the reader's ING account"
    )
