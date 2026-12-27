"""Report-builder net-worth breakdown ties to the canonical net-worth figure (#169).

``report_planner._net_worth_breakdown_in_base`` itemizes assets/liabilities independently while its
headline ``net_worth`` comes from ``compute_net_worth_eur`` (the single source of truth). This
parity test seeds every asset class net worth knows about — checking + savings accounts (one
non-EUR), a broker account, two loan accounts (one in debt, one standing in credit), an active
investment, a crypto wallet, a manual asset and a manual liability — and asserts the itemized
totals reconcile with the canonical figure.

Scope, precisely: this catches a divergence in how the two sides treat the asset classes seeded
here (including FX). It does NOT auto-detect a brand-new asset class — the fixture is a fixed row
set, so a class added to ``compute_net_worth_traced`` and missed in the breakdown only fails once
this fixture is extended to seed it. Extending the fixture is part of adding an asset class.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.services.report_planner import _net_worth_breakdown_in_base

pytestmark = pytest.mark.asyncio


def _eur(amount: float) -> Decimal:
    """A euro amount of the statement, exactly: its lines are `Money` of the base (#1849)."""
    return Decimal(repr(amount))


async def test_breakdown_totals_reconcile_with_canonical_net_worth(db_session: AsyncSession):
    db_session.add_all(
        [
            Account(id="a_cash", iban="NL00PARITY0000001", name="Checking", balance=2500.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_usd", iban="NL00PARITY0000002", name="Travel", balance=1000.0,
                    currency="USD", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_sav", iban="NL00PARITY0000003", name="Buffer", balance=10000.0,
                    currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                    manual_account_kind="savings"),
            # The broker kind (#416): its cash side is an account balance, and the statement
            # gives it its own line rather than hiding it under Cash & bank (not spendable) or
            # folding it into Investments (a different population under the same label).
            Account(id="a_broker", iban="NL00PARITY0000004", name="DEGIRO", balance=1500.0,
                    currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                    manual_account_kind="broker"),
            # The loan kind (#1021), once on each side of zero, because the statement splits it by
            # sign: the debt goes to "Loan accounts" as the amount owed, the overpaid one to an
            # asset line of its own. The one in credit is MANUAL on purpose — a synced loan above
            # zero has an unestablished sign and is withheld as NaN (`card_balance.is_unverified`),
            # which would take every total below with it. And it is written here through the ORM
            # because the API has refused a positive loan balance since #1332: this is the row an
            # install created before that still carries, and the only way the line is reached.
            Account(id="a_loan", iban="NL00PARITY0000005", name="Loan", balance=-20000.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    manual_account_kind="debt"),
            Account(id="a_loan_credit", iban="NL00PARITY0000006", name="Car loan", balance=300.0,
                    currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                    manual_account_kind="debt"),
            # 1 USD = 0.80 EUR: the ECB's 1.25 dollars to the euro. A rate that is the inverse of
            # no quote (0.90 was) has no exact figure, so the canonical net worth withholds it (#1849).
            ExchangeRate(currency="USD", rate=0.8, source="test"),
            Investment(id="inv1", name="World ETF", kind="etf", current_value=2000.0,
                       currency="USD", is_active=True),
            CryptoWallet(id="cw1", label="Cold wallet", blockchain="bitcoin", address="bc1qparity",
                         balance_native=0.5, balance_eur=750.0, is_active=True),
            ManualAsset(id="ma1", name="Car", kind="vehicle", current_value=30000.0,
                        currency="EUR", is_active=True),
            ManualAsset(id="ml1", name="Mortgage", kind="mortgage", current_value=150000.0,
                        currency="EUR", is_active=True),
        ]
    )
    await db_session.commit()

    breakdown = await _net_worth_breakdown_in_base(db_session)

    # Hand-derived: cash 2500 + 800 (1000 USD @ 0.8) + savings 10000 + broker cash 1500
    # + the loan standing in credit 300 + investments 1600 (2000 USD @ 0.8) + crypto 750
    # + car 30000 = 47450; liabilities: mortgage 150000 + the loan account's 20000 owed = 170000.
    assert breakdown["total_assets"].amount == _eur(47450.0)
    assert breakdown["total_liabilities"].amount == _eur(170000.0)
    # The line exists, carries exactly the broker account's cash, and sits under its own name —
    # not under Cash & bank, not under Investments.
    lines = dict(breakdown["asset_lines"])
    assert lines["Broker cash"].amount == _eur(1500.0)
    assert lines["Cash & bank"].amount == _eur(3300.0)
    assert lines["Investments"].amount == _eur(1600.0)
    # The two loan lines, each on the side its sign puts it: the debt as the amount owed among the
    # liabilities, the overpaid one as an asset of its own — and neither in Cash & bank, which the
    # 3300 above already proves.
    liabilities = breakdown["liability_kinds"]
    assert liabilities["Loan accounts"].amount == _eur(20000.0)
    assert lines["Loan accounts in credit"].amount == _eur(300.0)
    # Parity with the canonical figure: itemized assets − liabilities == net worth.
    assert breakdown["total_assets"] - breakdown["total_liabilities"] == breakdown["net_worth"]
    assert breakdown["net_worth"].amount == _eur(-122550.0)
