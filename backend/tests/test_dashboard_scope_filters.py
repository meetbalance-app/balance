"""Two rules the gauges keep and three endpoints did not (#458).

`_external_cashflow_filter` is the definition the cashflow gauges use: not an internal transfer, and
not in a category the reader switched off with **Exclude from totals**. Three endpoints carried part
of it and nobody had ever argued they should not carry the rest:

  /dashboard/daily-spend            drops internal transfers, counts excluded categories
  /dashboard/category-trend         counts BOTH
  /dashboard/multi-category-trend   drops internal transfers, counts excluded categories

This touches AMOUNTS, not presentation: money the reader has told the app to leave out of its totals
was being added back on three surfaces.

ONE DATASET, BOTH SHAPES, AND THAT IS THE POINT. Each endpoint is asked about the same three
transactions — an ordinary expense, an internal transfer, and one in an excluded category — so a fix
that adds only one of the two conditions leaves exactly one assertion red per endpoint. A test with a
transfer in one fixture and an excluded category in another would go green on half a repair.

The ordinary expense is in every assertion for the same reason: an endpoint that returned nothing at
all would satisfy every "is not counted" line in this file, and prove nothing.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

YEAR = 2026
MONTH = 5
DAY = date(YEAR, MONTH, 12)

ORDINARY = 40.0
TRANSFER = 500.0
EXCLUDED = 300.0


async def _seed(db: AsyncSession) -> str:
    """One account, two categories, three transactions — one per rule plus one that must survive."""
    account = Account(
        id="acc_458",
        iban="NL90ABNA0123456740",
        name="Current",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    counted = Category(id="cat_458_groceries", name="Groceries", is_excluded_from_cashflow=False)
    ignored = Category(
        id="cat_458_ignored", name="Left out on purpose", is_excluded_from_cashflow=True
    )
    db.add_all([account, counted, ignored])
    await db.flush()

    db.add_all(
        [
            Transaction(
                id="txn_458_ordinary",
                account_id=account.id,
                booking_date=DAY,
                value_date=DAY,
                amount=-ORDINARY,
                currency="EUR",
                counterparty_name="Baker",
                description="Bread",
                category_id=counted.id,
                is_internal_transfer=False,
                is_manual_override=False,
            ),
            Transaction(
                id="txn_458_transfer",
                account_id=account.id,
                booking_date=DAY,
                value_date=DAY,
                amount=-TRANSFER,
                currency="EUR",
                counterparty_name="Own savings",
                description="To savings",
                category_id=counted.id,
                is_internal_transfer=True,
                is_manual_override=False,
            ),
            Transaction(
                id="txn_458_excluded",
                account_id=account.id,
                booking_date=DAY,
                value_date=DAY,
                amount=-EXCLUDED,
                currency="EUR",
                counterparty_name="Left out",
                description="Excluded on purpose",
                category_id=ignored.id,
                is_internal_transfer=False,
                is_manual_override=False,
            ),
        ]
    )
    await db.commit()
    return counted.id


@pytest.mark.asyncio
async def test_daily_spend_counts_only_what_the_gauges_count(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The heatmap's day total is the ordinary expense and nothing else."""
    await _seed(db_session)

    response = await client.get(
        "/api/v1/dashboard/daily-spend",
        params={"from_date": DAY.isoformat(), "to_date": DAY.isoformat()},
    )
    assert response.status_code == 200, response.text
    days = {row["day"]: row["total"] for row in response.json()["days"]}
    total = days.get(DAY.isoformat(), 0.0)

    assert total == pytest.approx(ORDINARY), (
        "the day should hold the ordinary expense alone — "
        f"{TRANSFER} would mean the transfer counted, {EXCLUDED} the excluded category"
    )


@pytest.mark.asyncio
async def test_category_trend_counts_only_what_the_gauges_count(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The reports tab's single-category trend misses BOTH rules today."""
    category_id = await _seed(db_session)

    response = await client.get(
        "/api/v1/dashboard/category-trend",
        params={"category_id": category_id, "year": YEAR},
    )
    assert response.status_code == 200, response.text
    months = {row["month"]: row["total"] for row in response.json()}

    # The transfer sits in the SAME category as the ordinary expense on purpose: this endpoint is
    # asked about one category, so a transfer filed under it is the only way its missing rule shows.
    assert months[MONTH] == pytest.approx(ORDINARY), (
        f"{ORDINARY + TRANSFER} would mean the internal transfer counted"
    )


@pytest.mark.asyncio
async def test_multi_category_trend_leaves_out_an_excluded_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The card's twelve-month view must not name a category the reader switched off."""
    await _seed(db_session)

    response = await client.get(
        "/api/v1/dashboard/multi-category-trend", params={"year": YEAR}
    )
    assert response.status_code == 200, response.text
    rows = response.json()
    by_category = {row["category_id"]: row for row in rows}

    assert "cat_458_ignored" not in by_category, (
        "a category flagged Exclude from totals was still drawn on the trend card"
    )

    # And the category that IS counted holds only the ordinary expense — the transfer filed under it
    # must not swell the line.
    counted = by_category.get("cat_458_groceries")
    assert counted is not None, "the ordinary expense vanished — this test then measures nothing"
    # `months` is twelve floats with January at index 0, not a list of objects — read from the
    # schema rather than assumed, after the first draft of this line assumed the other shape.
    assert counted["months"][MONTH - 1] == pytest.approx(ORDINARY), (
        f"{ORDINARY + TRANSFER} would mean the internal transfer counted"
    )


@pytest.mark.asyncio
async def test_income_sources_uses_the_cashflow_account_scope(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The banner and the income-sources list sit on one screen and must not disagree.

    `/dashboard/cashflow` counts external transactions on Enable Banking payment accounts;
    `/dashboard/income-sources` counted every credit anywhere. A repayment onto a MANUAL card
    account therefore appeared as the household's second-largest income source, and the list under
    the banner summed to more than the banner above it — measured at EUR 20.000 apart on a real
    ledger, eight monthly card repayments.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    synced = Account(
        id="acc_scope_bank",
        iban="NL90ABNA0123456799",
        name="Current",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    card = Account(
        id="acc_scope_card",
        iban="MANUAL-CARD-SCOPE",
        name="Card",
        balance=-200.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        manual_account_kind="card",
    )
    db_session.add_all([synced, card])
    await db_session.flush()

    salary = Transaction(
        id="txn_scope_salary",
        account_id=synced.id,
        booking_date=DAY,
        amount=2500.0,
        currency="EUR",
        counterparty_name="Acme Corp",
        description="Salary",
        is_internal_transfer=False,
    )
    repayment = Transaction(
        id="txn_scope_repayment",
        account_id=card.id,
        booking_date=DAY,
        amount=800.0,
        currency="EUR",
        counterparty_name="Betaalrekening",
        description="Card repayment",
        is_internal_transfer=False,
    )
    db_session.add_all([salary, repayment])
    await db_session.commit()

    params = {"from_date": date(YEAR, MONTH, 1).isoformat(), "to_date": date(YEAR, MONTH, 28).isoformat()}
    sources = (await client.get("/api/v1/dashboard/income-sources", params=params)).json()
    names = {row["name"] for row in sources}
    assert "Acme Corp" in names, "the real payer must survive"
    assert "Betaalrekening" not in names, "a repayment onto a manual card is not an income source"

    cashflow = (await client.get("/api/v1/dashboard/cashflow", params=params)).json()
    banner_income = sum(point["income"] or 0.0 for point in cashflow)
    listed = sum(row["total"] for row in sources)
    assert abs(listed - banner_income) < MONEY_EPSILON, (
        "the list under the banner and the banner above it answer the same question"
    )


@pytest.mark.asyncio
async def test_income_sources_and_the_banner_still_agree_past_the_old_cap(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same invariant as above, with a fixture that can actually reach the cap.

    `test_income_sources_uses_the_cashflow_account_scope` asserts that the list sums to the banner
    — the exact thing a server-side top-N breaks — and seeds ONE income source. It could never
    fire. `/dashboard/income-sources` defaulted to the twenty largest while four consumers summed
    whatever came back and printed it as the period's income; on the dev ledger twelve months held
    twenty-seven sources, so the defect was live on a preset the phone offers.

    This seeds SOURCE_COUNT distinct payers, comfortably past that old twenty, and asserts the two
    figures agree. A cap is a drawing decision: every consumer already slices for its own layout,
    so the server has none to make.
    """

    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    source_count = 27
    account = Account(
        id="acc_cap_bank",
        iban="NL90ABNA0123456700",
        name="Current",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()

    # Descending amounts, so the ones the old cap dropped are the SMALL ones — the case a
    # careless fixture makes invisible, because losing the tail moves the total least.
    db_session.add_all([
        Transaction(
            id=f"txn_cap_{i}",
            account_id=account.id,
            booking_date=DAY,
            amount=float(source_count - i) * 10.0,
            currency="EUR",
            counterparty_name=f"Payer {i:02d}",
            description="Income",
            is_internal_transfer=False,
        )
        for i in range(source_count)
    ])
    await db_session.commit()

    params = {
        "from_date": date(YEAR, MONTH, 1).isoformat(),
        "to_date": date(YEAR, MONTH, 28).isoformat(),
    }
    sources = (await client.get("/api/v1/dashboard/income-sources", params=params)).json()
    assert len(sources) == source_count, (
        "the endpoint returns every source; the caller decides how many to draw"
    )

    cashflow = (await client.get("/api/v1/dashboard/cashflow", params=params)).json()
    banner_income = sum(point["income"] or 0.0 for point in cashflow)
    listed = sum(row["total"] for row in sources)
    assert abs(listed - banner_income) < MONEY_EPSILON, (
        "the list under the banner and the banner above it answer the same question"
    )
