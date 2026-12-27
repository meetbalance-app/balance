"""The Dutch demo household names its things in Dutch (#2128).

The designer, on the plate of the one list (her A12 of 5 October 2026): "De Nederlandse demo heeft
Engelse namen: Family home, Mortgage, Car, Pension (ABP)." A Dutch reader saw a house called
*Family home* under the heading "Bezittingen". Her follow-up the same day: the accounts too —
"Betaalrekening", "Vaste lasten", "Vakantiesparen", "Noodbuffer", "Autolening"; *Platinum Card* and
*Cold wallet* stay, the names a bank or a wallet uses itself. The names are what the household
typed, so they are in its language; the American household (`demo_household_us`) keeps its own.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.models.account import Account
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.net_worth_milestone import NetWorthMilestone
from app.models.transaction import Transaction
from app.services import demo_data
from tests.schema_template import create_schema


async def _seeded(household: str) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            await session.run_sync(demo_data.build_household, household)
            await session.commit()
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
async def dutch() -> AsyncIterator[AsyncSession]:
    """The Dutch household, seeded into a database of its own."""
    async for session in _seeded("nl"):
        yield session


@pytest.fixture
async def american() -> AsyncIterator[AsyncSession]:
    """The American household, seeded into a database of its own."""
    async for session in _seeded("us"):
        yield session


async def _names(
    session: AsyncSession, model: type[ManualAsset] | type[Investment] | type[Account]
) -> set[str]:
    return set((await session.execute(select(model.name))).scalars())


#: The Dutch household's accounts as they were named before her follow-up.
_ENGLISH_ACCOUNTS = {"Checking account", "Fixed Costs", "Holiday savings", "Emergency fund", "Car loan"}
#: The moves into the emergency fund and the milestones as the Dutch household wrote them in English
#: beside its Dutch account names (#2159).
_ENGLISH_EMERGENCY_MOVES = {"Emergency fund top-up", "Emergency fund deposit"}
_ENGLISH_MILESTONES = {"First 10,000 euro net worth", "Mortgage paid down", "Holiday goal reached"}


async def test_the_house_the_car_and_the_mortgage_carry_dutch_names(dutch: AsyncSession) -> None:
    assert await _names(dutch, ManualAsset) == {"Woning", "Auto", "Hypotheek"}


async def test_the_pension_carries_a_dutch_name(dutch: AsyncSession) -> None:
    names = await _names(dutch, Investment)
    assert "Pensioen (ABP)" in names
    assert "Pension (ABP)" not in names


async def test_the_american_household_keeps_its_english_names(american: AsyncSession) -> None:
    assert {"401(k)", "Roth IRA"} <= await _names(american, Investment)
    assert "Car" in await _names(american, ManualAsset)


async def test_the_accounts_carry_dutch_names_and_the_brand_names_stay(dutch: AsyncSession) -> None:
    assert await _names(dutch, Account) == {
        "Betaalrekening",
        "Vaste lasten",
        "Vakantiesparen",
        "Noodbuffer",
        "Autolening",
        "Platinum Card",
        "Broker",
        "PayPal",
    }
    assert set((await dutch.execute(select(CryptoWallet.label))).scalars()) == {"Cold wallet"}


async def test_a_transfer_between_own_accounts_names_the_other_by_its_dutch_name(
    dutch: AsyncSession,
) -> None:
    counterparties = set(
        (await dutch.execute(select(Transaction.counterparty_name).distinct())).scalars()
    )
    assert counterparties.isdisjoint(_ENGLISH_ACCOUNTS)
    assert {"Betaalrekening", "Vaste lasten", "Vakantiesparen"} <= counterparties


async def test_the_moves_into_the_emergency_fund_and_the_milestones_are_written_in_dutch(
    dutch: AsyncSession, american: AsyncSession
) -> None:
    """The household that calls the account "Noodbuffer" writes its moves into it and its
    milestones in Dutch too (#2159); the American household keeps its own."""
    descriptions = set((await dutch.execute(select(Transaction.description).distinct())).scalars())
    assert descriptions.isdisjoint(_ENGLISH_EMERGENCY_MOVES)
    assert {"Aanvulling noodbuffer", "Storting noodbuffer"} <= descriptions
    assert set((await dutch.execute(select(NetWorthMilestone.label))).scalars()) == {
        "Eerste 10.000 euro vermogen",
        "Extra afgelost op de hypotheek",
        "Vakantiedoel bereikt",
    }
    assert "First $25,000 saved" in set(
        (await american.execute(select(NetWorthMilestone.label))).scalars()
    )
