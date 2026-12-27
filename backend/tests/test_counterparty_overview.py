"""`GET /counterparties/{name}`: one counterparty's figures, honest about what it cannot convert (#1082, F52).

Four cases: the totals, the span, the top category and the months for a counterparty with rows in
two directions; a transfer and a hidden duplicate left out; a row in a currency without a rate
withholding the totals it belongs to rather than shrinking them; a name with a non-ASCII capital or
a slash in it, found by the page and by the copilot (#1969).
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import assistant

pytestmark = pytest.mark.asyncio


def _row(id_: str, when: date, amount: float, *, name: str = "Albert Heijn", category: str | None = "cat_groceries",
         internal: bool = False, duplicate_of: str | None = None, currency: str = "EUR", iban: str | None = None) -> Transaction:
    return Transaction(
        id=id_, account_id=None, booking_date=when, value_date=when, amount=amount, currency=currency,
        counterparty_name=name, counterparty_iban=iban, category_id=category, categorization_source="dictionary",
        is_internal_transfer=internal, is_manual_override=False, duplicate_of_id=duplicate_of,
    )


async def test_the_figures_of_one_counterparty(client: AsyncClient, db_session: AsyncSession) -> None:
    today = today_local()
    db_session.add_all([
        _row("a1", date(2026, 1, 5), -42.10, iban="NL00AH000001"),
        _row("a2", date(2026, 2, 5), -18.90, iban="NL00AH000001"),
        _row("a3", date(2026, 2, 20), 5.00, category="cat_income_other"),  # a refund
        _row("a4", today, -30.00, name="albert heijn"),  # case-insensitive, and this month
    ])
    await db_session.commit()

    r = await client.get("/api/v1/counterparties/Albert%20Heijn")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["transaction_count"] == 4
    assert body["paid_total"] == pytest.approx(91.0)
    assert body["received_total"] == pytest.approx(5.0)
    assert body["first_date"] == "2026-01-05" and body["last_date"] == today.isoformat()
    assert body["iban"] == "NL00AH000001"
    assert body["top_category_id"] == "cat_groceries"
    assert [c["category_id"] for c in body["categories"]] == ["cat_groceries", "cat_income_other"]
    assert len(body["months"]) == 12
    this_month = body["months"][-1]
    assert this_month["month"] == today.strftime("%Y-%m")
    assert this_month["paid"] == pytest.approx(30.0) and this_month["transaction_count"] == 1
    assert body["unconvertible_currencies"] == []


async def test_a_transfer_and_a_hidden_duplicate_are_not_counted(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add_all([
        _row("b1", date(2026, 3, 1), -100.0, name="Own savings", category="cat_internal", internal=True),
        _row("b2", date(2026, 3, 2), -25.0, name="Bakkerij"),
        _row("b3", date(2026, 3, 2), -25.0, name="Bakkerij", duplicate_of="b2"),
    ])
    await db_session.commit()

    assert (await client.get("/api/v1/counterparties/Own%20savings")).status_code == 404
    r = await client.get("/api/v1/counterparties/Bakkerij")
    assert r.status_code == 200
    assert r.json()["transaction_count"] == 1 and r.json()["paid_total"] == pytest.approx(25.0)


async def test_a_row_without_a_rate_withholds_the_totals_and_names_the_currency(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add_all([
        _row("c1", date(2026, 4, 1), -10.0, name="London Ltd"),
        _row("c2", date(2026, 5, 1), -20.0, name="London Ltd", currency="GBP"),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/counterparties/London%20Ltd")).json()
    assert body["transaction_count"] == 2
    assert body["paid_total"] is None and body["received_total"] is None
    assert body["unconvertible_currencies"] == ["GBP"]
    # The category share holding the GBP row is withheld; the count is not.
    assert body["categories"][0]["transaction_count"] == 2 and body["categories"][0]["amount"] is None


async def test_an_unknown_name_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/counterparties/Nobody")).status_code == 404


async def test_a_name_with_a_non_ascii_capital_or_a_slash_has_its_page(client: AsyncClient, db_session: AsyncSession) -> None:
    """SQLite's own lower() folds ASCII only, and the route took no slash (#1969): "MÜLLER DROGERIE"
    and "BOL.COM/NL" were both 404 while their rows stood in the list."""
    db_session.add_all([
        _row("e1", date(2026, 3, 3), -12.50, name="MÜLLER DROGERIE"),
        _row("e2", date(2026, 3, 9), -7.50, name="MÜLLER Drogerie"),
        _row("e3", date(2026, 3, 4), -30.00, name="BOL.COM/NL"),
        _row("e4", date(2026, 3, 6), 10.00, name="bol.com/nl", category="cat_income_other"),
    ])
    await db_session.commit()

    upper = await client.get("/api/v1/counterparties/M%C3%9CLLER%20DROGERIE")
    lower = await client.get("/api/v1/counterparties/m%C3%BCller%20drogerie")
    slash = await client.get("/api/v1/counterparties/BOL.COM%2FNL")

    for response in (upper, lower, slash):
        assert response.status_code == 200, response.text
    for body in (upper.json(), lower.json()):
        assert (body["transaction_count"], body["paid_total"]) == (2, pytest.approx(20.0))
    assert slash.json()["transaction_count"] == 2
    assert slash.json()["paid_total"] == pytest.approx(30.0)
    assert slash.json()["received_total"] == pytest.approx(10.0)


@pytest.mark.parametrize("asked", ["MÜLLER DROGERIE", "Müller Drogerie", "müller", "BOL.COM/NL"])
async def test_the_copilot_finds_them_too(db_session: AsyncSession, asked: str) -> None:
    """The copilot reads the same rows (`counterparty_conditions`) and said nothing was spent (#1969);
    the reader's words find the stored name whole or as a part, in any case."""
    db_session.add_all([
        _row("f1", date(2026, 3, 3), -12.50, name="MÜLLER DROGERIE"),
        _row("f2", date(2026, 3, 9), -7.50, name="MÜLLER Drogerie"),
        _row("f3", date(2026, 3, 4), -20.00, name="BOL.COM/NL"),
    ])
    await db_session.commit()

    spent = await assistant.execute_query(
        db_session,
        AssistantQuery(
            intent="spend_at_merchant", entity=asked, date_from=date(2000, 1, 1), date_to=today_local(),
            period_label="custom",
        ),
        source="test",
    )

    assert spent.value is not None and float(spent.value.amount) == pytest.approx(20.0)
