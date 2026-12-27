"""A currency with no rate is named on the account totals even when its own figure is withheld
(#2167, item 5).

The accounts panel's summary and an account's flows named a currency in `unconvertible_currencies`
only when its figure existed and did not convert. A dollar account whose balance nobody established,
or a dollar row without its minor-unit twin, withholds its figure, and with no dollar rate the
currency went unnamed there while the transaction list's summary, which asks whether the currency
converts at all (#2148), named it: the same currency, two answers.
"""
from __future__ import annotations

from datetime import date

from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


def _account(id_: str, currency: str, **over: object) -> Account:
    fields: dict[str, object] = {
        "id": id_, "iban": f"NL00RATE{id_.upper():0>10}"[:34], "name": id_, "balance": 250.0,
        "currency": currency, "is_active": True, "is_manual": False, "is_own_account": True,
        "balance_source": "provider",
    }
    fields.update(over)
    return Account(**fields)


async def test_the_panel_names_a_rateless_currency_whose_balance_nobody_established(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([
        _account("rate_eur", "EUR"),
        _account("rate_usd", "USD", balance_source="absent"),
    ])
    await db_session.commit()

    response = await client.get("/api/v1/accounts/summary")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_base"] is None
    # Before: [], so the null total gave no currency for its missing rate.
    assert body["unconvertible_currencies"] == ["USD"]


async def test_the_flows_name_a_rateless_currency_whose_row_lacks_its_twin(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(_account("rate_usd_flow", "USD"))
    await db_session.flush()
    db_session.add(Transaction(id="rate_usd_row", account_id="rate_usd_flow", booking_date=date(2026, 9, 2),
                               amount=-40.0, currency="USD", is_internal_transfer=False))
    await db_session.commit()
    await db_session.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = 'rate_usd_row'"))
    await db_session.commit()
    period = {"from_date": "2026-09-01", "to_date": "2026-09-30"}

    flows = (await client.get("/api/v1/accounts/rate_usd_flow/flows", params=period)).json()
    listed = (
        await client.get("/api/v1/transactions/summary", params={"account_id": "rate_usd_flow", **period})
    ).json()

    assert flows["expenses"] is None
    # Before: [], while the transaction list named USD for the same row.
    assert flows["unconvertible_currencies"] == ["USD"]
    assert listed["unconvertible_currencies"] == ["USD"]


async def test_a_currency_with_a_rate_is_not_named_when_its_figure_is_withheld(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The base's own currency always converts: a withheld euro balance names nothing."""
    db_session.add_all([_account("rate_eur_ok", "EUR"), _account("rate_eur_absent", "EUR", balance_source="absent")])
    await db_session.commit()

    body = (await client.get("/api/v1/accounts/summary")).json()

    assert body["total_base"] is None
    assert body["unconvertible_currencies"] == []
