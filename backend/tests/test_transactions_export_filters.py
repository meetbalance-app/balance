from __future__ import annotations

import csv
import io
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


@pytest.mark.asyncio
async def test_transactions_export_matches_list_filters(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add_all(
        [
            Account(
                id="acc_filter_main",
                iban="NL98ABNA0123456789",
                name="Main",
                balance=100.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
            ),
            Account(
                id="acc_filter_other",
                iban="NL99ABNA0123456790",
                name="Other",
                balance=100.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
            ),
        ]
    )

    db_session.add_all(
        [
            Transaction(
                id="txn_filter_match",
                account_id="acc_filter_main",
                booking_date=date(2026, 5, 10),
                value_date=date(2026, 5, 10),
                amount=-12.34,
                currency="EUR",
                description="Coffee beans",
                counterparty_name="Coffee Shop",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_filter_credit",
                account_id="acc_filter_main",
                booking_date=date(2026, 5, 11),
                value_date=date(2026, 5, 11),
                amount=1000.0,
                currency="EUR",
                description="Salary",
                counterparty_name="Employer",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_filter_other_account",
                account_id="acc_filter_other",
                booking_date=date(2026, 5, 12),
                value_date=date(2026, 5, 12),
                amount=-20.0,
                currency="EUR",
                description="Coffee at station",
                counterparty_name="Station Cafe",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
        ]
    )
    await db_session.flush()

    params = {
        "account_iban": "NL98ABNA0123456789",
        "direction": "debit",
        "search": "coffee",
    }

    list_response = await client.get("/api/v1/transactions", params=params)
    assert list_response.status_code == 200
    listed_ids = [item["id"] for item in list_response.json()["items"]]

    export_response = await client.get("/api/v1/transactions/export", params=params)
    assert export_response.status_code == 200

    csv_rows = list(csv.DictReader(io.StringIO(export_response.text)))
    exported_ids = [row["id"] for row in csv_rows]

    assert listed_ids == ["txn_filter_match"]
    assert exported_ids == listed_ids


@pytest.mark.asyncio
async def test_patch_transaction_sets_internal_category_on_internal_flag(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_patch_internal",
            iban="NL10ABNA0123456791",
            name="Patch Internal",
            balance=250.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add(
        Transaction(
            id="txn_patch_internal",
            account_id="acc_patch_internal",
            booking_date=date(2026, 6, 1),
            value_date=date(2026, 6, 1),
            amount=-15.0,
            currency="EUR",
            description="Test interne markering",
            category_id="cat_uncategorized",
            is_manual_override=False,
            is_internal_transfer=False,
        )
    )
    await db_session.flush()

    resp = await client.patch(
        "/api/v1/transactions/txn_patch_internal",
        json={"is_internal_transfer": True},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["is_internal_transfer"] is True
    assert payload["is_manual_override"] is True
    assert payload["category_id"] == "cat_internal"


@pytest.mark.asyncio
async def test_patch_transaction_unsets_internal_category_on_toggle_off(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_patch_toggle_off",
            iban="NL11ABNA0123456792",
            name="Patch Toggle Off",
            balance=300.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add(
        Transaction(
            id="txn_patch_toggle_off",
            account_id="acc_patch_toggle_off",
            booking_date=date(2026, 6, 1),
            value_date=date(2026, 6, 1),
            amount=15.0,
            currency="EUR",
            description="Test interne markering uit",
            category_id="cat_internal",
            is_manual_override=True,
            is_internal_transfer=True,
        )
    )
    await db_session.flush()

    resp = await client.patch(
        "/api/v1/transactions/txn_patch_toggle_off",
        json={"is_internal_transfer": False},
    )

    assert resp.status_code == 200
    payload = resp.json()
    assert payload["is_internal_transfer"] is False
    assert payload["is_manual_override"] is True
    assert payload["category_id"] == "cat_uncategorized"


@pytest.mark.asyncio
async def test_duplicate_suspects_groups_exact_amount_matches(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        Account(
            id="acc_dup_exact",
            iban="NL20ABNA0123456793",
            name="Duplicates Exact",
            balance=100.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id="txn_dup_exact_a",
                account_id="acc_dup_exact",
                booking_date=date(2026, 6, 10),
                value_date=date(2026, 6, 10),
                amount=-12.34,
                currency="EUR",
                description="Gym membership",
                counterparty_iban="NL91TEST0000000091",
                counterparty_name="Gym BV",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_dup_exact_b",
                account_id="acc_dup_exact",
                booking_date=date(2026, 6, 11),
                value_date=date(2026, 6, 11),
                amount=-12.34,
                currency="EUR",
                description="Gym membership",
                counterparty_iban="NL91TEST0000000091",
                counterparty_name="Gym BV",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get("/api/v1/transactions/duplicate-suspects")
    assert resp.status_code == 200

    body = resp.json()
    groups = body["groups"]
    assert any(
        {txn["id"] for txn in group} == {"txn_dup_exact_a", "txn_dup_exact_b"}
        for group in groups
    )
    # The count is now a property of the scan rather than of the payload, and it is not a floor.
    assert body["total_groups"] >= 1
    assert body["truncated"] is False


@pytest.mark.asyncio
async def test_duplicate_suspects_skips_genuinely_different_amounts(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Two same-day, same-counterparty transactions whose amounts differ by more than
    the tolerance band are genuinely different and must not be flagged as suspects."""
    db_session.add(
        Account(
            id="acc_dup_near",
            iban="NL21ABNA0123456794",
            name="Duplicates Near",
            balance=100.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id="txn_dup_near_a",
                account_id="acc_dup_near",
                booking_date=date(2026, 6, 12),
                value_date=date(2026, 6, 12),
                amount=-12.34,
                currency="EUR",
                description="Insurance premium",
                counterparty_iban="NL92TEST0000000092",
                counterparty_name="Insurer BV",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_dup_near_b",
                account_id="acc_dup_near",
                booking_date=date(2026, 6, 13),
                value_date=date(2026, 6, 13),
                amount=-12.50,
                currency="EUR",
                description="Insurance premium",
                counterparty_iban="NL92TEST0000000092",
                counterparty_name="Insurer BV",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get("/api/v1/transactions/duplicate-suspects")
    assert resp.status_code == 200
    body = resp.json()
    assert body["groups"] == []
    assert body["total_groups"] == 0
    assert body["truncated"] is False


@pytest.mark.asyncio
async def test_duplicate_suspects_flags_within_tolerance_amount_drift(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """#165: a pending->settled bank correction shifting the amount by a
    cent or two (card-abroad FX rounding) must now be flagged, not silently missed by
    an exact-match-only comparison."""
    db_session.add(
        Account(
            id="acc_dup_tol",
            iban="NL21ABNA0123456795",
            name="Duplicates Tolerance",
            balance=100.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
        )
    )
    db_session.add_all(
        [
            Transaction(
                id="txn_dup_tol_a",
                account_id="acc_dup_tol",
                booking_date=date(2026, 6, 12),
                value_date=date(2026, 6, 12),
                amount=-49.90,
                currency="EUR",
                description="Card payment abroad",
                counterparty_iban="NL92TEST0000000093",
                counterparty_name="Merchant BV",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
            Transaction(
                id="txn_dup_tol_b",
                account_id="acc_dup_tol",
                booking_date=date(2026, 6, 13),
                value_date=date(2026, 6, 13),
                amount=-49.91,
                currency="EUR",
                description="Card payment abroad",
                counterparty_iban="NL92TEST0000000093",
                counterparty_name="Merchant BV",
                is_manual_override=False,
                is_internal_transfer=False,
            ),
        ]
    )
    await db_session.flush()

    resp = await client.get("/api/v1/transactions/duplicate-suspects")
    assert resp.status_code == 200
    groups = resp.json()["groups"]
    assert any(
        {txn["id"] for txn in group} == {"txn_dup_tol_a", "txn_dup_tol_b"} for group in groups
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/transactions", "/api/v1/transactions/export"])
async def test_reversed_date_range_is_rejected(client: AsyncClient, path: str) -> None:
    # Item 6.1 — a reversed range must answer 422 instead of a silently empty result.
    resp = await client.get(
        path,
        params={"from_date": "2026-06-30", "to_date": "2026-06-01"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["/api/v1/transactions", "/api/v1/transactions/export"])
async def test_reversed_amount_range_is_rejected(client: AsyncClient, path: str) -> None:
    resp = await client.get(path, params={"min_amount": "100", "max_amount": "10"})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_too_many_filter_ids_is_rejected(client: AsyncClient) -> None:
    # Item 6.3 — cap op aantal IDs in comma-gescheiden filters.
    many = ",".join(f"id{i}" for i in range(101))
    resp = await client.get("/api/v1/transactions", params={"account_ids": many})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_reset_manual_overrides_requires_confirmation(client: AsyncClient) -> None:
    # Item 6.2 — a mass reset without a selection requires confirm=true.
    resp = await client.post("/api/v1/transactions/reset-manual-overrides", json={})
    assert resp.status_code == 422

    resp_ok = await client.post(
        "/api/v1/transactions/reset-manual-overrides",
        json={"confirm": True},
    )
    assert resp_ok.status_code == 200
