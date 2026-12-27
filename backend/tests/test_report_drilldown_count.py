"""Rule 48: the drilldown says how many rows the figure counted, not how many it shows.

The list behind a bar is a page (`rows`, cut by `limit`) of a population (`total_rows`), and the
panel reads `showing N of M` off that pair. Every other drilldown test seeds fewer rows than it asks
for, so on them `total_rows == len(rows)` holds for a reason unrelated to the count, and a count
that reports the page's own length passes them. This fixture IS cut by the limit and holds rows
outside the selection, so only the right count reads as five.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.test_report_templates import _seed_account, _txn


async def test_the_drilldown_counts_the_whole_population_and_shows_a_page_of_it(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)

    account = await _seed_account(db_session)
    db_session.add_all(
        [
            _txn(
                txn_id=f"txn_page_{i}",
                account_id=account.id,
                booking_date=date(2026, 1, 2 + i),
                amount=-10.0 * (i + 1),
                category_id="cat_groceries",
                counterparty_name=f"Shop {i}",
            )
            for i in range(5)
        ]
        + [
            # OUTSIDE THE SELECTION: another category inside the window, and the selected
            # category outside it. A count that drops a clause lands on 6 or 7, never on 5.
            _txn(
                txn_id="txn_page_other_cat",
                account_id=account.id,
                booking_date=date(2026, 1, 20),
                amount=-28.0,
                category_id="cat_transport",
                counterparty_name="NS",
            ),
            _txn(
                txn_id="txn_page_other_month",
                account_id=account.id,
                booking_date=date(2026, 2, 3),
                amount=-12.0,
                category_id="cat_groceries",
                counterparty_name="Shop 9",
            ),
        ]
    )
    await db_session.commit()

    resp = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "cashflow_by_category",
            "widget_id": "w1",
            "dimensions": ["month", "category"],
            "from_date": "2026-01-01",
            "to_date": "2026-01-31",
            "runtime_filters": {"exclude_internal": True},
            "datasource_filters": {},
            "selected_row": {"month": "2026-01", "category": "Boodschappen"},
            "limit": 2,
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()

    # THE INSTRUMENT: the limit actually cut. On a fixture the limit does not reach, the claim
    # below holds whatever the endpoint counts.
    assert len(payload["rows"]) == 2
    assert payload["total_rows"] > len(payload["rows"])

    # THE CLAIM: the population the figure counted — five, not the seven in the table and not
    # the two on the page.
    assert payload["total_rows"] == 5
    # And the page is the newest slice of that same population (booking_date desc, id desc):
    # a page drawn from a wider population than the count would start on the 20th.
    assert [row["id"] for row in payload["rows"]] == ["txn_page_4", "txn_page_3"]
