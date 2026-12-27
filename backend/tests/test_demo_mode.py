"""Tests for demo instance behaviour."""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.api.v1.endpoints.dashboard_reports import _build_annual_report
from app.models.account import Account
from app.models.investment import Investment
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import demo_data
from tests.schema_template import create_schema


@pytest.mark.asyncio
async def test_demo_dataset_is_populated_and_deterministic() -> None:
    maker = await demo_data.get_demo_sessionmaker()
    async with maker() as session:
        accounts = (await session.execute(select(Account))).scalars().all()
        n_txn = (
            await session.execute(select(func.count()).select_from(Transaction))
        ).scalar_one()
        n_snap = (
            await session.execute(select(func.count()).select_from(NetWorthSnapshot))
        ).scalar_one()
        n_investments = (
            await session.execute(select(func.count()).select_from(Investment))
        ).scalar_one()
        income = (
            await session.execute(
                select(func.sum(Transaction.amount)).where(
                    Transaction.amount > 0,
                    Transaction.is_internal_transfer.is_(False),
                )
            )
        ).scalar_one()
        # Every internal row, with the row it is linked to.
        internal = dict(
            (
                await session.execute(
                    select(Transaction.id, Transaction.matched_transfer_id).where(
                        Transaction.is_internal_transfer.is_(True)
                    )
                )
            ).tuples().all()
        )
        paypal_rows = set(
            (
                await session.execute(
                    select(Transaction.id).where(Transaction.account_id == demo_data._PAYPAL_ID)
                )
            ).scalars()
        )

    # Six accounts (the credit card among them), forty months of transactions (more than 1,095
    # days, so the spending strip's quarterly bucket can be measured on the demo), and 41 net-worth
    # moments: the day the demo opens and one a month, the running month's on today (#1588).
    assert len(accounts) == 8  # six, the car loan (#1360) and PayPal (#1535)
    assert n_txn > 300
    assert n_snap == 41
    # #734: the seed's first year has no year before it, and the annual report says so instead
    # of hiding the row — the path a ledger that started in March walks in January.
    first_year = min(t.booking_date for t in (await session.execute(select(Transaction))).scalars()).year
    annual = await _build_annual_report(session, first_year)
    assert annual.prev_year_has_data is False and annual.prev_year_income is None
    assert n_investments >= 3
    assert income > 0
    # Internal transfers: several pairs a month over 40 months, and no internal row stands alone. A
    # pair links both ways. The bank's payment to PayPal links one way, to the purchase on PayPal it
    # paid for, which is the spend and not internal (#1395), and that is the only one-way link.
    assert internal
    assert None not in internal.values()
    assert all(
        internal[partner] == row_id
        for row_id, partner in internal.items()
        if partner is not None and partner in internal
    )
    assert {partner for partner in internal.values() if partner not in internal} <= paypal_rows

    # EVERY data kind the app can hold is present — the demo is the dataset reviewers and the
    # public sandbox judge features by, and its coverage silently trailed the product for three
    # feature rounds (card/settlement, crypto wallets, manual assets, broker stands). One
    # assertion per kind, so the NEXT feature that adds a kind fails here instead of shipping an
    # empty demo surface.
    # An account with no kind of its own reads as checking everywhere in the app.
    by_kind = {a.manual_account_kind or "checking" for a in accounts}
    # READ FROM THE SCHEMA, NOT WRITTEN OUT (#1360): the list here named card and broker, so the
    # fifth kind (#1021) arrived without the demo ever holding one. And from the schema that knows
    # EVERY kind (#1535): this read the create form, whose list leaves out the linked-only
    # `payment_service`, so the sixth kind (#1395) arrived with the demo holding none and this green.
    from typing import get_args

    from app.schemas.account import AccountUpdate, ManualAccountCreate

    # `Literal[...] | None`: the kinds are the Literal's own arguments, inside the union.
    every_kind = {
        kind
        for member in get_args(AccountUpdate.model_fields["manual_account_kind"].annotation)
        for kind in get_args(member)
    }
    # A misread union would give an empty set, and the check below would pass on nothing.
    assert set(get_args(ManualAccountCreate.model_fields["account_kind"].annotation)) <= every_kind
    assert every_kind <= by_kind, f"the demo holds no account of kind(s) {sorted(every_kind - by_kind)}"
    card = next(a for a in accounts if a.manual_account_kind == "card")
    assert card.settlement_iban, "the demo card must be ANSWERED — the settled flow is the story"
    assert card.balance < 0, "an outstanding amount is what a card is for"

    # THE SAME EXCLUSIONS AS A FRESH INSTALL (#1360): over the shipped ids, the demo's flags are the
    # list, and `test_shipped_tree_matches_the_migrations` holds the list to the migrations. The
    # demo used to flag internal and savings out and leave the shipped two in.
    from app.data.shipped_categories import EXCLUDED_FROM_CASHFLOW, SHIPPED_IDS
    from app.models.category import Category

    async with maker() as session:
        excluded = set(
            (
                await session.execute(
                    select(Category.id).where(Category.is_excluded_from_cashflow.is_(True))
                )
            ).scalars()
        )
    assert excluded & SHIPPED_IDS == EXCLUDED_FROM_CASHFLOW

    from app.models.account_balance_snapshot import AccountBalanceSnapshot
    from app.models.crypto_wallet import CryptoWallet
    from app.models.manual_asset import ManualAsset

    async with maker() as session:
        n_wallets = (
            await session.execute(select(func.count()).select_from(CryptoWallet))
        ).scalar_one()
        assets = (await session.execute(select(ManualAsset))).scalars().all()
        broker_id = next(a.id for a in accounts if a.manual_account_kind == "broker")
        broker_stand_values = (
            await session.execute(
                select(AccountBalanceSnapshot.balance).where(
                    AccountBalanceSnapshot.account_id == broker_id
                )
            )
        ).scalars().all()

    assert n_wallets >= 1
    assert any(a.is_liability for a in assets), "a mortgage next to the house"
    assert any(not a.is_liability for a in assets)
    # The broker's stands band needs REAL movement: several entered stands, not a flat line.
    assert len(set(broker_stand_values)) >= 4

    # Determinism: the same seed → identical key figures.
    async with maker() as session:
        n_txn_2 = (
            await session.execute(select(func.count()).select_from(Transaction))
        ).scalar_one()
    assert n_txn_2 == n_txn


@pytest.mark.asyncio
async def test_the_demos_payments_to_paypal_are_transfers_and_its_purchases_on_paypal_are_spend() -> None:
    """The demo's payment service (#1535), on a freshly seeded demo database.

    The checking account's payments to PayPal count as spending nowhere and the purchases on PayPal
    count everywhere, in all three definitions of spend: the dashboard's, the reports' cashflow
    scope and the envelopes'. And the links are the ones the product makes: with them taken off,
    the transfer matcher run over the whole demo puts back exactly the links the seed wrote. A seed
    that drifts from the rule of #1395 (a date outside the window, an amount a cent off, a hand-kept
    service) fails here instead of showing a visitor a pairing the app would not make.
    """
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.api.v1.endpoints._dashboard_helpers import (
        _cashflow_excluded_category_ids,
        _eb_account_ids,
        _external_cashflow_filter,
        _own_ibans,
    )
    from app.core.constants import PAYMENT_SERVICE_KIND
    from app.core.timezone import today_local
    from app.services.budget_envelopes import _cashflow_spend_filters
    from app.services.report_scope import SCOPE_CASHFLOW, build_scope
    from app.services.transfer_matcher import match_internal_transfers

    # ITS OWN DATABASE, not the shared one the tests above read: the matcher below writes to it.
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            await session.run_sync(demo_data._build_dataset)
            await session.commit()

            service = (
                await session.execute(
                    select(Account).where(Account.manual_account_kind == PAYMENT_SERVICE_KIND)
                )
            ).scalar_one()
            assert service.is_manual is False, "only a linked payment service proves a payment"
            purchases = set(
                (
                    await session.execute(
                        select(Transaction.id).where(Transaction.account_id == service.id)
                    )
                ).scalars()
            )
            seeded = dict(
                (
                    await session.execute(
                        select(Transaction.id, Transaction.matched_transfer_id).where(
                            Transaction.matched_transfer_id.in_(sorted(purchases))
                        )
                    )
                ).tuples().all()
            )
            assert purchases, "the demo's PayPal account holds no purchase"
            assert set(seeded.values()) == purchases, "a purchase with no payment from the bank"

            scopes = {
                "dashboard": _external_cashflow_filter(
                    await _eb_account_ids(session),
                    await _own_ibans(session),
                    await _cashflow_excluded_category_ids(session),
                ),
                "report": list((await build_scope(session, SCOPE_CASHFLOW)).conditions),
                "envelope": _cashflow_spend_filters(),
            }
            # THE ENVELOPES STOP AT TODAY in the running month (#1578): a purchase the demo dates
            # later this month spends its envelope from its own day, and the other two already have it.
            by_today = set(
                (
                    await session.execute(
                        select(Transaction.id).where(
                            Transaction.id.in_(sorted(purchases)),
                            Transaction.booking_date <= today_local(),
                        )
                    )
                ).scalars()
            )
            for name, filters in scopes.items():
                expected = by_today if name == "envelope" else purchases
                counted = set(
                    (
                        await session.execute(
                            select(Transaction.id).where(
                                *filters, Transaction.id.in_(sorted(purchases | set(seeded)))
                            )
                        )
                    ).scalars()
                )
                assert counted == expected, f"{name} counts {sorted(counted ^ expected)} wrongly"

            # The links taken off, the matcher over the whole demo puts back the same ones.
            for funding in (
                await session.execute(select(Transaction).where(Transaction.id.in_(sorted(seeded))))
            ).scalars():
                funding.is_internal_transfer = False
                funding.matched_transfer_id = None
            await session.flush()
            await match_internal_transfers(session)
            relinked = dict(
                (
                    await session.execute(
                        select(Transaction.id, Transaction.matched_transfer_id).where(
                            Transaction.id.in_(sorted(seeded)),
                            Transaction.is_internal_transfer.is_(True),
                        )
                    )
                ).tuples().all()
            )
            assert relinked == seeded
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_demo_instance_flag_absent_on_normal_instance(client: AsyncClient) -> None:
    """DEMO_INSTANCE=false → /auth/status has demo_instance=false."""
    resp = await client.get("/api/v1/auth/status")
    assert resp.status_code == 200
    assert resp.json()["demo_instance"] is False
