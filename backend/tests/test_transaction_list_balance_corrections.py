"""Balance corrections as the list's fourth kind (#1077, F44).

The owner's decision of 25 September 2026: a balance correction is a kind of its own in the list,
not a booking. So it is read from the audit log a restatement writes and never from `transactions`:
it is on the local day it was made, filtered by account and by that day, and in no total.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment

pytestmark = pytest.mark.asyncio


def _account(aid: str, currency: str = "EUR") -> Account:
    return Account(
        id=aid,
        iban=f"NL00CORR{aid[:10].ljust(10, '0')}",
        name=aid,
        balance=0.0,
        currency=currency,
        is_active=True,
        is_manual=True,
    )


def _restated(
    aid: str, old: float, new: float, at: datetime, reason: str | None = None
) -> AccountBalanceAdjustment:
    return AccountBalanceAdjustment(
        account_id=aid,
        old_balance=old,
        new_balance=new,
        delta=new - old,
        reason=reason,
        created_at=at,
    )


async def _seed(db: AsyncSession) -> None:
    db.add_all([_account("acc_pot"), _account("acc_usd", "usd")])
    await db.flush()
    db.add_all(
        [
            # 22:30 UTC on 3 September is 00:30 on the 4th in Amsterdam: the reader's day, the 4th.
            _restated("acc_pot", 5500.0, 6000.0, datetime(2026, 9, 3, 22, 30), "cash counted in"),
            _restated("acc_pot", 6000.0, 5900.0, datetime(2026, 9, 10, 9, 0)),
            _restated("acc_usd", 100.0, 40.0, datetime(2026, 9, 12, 9, 0)),
        ]
    )
    await db.commit()


async def _corrections(client: AsyncClient, **params: object) -> dict:
    response = await client.get("/api/v1/transactions/balance-corrections", params=params)
    assert response.status_code == 200, response.text
    return response.json()


async def test_newest_first_on_the_local_day_in_the_account_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    body = await _corrections(client)

    assert body["total"] == 3
    assert [(c["account_id"], c["day"]) for c in body["items"]] == [
        ("acc_usd", "2026-09-12"),
        ("acc_pot", "2026-09-10"),
        ("acc_pot", "2026-09-04"),
    ]
    first_pot = body["items"][2]
    assert first_pot["delta"] == pytest.approx(500.0)
    assert first_pot["old_balance"] == pytest.approx(5500.0)
    assert first_pot["new_balance"] == pytest.approx(6000.0)
    assert first_pot["currency"] == "EUR"
    assert first_pot["reason"] == "cash counted in"
    assert body["items"][0]["currency"] == "USD"


async def test_filtered_by_account_and_by_the_local_day(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    pot = await _corrections(client, account_ids="acc_pot")
    assert [c["day"] for c in pot["items"]] == ["2026-09-10", "2026-09-04"]

    # The 3rd holds nothing: the restatement stamped 22:30 UTC that day was made on the 4th.
    third = await _corrections(client, from_date="2026-09-03", to_date="2026-09-03")
    assert third["total"] == 0
    fourth = await _corrections(client, from_date="2026-09-04", to_date="2026-09-04")
    assert [c["day"] for c in fourth["items"]] == ["2026-09-04"]


async def test_sorted_on_the_change_and_paged(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    by_change = await _corrections(client, sort_by="amount", sort_dir="asc")
    assert [c["delta"] for c in by_change["items"]] == [
        pytest.approx(-100.0),
        pytest.approx(-60.0),
        pytest.approx(500.0),
    ]
    second = await _corrections(client, page=2, page_size=2)
    assert second["pages"] == 2
    assert [c["day"] for c in second["items"]] == ["2026-09-04"]


async def test_a_correction_is_in_no_booking_total(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    listed = await client.get("/api/v1/transactions", params={"account_ids": "acc_pot"})
    summary = await client.get("/api/v1/transactions/summary", params={"account_ids": "acc_pot"})

    assert listed.json()["total"] == 0
    assert summary.json()["count"] == 0
    assert summary.json()["net_eur"] == pytest.approx(0.0)
