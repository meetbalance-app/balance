"""A card reaches the reader correctly, through the endpoints and not through their helpers — #410.

WHY THIS FILE EXISTS SEPARATELY. Seven of the twenty-one money sites are endpoint call sites that
build their scope from `_eb_account_ids` + `_external_cashflow_filter`. Those two helpers are
tested with a card, and every one of the seven inherits its behaviour from them — which is an
argument, not a measurement. Coverage said plainly that no card had ever been in the database while
any of these seven ran, and inheriting from a tested function is the same shape as a WebAuthn suite
that proves the login path and says nothing about registration.

So this drives each endpoint over HTTP, once, with a real card holding real purchases and a real
settlement, and asserts the figure THAT endpoint returns. The month is the current one, because
that is the period every one of them defaults to.

THE ARITHMETIC, one set of rows for all seven: € 250 of purchases on the card, settled from the
current account the same month. € 250 left the household — once. Any endpoint reporting € 500 has
counted the card's spending and the payment that settles it as two different things.
"""

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000001"
_ISSUER_IBAN = "NL99ICSB0000000099"
_SPEND = 250.0


@pytest.fixture
async def card_month(db_session: AsyncSession) -> date:
    """A card whose settlement is recognised, with everything inside the current month.

    Days 3/5/10 so the whole set lands in this month, and so the two settlement legs sit inside the
    matcher's window of each other.

    NEVER PAST TODAY, and the clamp is the whole of this comment. The line above used to end "…
    whatever day the suite runs", which is false for the first ten days of a month: on 1 September
    2026 the fixture booked its rows on the 3rd, 5th and 10th, every endpoint under test windows to
    today, and all five assertions read EUR 0,00 for a card that had spent 250. A future-dated
    fixture does not measure the card; it measures the calendar.
    """
    today = today_local()
    first = today.replace(day=1)

    def on(offset: int) -> date:
        return min(first + timedelta(days=offset), today)
    db_session.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban="1c1c1c1c-1111-2222-3333-444444444444", name="ICS Visa",
                balance=-_SPEND, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind="card",
                settlement_iban=_ISSUER_IBAN,
            ),
        ]
    )
    await db_session.flush()

    rows = [
        ("buy_1", "card", -150.0, on(2), "Albert Heijn", None),
        ("buy_2", "card", -100.0, on(4), "NS", None),
        ("settle_debit", "chk", -_SPEND, on(9),
         "INTERNATIONAL CARD SERVICES", _ISSUER_IBAN),
        ("settle_credit", "card", _SPEND, on(9),
         "Betaling ontvangen", None),
        # An income row, so "counted once" is visible against a non-zero other side too.
        ("salary", "chk", 3000.0, on(1), "Werkgever", "NL77WERK0000000077"),
    ]
    for txn_id, account_id, amount, day, name, iban in rows:
        db_session.add(
            Transaction(
                id=txn_id, account_id=account_id, booking_date=day, value_date=day,
                amount=amount, currency="EUR", counterparty_name=name,
                counterparty_iban=iban, is_internal_transfer=False,
            )
        )
    await db_session.flush()

    await match_internal_transfers(db_session)
    await db_session.commit()
    return today


# ── 1/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_summary_counts_the_card_spend_once(
    client: AsyncClient, card_month: date
) -> None:
    """The three headline tiles. Unpaired, `total_expenses_month` reads € 500."""
    response = await client.get("/api/v1/dashboard/summary")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_expenses_month"] == pytest.approx(_SPEND)
    assert body["total_income_month"] == pytest.approx(3000.0), "the card's payment leg is not income"
    assert body["cashflow_month"] == pytest.approx(2750.0)


# ── 2/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_cashflow_series_counts_it_once(
    client: AsyncClient, card_month: date
) -> None:
    """The monthly bars. A double count here is a bar twice the height it should be."""
    response = await client.get("/api/v1/dashboard/cashflow")

    assert response.status_code == 200, response.text
    this_month = next(
        (p for p in response.json() if p["month"] == card_month.strftime("%Y-%m")), None
    )
    assert this_month is not None, "the current month must be in the series"
    assert this_month["expenses"] == pytest.approx(_SPEND)
    assert this_month["net"] == pytest.approx(2750.0)


# ── 3/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_category_breakdown_totals_it_once(
    client: AsyncClient, card_month: date
) -> None:
    """`total_spend` is contractually equal to the summary's expenses (the reconciliation the
    breakdown asserts about itself), so a card that broke one would break both."""
    response = await client.get("/api/v1/dashboard/categories")

    assert response.status_code == 200, response.text
    assert response.json()["total_spend"] == pytest.approx(_SPEND)


# ── 4/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_forecast_sees_one_month_of_spending(
    client: AsyncClient, card_month: date
) -> None:
    """Month-to-date actuals feed the projection, so a doubled expense compounds into the runway
    the reader plans against."""
    response = await client.get("/api/v1/dashboard/forecast")

    assert response.status_code == 200, response.text
    body = response.json()
    current = body[0] if isinstance(body, list) else body
    assert current["actual_expenses"] == pytest.approx(_SPEND)


# ── 5/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_safe_to_spend_sets_the_card_aside_once(
    client: AsyncClient, card_month: date
) -> None:
    """The card's BALANCE is not part of the buffer — money already spent — so the buffer is the
    checking account alone. What is open on the card is set aside beside it, once (#1824): the
    fixture's card stands at -250, no bill is due before the month ends, and the settlement is a
    transfer, not a bill. It read 1,000 until safe_to_spend.v2, when the card was not set aside.

    THE BURN IS NOT MEASURED HERE, although this docstring used to say it was ("the settlement is
    not a second expense in the burn"). The burn reads the last six COMPLETE months and this
    fixture lives in the current one, so it is 0 whatever the card does — the control below reads
    it before and after, and it does not move. Pinning the settlement out of the burn needs a
    fixture with a previous month."""
    response = await client.get("/api/v1/dashboard/safe-to-spend")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["buffer"] == pytest.approx(1000.0), "the card's balance is not money to spend"
    assert body["card_balances_due"] == pytest.approx(_SPEND)
    assert body["bills"] == []
    assert body["safe_to_spend"] == pytest.approx(1000.0 - _SPEND)
    assert body["monthly_burn"] == pytest.approx(0.0)


# ── 6/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_insights_endpoint_survives_a_card_and_never_quotes_the_double(
    client: AsyncClient, card_month: date
) -> None:
    """Insights are sentences with numbers interpolated into them, which is the one place a wrong
    figure cannot be spotted by looking at a chart. It must not print € 500 anywhere.

    WHAT THIS CAN SHOW ON THIS FIXTURE IS SURVIVAL. Every rule behind the pills compares this month
    with the months before it, and the fixture has one month, so no rule has the history to quote
    the card's spending and the assertion below can hold over a list that never mentions it. The
    control reads the list with and without the settlement IBAN and it does not move; a pill that
    could quote the doubled figure needs a previous month in the fixture."""
    response = await client.get("/api/v1/dashboard/insights")

    assert response.status_code == 200, response.text
    values = [i["value"] for i in response.json() if i.get("value") is not None]
    assert all(
        abs(float(v) - (_SPEND * 2)) > 0.005 for v in values
    ), f"an insight quoted the doubled figure: {values}"


# ── 7/7 ───────────────────────────────────────────────────────────────────────────────────────
async def test_the_annual_report_counts_it_once(
    client: AsyncClient, card_month: date
) -> None:
    """The report a reader keeps. Its month row and its year total have to agree with the
    dashboard the whole year was watched on."""
    response = await client.get(f"/api/v1/dashboard/annual?year={card_month.year}")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_expenses"] == pytest.approx(_SPEND)
    month_row = next((m for m in body["months"] if m["month"] == card_month.month), None)
    assert month_row is not None
    assert month_row["expenses"] == pytest.approx(_SPEND)


# ── The other half of the same statement ──────────────────────────────────────────────────────
async def test_without_the_settlement_iban_every_endpoint_says_five_hundred(
    client: AsyncClient, db_session: AsyncSession, card_month: date
) -> None:
    """THE CONTROL. Clear the one fact and every endpoint that can move, moves — which is what
    proves these tests are measuring the card and not just asserting today's numbers back at
    themselves.

    FIVE OF THE SEVEN MOVE, AND THE OTHER TWO CANNOT ON THIS FIXTURE — this docstring said "all
    seven" while it checked three. Both reasons are the calendar, not the card: safe-to-spend
    reads its burn from the last six COMPLETE months and its buffer from a balance, and insights
    compare this month with the months before it. A fixture that lives inside the current month
    gives neither anything to double. So those two are read before and after and asserted NOT to
    move: the claim is measured instead of left out, and a fixture with a previous month is what it
    would take to make them move.
    """
    safe_before = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    insights_before = (await client.get("/api/v1/dashboard/insights")).json()

    account = await db_session.get(Account, "card")
    assert account is not None
    account.settlement_iban = None
    settlement = await db_session.get(Transaction, "settle_debit")
    credit = await db_session.get(Transaction, "settle_credit")
    assert settlement is not None and credit is not None
    settlement.is_internal_transfer = False
    settlement.matched_transfer_id = None
    credit.is_internal_transfer = False
    credit.matched_transfer_id = None
    await db_session.commit()

    summary = (await client.get("/api/v1/dashboard/summary")).json()
    cashflow = (await client.get("/api/v1/dashboard/cashflow")).json()
    categories = (await client.get("/api/v1/dashboard/categories")).json()
    forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    annual = (await client.get(f"/api/v1/dashboard/annual?year={card_month.year}")).json()
    safe_after = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    insights_after = (await client.get("/api/v1/dashboard/insights")).json()

    this_month = next((p for p in cashflow if p["month"] == card_month.strftime("%Y-%m")), None)
    assert this_month is not None, "the current month must be in the series"
    current = forecast[0] if isinstance(forecast, list) else forecast

    # The five that read the current month: each now counts the card's spending twice.
    assert summary["total_expenses_month"] == pytest.approx(_SPEND * 2)
    assert this_month["expenses"] == pytest.approx(_SPEND * 2)
    assert categories["total_spend"] == pytest.approx(_SPEND * 2)
    assert current["actual_expenses"] == pytest.approx(_SPEND * 2)
    assert annual["total_expenses"] == pytest.approx(_SPEND * 2)
    # The two that cannot move on this fixture, measured as not moving.
    for key in ("buffer", "safe_to_spend", "monthly_burn"):
        assert safe_after[key] == pytest.approx(safe_before[key]), key
    assert [i["type"] for i in insights_after] == [i["type"] for i in insights_before]
    assert [i["value"] for i in insights_after if i.get("value") is not None] == pytest.approx(
        [i["value"] for i in insights_before if i.get("value") is not None]
    )
