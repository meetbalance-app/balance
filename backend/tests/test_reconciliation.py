"""Behavioural spec for the read-side internal-transfer reconciliation (#47, step (c)).

The service is OBSERVABILITY ONLY — it reads the matcher's output (`is_internal_transfer`,
`matched_transfer_id`) and surfaces *orphan* one-sided internals: a transaction flagged internal
with no reconciling counterpart, i.e. a real transaction that may have been silently dropped from
cashflow. The hard requirement is that it must NOT fire on legitimate transfers — so every legit
shape (paired, manual-account leg, cross-currency pair, imported statement, still-within-grace) is
asserted here as producing NO orphan. It also exposes the resolution-method breakdown that measures
option (a)'s prompt frequency, and an anti-drift test pins that its read-side re-resolution agrees
with the matcher's own resolution.
"""
from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, reconciliation
from app.services.transfer_matcher import match_internal_transfers
from tests.conftest import USD_QUOTE, USD_RATE

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 7, 15)
OLD = date(2026, 6, 1)      # in the 90d window, past the 14d grace -> eligible to be an orphan
RECENT = date(2026, 7, 10)  # within the 14d grace -> pending, never an orphan

IBAN_MAIN = "NL00RECOEUR000000001"
IBAN_SAV = "NL00RECOSAV000000002"
IBAN_USD = "NL00RECOUSD000000003"
IBAN_MAN = "NL00RECOMAN000000004"
IBAN_EXT = "NL99EXTERNAL0000000099"


def _acct(aid: str, iban: str, name: str, *, currency: str = "EUR", manual: bool = False) -> Account:
    return Account(id=aid, iban=iban, name=name, balance=0.0, currency=currency,
                   is_active=True, is_manual=manual, is_own_account=True)


def _itxn(
    tid: str, account: str, amount: float, booking: date, *,
    currency: str = "EUR", counterparty_iban: str | None = None,
    counterparty_name: str | None = None, description: str | None = None,
    internal: bool = True, matched: str | None = None,
) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=booking, value_date=booking,
        amount=amount, currency=currency, counterparty_iban=counterparty_iban,
        counterparty_name=counterparty_name, description=description,
        is_internal_transfer=internal, matched_transfer_id=matched, is_manual_override=False,
    )


async def _run(db: AsyncSession, **kwargs):
    conversion = await exact_figures.conversion(db)
    return await reconciliation.reconciliation_in_base(
        db, **conversion._asdict(), today=TODAY, **kwargs
    )


# ── The invariant: paired transfers reconcile to zero ─────────────────────────

async def test_paired_transfer_reconciles_to_zero(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _itxn("d", "a_main", -100.0, OLD, counterparty_iban=IBAN_SAV, matched="c"),
        _itxn("c", "a_sav", 100.0, OLD, counterparty_iban=IBAN_MAIN, matched="d"),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert len(res.orphans) == 0
    assert float(res.residual.amount) == pytest.approx(0.0)
    assert res.paired_total == 2 and res.one_sided_total == 0


# ── Caveat: one-sided leg to a MANUAL account is legitimate ───────────────────

async def test_one_sided_to_manual_account_is_not_flagged(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_man", IBAN_MAN, "Cash Wallet", manual=True),
        # A one-sided internal whose counterparty resolves to a MANUAL account: legit (balance-adjust).
        _itxn("d", "a_main", -60.0, OLD, counterparty_iban=IBAN_MAN),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert len(res.orphans) == 0
    assert res.breakdown.manual_target == 1


# ── The #47 case: an orphan one-sided leg to a non-manual own account ─────────

async def test_orphan_one_sided_past_grace_is_flagged(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        # Flagged internal, no counterpart, older than grace -> the suspect.
        _itxn("d", "a_main", -75.0, OLD, counterparty_iban=IBAN_SAV),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert len(res.orphans) == 1
    assert res.orphans[0].txn_id == "d"
    assert float(res.residual.amount) == pytest.approx(75.0)
    assert res.breakdown.iban == 1


async def test_two_orphans_in_opposite_directions_do_not_cancel(db_session: AsyncSession) -> None:
    """#1956: 75 out of Main towards Savings and 75 into Savings from a third account, neither with
    its other half. Two loose legs, 150 of money the figures may have wrong; as a signed sum they
    cancelled, and the dashboard showed a residual of nothing beside two orphans."""
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _acct("a_third", IBAN_USD, "Holiday Pot"),
        _itxn("d", "a_main", -75.0, OLD, counterparty_iban=IBAN_SAV),
        _itxn("c", "a_sav", 75.0, OLD, counterparty_iban=IBAN_USD),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert sorted(o.txn_id for o in res.orphans) == ["c", "d"]
    assert res.residual == Money(Decimal("150.00"), "EUR")


# ── Caveat: a still-recent one-sided leg is pending, not an orphan ─────────────

async def test_one_sided_within_grace_is_pending_not_flagged(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _itxn("d", "a_main", -75.0, RECENT, counterparty_iban=IBAN_SAV),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert len(res.orphans) == 0


# ── Caveat: a cross-currency transfer self-reconciles within the FX band ──────

async def test_cross_currency_transfer_self_reconciles(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_usd", IBAN_USD, "Travel USD", currency="USD"),
        ExchangeRate(currency="USD", rate=1 / 1.11, quote="1.11", source="ecb"),  # 1 USD ≈ 0.90 EUR
        # €100 out, $108 in (a ~2.8% FX spread) — both one-sided, cross-referencing each other.
        _itxn("d", "a_main", -100.0, OLD, currency="EUR", counterparty_iban=IBAN_USD),
        _itxn("c", "a_usd", 108.0, OLD, currency="USD", counterparty_iban=IBAN_MAIN),
    ])
    await db_session.commit()
    # -100 EUR + 108 / 1.11 = +97.30 EUR -> residual 2.70, inside 3% of 100.
    res = await _run(db_session)
    assert len(res.orphans) == 0, "a legitimate cross-currency transfer must not be flagged"


# ── Caveat: imported-statement transactions are out of scope ──────────────────

async def test_imported_statement_internal_is_excluded(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _itxn("imp_stmt_d", "a_main", -75.0, OLD, counterparty_iban=IBAN_SAV),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert len(res.orphans) == 0
    assert res.one_sided_total == 0  # excluded from the candidate set entirely


# ── (a) dry-run: the resolution-method breakdown measures prompt frequency ─────

async def test_method_breakdown_counts_name_and_text_vs_iban(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _acct("a_usd", IBAN_USD, "Travel USD"),
        # IBAN-resolved one-sided (strong):
        _itxn("d_iban", "a_main", -10.0, OLD, counterparty_iban=IBAN_SAV),
        # name-resolved (soft): no counterparty IBAN, name uniquely matches "Savings Buffer".
        _itxn("d_name", "a_main", -11.0, OLD, counterparty_name="Savings Buffer"),
        # text-resolved (soft): no IBAN, own IBAN embedded in free text (>=8 char match handled by matcher helper).
        _itxn("d_text", "a_main", -12.0, OLD, description=f"transfer to {IBAN_USD}"),
    ])
    await db_session.commit()
    res = await _run(db_session)
    assert res.breakdown.iban == 1
    assert res.breakdown.name == 1
    assert res.breakdown.text == 1
    # option (a) would downgrade the name/text-only ones to needs-confirmation:
    assert res.downgrade_candidates == 2


# ── Anti-drift: read-side re-resolution must agree with the matcher ────────────

async def test_resolution_matches_matcher(db_session: AsyncSession) -> None:
    """The reconciliation re-resolves targets with a COPY of the matcher's IBAN->name->text order.
    Drive the real matcher to flag one-sided legs via each method, then assert the reconciliation
    resolves the SAME target for each — so a future change to the matcher's resolution that this
    copy doesn't track will break this test."""
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _acct("a_usd", IBAN_USD, "Travel USD"),
        # One-sided legs (no counterpart credit) resolvable by iban / name / text respectively.
        _itxn("t_iban", "a_main", -10.0, OLD, counterparty_iban=IBAN_SAV, internal=False),
        _itxn("t_name", "a_main", -11.0, OLD, counterparty_name="Savings Buffer", internal=False),
        _itxn("t_text", "a_main", -12.0, OLD, description=f"naar {IBAN_USD}", internal=False),
    ])
    await db_session.commit()
    # The matcher flags them one-sided internal (each resolves to a known own account).
    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=False)
    await db_session.commit()

    maps = await reconciliation._build_account_maps(db_session)
    for tid, expected_target in (("t_iban", "a_sav"), ("t_name", "a_sav"), ("t_text", "a_usd")):
        txn = await db_session.get(Transaction, tid)
        assert txn is not None and txn.is_internal_transfer, f"{tid} should be flagged internal"
        target, _method = reconciliation._resolve_target(txn, maps)
        assert target == expected_target, f"{tid}: reconciliation resolved {target}, matcher used {expected_target}"


# ── Post-sync monitor: MUST never break a sync ────────────────────────────────

async def test_monitor_never_raises_on_failure(db_session: AsyncSession, monkeypatch) -> None:
    """The post-sync monitor must swallow any failure — a reconciliation error can never be allowed
    to propagate into (and break) a sync."""
    async def _boom(*_a, **_k):
        raise RuntimeError("reconciliation exploded")
    monkeypatch.setattr(reconciliation, "reconciliation_in_base", _boom)
    # No exception must escape.
    await reconciliation.run_orphan_monitor(db_session, today=TODAY)


async def test_the_monitor_names_the_base_a_leg_has_no_rate_into(
    db_session: AsyncSession, base_currency: str, caplog: pytest.LogCaptureFixture
) -> None:
    """The legs nobody could weigh are named with the currency and the installation's base, never
    as "no EUR rate" on a dollar install."""
    db_session.add_all([
        ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"),
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_gbp", IBAN_USD, "Pound Account", currency="GBP"),
        _itxn("d", "a_main", -100.0, OLD, counterparty_iban=IBAN_USD),
        _itxn("c", "a_gbp", 85.0, OLD, currency="GBP", counterparty_iban=IBAN_MAIN),
    ])
    await db_session.commit()

    with caplog.at_level(logging.WARNING, logger="app.services.reconciliation"):
        await reconciliation.run_orphan_monitor(db_session, today=TODAY)

    assert f"no rate into {base_currency} for GBP" in caplog.text


async def test_monitor_logs_an_orphan_and_no_orphan_on_a_clean_feed(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The monitor's only output is its log line: a count of orphans, never the sum."""
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_man", IBAN_MAN, "Cash Wallet", manual=True),
        _itxn("d", "a_main", -60.0, OLD, counterparty_iban=IBAN_MAN),  # manual-target -> not an orphan
    ])
    await db_session.commit()
    with caplog.at_level(logging.INFO, logger="app.services.reconciliation"):
        await reconciliation.run_orphan_monitor(db_session, today=TODAY)
    assert "reconciliation: 0 orphans" in caplog.text

    caplog.clear()
    db_session.add_all([
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _itxn("o", "a_main", -75.0, OLD, counterparty_iban=IBAN_SAV),  # orphan
    ])
    await db_session.commit()
    with caplog.at_level(logging.INFO, logger="app.services.reconciliation"):
        await reconciliation.run_orphan_monitor(db_session, today=TODAY)
    assert "reconciliation: 1 internal-transfer orphan(s)" in caplog.text
    assert "75" not in caplog.text
