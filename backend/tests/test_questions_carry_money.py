"""A question's amounts are money in the rows' own currency, exactly (#1850, #1849).

The question screen added each row's float: three payments of 0.10 were 0.30000000000000004 on the
wire, and a row whose stored amount is no number (an infinity an old import left) made the whole
screen fail to serialise. Each amount is now its row's twin as `Money` in the row's currency (a row
without a currency is in the installation's base, not the euro); a total, a smallest and a largest
are exact, and a figure that cannot be read is no figure: the question still asks, without a total.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.transaction import Transaction
from app.services import questions


def _row(row_id: str, party: str, amount: float, *, currency: str = "EUR", days_ago: int = 3) -> Transaction:
    day = today_local() - timedelta(days=days_ago)
    return Transaction(id=row_id, account_id="acc_q", booking_date=day, value_date=day, amount=amount,
                       currency=currency, counterparty_name=party, description=f"{party} {row_id}")


async def _seed(db: AsyncSession, *rows: Transaction) -> None:
    db.add(Account(id="acc_q", iban="NL00QUES0000001850", name="Checking", balance=0.0, currency="EUR",
                   is_active=True, is_own_account=True))
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def test_a_question_adds_its_rows_exactly_in_their_currency(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session, *(_row(f"dime_{i}", "Dimes Store", -0.1, days_ago=3 + i) for i in range(3)))

    (question,) = [q for q in await questions.build_questions(db_session) if q["party"] == "Dimes Store"]
    assert question["amount_total"] == Money(Decimal("0.30"), "EUR")
    assert (question["amount_min"], question["amount_max"]) == (Money(Decimal("0.10"), "EUR"),) * 2
    assert [p["amount"] for p in question["recent"]] == [Money(Decimal("-0.10"), "EUR")] * 3

    answer = (await client.get("/api/v1/questions")).json()
    (sent,) = [q for q in answer["questions"] if q["party"] == "Dimes Store"]
    assert (sent["amount_total"], sent["amount_min"], sent["currency"]) == (0.3, 0.1, "EUR")


async def test_a_row_without_a_currency_is_in_the_base(db_session: AsyncSession) -> None:
    db_session.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    await _seed(db_session, _row("nocode_1", "Corner Deli", -12.5, currency=""),
                _row("nocode_2", "Corner Deli", -7.25, currency="", days_ago=9))

    (question,) = [q for q in await questions.build_questions(db_session) if q["party"] == "Corner Deli"]
    assert question["currency"] == "USD"
    assert question["amount_total"] == Money(Decimal("19.75"), "USD")


async def test_an_amount_that_cannot_be_read_leaves_the_question_without_a_total(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session, _row("ok_1", "Odd Shop", -20.0), _row("ok_2", "Odd Shop", -30.0, days_ago=8),
                _row("bad_1", "Odd Shop", -1.0, days_ago=5))
    await db_session.execute(update(Transaction).where(Transaction.id == "bad_1").values(amount=float("inf")))
    await db_session.commit()

    response = await client.get("/api/v1/questions")

    assert response.status_code == 200, response.text[:300]
    (sent,) = [q for q in response.json()["questions"] if q["party"] == "Odd Shop"]
    assert (sent["rows"], sent["amount_total"], sent["amount_min"], sent["amount_max"]) == (3, None, None, None)
    assert [p["id"] for p in sent["recent"]] == ["ok_1", "ok_2"], "the row that cannot be read is not listed"


async def test_a_question_whose_total_is_withheld_takes_the_sign_its_rows_share(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The direction is the sign of the rows' total, in the base where they are in two currencies.
    Without a quote for one of them (no peso here), or with a row that cannot be read, that total is
    withheld: the sign every row shares answers, and rows of both signs claim neither way. A row that
    cannot be read has no twin, so no sign either, and claims neither way too (#1852 PR3a)."""
    await _seed(
        db_session,
        _row("in_eur", "Two Way In", 100.0), _row("in_ars", "Two Way In", 2000.0, currency="ARS", days_ago=6),
        _row("out_eur", "Two Way Out", -100.0), _row("out_ars", "Two Way Out", -2000.0, currency="ARS", days_ago=6),
        _row("mix_eur", "Two Way Mixed", 100.0), _row("mix_ars", "Two Way Mixed", -2000.0, currency="ARS", days_ago=6),
        _row("endless", "Endless Refund", 1.0),
    )
    await db_session.execute(update(Transaction).where(Transaction.id == "endless").values(amount=float("inf")))
    await db_session.commit()

    built = {q["party"]: q["direction"] for q in await questions.build_questions(db_session)}
    assert {party: built[party] for party in ("Two Way In", "Two Way Out", "Two Way Mixed", "Endless Refund")} == {
        "Two Way In": "in", "Two Way Out": "out", "Two Way Mixed": None, "Endless Refund": None,
    }
    sent = {q["party"]: q for q in (await client.get("/api/v1/questions")).json()["questions"]}
    assert (sent["Two Way Mixed"]["direction"], sent["Two Way Mixed"]["amount_total"]) == (None, None)
