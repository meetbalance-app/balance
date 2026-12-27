"""The installation's base currency: chosen at the first start, fixed once the ledger has data
(#1851, ADR-0045).

Every figure that folds amounts together — net worth, cash flow, budgets, Insights, a report — is
in the base, and so is every figure stored as one (a net-worth moment, a budget, an envelope's
month). `fx.get_base_currency` reads it from its `app_settings` row; this module decides what that
row may say and when it may change.

THE CHOICE FOLLOWS THE COUNTRY (`base_for_country`): the currency of the installation's country
when the ECB publishes a reference rate for it, and the euro otherwise. The ECB is the one source
of rates and quotes every currency against the euro, so a figure in the base is the amount times
the base's quote over the amount's (`fx.to_base`); a base the ECB does not quote could convert
nothing, and an explicit choice of one is refused with that reason (`choose`).

FIXED ONCE THE LEDGER HAS DATA (`ledger_has_data`). A later change would have to value every
stored figure again at the rate of its own day, and those rates are not there for every day
(plan #1811, point 7). Until then the base follows each new country (`follow_country`): the first
start writes the country once the session exists (`setup-form.tsx`), and a country corrected in
Settings → Region before the first account still moves it.

AN EXISTING INSTALLATION KEEPS THE EURO: migration `4f7a2c9e1b85` (#1847) wrote the row, EUR, for
every database that existed, and a ledger with data cannot leave it.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import region
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.money_minor_triggers import BASE_CURRENCY_KEY
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import fx

#: The currencies the ECB publishes a daily reference rate for, as its feed listed them on
#: 30 September 2026 (`eurofxref-daily.xml`). The lev left on 1 January 2026 with Bulgaria's euro;
#: the rouble has been suspended since March 2022. A currency outside it has no quote, so it cannot
#: be a base.
ECB_QUOTED: frozenset[str] = frozenset({
    "AUD", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "GBP", "HKD", "HUF", "IDR", "ILS", "INR",
    "ISK", "JPY", "KRW", "MXN", "MYR", "NOK", "NZD", "PHP", "PLN", "RON", "SEK", "SGD", "THB",
    "TRY", "USD", "ZAR",
})
#: What a base can be: a currency the ECB quotes, or the euro it quotes them against.
BASE_CURRENCIES: frozenset[str] = ECB_QUOTED | {fx.ECB_PIVOT}

#: The rows every figure in the base is made from. One of them, of any kind, and the ledger has data.
_LEDGER_TABLES = (Account, Transaction, ManualAsset, Investment, CryptoWallet)


class BaseCurrencyRefused(ValueError):
    """A base the installation cannot take, with the reason a reader is given; `status` is the
    HTTP answer: 422 for a currency that cannot be a base, 409 for a base that is fixed."""

    def __init__(self, reason: str, status: int) -> None:
        super().__init__(reason)
        self.status = status


def base_for_country(country: str | None = None) -> str:
    """The base an installation in `country` starts with: its currency where the ECB quotes it,
    else the euro. The installation's own country when none is given."""
    currency = region.default_currency(country)
    return currency if currency in BASE_CURRENCIES else fx.ECB_PIVOT


async def ledger_has_data(db: AsyncSession) -> bool:
    """Whether the ledger holds data, which fixes the base: ONE ROW of any of an account, a
    transaction, a manual asset, an investment or a crypto wallet, or of what is stored in the base
    beside them (#1999, ADR-0045 decision 6) when it holds money: a net-worth moment, an envelope, a
    manual posting, or a category's budget or target.

    A row that is hidden, inactive or left out of the totals counts too: it still holds an amount,
    and showing it again must not show it in another base. Rules and settings do not count, nor a
    category without a budget or a target, nor the night's moment of an empty ledger (zero): a fresh
    installation has those before it has a ledger, its seeded budgets cleared (migration b3f6d21c8a47).
    """
    for model in _LEDGER_TABLES:
        if await db.scalar(select(model.id).limit(1)) is not None:
            return True
    envelope = (
        BudgetEnvelope.opening_balance_minor, BudgetEnvelope.budgeted_amount_minor,
        BudgetEnvelope.spent_amount_minor, BudgetEnvelope.rollover_in_minor,
        BudgetEnvelope.rollover_out_minor, BudgetEnvelope.closing_balance_minor,
    )
    for query in (
        select(NetWorthSnapshot.id).where(_holds(NetWorthSnapshot.total_balance_minor)),
        select(BudgetEnvelope.id).where(or_(*(_holds(column) for column in envelope))),
        select(BudgetEnvelopePosting.id).where(
            BudgetEnvelopePosting.source_type == "manual", _holds(BudgetEnvelopePosting.amount_minor)
        ),
        select(Category.id).where(or_(
            _holds(Category.monthly_budget_minor),
            and_(Category.target_amount.is_not(None), _holds(Category.target_amount_minor)),
        )),
    ):
        if await db.scalar(query.limit(1)) is not None:
            return True
    return False


def _holds(minor: Any) -> Any:
    """A stored figure that is money: not zero, or one whose twin is missing."""
    return or_(minor.is_(None), minor != 0)


async def _write(db: AsyncSession, code: str) -> None:
    """Upsert the row; no commit. #1847's triggers rebase the base-currency twins on the flush."""
    row = await db.get(AppSetting, BASE_CURRENCY_KEY)
    if row is None:
        db.add(AppSetting(key=BASE_CURRENCY_KEY, value=code))
    elif row.value != code:
        row.value = code
    await db.flush()


async def choose(db: AsyncSession, code: str) -> str:
    """Make `code` the base, or refuse with the reason: a currency the ECB does not quote can never
    be one (422), and a base that differs from the one held is refused once the ledger has data
    (409). Choosing the base already held is no change and always allowed. No commit."""
    code = code.strip().upper()
    if code not in BASE_CURRENCIES:
        raise BaseCurrencyRefused(
            f"{code} cannot be the base currency: the ECB publishes no reference rate for it, and "
            "every figure is converted through the ECB's rates.",
            422,
        )
    held = await fx.get_base_currency(db)
    if code == held:
        return held
    if await ledger_has_data(db):
        raise BaseCurrencyRefused(
            f"The base currency is {held} and is fixed once the ledger has data: every stored "
            "figure is in it, and the rates to value them again are not there for every day.",
            409,
        )
    await _write(db, code)
    return code


async def follow_country(db: AsyncSession, country: str) -> str:
    """The base after `country` was chosen: the country's (`base_for_country`) while the ledger is
    empty, else the base held, unchanged. No commit."""
    if await ledger_has_data(db):
        return await fx.get_base_currency(db)
    code = base_for_country(country)
    await _write(db, code)
    return code
