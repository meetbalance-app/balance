"""A crypto wallet's value is in the installation's base, everywhere it is read (#1849, #1850).

The review of stop 2 found one column with two meanings. `crypto_service.sync_wallet` stored the
coins at CoinGecko's euro price (`fx.to_eur`), while the column's twin is declared in the BASE
(`money_minor_triggers`), net worth added that twin as the base without converting it, the API sent
it as `balance_base`, and the report's statement of net worth read the same twin as euro cents and
converted it. On a dollar installation the dashboard counted euros as dollars and the report
disagreed with it; on a yen one the twin was written on the yen's grid and read back as cents.

ONE MEANING NOW: the base. A sync values the coins in the base, the coins times their price in
euros times the base's ECB quote, exact to the end and rounded once (ADR-0045). The dashboard, the
nightly snapshot, the report and the API read that one figure. Run with EUR, USD and JPY as the
base: a euro installation's figures are the ones it had, but for one cent where the old trigger
rounded twice (the parity below).

0.12345678 BTC at EUR 58,123.45 is EUR 7,175.7339794910: EUR 7,175.73. At 1.25 dollars to the
euro it is USD 8,969.66747..., USD 8,969.67 rounded once, where rounding the euros first gives
8,969.66. At 160 yen it is JPY 1,148,117.
"""

from __future__ import annotations

import random
import sqlite3
from unittest.mock import AsyncMock, Mock, patch

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.app_setting import AppSetting
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.money_minor_triggers import minor_sql
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import fx, fx_health
from app.services.crypto_service import sync_wallet
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio

_QUOTES = {"USD": "1.25", "JPY": "160"}
_PRICE = 58123.45
_SATOSHI = 12_345_678
#: The wallet in each base, rounded once.
_VALUE = {"EUR": 7175.73, "USD": 8969.67, "JPY": 1148117.0}
#: The euro twin the triggers write for a float `:v` (their own SQL).
_OLD_TWIN = "SELECT " + minor_sql(":v", "'EUR'")


@pytest_asyncio.fixture(params=["EUR", "USD", "JPY"])
async def base(request: pytest.FixtureRequest, db_session: AsyncSession) -> str:
    """The installation's base, its row committed, with the ECB's quotes and CoinGecko's prices
    as a refresh writes them."""
    db_session.add(AppSetting(key="BASE_CURRENCY", value=request.param))
    db_session.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    db_session.add_all([
        ExchangeRate(currency="BTC", rate=_PRICE, source="coingecko"),
        ExchangeRate(currency="ETH", rate=2345.67, source="coingecko"),
    ])
    await db_session.commit()
    return str(request.param)


async def _sync(db: AsyncSession, wallet: CryptoWallet, satoshi: int) -> None:
    """`sync_wallet` with the chain answering `satoshi` and CoinGecko answering nothing new."""
    answer = Mock()
    answer.json.return_value = {"chain_stats": {"funded_txo_sum": satoshi, "spent_txo_sum": 0}}
    answer.raise_for_status = Mock()
    with (
        patch("app.services.crypto_service.httpx.AsyncClient") as client_class,
        patch("app.services.crypto_service.refresh_crypto_rates", new_callable=AsyncMock) as refresh,
    ):
        client = AsyncMock()
        client.__aenter__.return_value = client
        client.get = AsyncMock(return_value=answer)
        client_class.return_value = client
        refresh.return_value = {}
        await sync_wallet(wallet, db)


def _wallet() -> CryptoWallet:
    return CryptoWallet(
        id="cw_base", label="Cold", blockchain="BTC", address="1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna"
    )


async def test_a_sync_values_the_wallet_in_the_base(db_session: AsyncSession, base: str) -> None:
    wallet = _wallet()
    db_session.add(wallet)
    await db_session.commit()

    await _sync(db_session, wallet, _SATOSHI)

    assert wallet.last_error is None
    assert (wallet.balance_native, wallet.balance_eur) == (0.12345678, _VALUE[base])
    assert wallet.balance_eur_minor == round(_VALUE[base] * (1 if base == "JPY" else 100))


async def test_the_dashboard_the_snapshot_the_report_and_the_api_agree(
    client: AsyncClient, db_session: AsyncSession, base: str
) -> None:
    wallet = _wallet()
    db_session.add(wallet)
    await db_session.commit()
    await _sync(db_session, wallet, _SATOSHI)

    summary = (await client.get("/api/v1/dashboard/summary")).json()
    wallets = (await client.get("/api/v1/crypto/wallets")).json()
    # The running month: its statement is today's, as the dashboard is (RPT-6, #2825).
    today = today_local()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="balance_statement", from_date=today.replace(day=1),
        to_date=today, dimensions=["line"], metrics=["amount"], merged_filters={"compare_to": "none"},
    )
    report = {(row["group"], row["label"]): row["amount"] for row in rows}
    from app.services.sync_service import record_net_worth_snapshot

    await record_net_worth_snapshot(db_session)
    await db_session.commit()
    snapshot = (await db_session.execute(select(NetWorthSnapshot.total_balance))).scalar_one()

    assert {
        "dashboard": summary["net_worth"],
        "snapshot": snapshot,
        "report": report[("asset", "Crypto")],
        "report assets": report[("asset", "Total assets")],
        "report net worth": report[("result", "Net worth")],
        "api": wallets[0]["balance_base"],
    } == dict.fromkeys(
        ["dashboard", "snapshot", "report", "report assets", "report net worth", "api"], _VALUE[base]
    )
    assert summary["base_currency"] == wallets[0]["base_currency"] == base


async def _a_dollar_wallet_without_the_quote(db: AsyncSession) -> CryptoWallet:
    """A dollar base with the coin prices but not the dollar's quote, the state of a new American
    installation before its first ECB refresh, and a wallet holding a last value."""
    db.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    db.add(ExchangeRate(currency="BTC", rate=_PRICE, source="coingecko"))
    db.add(ExchangeRate(currency="ETH", rate=2345.67, source="coingecko"))
    wallet = _wallet()
    wallet.balance_native, wallet.balance_eur = 0.1, 6000.0
    db.add(wallet)
    await db.commit()
    return wallet


async def test_a_base_without_a_quote_keeps_the_last_value(db_session: AsyncSession) -> None:
    """A dollar base whose quote no ECB fetch can bring: the coins cannot be valued in the base, so
    the sync keeps the wallet's last value and says why, as it does for a missing coin price,
    rather than storing euros under the base's name."""
    wallet = await _a_dollar_wallet_without_the_quote(db_session)

    with patch.object(fx, "refresh_rates", AsyncMock(side_effect=fx.FxRefreshError("unreachable"))):
        await _sync(db_session, wallet, _SATOSHI)

    assert (wallet.balance_native, wallet.balance_eur) == (0.1, 6000.0)
    assert wallet.last_error is not None and "USD" in wallet.last_error


async def test_a_sync_without_the_bases_quote_fetches_it_once(db_session: AsyncSession) -> None:
    """The review of #1849: the first sync on a new dollar installation came before the first daily
    ECB refresh, so it failed until the next morning, however often it was pressed. The sync fetches
    the ECB's rates once when the base's quote is missing, as it fetches the coin prices."""
    wallet = await _a_dollar_wallet_without_the_quote(db_session)

    async def ecb_answers(db: AsyncSession) -> int:
        db.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
        await db.commit()
        return 1

    with patch.object(fx, "refresh_rates", AsyncMock(side_effect=ecb_answers)) as refresh:
        await _sync(db_session, wallet, _SATOSHI)

    assert wallet.last_error is None
    assert (wallet.balance_native, wallet.balance_eur) == (0.12345678, _VALUE["USD"])
    assert refresh.await_count == 1


@pytest.mark.parametrize(
    ("base_currency", "active", "needed"),
    [
        # A euro base values a wallet at the coin price alone: nothing to fetch, as before.
        ("EUR", True, set()),
        # Another base values it at the base's ECB quote too, so the wallet needs that rate.
        ("USD", True, {"USD"}),
        # A wallet that is not synced needs nothing.
        ("USD", False, set()),
    ],
)
async def test_a_wallet_alone_arms_the_daily_rate_refresh(
    db_session: AsyncSession, base_currency: str, active: bool, needed: set[str]
) -> None:
    """The review of #1849: a dollar installation whose only holding is a wallet never armed the
    daily ECB refresh, because the set that arms it (`fx_health.foreign_currencies_held`) read no
    wallet. No dollar quote ever arrived, so every sync refused, or one pressed refresh valued the
    wallet on that day's quote for good, with no notice that it aged."""
    db_session.add(AppSetting(key="BASE_CURRENCY", value=base_currency))
    wallet = _wallet()
    wallet.is_active = active
    db_session.add(wallet)
    await db_session.commit()

    assert await fx_health.foreign_currencies_held(db_session) == needed
    assert await fx_health.has_foreign_currency(db_session) is bool(needed)


async def test_a_euro_installation_stores_the_twin_it_stored_before(db_session: AsyncSession) -> None:
    """THE PARITY. On a euro base the sync stored the coins times the price as a float, and the
    twin was that float's cents as the trigger rounds them; net worth and the report read the twin.
    The sync now stores the exact product rounded once to the cent. Over a seeded sample of
    balances and prices below EUR 10 million, and a few halves of a cent, the twin is the same
    integer, so what a euro installation shows does not move. The sample held before the change too.

    ONE EXCEPTION, AND IT IS THE OLD FIGURE THAT WAS WRONG (the review of #1849): the trigger
    rounds twice, to six places of a cent and then to the cent, so a product whose cent fraction
    lies in [0.4999995, 0.5) went up where it rounds down. 0.04999989 BTC at EUR 50,000.01 is
    EUR 2,499.9949999989: the old twin was 250000, the new one 249999, one cent less on the
    dashboard, the snapshot and the report, and the figure rounded once as ADR-0045 asks.
    A random sample lands in that window about once in ten thousand, so the case is written out."""
    rng = random.Random(1849)  # noqa: S311 — non-crypto: a seeded sample of amounts
    cases = [(rng.randrange(10**10), rng.randrange(10**7) / 100) for _ in range(150)]
    cases += [(50_000_000, 0.01), (150_000_000, 0.01), (1, 0.5), (12_345_678, 0.05)]
    #: (satoshi, price, the old twin, the new twin): rounded twice, rounded once.
    rounded_twice = [(4_999_989, 50000.01, 250000, 249999)]
    trigger = sqlite3.connect(":memory:")
    db_session.add(AppSetting(key="BASE_CURRENCY", value="EUR"))
    db_session.add(ExchangeRate(currency="ETH", rate=2345.67, source="coingecko"))
    price_row = ExchangeRate(currency="BTC", rate=1.0, source="coingecko")
    wallet = _wallet()
    db_session.add_all([price_row, wallet])
    await db_session.commit()
    moved = {(satoshi, price): (old, new) for satoshi, price, old, new in rounded_twice}
    different = []
    for satoshi, price in cases + list(moved):
        # The old sync's float, and the twin the trigger wrote for it.
        old_float = (satoshi / 1e8) * price
        (old_twin,) = trigger.execute(_OLD_TWIN, {"v": old_float}).fetchone()
        price_row.rate = price
        await db_session.commit()
        await _sync(db_session, wallet, satoshi)
        expected = moved.get((satoshi, price), (old_twin, old_twin))
        if wallet.last_error is not None or (old_twin, wallet.balance_eur_minor) != expected:
            different.append((satoshi, price, old_twin, wallet.balance_eur_minor))
    assert different == []
