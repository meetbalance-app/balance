"""`entries` dates each component from its own row, leg by leg (#3036).

The marker's own tests (`test_net_worth_entries.py`) read it through `net_worth_entries` and never
import this module themselves, and the weekly mutation run of `net_worth_history` selects only the
test files that do, so it never ran them and left most of `entries` alive. Each test here calls
`entries` itself, on a few rows, with no day stored unless it says so:

* accounts: bookings in two currencies with a booking of no account beside them, a row and a
  booking that carry no currency code, a pot whose balance the bank states, a hand-kept account
  stated for a day before it was created;
* accounts out of every total since a known day, read against the stored days: none stored, a
  hand-kept card that holds its stored day, an account whose bank gave no balance;
* assets and debts, investments and wallets: their first dated value, else their creation day,
  and an inactive one on its creation day.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_hide_period import AccountHidePeriod
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.net_worth_history import (
    LEG_ACCOUNT,
    LEG_ASSET,
    LEG_CRYPTO,
    LEG_INVESTMENT,
    LEG_LIABILITY,
    entries,
)

pytestmark = pytest.mark.asyncio


def _noon(day: date) -> datetime:
    """A naive UTC `created_at` at noon: its local day is `day` itself."""
    return datetime(day.year, day.month, day.day, 12, 0)


def _account(account_id: str, created: date, **extra: Any) -> Account:
    fields: dict[str, Any] = {
        "iban": f"XX00{account_id.upper()}",
        "name": account_id,
        "balance": 100.0,
        "currency": "EUR",
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "balance_source": "provider",
        "created_at": _noon(created),
    }
    fields.update(extra)
    return Account(id=account_id, **fields)


def _txn(txn_id: str, account_id: str | None, day: date, currency: str) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=-5.0,
        currency=currency,
    )


async def test_an_account_enters_on_its_first_booking_in_any_currency(
    db_session: AsyncSession,
) -> None:
    """A dollar account's first booking is in euros, before its first in dollars: it enters then.

    The walk ends at the newest euro booking, which is that same day, and a booking of no account
    beside them moves no balance and stops nothing.
    """
    db_session.add(_account("ent_usd", date(2025, 6, 1), currency="USD"))
    await db_session.flush()
    db_session.add_all(
        [
            _txn("ent_t_none", None, date(2023, 3, 3), "EUR"),
            _txn("ent_t_eur", "ent_usd", date(2024, 1, 10), "EUR"),
            _txn("ent_t_usd1", "ent_usd", date(2024, 6, 1), "USD"),
            _txn("ent_t_usd2", "ent_usd", date(2024, 9, 1), "USD"),
        ]
    )
    await db_session.commit()

    assert await entries(db_session) == [(date(2024, 1, 10), LEG_ACCOUNT)]


async def test_a_row_without_a_currency_code_reads_as_the_base(db_session: AsyncSession) -> None:
    """An account and a booking that carry no code are in the base currency, as the twins read
    them: the account enters on its first booking."""
    db_session.add(_account("ent_nocode", date(2025, 6, 1), currency=""))
    await db_session.flush()
    db_session.add(_txn("ent_t_nocode", "ent_nocode", date(2024, 2, 2), ""))
    await db_session.commit()

    assert await entries(db_session) == [(date(2024, 2, 2), LEG_ACCOUNT)]


async def test_a_stated_day_starts_only_a_hand_kept_balance(db_session: AsyncSession) -> None:
    """With no day stored, a hand-kept balance stated for a day before it was created enters on
    that day; a pot whose balance the bank states enters on its creation day, whatever its
    `balance_as_of` says."""
    db_session.add_all(
        [
            _account(
                "ent_kept",
                date(2025, 6, 1),
                is_manual=True,
                balance_source="user",
                manual_account_kind="savings",
                balance_as_of=date(2023, 9, 1),
            ),
            _account(
                "ent_pot",
                date(2025, 7, 1),
                is_manual=True,
                balance_source="provider",
                manual_account_kind="savings",
                balance_as_of=date(2024, 2, 1),
            ),
        ]
    )
    await db_session.commit()

    assert sorted(await entries(db_session)) == [
        (date(2023, 9, 1), LEG_ACCOUNT),
        (date(2025, 7, 1), LEG_ACCOUNT),
    ]


async def test_an_account_out_with_no_stored_day_enters_nowhere(db_session: AsyncSession) -> None:
    """Out of every total since a known day, and no day stored at all: no snapshot ever held it."""
    db_session.add(_account("ent_gone", date(2025, 6, 1), hidden_by_user=True))
    await db_session.flush()
    db_session.add(AccountHidePeriod(account_id="ent_gone", hidden_on=date(2025, 8, 1)))
    await db_session.commit()

    assert await entries(db_session) == []


async def test_a_card_on_its_stored_day_enters_nowhere_and_the_next_account_is_read(
    db_session: AsyncSession,
) -> None:
    """A hand-kept card with money on it is a stated balance. Out since 1 August and known from the
    day it was created, the stored day of its creation held it, so it enters nowhere. The account
    after it is still read."""
    created = date(2025, 6, 1)
    db_session.add(
        _account(
            "ent_card",
            created,
            is_manual=True,
            balance_source="user",
            manual_account_kind="card",
            balance=50.0,
            hidden_by_user=True,
        )
    )
    await db_session.flush()
    db_session.add_all(
        [
            _account(
                "ent_after",
                date(2025, 6, 2),
                is_manual=True,
                balance_source="user",
                manual_account_kind="savings",
                balance_as_of=date(2024, 1, 1),
            ),
            AccountHidePeriod(account_id="ent_card", hidden_on=date(2025, 8, 1)),
            NetWorthSnapshot(snapshot_date=created, total_balance=150.0),
            NetWorthSnapshot(snapshot_date=date(2025, 8, 5), total_balance=100.0),
        ]
    )
    await db_session.commit()

    assert await entries(db_session) == [(date(2024, 1, 1), LEG_ACCOUNT)]


async def test_an_out_account_with_no_balance_enters_on_its_first_stored_day(
    db_session: AsyncSession,
) -> None:
    """The bank gave no balance (`absent`), so the stored days cannot be read without it: it enters
    on the first stored day from its creation day on, the creation day itself included, and not on
    one before it. The account after it is still read."""
    created = date(2025, 6, 1)
    db_session.add(_account("ent_absent", created, balance_source="absent", hidden_by_user=True))
    await db_session.flush()
    db_session.add_all(
        [
            _account(
                "ent_next",
                date(2025, 6, 2),
                is_manual=True,
                balance_source="user",
                manual_account_kind="savings",
                balance_as_of=date(2024, 1, 1),
            ),
            AccountHidePeriod(account_id="ent_absent", hidden_on=date(2025, 8, 1)),
            NetWorthSnapshot(snapshot_date=date(2025, 5, 20), total_balance=100.0),
            NetWorthSnapshot(snapshot_date=created, total_balance=100.0),
            NetWorthSnapshot(snapshot_date=date(2025, 7, 1), total_balance=100.0),
            NetWorthSnapshot(snapshot_date=date(2025, 8, 5), total_balance=100.0),
        ]
    )
    await db_session.commit()

    assert sorted(await entries(db_session)) == [
        (date(2024, 1, 1), LEG_ACCOUNT),
        (created, LEG_ACCOUNT),
    ]


async def test_assets_and_debts_enter_on_their_first_valuation(db_session: AsyncSession) -> None:
    """With no day stored, each on its own first valuation, a debt on the debt leg; one without a
    valuation, and an inactive one, on the day it was created."""
    db_session.add_all(
        [
            ManualAsset(
                id="ent_house",
                name="House",
                kind="property",
                current_value=2.0,
                currency="EUR",
                is_active=True,
                created_at=_noon(date(2025, 6, 1)),
            ),
            ManualAsset(
                id="ent_mortgage",
                name="Mortgage",
                kind="mortgage",
                current_value=1.0,
                currency="EUR",
                is_active=True,
                created_at=_noon(date(2025, 6, 2)),
            ),
            ManualAsset(
                id="ent_car",
                name="Car",
                kind="vehicle",
                current_value=1.0,
                currency="EUR",
                is_active=True,
                created_at=_noon(date(2025, 6, 3)),
            ),
            ManualAsset(
                id="ent_boat",
                name="Boat",
                kind="vehicle",
                current_value=1.0,
                currency="EUR",
                is_active=False,
                created_at=_noon(date(2025, 6, 4)),
            ),
        ]
    )
    await db_session.flush()

    def valuation(valuation_id: str, asset_id: str, day: date) -> ManualAssetValuation:
        return ManualAssetValuation(
            id=valuation_id, asset_id=asset_id, as_of=day, value=1.0, created_at=_noon(day)
        )

    db_session.add_all(
        [
            valuation("ent_v_house2", "ent_house", date(2021, 1, 1)),
            valuation("ent_v_house1", "ent_house", date(2020, 1, 15)),
            valuation("ent_v_mortgage", "ent_mortgage", date(2019, 7, 1)),
            valuation("ent_v_boat", "ent_boat", date(2017, 3, 1)),
        ]
    )
    await db_session.commit()

    assert sorted(await entries(db_session)) == [
        (date(2019, 7, 1), LEG_LIABILITY),
        (date(2020, 1, 15), LEG_ASSET),
        (date(2025, 6, 3), LEG_ASSET),
        (date(2025, 6, 4), LEG_ASSET),
    ]


async def test_investments_enter_on_their_own_first_dated_value(db_session: AsyncSession) -> None:
    """With no day stored, each fund on its own first snapshot, not its newer figure; one with no
    snapshot on the day its figure names; one with neither, and an inactive one, on the day it was
    created."""

    def fund(fund_id: str, created: date, **extra: Any) -> Investment:
        fields: dict[str, Any] = {
            "name": fund_id,
            "kind": "fund",
            "current_value": 1.0,
            "currency": "EUR",
            "is_active": True,
            "created_at": _noon(created),
        }
        fields.update(extra)
        return Investment(id=fund_id, **fields)

    db_session.add_all(
        [
            fund("ent_f1", date(2025, 6, 1), last_valued=datetime(2025, 5, 1, 12, 0)),
            fund("ent_f2", date(2025, 6, 2), last_valued=datetime(2025, 5, 2, 12, 0)),
            fund("ent_f3", date(2025, 6, 3), last_valued=datetime(2024, 4, 4, 12, 0)),
            fund("ent_f4", date(2025, 6, 4)),
            fund("ent_f5", date(2025, 6, 5), is_active=False),
        ]
    )
    await db_session.flush()

    def snapshot(snapshot_id: str, fund_id: str, day: date) -> InvestmentSnapshot:
        return InvestmentSnapshot(
            id=snapshot_id,
            investment_id=fund_id,
            snapshot_date=day,
            value_eur=1.0,
            created_at=_noon(day),
        )

    db_session.add_all(
        [
            snapshot("ent_s1b", "ent_f1", date(2021, 1, 1)),
            snapshot("ent_s1a", "ent_f1", date(2020, 3, 1)),
            snapshot("ent_s2", "ent_f2", date(2019, 5, 1)),
            snapshot("ent_s5", "ent_f5", date(2018, 1, 1)),
        ]
    )
    await db_session.commit()

    assert sorted(await entries(db_session)) == [
        (date(2019, 5, 1), LEG_INVESTMENT),
        (date(2020, 3, 1), LEG_INVESTMENT),
        (date(2024, 4, 4), LEG_INVESTMENT),
        (date(2025, 6, 4), LEG_INVESTMENT),
        (date(2025, 6, 5), LEG_INVESTMENT),
    ]


async def test_a_wallet_enters_on_the_day_it_was_created(db_session: AsyncSession) -> None:
    """A wallet has no dated value: with no day stored, active or not, it enters on its creation
    day."""

    def wallet(wallet_id: str, created: date, *, active: bool) -> CryptoWallet:
        return CryptoWallet(
            id=wallet_id,
            label=wallet_id,
            blockchain="BTC",
            address=f"addr-{wallet_id}",
            balance_native=0.5,
            balance_eur=10.0,
            is_active=active,
            created_at=_noon(created),
        )

    db_session.add_all(
        [
            wallet("ent_w_on", date(2025, 6, 1), active=True),
            wallet("ent_w_off", date(2025, 6, 2), active=False),
        ]
    )
    await db_session.commit()

    assert sorted(await entries(db_session)) == [
        (date(2025, 6, 1), LEG_CRYPTO),
        (date(2025, 6, 2), LEG_CRYPTO),
    ]
