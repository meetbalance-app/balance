from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.services.recurring_expenses import _refresh_flags
from tests.test_engine import _account, _txn


@pytest.mark.asyncio
async def test_refresh_subscription_flags_marks_detected_groups(db_session: AsyncSession) -> None:
    today = today_local()
    account = _account("acc_sub_det", "NL91SUBS0000000001")
    db_session.add(account)

    # Subscription-like recurring merchant.
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"sub_{idx}",
                account_id=account.id,
                amount=-11.99,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Netflix.com Amsterdam B.V.",
                counterparty_iban="NL11FLIX0000000001",
                description="Netflix monthly",
            )
        )

    # Fixed cost that should generally not be classified as subscription.
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"energy_{idx}",
                account_id=account.id,
                amount=-189.0,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Vattenfall Energie",
                counterparty_iban="NL22ENER0000000001",
                description="Energy invoice",
                is_manual_override=False,
                is_internal_transfer=False,
            )
        )

    await db_session.commit()

    stats = await _refresh_flags(db_session, reference=today)
    await db_session.commit()

    assert stats["subscription_groups"] >= 1

    sub_rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.id.like("sub_%"))
        )
    ).scalars().all()
    assert sub_rows
    assert all(row.is_subscription is True for row in sub_rows)


@pytest.mark.asyncio
async def test_subscription_profile_crud_enriches_recurring_endpoint(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    today = today_local()
    account = _account("acc_sub_profile", "NL92SUBS0000000002")
    db_session.add(account)

    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"tx_sub_profile_{idx}",
                account_id=account.id,
                amount=-14.99,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Spotify AB",
                counterparty_iban="NL33SPOT0000000001",
                description="Spotify Premium",
            )
        )
    await db_session.commit()

    # Ensure deterministic flag exists before reading dashboard recurring.
    await _refresh_flags(db_session, reference=today)
    await db_session.commit()

    before = await client.get("/api/v1/dashboard/recurring")
    assert before.status_code == 200
    items_before = before.json()
    spotify = next(
        item for item in items_before if item["key_kind"] == "iban" and item["key_value"] == "NL33SPOT0000000001"
    )
    assert spotify["label"] == "Spotify"
    assert spotify["is_subscription"] is True
    assert spotify["subscription_start_date"] is None
    assert spotify["contract_end_date"] is None

    start_date = (today - timedelta(days=365)).isoformat()
    contract_end = (today + timedelta(days=40)).isoformat()
    upsert = await client.put(
        "/api/v1/dashboard/subscriptions/profiles/iban/NL33SPOT0000000001",
        json={
            "start_date": start_date,
            "contract_end_date": contract_end,
            "notice_period_days": 30,
            "billing_cycle": "monthly",
            "status": "active",
        },
    )
    assert upsert.status_code == 200
    assert upsert.json()["notice_period_days"] == 30

    after = await client.get("/api/v1/dashboard/recurring")
    assert after.status_code == 200
    items_after = after.json()
    spotify_after = next(
        item for item in items_after if item["key_kind"] == "iban" and item["key_value"] == "NL33SPOT0000000001"
    )
    assert spotify_after["subscription_start_date"] == start_date
    assert spotify_after["contract_end_date"] == contract_end
    assert spotify_after["subscription_status"] == "active"
    assert spotify_after["notice_warning_days"] is not None

    delete = await client.delete("/api/v1/dashboard/subscriptions/profiles/iban/NL33SPOT0000000001")
    assert delete.status_code == 204

    after_delete = await client.get("/api/v1/dashboard/recurring")
    assert after_delete.status_code == 200
    spotify_deleted = next(
        item
        for item in after_delete.json()
        if item["key_kind"] == "iban" and item["key_value"] == "NL33SPOT0000000001"
    )
    assert spotify_deleted["contract_end_date"] is None
    assert spotify_deleted["notice_period_days"] is None


@pytest.mark.asyncio
async def test_transaction_subscription_profile_crud_uses_derived_counterparty_key(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    today = today_local()
    account = _account("acc_sub_txn", "NL93SUBS0000000003")
    db_session.add(account)

    txn = _txn(
        "tx_sub_txn_1",
        account_id=account.id,
        amount=-9.99,
        booking_date=today - timedelta(days=12),
        counterparty_name="Spotify AB",
        counterparty_iban="nl33 spot0000000001",
        description="Spotify Premium",
    )
    txn.is_subscription = True
    db_session.add(txn)
    await db_session.commit()

    before = await client.get(f"/api/v1/transactions/{txn.id}/subscription-profile")
    assert before.status_code == 200
    before_payload = before.json()
    assert before_payload["key_kind"] == "iban"
    assert before_payload["key_value"] == "NL33SPOT0000000001"
    assert before_payload["is_subscription"] is True
    assert before_payload["profile_exists"] is False

    start_date = (today - timedelta(days=200)).isoformat()
    contract_end = (today + timedelta(days=30)).isoformat()
    upsert = await client.put(
        f"/api/v1/transactions/{txn.id}/subscription-profile",
        json={
            "start_date": start_date,
            "contract_end_date": contract_end,
            "notice_period_days": 14,
            "billing_cycle": "monthly",
            "status": "active",
        },
    )
    assert upsert.status_code == 200
    assert upsert.json()["profile_exists"] is True
    assert upsert.json()["start_date"] == start_date

    after = await client.get(f"/api/v1/transactions/{txn.id}/subscription-profile")
    assert after.status_code == 200
    after_payload = after.json()
    assert after_payload["start_date"] == start_date
    assert after_payload["contract_end_date"] == contract_end
    assert after_payload["notice_period_days"] == 14

    delete = await client.delete(f"/api/v1/transactions/{txn.id}/subscription-profile")
    assert delete.status_code == 204

    after_delete = await client.get(f"/api/v1/transactions/{txn.id}/subscription-profile")
    assert after_delete.status_code == 200
    assert after_delete.json()["profile_exists"] is False
    assert after_delete.json()["start_date"] is None


@pytest.mark.asyncio
async def test_recurring_endpoint_exposes_is_fixed_cost(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """GET /dashboard/recurring must surface is_fixed_cost (not just is_subscription) so the
    frontend buckets groups by the backend classification instead of hardcoded category hints.
    Regression: the field is declared on the schema but was omitted from the response builder."""
    today = today_local()
    account = _account("acc_fixed_cost", "NL93SUBS0000000003")
    db_session.add(account)

    # Large recurring insurance charge → fixed cost (not a subscription).
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"tx_vgz_{idx}",
                account_id=account.id,
                amount=-189.0,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="VGZ Zorgverzekeraar N.V.",
                counterparty_iban="NL44INSU0000000001",
                description="Zorgverzekering doorlopende incasso",
            )
        )
    # Small branded recurring charge → subscription.
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"tx_nflx_{idx}",
                account_id=account.id,
                amount=-12.99,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Netflix.com",
                counterparty_iban="NL44FLIX0000000001",
                description="Netflix monthly",
            )
        )
    await db_session.commit()

    await _refresh_flags(db_session, reference=today)
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/recurring")
    assert resp.status_code == 200
    items = resp.json()

    vgz = next(it for it in items if it["key_value"] == "NL44INSU0000000001")
    netflix = next(it for it in items if it["key_value"] == "NL44FLIX0000000001")

    # The endpoint must populate both classification flags, mutually exclusively.
    assert vgz["is_fixed_cost"] is True
    assert vgz["is_subscription"] is False
    assert netflix["is_subscription"] is True
    assert netflix["is_fixed_cost"] is False


@pytest.mark.asyncio
async def test_sync_subscription_profiles_autocreates_for_detected_subscription(
    db_session: AsyncSession,
) -> None:
    """A detected, active subscription gets a SubscriptionProfile auto-created
    (start_date = first payment, billing_cycle = cadence, status active) so the
    contract/cancel features light up without the user hand-typing the row. A
    fixed cost (large utility charge) is NOT auto-profiled — scoped to subscriptions."""
    from app.models.subscription_profile import SubscriptionProfile
    from app.services.recurring_expenses import sync_subscription_profiles

    today = today_local()
    account = _account("acc_autosync", "NL94SUBS0000000004")
    db_session.add(account)

    first_date = today - timedelta(days=120)
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"auto_sub_{idx}",
                account_id=account.id,
                amount=-12.99,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Netflix.com",
                counterparty_iban="NL00NFLX0000000001",
                description="Netflix monthly",
            )
        )
    # Large utility = fixed cost, must not be profiled.
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"auto_energy_{idx}",
                account_id=account.id,
                amount=-189.0,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Vattenfall Energie",
                counterparty_iban="NL22ENER0000000001",
                description="Energy invoice",
            )
        )
    await db_session.commit()

    created = await sync_subscription_profiles(db_session, reference=today)
    await db_session.commit()
    assert created == 1

    rows = (await db_session.execute(select(SubscriptionProfile))).scalars().all()
    assert len(rows) == 1
    profile = rows[0]
    assert profile.key_kind == "iban"
    assert profile.key_value == "NL00NFLX0000000001"
    assert profile.start_date == first_date
    assert profile.billing_cycle == "monthly"
    assert profile.status == "active"
    assert profile.contract_end_date is None
    assert profile.notice_period_days is None

    # Idempotent: a second run creates/backfills nothing.
    again = await sync_subscription_profiles(db_session, reference=today)
    await db_session.commit()
    assert again == 0


@pytest.mark.asyncio
async def test_sync_subscription_profiles_never_clobbers_user_fields(
    db_session: AsyncSession,
) -> None:
    """Auto-sync fills nothing a reader saved: a user-set billing_cycle, contract data and a
    non-active status are left intact, and so is an empty start_date, which the sync sets only on
    the row it makes (#2167)."""
    from app.models.subscription_profile import SubscriptionProfile
    from app.services.recurring_expenses import sync_subscription_profiles

    today = today_local()
    account = _account("acc_no_clobber", "NL95SUBS0000000005")
    db_session.add(account)
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"clob_sub_{idx}",
                account_id=account.id,
                amount=-9.99,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Spotify AB",
                counterparty_iban="NL33SPOT0000000001",
                description="Spotify Premium",
            )
        )

    contract_end = today + timedelta(days=20)
    db_session.add(
        SubscriptionProfile(
            key_kind="iban",
            key_value="NL33SPOT0000000001",
            start_date=None,
            contract_end_date=contract_end,
            notice_period_days=30,
            billing_cycle="yearly",  # user-set; cadence is monthly — must not flip
            status="paused",
        )
    )
    await db_session.commit()

    changed = await sync_subscription_profiles(db_session, reference=today)
    await db_session.commit()
    assert changed == 0

    profile = await db_session.get(SubscriptionProfile, ("iban", "NL33SPOT0000000001"))
    assert profile is not None
    assert profile.start_date is None  # preserved (#2167)
    assert profile.billing_cycle == "yearly"  # preserved
    assert profile.contract_end_date == contract_end  # preserved
    assert profile.notice_period_days == 30  # preserved
    assert profile.status == "paused"  # preserved


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "expected"),
    [("active", 10), ("pending_cancel", None), ("paused", None), ("canceled", None)],
)
async def test_notice_warning_days_only_for_an_active_profile(
    client: AsyncClient,
    db_session: AsyncSession,
    status: str,
    expected: int | None,
) -> None:
    """#2060: the dashboard alert skips a profile that is not active, and so does the field the
    phone's "Cancel within N days" and the edit panel's box read. Pending cancel, paused or
    canceled: nothing left to warn about."""
    today = today_local()
    account = _account("acc_notice_status", "NL96SUBS0000000006")
    db_session.add(account)
    for idx, month_delta in enumerate([120, 90, 60, 30], start=1):
        db_session.add(
            _txn(
                f"tx_notice_status_{idx}",
                account_id=account.id,
                amount=-14.99,
                booking_date=today - timedelta(days=month_delta),
                counterparty_name="Spotify AB",
                counterparty_iban="NL33SPOT0000000001",
                description="Spotify Premium",
            )
        )
    await db_session.commit()
    await _refresh_flags(db_session, reference=today)
    await db_session.commit()

    upsert = await client.put(
        "/api/v1/dashboard/subscriptions/profiles/iban/NL33SPOT0000000001",
        json={
            "start_date": None,
            # Cancel by 10 days from now (TIME-2: the field counts to the cancel-by day).
            "contract_end_date": (today + timedelta(days=40)).isoformat(),
            "notice_period_days": 30,
            "billing_cycle": "monthly",
            "status": status,
        },
    )
    assert upsert.status_code == 200

    response = await client.get("/api/v1/dashboard/recurring")
    assert response.status_code == 200
    spotify = next(
        item
        for item in response.json()
        if item["key_kind"] == "iban" and item["key_value"] == "NL33SPOT0000000001"
    )
    assert spotify["subscription_status"] == status
    assert spotify["notice_warning_days"] == expected
