"""`load_holdings` hands the walk exactly what the tables hold, field by field (#3036).

The net worth tests read its answer through `resolve`, a day's figure, so the weekly mutation run left
many of its edges alive: a day's bookings summed over two currencies, a pot's moves out of date
order, a move without its twin, the day after a one-day walk, a duplicate counted, the balance of a
hand-kept card, the order of two valuations of one day. Each test here reads the holdings
themselves, on one small ledger:

* the current account: on 10 January 10 and 5 EUR and 2 USD out; on 20 January 7 EUR whose twin is
  missing; on 5 February 3 EUR and 4 USD out, with a merged duplicate of the 4 USD beside it;
* two hand-kept pots, one in euros and one in dollars, and the moves the transfer pass made into
  them from a second account: kept in the pot's currency, or (older rows) by the row itself;
* a hand-kept card with money on it, and an account whose balance the bank did not give;
* a property valued twice on one day, a car without a valuation, a sold boat; a fund with three
  snapshots, two of one day; an active and a switched-off wallet.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.transaction import Transaction
from app.services.net_worth_history import (
    LEG_ACCOUNT,
    LEG_ASSET,
    LEG_CRYPTO,
    LEG_INVESTMENT,
    Holding,
    load_holdings,
)

pytestmark = pytest.mark.asyncio

_CREATED = datetime(2025, 1, 1, 12, 0)
_D0, _D1, _D2, _D3 = date(2026, 1, 5), date(2026, 1, 10), date(2026, 1, 20), date(2026, 2, 5)
_WALK_TO = date(2026, 1, 15)
_AFTER = date(2026, 1, 16)


def _account(account_id: str, balance: float, currency: str = "EUR", **extra: Any) -> Account:
    fields: dict[str, Any] = {
        "iban": f"XX00{account_id.upper()}",
        "name": account_id,
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "balance_source": "user",
        "created_at": _CREATED,
    }
    fields.update(extra)
    return Account(id=account_id, balance=balance, currency=currency, **fields)


def _txn(
    txn_id: str, account_id: str, day: date, amount: float, currency: str = "EUR", **extra: Any
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        **extra,
    )


async def _ledger(db: AsyncSession) -> None:
    db.add_all(
        [
            _account("lh_main", 1000.0, manual_account_kind="checking"),
            _account("lh_src", 500.0),
            _account("lh_card", 50.0, is_manual=True, manual_account_kind="card"),
            _account("lh_absent", 10.0, balance_source="absent"),
            _account("lh_pot_eur", 300.0, is_manual=True),
            _account("lh_pot_usd", 100.0, "USD", is_manual=True),
            _account("lh_linked", 3.0, is_manual=True, balance_source="provider"),
        ]
    )
    await db.flush()
    db.add_all(
        [
            _txn("lh_d1_a", "lh_main", _D1, -10.0),
            _txn("lh_d1_b", "lh_main", _D1, -5.0),
            _txn("lh_d1_usd", "lh_main", _D1, -2.0, "USD"),
            _txn("lh_d2_gone", "lh_main", _D2, -7.0),
            _txn("lh_d3_eur", "lh_main", _D3, -3.0),
            _txn("lh_d3_usd", "lh_main", _D3, -4.0, "USD"),
            # The pass's moves, from the second account into the pots.
            _txn(
                "lh_m0",
                "lh_src",
                _D0,
                -20.0,
                moved_manual_account_id="lh_pot_usd",
                moved_manual_minor_units=-2000,
            ),
            _txn("lh_m1", "lh_src", _D1, -10.0, moved_manual_account_id="lh_pot_eur"),
            _txn("lh_m2", "lh_src", _D3, -50.0, moved_manual_account_id="lh_pot_eur"),
            _txn("lh_m3", "lh_src", _D2, -6.0, moved_manual_account_id="lh_pot_eur"),
            _txn(
                "lh_m4",
                "lh_src",
                _D3,
                -5.0,
                moved_manual_account_id="lh_pot_usd",
                moved_manual_minor_units=-500,
            ),
            _txn("lh_m5", "lh_src", _D3, -1.0, "USD", moved_manual_account_id="lh_pot_eur"),
            _txn("lh_m6", "lh_src", _D3, -2.0, moved_manual_account_id="lh_pot_usd"),
        ]
    )
    await db.flush()
    db.add(_txn("lh_d3_dup", "lh_main", _D3, -99.0, "USD", duplicate_of_id="lh_d3_usd"))
    db.add(_txn("lh_d0_dup", "lh_main", _D0, -10.0, duplicate_of_id="lh_d1_a"))
    await db.flush()
    await db.execute(
        text("UPDATE transactions SET amount_minor = NULL WHERE id IN ('lh_d2_gone', 'lh_m3')")
    )
    db.add_all(
        [
            ManualAsset(
                id="lh_house",
                name="House",
                kind="property",
                current_value=2.0,
                currency="EUR",
                is_active=True,
                created_at=_CREATED,
            ),
            ManualAsset(
                id="lh_car",
                name="Car",
                kind="vehicle",
                current_value=1.0,
                currency="EUR",
                is_active=True,
                created_at=_CREATED,
            ),
            ManualAsset(
                id="lh_boat",
                name="Boat",
                kind="vehicle",
                current_value=1.0,
                currency="EUR",
                is_active=False,
                created_at=_CREATED,
                updated_at=datetime(2025, 3, 3, 12, 0),
            ),
            Investment(
                id="lh_fund",
                name="Fund",
                kind="fund",
                current_value=1.0,
                currency="EUR",
                is_active=True,
                created_at=_CREATED,
                last_valued=datetime(2025, 5, 1, 12, 0),
            ),
            CryptoWallet(
                id="lh_w_on",
                label="On",
                blockchain="BTC",
                address="addr-lh-on",
                balance_native=0.5,
                balance_eur=10.0,
                is_active=True,
                created_at=_CREATED,
            ),
            CryptoWallet(
                id="lh_w_off",
                label="Off",
                blockchain="BTC",
                address="addr-lh-off",
                balance_native=0.5,
                balance_eur=10.0,
                is_active=False,
                created_at=_CREATED,
                updated_at=datetime(2025, 4, 4, 12, 0),
            ),
        ]
    )
    await db.flush()
    # Inserted in an order neither the day nor the creation gives: the read orders them.
    db.add_all(
        [
            ManualAssetValuation(
                id="lh_v_new",
                asset_id="lh_house",
                as_of=date(2025, 6, 1),
                value=200.0,
                created_at=datetime(2025, 6, 2, 12, 0),
            ),
            ManualAssetValuation(
                id="lh_v_old",
                asset_id="lh_house",
                as_of=date(2025, 6, 1),
                value=100.0,
                created_at=datetime(2025, 6, 1, 12, 0),
            ),
            InvestmentSnapshot(
                id="lh_s1",
                investment_id="lh_fund",
                snapshot_date=date(2025, 4, 1),
                value_eur=10.0,
                created_at=datetime(2025, 5, 10, 12, 0),
            ),
            InvestmentSnapshot(
                id="lh_s2",
                investment_id="lh_fund",
                snapshot_date=date(2025, 5, 1),
                value_eur=30.0,
                created_at=datetime(2025, 5, 2, 12, 0),
            ),
            InvestmentSnapshot(
                id="lh_s3",
                investment_id="lh_fund",
                snapshot_date=date(2025, 5, 1),
                value_eur=20.0,
                created_at=datetime(2025, 5, 1, 12, 0),
            ),
        ]
    )
    await db.commit()


def _accounts(holdings: tuple[Holding, ...]) -> dict[int | None, Holding]:
    """The account holdings by their balance, which is unique on this ledger (None at most once)."""
    by_balance = {h.balance: h for h in holdings if h.leg == LEG_ACCOUNT}
    assert len(by_balance) == sum(1 for h in holdings if h.leg == LEG_ACCOUNT)
    return by_balance


def _key(move: tuple[date, int | None, str]) -> tuple[date, str, int]:
    return (move[0], move[2], 0 if move[1] is None else move[1])


def _same_moves(moves: tuple[tuple[date, int | None, str], ...], expected: list[Any]) -> None:
    """The moves as a multiset, oldest first: the walk bisects on the day."""
    assert [m[0] for m in moves] == sorted(m[0] for m in moves), "oldest first"
    assert sorted(moves, key=_key) == sorted(expected, key=_key)


async def test_the_full_walk_reads_each_days_bookings_per_currency(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)
    accounts = _accounts(await load_holdings(db_session))
    main = accounts[100000]
    _same_moves(
        main.moves,
        [
            (_D1, -1500, "EUR"),
            (_D1, -200, "USD"),
            (_D2, None, "EUR"),
            (_D3, -300, "EUR"),
            (_D3, -400, "USD"),
        ],
    )
    pot_eur, pot_usd = accounts[30000], accounts[10000]
    assert pot_usd.currency == "USD"
    _same_moves(
        pot_eur.moved_in,
        [(_D1, 1000, "EUR"), (_D2, None, "EUR"), (_D3, 5000, "EUR"), (_D3, 100, "USD")],
    )
    _same_moves(pot_usd.moved_in, [(_D0, 2000, "USD"), (_D3, 500, "USD"), (_D3, 200, "EUR")])
    for holding in accounts.values():
        assert holding.active is True
        assert holding.out == ()
        assert holding.booked_from is None


async def test_a_one_day_walk_sums_what_came_after_per_currency(db_session: AsyncSession) -> None:
    """Dated the day after the day asked; the 7 EUR without its twin withholds the euros, the
    duplicate of the 4 USD is no booking, and a pot's moves are summed per pot and currency."""
    await _ledger(db_session)
    accounts = _accounts(await load_holdings(db_session, walk_to=_WALK_TO))
    main = accounts[100000]
    _same_moves(main.moves, [(_AFTER, None, "EUR"), (_AFTER, -400, "USD")])
    assert main.booked_from == _D1
    _same_moves(accounts[30000].moved_in, [(_AFTER, None, "EUR"), (_AFTER, 100, "USD")])
    _same_moves(accounts[10000].moved_in, [(_AFTER, 500, "USD"), (_AFTER, 200, "EUR")])


async def test_a_hand_kept_card_counts_its_balance_and_an_absent_one_none(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)
    accounts = _accounts(await load_holdings(db_session))
    assert 5000 in accounts, "a hand-kept card with money on it is the reader's figure"
    assert 1000 not in accounts and None in accounts, "a balance the bank did not give is withheld"


async def test_the_components_beside_the_accounts(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    holdings = await load_holdings(db_session)
    assets = [h for h in holdings if h.leg == LEG_ASSET]
    assert sorted(h.observed for h in assets) == [
        (),
        ((date(2025, 6, 1), 10000), (date(2025, 6, 1), 20000)),
    ]
    assert all(h.active is True and h.changed is None for h in assets)
    (fund,) = [h for h in holdings if h.leg == LEG_INVESTMENT]
    assert fund.active is True and fund.changed is None
    assert fund.observed == (
        (date(2025, 4, 1), 1000),
        (date(2025, 5, 1), 2000),
        (date(2025, 5, 1), 3000),
    )
    (wallet,) = [h for h in holdings if h.leg == LEG_CRYPTO]
    assert wallet.active is True and wallet.changed is None


async def test_switched_off_components_carry_the_day_they_changed(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    holdings = await load_holdings(db_session, switched_off=True)
    off = sorted(
        (h.leg, h.changed) for h in holdings if h.leg in (LEG_ASSET, LEG_CRYPTO) and not h.active
    )
    assert off == [(LEG_ASSET, date(2025, 3, 3)), (LEG_CRYPTO, date(2025, 4, 4))]


async def test_created_after_keeps_only_what_came_after_that_day(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    db_session.add(_account("lh_late", 7.0, created_at=datetime(2025, 1, 2, 12, 0)))
    await db_session.commit()
    holdings = await load_holdings(db_session, created_after=_CREATED.date())
    assert [(h.leg, h.balance) for h in holdings] == [(LEG_ACCOUNT, 700)]


async def test_a_hand_kept_balance_is_stated_from_its_first_day_unless_its_bank_is_linked(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)
    accounts = _accounts(await load_holdings(db_session))
    assert accounts[30000].stated_from == _CREATED.date()
    assert accounts[300].stated_from is None, "a pot whose own bank was linked since"
    assert accounts[300].moved_in == ()


async def test_every_row_read_keeps_whether_it_counts_and_its_closing_day(
    db_session: AsyncSession,
) -> None:
    """Read with `active_only` off, as the entry marker does: a closed account counts on no day
    after its closing day and carries that day; a hidden one carries none, being out of every
    total whether closed or not."""
    await _ledger(db_session)
    closed_on = date(2026, 1, 31)
    db_session.add_all(
        [
            _account("lh_closed", 4.0, closed_on=closed_on),
            _account("lh_hidden", 6.0, hidden_by_user=True, closed_on=closed_on),
        ]
    )
    await db_session.commit()
    accounts = _accounts(await load_holdings(db_session, active_only=False))
    assert (accounts[400].active, accounts[400].closed_on) == (False, closed_on)
    assert (accounts[600].active, accounts[600].closed_on) == (False, None)
    assert (accounts[100000].active, accounts[100000].closed_on) == (True, None)
