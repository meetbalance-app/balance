"""Crypto-wallet synchronisation via public blockchain APIs (K1).

Blockchain APIs (no API key required, unless Etherscan quota is needed):
- Bitcoin  : blockstream.info
- Ethereum : etherscan.io (API key optional for higher limits)

Exchange rate BTC/ETH → EUR : CoinGecko free tier (no key needed).
The rates are stored in the existing `exchange_rates` table via `fx.py`.
"""
from __future__ import annotations

import contextlib
import logging
from decimal import Decimal
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.money import Unrounded, decimal_from_json, to_float_for_unconverted
from app.core.redaction import redact_sensitive_text
from app.core.timezone import now_utc
from app.models.crypto_wallet import CryptoWallet
from app.services import fx

logger = logging.getLogger(__name__)

_HTTP_TIMEOUT = 15.0
_COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
_BLOCKSTREAM_URL = "https://blockstream.info/api/address/{address}"
_ETHERSCAN_URL = "https://api.etherscan.io/api"


def _coingecko_prices(data: dict[str, Any]) -> dict[str, Decimal]:
    """BTC and ETH in EUR per coin as CoinGecko's answer writes them, exactly (#1848).

    A price is a rate, and a rate is kept as the digits that were published (ADR-0045): the answer
    is parsed with `parse_float=Decimal`, so no float sits between it and the figure. A price that
    is no finite number raises (`ValueError`, `TypeError`), as a missing one does (`KeyError`).
    """
    prices: dict[str, Decimal] = {}
    if "bitcoin" in data:
        prices["BTC"] = decimal_from_json(data["bitcoin"]["eur"])
    if "ethereum" in data:
        prices["ETH"] = decimal_from_json(data["ethereum"]["eur"])
    return prices


async def _fetch_coingecko_rates() -> dict[str, Decimal]:
    """Fetch BTC and ETH prices from CoinGecko (EUR per 1 coin), exactly (`_coingecko_prices`).

    A NaN, an infinite price or one past what a float holds is refused, as a price that is no
    number is: `exchange_rates.rate` is a Float column until #1852. On an error an empty dict is
    returned so that the existing rates in the DB are preserved.
    """
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(
                _COINGECKO_URL,
                params={"ids": "bitcoin,ethereum", "vs_currencies": "eur"},
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json(parse_float=Decimal)
        prices = _coingecko_prices(data)
        for price in prices.values():
            to_float_for_unconverted(price)
        return prices
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        logger.warning("CoinGecko rate fetch failed: %s", exc)
        return {}


async def refresh_crypto_rates(db: AsyncSession) -> dict[str, Decimal]:
    """Refresh BTC/ETH exchange rates and store them in the exchange_rates table, each price as
    the float its column holds. Returns {coin: euros per coin} (possibly empty on error).
    """
    from app.models.exchange_rate import ExchangeRate

    rates = await _fetch_coingecko_rates()
    for currency, price in rates.items():
        eur_per_unit = to_float_for_unconverted(price)
        existing = await db.get(ExchangeRate, currency.upper())
        if existing is None:
            db.add(
                ExchangeRate(
                    currency=currency.upper(),
                    rate=eur_per_unit,
                    source="coingecko",
                )
            )
        else:
            existing.rate = eur_per_unit
            existing.source = "coingecko"
    if rates:
        await db.commit()
    return rates


async def _get_btc_quantity(address: str) -> float:
    """Fetch the BTC balance via blockstream.info. Returns the coins held in BTC (not satoshi).

    Single source (the blockchain.info fallback was dropped to reduce the external-API surface
    — a transient failure just means the wallet syncs on the next cycle). Raises ValueError with
    a descriptive message on error.
    """
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(_BLOCKSTREAM_URL.format(address=address))
            resp.raise_for_status()
            data = resp.json()
        chain = data.get("chain_stats", {})
        funded = int(chain.get("funded_txo_sum", 0))
        spent = int(chain.get("spent_txo_sum", 0))
        return (funded - spent) / 1e8
    except Exception as exc:
        raise ValueError(f"Failed to fetch BTC balance from blockstream.info: {exc}") from exc


async def _get_eth_quantity(address: str) -> float:
    """Fetch the ETH balance via Etherscan.

    Returns the coins held in ETH (not Wei).
    On an error a ValueError is raised.
    """
    settings = get_settings()
    params: dict[str, str] = {
        "module": "account",
        "action": "balance",
        "address": address,
        "tag": "latest",
    }
    if settings.ETHERSCAN_API_KEY:
        params["apikey"] = settings.ETHERSCAN_API_KEY
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(_ETHERSCAN_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
        if data.get("status") != "1":
            raise ValueError(f"Etherscan error: {data.get('message', 'unknown')}")
        return int(data["result"]) / 1e18
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Failed to fetch ETH balance: {exc}") from exc


async def sync_wallet(wallet: CryptoWallet, db: AsyncSession) -> None:
    """Synchronise one wallet: fetch the balance and value it in the installation's base.

    IN THE BASE, NOT IN EUROS (#1849, #1850). `balance_eur` keeps its name until #1852, but its
    twin is a base column (`money_minor_triggers`) that every reader reads in the base. The value is
    the coins times CoinGecko's price in euros times the base's ECB quote (the euro's is 1), exact
    to the end and rounded once (ADR-0045).

    On an error `last_error` is updated but the exception is not
    propagated (same pattern as EB sync: error per wallet → log + continue).
    """
    prices = await fx.load_coin_prices(db)
    # Make sure CoinGecko rates are present; refresh if they are missing.
    if "BTC" not in prices or "ETH" not in prices:
        await refresh_crypto_rates(db)
        prices = await fx.load_coin_prices(db)

    try:
        if wallet.blockchain == "BTC":
            balance_native = await _get_btc_quantity(wallet.address)
        elif wallet.blockchain == "ETH":
            balance_native = await _get_eth_quantity(wallet.address)
        else:
            raise ValueError(f"Unknown blockchain: {wallet.blockchain!r}")

        # Refuse to value the coin 1:1 as EUR when its rate is missing (CoinGecko unavailable or
        # rate-limited, no rate stored yet): raise so the handler below records last_error and
        # keeps the last-known balance, the contract fx.refresh_rates keeps for ECB.
        price = prices.get(wallet.blockchain.upper())
        if price is None:
            raise ValueError(
                f"No EUR rate for {wallet.blockchain} (CoinGecko unavailable); "
                "balance not converted — keeping last-known value"
            )
        # The same refusal for the base (#1849): storing euros would put them under its name. The
        # quote is fetched here once when it is missing, as a new installation's first sync comes
        # before its first daily refresh.
        base = await fx.get_base_currency(db)
        quote = (await fx.load_quotes(db)).get(base)
        if quote is None:
            with contextlib.suppress(fx.FxRefreshError):
                await fx.refresh_rates(db)
            quote = (await fx.load_quotes(db)).get(base)
        if quote is None:
            raise ValueError(
                f"No ECB rate for {base}, the base currency; "
                "balance not converted — keeping last-known value"
            )
        # Coins times euros per coin times the base's units per euro: a figure in the base, exact
        # until its one rounding.
        value = (Unrounded(decimal_from_json(balance_native), base) * price * quote).round()
        wallet.balance_native = balance_native
        wallet.balance_eur = to_float_for_unconverted(value.amount)
        wallet.last_synced_at = now_utc()
        wallet.last_error = None
        # No label and no figures (#1616): the label is the owner's own name for the wallet and
        # the amounts are theirs; the shortened address says which wallet synced.
        logger.info("Crypto sync OK — %s (%s)", wallet.address[:10] + "...", wallet.blockchain)
    except Exception as exc:
        # Redacted, with the address shortened the way the log lines print it (#1616): httpx puts
        # the whole request URL in its error text — the Etherscan key and the full address — and
        # this text is stored, returned by the API, shown as a tooltip and logged.
        short_address = wallet.address[:10] + "..."
        error = str(exc).replace(wallet.address, short_address) if wallet.address else str(exc)
        wallet.last_error = redact_sensitive_text(error, max_length=511)  # 511 + "…" fits String(512)
        logger.warning("Crypto sync FAILED for %s: %s", short_address, wallet.last_error)

    await db.commit()


async def sync_all_wallets(db: AsyncSession) -> dict[str, str]:
    """Synchronise all active crypto wallets.

    Returns a dict {wallet_id: error_message} for wallets that failed.
    """
    result = await db.execute(
        select(CryptoWallet).where(CryptoWallet.is_active.is_(True))
    )
    wallets = list(result.scalars().all())
    errors: dict[str, str] = {}
    for wallet in wallets:
        await sync_wallet(wallet, db)
        if wallet.last_error:
            errors[wallet.id] = wallet.last_error
    return errors
