"""Phase-0 auditable-numbers proof: dashboard.net_worth carries a reconciling FigureTrace.

These tests encode the two enforcement invariants from the design's Part 3, on this one figure:
  (1) the trace's steps reproduce its result (``trace.reconciles()``); and
  (2) the number the endpoint emits equals the trace it ships with.
Also checks the traced total against an independent hand-computed oracle and that the
self-declared degraded-condition flags fire. (``compute_net_worth_eur`` now delegates to
``compute_net_worth_traced`` — a single source of truth — so there is no second implementation
to run a parity check against.)

The tests of the figure itself run with EUR and with USD as the installation's base
(`base_currency`, #1849): the euro amounts at 1.25 dollars to the euro, a wallet's stored value as
it is, since it is stored in the base.
"""
import pytest

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.schemas.figure_trace import FLAG_CRYPTO_VALUE_FROZEN
from app.services.net_worth import compute_net_worth_traced

#: What one euro is in each base the tests run with.
_PER_EURO = {"EUR": 1.0, "USD": 1.25}


@pytest.mark.asyncio
async def test_net_worth_trace_reconciles(db_session, base_currency):
    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    db_session.add(
        Account(
            id="acc_nw", iban="NL00NETWORTH00001", name="Main", balance=2500.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db_session.add(
        Investment(id="inv_nw", name="World ETF", kind="etf", current_value=10000.0, currency="EUR", is_active=True)
    )
    db_session.add_all(
        [
            ManualAsset(id="ast_h", name="House", kind="property", current_value=300000.0, currency="EUR", is_active=True),
            ManualAsset(id="ast_m", name="Mortgage", kind="mortgage", current_value=200000.0, currency="EUR", is_active=True),
        ]
    )
    await db_session.commit()

    value, trace = await compute_net_worth_traced(db_session)

    # 2500 (account) + 10000 (ETF) + 300000 (house) − 200000 (mortgage) = 112500 euros
    assert value == pytest.approx(112500.0 * _PER_EURO[base_currency])
    assert trace.currency == base_currency
    # Invariant (1): the steps reproduce the result.
    assert trace.reconciles()
    assert trace.result == pytest.approx(value)
    # The trace is the five signed net-worth components, in order.
    assert [s.op for s in trace.steps] == [
        "sum_accounts",
        "sum_investments",
        "sum_crypto",
        "sum_manual_assets",
        "subtract_manual_liabilities",
    ]
    liability_step = next(s for s in trace.steps if s.op == "subtract_manual_liabilities")
    assert liability_step.result == pytest.approx(-200000.0 * _PER_EURO[base_currency])
    # Clean EUR-only data trips no degraded-condition flag.
    assert trace.flags == []


@pytest.mark.asyncio
async def test_net_worth_trace_flags_crypto_value_frozen(db_session, base_currency):
    db_session.add(
        CryptoWallet(
            id="wal_btc", label="BTC savings", blockchain="BTC", address="bc1qexampleaddr000",
            balance_native=0.5, balance_eur=20000.0, is_active=True,
        )
    )
    await db_session.commit()

    value, trace = await compute_net_worth_traced(db_session)

    assert value == pytest.approx(20000.0)
    assert FLAG_CRYPTO_VALUE_FROZEN in trace.flags
    assert trace.reconciles()


@pytest.mark.asyncio
async def test_net_worth_is_withheld_when_a_held_currency_has_no_rate(db_session):
    """THIS TEST USED TO ASSERT THE ESTIMATE, and its own comment gave the argument away: "the
    fallback values USD 1:1 as EUR — the number self-declares that it did so". A flag beside a
    figure is not a self-declaration the reader can act on: the number is still there, still looks
    certain, and is wrong by whatever the rate would have been. On the owner's data 73% of net
    worth revalues daily, so "1:1" is not approximately right, it is arbitrary.

    The figure is now withheld and the trace says which currency stopped it — which is the case
    where somebody most needs a trace, because there is no number left to reason about.
    """
    db_session.add(
        Account(
            id="acc_usd", iban="US00NETWORTH00002", name="USD wallet", balance=1000.0,
            currency="USD", is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db_session.commit()

    value, trace = await compute_net_worth_traced(db_session)

    assert value is None, "an unconvertible amount must not be folded in at 1:1"
    assert trace.result is None
    assert trace.reconciles(), "a withheld figure has no arithmetic to reconcile"
    assert [step.op for step in trace.steps] == ["fx_rate_missing"]
    assert "USD" in (trace.steps[0].detail or {}).get("currencies", "")


@pytest.mark.asyncio
async def test_summary_endpoint_emits_reconciling_net_worth_trace(client, db_session):
    db_session.add(
        Account(
            id="acc_sum", iban="NL00NETWORTH00003", name="Main", balance=5000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/summary")
    assert resp.status_code == 200
    body = resp.json()

    assert "net_worth_trace" in body
    trace = body["net_worth_trace"]
    assert trace is not None
    assert trace["figure_id"] == "dashboard.net_worth"
    # Invariant (2): the emitted number equals the trace it ships with.
    assert trace["result"] == pytest.approx(body["net_worth"], abs=MONEY_EPSILON)
    # Invariant (1) over the wire: the steps reproduce the result.
    assert abs(sum(s["result"] for s in trace["steps"]) - trace["result"]) <= MONEY_EPSILON


@pytest.mark.asyncio
async def test_a_wallet_that_never_synced_counts_zero_and_says_so(db_session, base_currency):
    """#1346, the owner's decision of 23 September 2026: a wallet with no sync stays in net worth at
    0, and the figure carries its own reservation — the synced wallet beside it does not add one."""
    from datetime import datetime

    from app.schemas.figure_trace import FLAG_CRYPTO_NEVER_VALUED

    db_session.add_all([
        CryptoWallet(id="wal_new", label="New wallet", blockchain="ETH", address="0xexample000000000001",
                     balance_native=0.0, balance_eur=0.0, is_active=True, last_synced_at=None),
        CryptoWallet(id="wal_old", label="Old wallet", blockchain="BTC", address="bc1qexampleaddr000002",
                     balance_native=0.1, balance_eur=4000.0, is_active=True, last_synced_at=datetime(2026, 9, 1, 12, 0)),
    ])
    await db_session.commit()

    value, trace = await compute_net_worth_traced(db_session)

    assert value == pytest.approx(4000.0)
    assert FLAG_CRYPTO_NEVER_VALUED in trace.flags
    step = next(s for s in trace.steps if s.op == "sum_crypto")
    assert step.detail["never_valued"] == 1
    assert trace.reconciles()
