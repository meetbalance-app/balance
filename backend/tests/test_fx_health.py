"""The global FX-estimate condition, and the two paths that must refuse it (#166).

`fx.to_eur` values a currency with no loaded rate 1:1, as if it were EUR. Per-figure
disclosure covers 6 of the 45 surfaces that can hit that, so the app states the condition
ONCE, globally, instead — and the two paths that would make it PERMANENT refuse outright,
following `crypto_service.sync_wallet`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.figure_trace import FLAG_STALE_FX_RATE
from app.services import fx
from app.services.fx_health import currencies_valued_without_a_rate


def _wallet(code: str, *, active: bool = True) -> CryptoWallet:
    """A wallet the sync valued this morning, as it does at whatever price is on file."""
    return CryptoWallet(
        id=f"w_{code.lower()}", label=f"{code} savings", blockchain=code,
        address=f"addr-{code.lower()}-0001", balance_native=0.5, balance_eur=30000.0, is_active=active,
        last_synced_at=datetime.utcnow(),
    )


def _coin_price(code: str, *, days_old: int) -> ExchangeRate:
    return ExchangeRate(
        currency=code, rate=60000.0, source="coingecko",
        updated_at=datetime.utcnow() - timedelta(days=days_old),
    )


def _flagged(body: dict[str, object]) -> list[str]:
    """The traces of a response that declare a stale rate."""
    return sorted(
        key for key, trace in body.items()
        if key.endswith("_trace") and isinstance(trace, dict)
        and FLAG_STALE_FX_RATE in trace.get("flags", [])
    )


@pytest.mark.asyncio
async def test_a_stale_coin_price_on_an_active_wallet_is_stale(db_session: AsyncSession) -> None:
    """#1984. A wallet is valued at CoinGecko's price, and a price that stopped arriving ages like a
    rate: ten days old, it is stale. The held set left coins out, so it never was, and net worth
    folded a ten-day-old bitcoin price with nothing said. A coin is no currency a figure in the
    base folds, so the currencies' set stays without it."""
    db_session.add(_wallet("BTC"))
    db_session.add(_coin_price("BTC", days_old=10))
    db_session.add(_coin_price("ETH", days_old=10))  # no wallet holds it: no figure folds it
    await db_session.commit()

    assert await fx.stale_currencies(db_session, coins=True) == {"BTC"}
    assert await fx.stale_currencies(db_session) == set()


@pytest.mark.asyncio
async def test_an_inactive_wallet_ages_no_price(db_session: AsyncSession) -> None:
    """An inactive wallet counts toward no net worth, so its coin's old price warns about nothing."""
    db_session.add(_wallet("BTC", active=False))
    db_session.add(_coin_price("BTC", days_old=10))
    await db_session.commit()

    assert await fx.stale_currencies(db_session, coins=True) == set()


@pytest.mark.asyncio
async def test_net_worth_says_its_coin_price_is_stale(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The figure the stale price reaches: net worth declares `stale_fx_rate` (#1984), and it alone.
    Income, the cash figures, Safe to spend and the budget board fold no wallet, and on the one
    shared set they all said a rate they used was old."""
    db_session.add(_wallet("BTC"))
    db_session.add(_coin_price("BTC", days_old=10))
    await db_session.commit()

    assert _flagged((await client.get("/api/v1/dashboard/summary")).json()) == ["net_worth_trace"]
    assert _flagged((await client.get("/api/v1/dashboard/safe-to-spend")).json()) == []
    board = await client.get("/api/v1/budgets/envelopes")
    assert board.status_code == 200, board.text
    assert _flagged(board.json()) == []


@pytest.mark.asyncio
async def test_eur_only_install_reports_nothing(db_session: AsyncSession) -> None:
    """The common case must be silent — no notice, no footer line, no refusal."""
    db_session.add(
        Account(id="eur_1", iban="NL01TEST0000000001", name="EUR", balance=10.0, currency="EUR", is_active=True)
    )
    await db_session.flush()

    assert await currencies_valued_without_a_rate(db_session) == set()


@pytest.mark.asyncio
async def test_a_held_currency_without_a_rate_is_reported(db_session: AsyncSession) -> None:
    """This is the condition: money is held in a currency with no rate, so its value is withheld."""
    db_session.add(
        Account(id="usd_1", iban="NL02TEST0000000002", name="USD", balance=10.0, currency="USD", is_active=True)
    )
    await db_session.flush()

    assert await currencies_valued_without_a_rate(db_session) == {"USD"}


@pytest.mark.asyncio
async def test_a_held_currency_WITH_a_rate_is_not_reported(db_session: AsyncSession) -> None:
    """The guard against crying wolf: a loaded rate means the value is real, not an estimate."""
    db_session.add(
        Account(id="usd_2", iban="NL03TEST0000000003", name="USD", balance=10.0, currency="USD", is_active=True)
    )
    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25"))
    await db_session.flush()

    assert await currencies_valued_without_a_rate(db_session) == set()


@pytest.mark.asyncio
async def test_close_month_refuses_rather_than_carrying_an_estimate(db_session: AsyncSession) -> None:
    """The persisted path. A flag on a response cannot reach next month's opening balance.

    The dollars are SPENT in a budgeted envelope of the month being closed: since #1626 the refusal
    covers what the close folds, and a held currency elsewhere no longer reaches it
    (`test_a_currency_the_ecb_never_publishes.py`).
    """
    from app.services.budget_envelopes import close_month, record_month_plan

    db_session.add(
        Account(id="usd_3", iban="NL04TEST0000000004", name="USD", balance=10.0, currency="USD", is_active=True)
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="usd_3_groceries", account_id="usd_3", booking_date=date(2026, 1, 12),
                    value_date=date(2026, 1, 12), amount=-25.0, currency="USD",
                    category_id="cat_groceries")
    )
    await db_session.flush()
    # January's rows, as its recording writes them: the close goes through the rows a month holds,
    # and a month holding none carries nothing to refuse (#1655).
    await record_month_plan(db_session, "2026-01")

    with pytest.raises(ValueError, match="month not closed"):
        await close_month(db_session, month_key="2026-01", carry_deficit=False)


@pytest.mark.asyncio
async def test_the_snapshot_is_skipped_rather_than_written_at_a_guessed_rate(
    db_session: AsyncSession,
) -> None:
    """The OTHER persisted path, and the one that becomes history.

    Her ruling of 13 August, and the reason she gives is the one that matters: a wrong figure on
    screen is gone at the next render; a wrong figure in a snapshot is permanent. It becomes a
    point on Vermogensontwikkeling, and nothing about that point says a rate was missing when it
    was written — the card would show a dash for TODAY and a smooth line across the day it went
    wrong. A gap in a series is readable; an invented point is not.

    `record_net_worth_snapshot` has refused since #255 and the month-close refusal beside it
    was tested; this one was not. So the behaviour she asked for existed and nothing held it in
    place, which is the shape of every defect this programme has found.
    """
    from app.models.net_worth_snapshot import NetWorthSnapshot
    from app.services.sync_service import record_net_worth_snapshot

    db_session.add(
        Account(
            id="chf_1", iban="NL05TEST0000000005", name="CHF", balance=1000.0,
            currency="CHF", is_active=True,
        )
    )
    await db_session.flush()
    assert await currencies_valued_without_a_rate(db_session) == {"CHF"}

    await record_net_worth_snapshot(db_session)
    await db_session.commit()

    rows = (await db_session.execute(select(NetWorthSnapshot))).scalars().all()
    assert rows == [], "a snapshot was written while a held currency had no rate"


@pytest.mark.asyncio
async def test_the_snapshot_IS_written_once_every_held_currency_has_a_rate(
    db_session: AsyncSession,
) -> None:
    """The other half, so the test above cannot pass by the writer being broken outright."""
    from app.models.net_worth_snapshot import NetWorthSnapshot
    from app.services.sync_service import record_net_worth_snapshot

    db_session.add(
        Account(
            id="chf_2", iban="NL06TEST0000000006", name="CHF", balance=1000.0,
            currency="CHF", is_active=True,
        )
    )
    # The inverse of a quote the ECB could publish (0.8 francs to the euro): net worth converts at
    # the quote (#1849), and a rate that is the inverse of none has no figure.
    db_session.add(ExchangeRate(currency="CHF", rate=1.25))
    await db_session.flush()
    assert await currencies_valued_without_a_rate(db_session) == set()

    await record_net_worth_snapshot(db_session)
    await db_session.commit()

    rows = (await db_session.execute(select(NetWorthSnapshot))).scalars().all()
    assert len(rows) == 1, "the day was skipped even though every rate was there"


@pytest.mark.parametrize("code", ["EU", "E1", "€", "   ", "E U"])
@pytest.mark.asyncio
async def test_a_currency_that_is_not_three_capitals_is_refused(
    client: AsyncClient, code: str
) -> None:
    """Not the list of rated currencies — her ruling of 13 August.

    `max_length=3` alone let every one of these through, and each would have reached `to_eur` as
    a code with no rate. A lower-case "eur" left this list on 1 October 2026: the owner's decision
    on #1886 takes it and stores it as "EUR", so it reaches no dict lookup in lower case either
    (`test_currency_entry.py`). The ISO 4217 list it now meets is not a list of rates: AED, below,
    is on it.
    """
    resp = await client.post(
        "/api/v1/assets",
        json={"name": "Test", "kind": "property", "current_value": 100.0, "currency": code},
    )
    assert resp.status_code == 422, f"{code!r} was accepted"


@pytest.mark.asyncio
async def test_a_real_currency_WITHOUT_a_rate_is_still_accepted(client: AsyncClient) -> None:
    """The other side of the line, and the reason this is a shape check and not a whitelist.

    AED is a real currency with no ECB rate. Refusing the row would lose the holding over a rate
    that may load tomorrow; accepting it yields a dash on the total with the currency named
    beside it, which is what the reader can act on. What a MACHINE delivers is tolerated; what a
    person CHOOSES is restricted to the codes that have a rate — that half lives in the one
    currency dropdown in the app, not here.
    """
    resp = await client.post(
        "/api/v1/assets",
        json={"name": "Dubai flat", "kind": "property", "current_value": 100.0, "currency": "AED"},
    )
    assert resp.status_code in (200, 201), resp.text
    assert resp.json()["currency"] == "AED"


@pytest.mark.asyncio
async def test_what_blocks_the_snapshot_can_always_be_lifted_by_the_refresh(
    db_session: AsyncSession,
) -> None:
    """THE INVARIANT (#272): the set that BLOCKS must be a subset of the set that ARMS.

    Two functions decided independently whether this install has foreign currency. The one that
    blocked the nightly net-worth snapshot scanned four tables and filtered nothing; the one that
    armed the daily rate refresh scanned three and filtered two of them to active rows. When they
    diverged, nothing reconciled them: the currency blocked forever, the refresh never ran, and
    the only sign was one warning a night.

    The three rows below are exactly the divergences, and each of them used to block without
    arming. Asserting the subset relation is what keeps a future filter from re-opening the gap on
    one side only — which is how it opened the first time.
    """
    from app.models.investment import Investment
    from app.models.manual_asset import ManualAsset
    from app.services.fx_health import foreign_currencies_held, has_foreign_currency

    # (1) A foreign-currency transaction on a EUR account. The old armer never looked at
    #     transactions at all, so one purchase abroad blocked the snapshot from that day on.
    db_session.add(
        Account(id="eur", iban="NL00FXH00000000001", name="EUR", balance=100.0,
                currency="EUR", is_active=True)
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="usd_buy", account_id="eur", booking_date=date(2026, 6, 1),
                    value_date=date(2026, 6, 1), amount=-40.0, currency="USD",
                    counterparty_name="Bookshop abroad", is_internal_transfer=False)
    )
    # (2) A closed foreign account and (3) an inactive foreign manual asset: still held, still in
    #     the blocking set, and both filtered out of the old armer by `is_active`.
    db_session.add(
        Account(id="gbp_closed", iban="NL00FXH00000000002", name="Closed GBP", balance=0.0,
                currency="GBP", is_active=False)
    )
    db_session.add(
        ManualAsset(id="ma_off", name="Old bond", current_value=500.0, currency="JPY",
                    is_active=False)
    )
    db_session.add(Investment(id="inv_chf", name="CH fund", kind="etf", current_value=10.0,
                              currency="CHF", is_active=True))
    await db_session.commit()

    blocked = await currencies_valued_without_a_rate(db_session)
    armed = await foreign_currencies_held(db_session)

    assert blocked <= armed, "a block nothing can lift is a block that never lifts"
    assert {"USD", "GBP", "JPY", "CHF"} <= blocked, "all four have no rate loaded here"
    assert await has_foreign_currency(db_session) is True
