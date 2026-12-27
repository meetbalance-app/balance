"""Is any money in this install held in a currency that no rate converts? (#166)

Such an amount is not converted: `fx.to_eur` yields NaN and `fx.to_base` None, and every figure
that holds it is WITHHELD, never estimated (ADR-0045). It once fell back to a rate of one, and this
module disclosed that fallback; the estimate is gone, but a reader still needs to know which
currency stopped a figure, and a dash beside each one would not say.

So this module answers one question for the whole install:

    Is a currency held here, other than the euro, that no rate converts?

One query, one answer, one place to say it: `currencies_valued_without_a_rate` names the
currencies that withhold a figure, and what is held arms the daily ECB refresh
(`has_foreign_currency`).

Deliberately in its OWN module, not in `fx.py` or `fx_disclosure.py`: both are guarded
money paths (ADR-0003), and this does no conversion and no summation. It only asks which
currencies are held. That is the same caller-side technique `fx_disclosure` documents for
itself — an independent existence query, outside the guarded path.

EUR is synthetic and always present, so an EUR-only install returns an empty set and every
caller degrades to saying nothing.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction
from app.services import fx


async def foreign_currencies_held(db: AsyncSession) -> set[str]:
    """Every non-EUR currency this install holds anywhere that feeds a EUR total.

    THE ONE DEFINITION OF "this install has foreign currency" (#272). Covers the four tables that
    carry a currency: transactions, accounts, manual assets and investments — unfiltered,
    deliberately. A coin is not counted as a currency: CoinGecko's own refresh brings its price,
    and `crypto_service` REFUSES to value a wallet whose price is missing, so a missing coin price
    never becomes a wrong number.

    Unfiltered is the point. An INACTIVE foreign account is not in net worth, but the currency is
    still held, its transactions still fold into cashflow, and the daily rate refresh is what makes
    the figure answerable. Whether a row counts toward a total and whether its currency needs a
    rate are two different questions.

    A BASE THAT IS NOT THE EURO NEEDS ITS OWN RATE TOO (#1851), once anything else is held: every
    rate is the ECB's, against the euro, so a euro amount in a dollar base is converted at the
    dollar's. And while a float path still folds to euros (`fx.to_eur`), an amount in the base
    needs the base's rate there as well, so a base held alone counts too.

    A WALLET NEEDS THE BASE'S RATE AS WELL (#1849): its coins are priced in euros and valued in the
    base at the base's ECB quote. On a dollar installation whose only holding was a wallet nothing
    armed the refresh, so no dollar quote arrived and every sync refused, or one refresh pressed by
    hand valued the wallet on that day's quote for good, aging with no notice. An active wallet
    counts, the ones the sync values (`crypto_service.sync_all_wallets`).

    Returns upper-cased codes. Empty on an EUR-only install, which is the common case.
    """
    held: set[str] = set()
    for column in (
        Transaction.currency,
        Account.currency,
        ManualAsset.currency,
        Investment.currency,
    ):
        rows = await db.execute(select(column).distinct())
        held.update(code.upper() for (code,) in rows.all() if code and code.strip())
    wallet = select(CryptoWallet.id).where(CryptoWallet.is_active.is_(True)).limit(1)
    if held or (await db.execute(wallet)).first() is not None:
        held.add(await fx.get_base_currency(db))
    return {code for code in held if code != fx.ECB_PIVOT}


async def coins_held(db: AsyncSession) -> set[str]:
    """The coins an active wallet holds, upper-cased: the prices net worth alone folds, which age
    like a rate when CoinGecko stops answering (`fx.stale_currencies` with `coins`, #1984)."""
    rows = await db.execute(
        select(CryptoWallet.blockchain).where(CryptoWallet.is_active.is_(True)).distinct()
    )
    return {code.upper() for (code,) in rows.all() if code and code.strip()}


async def has_foreign_currency(db: AsyncSession) -> bool:
    """True when FX rates are actually needed here — the gate on the daily ECB refresh.

    THE INVARIANT (#272): what is REPORTED missing must be a subset of what ARMS. This arms on
    every held foreign currency and :func:`currencies_valued_without_a_rate` reports a subset of
    the same set, so the refresh is always running for a code it names.

    Running is not lifting (#1626): for a code the ECB never publishes — AED, EGP, TWD, VND — no
    refresh ever brings a rate. So no persisted write gates on the ledger-wide set: the net-worth
    snapshot and the month close each refuse on the rows their own figure folds, and the reader
    lifts the block on an unpublished code by deactivating the account or leaving the booking out
    of the totals. One scan arms the refresh: a second, narrower one would make every divergence a
    permanent block, a rate never loaded for a code that blocked.

    The cost of arming wider is that someone who bought a coffee abroad once has the ECB job
    running daily. That is the correct trade now the read paths WITHHOLD rather than estimate:
    without the rate that purchase does not merely lack a disclosure, it makes the totals it
    lands in unanswerable.
    """
    return bool(await foreign_currencies_held(db))


async def _converted(db: AsyncSession) -> set[str]:
    """The currencies an exact figure converts: an ECB quote or a coin's price (#1849)."""
    return set(await fx.load_quotes(db)) | set(await fx.load_coin_prices(db))


async def currencies_valued_without_a_rate(db: AsyncSession) -> set[str]:
    """The held foreign currencies no exact figure converts — a subset of what arms the refresh.

    The GLOBAL statement (the dashboard's `fx_estimate_currencies`, the report). A rate typed
    without an ECB quote is none (#1849): every figure in its currency is withheld, and this says
    which currency stopped it. Since #1626 it gates no write.
    """
    converted = await _converted(db)
    return {code for code in await foreign_currencies_held(db) if code not in converted}


async def rates_without_a_quote(db: AsyncSession) -> set[str]:
    """The currencies whose rate on file is neither an ECB quote nor a coin's price: typed in, and
    converting no exact figure (#1849). `/system/fx/rates` marks them."""
    converted = await _converted(db)
    return {code for code in await fx.load_rates(db) if code not in converted}
