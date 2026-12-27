"""Property-based invariants for the money engine (ADR-0008).

Amounts the exact-money build has not converted yet are still ``Float`` (ADR-0003, superseded
module by module by ADR-0045), so example-based tests can miss accumulation / ordering /
rounding edges. These Hypothesis properties pin the invariants the money paths rely on: the
helpers of :mod:`app.services.fx` directly, and :mod:`app.services.money_agg` and
:mod:`app.services.transfer_matcher` on a fresh in-memory database per example.

They assert behaviour; they do **not** change any money logic. Per the session rules, a
counterexample here is reported as a possible bug in the code under test — never "fixed" by
loosening the assertion.

Covered:
  * sum-conservation of the category totals across currencies and splits;
  * currency-fold roundtrips;
  * rounding-tolerance bands (the transfer-matcher cent-bucket guard).
"""
from __future__ import annotations

import asyncio
import math
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal

from hypothesis import assume, given, settings
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — importing registers every table on Base.metadata
from app.core.constants import MONEY_EPSILON
from app.core.money import from_minor, minor_exponent, round_money, to_minor
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx, money_agg
from app.services.transfer_matcher import match_internal_transfers
from tests.schema_template import create_schema

# ── Strategies ────────────────────────────────────────────────────────────────
# Personal-finance amounts, bounded well within the range where cents are exactly
# representable in float64, and excluding NaN/inf which are never valid money.
MONEY = st.floats(min_value=-1e7, max_value=1e7, allow_nan=False, allow_infinity=False)
# Cent-aligned amounts model real bank data (`Transaction.amount` is 2-decimal) and the
# matcher's ``expected_amount = abs(debit.amount)``. Whole cents in ±1e7.
CENT_ALIGNED = st.integers(min_value=-10**9, max_value=10**9).map(lambda cents: cents / 100.0)
POSITIVE_CENTS = st.integers(min_value=0, max_value=10**9).map(lambda cents: cents / 100.0)
# Sub-cent drift strictly inside the matcher's MONEY_EPSILON (0.005) tolerance band —
# the FX/fee rounding the tolerance exists to absorb.
DRIFT = st.floats(min_value=-0.004999, max_value=0.004999, allow_nan=False, allow_infinity=False)
# EUR-per-unit rates are always finite and strictly positive (load_rates drops rate<=0).
RATE = st.floats(min_value=1e-4, max_value=1e4, allow_nan=False, allow_infinity=False)
CURRENCIES = ["EUR", "USD", "GBP", "JPY", "CHF", "SEK", "NOK"]
# The two database-backed properties below take two fifths of the profile's examples: 40 on the
# default and `ci` profiles, where they were pinned before, and 400 on `nightly` (conftest.py).
_TWO_FIFTHS = settings.default.max_examples * 2 // 5


def _rates(**overrides: float) -> dict[str, float]:
    base = {"EUR": 1.0}
    base.update(overrides)
    return base


# ── Currency-fold roundtrips ──────────────────────────────────────────────────
@given(amount=MONEY)
@settings(deadline=None)
def test_to_eur_is_identity_for_eur(amount: float) -> None:
    """EUR never converts: ``to_eur(x, 'EUR', rates) == x`` exactly, whatever else is set."""
    assert fx.to_eur(amount, "EUR", _rates(USD=0.9, GBP=1.17)) == amount


@given(amount=MONEY, code=st.sampled_from(CURRENCIES))
@settings(deadline=None)
def test_an_amount_without_a_rate_is_never_a_number(amount: float, code: str) -> None:
    """The property the whole refusal rests on, over the money range.

    `convert_currency` used to live here with three properties of its own — identity, agreement
    with `to_eur`, and a round trip. It had zero production call sites and carried the same 1:1
    fallback, so it was a second, unused way to estimate; it is gone. What is worth a property is
    this: for ANY amount, a currency with no rate yields not-a-number, and EUR never does.
    """
    assert math.isnan(fx.to_eur(amount, "XYZ", _rates()))
    assert fx.to_eur(amount, "EUR", _rates()) == amount
    # And the same code WITH a rate always converts, so the refusal is about the rate that is
    # missing and never about the code itself.
    assert not math.isnan(fx.to_eur(amount, code, _rates(**{code: 1.05})))


@given(amount=MONEY, rate=RATE)
@settings(deadline=None)
def test_a_present_rate_scales_exactly(amount: float, rate: float) -> None:
    """The other half: where a rate exists the fold is the plain product, at any rate in range —
    the same double `amount * rate` makes, so the comparison is exact (#1848)."""
    assert fx.to_eur(amount, "USD", _rates(USD=rate)) == amount * rate


# ── Real-code DB harness ──────────────────────────────────────────────────────
# The conservation properties below drive the REAL money_agg / transfer_matcher code, not a
# Python re-implementation of it: a fresh throwaway in-memory DB per Hypothesis
# example keeps examples isolated while the actual SQL split-branch selection + FX fold + matcher
# ranking are what the edge-space search exercises.
_PROP_RATES = {"USD": 0.9, "GBP": 1.17, "JPY": 0.006, "CHF": 1.05, "SEK": 0.087, "NOK": 0.086}
_SPLIT_CATEGORIES = ["c1", "c2", "c3", None]


def _run_on_fresh_db(body: Callable[[AsyncSession], Awaitable[None]]) -> None:
    """Run ``body(session)`` against a throwaway in-memory DB with every table created."""

    async def _main() -> None:
        engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            poolclass=StaticPool,  # one shared connection so the in-memory DB persists
            connect_args={"check_same_thread": False},
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with maker() as session:
                await body(session)
        finally:
            await engine.dispose()

    asyncio.run(_main())


# ── Sum-conservation across splits (real category_totals_eur) ──────────────────
@st.composite
def _txn_spec(draw: st.DrawFn) -> tuple[str, float, list[dict] | None, str | None]:
    """(currency, amount, splits, category_id) where, when split, the parts sum exactly to
    ``amount`` (money_agg's contract) — guaranteed by deriving the parent from the parts. Amounts
    lie on their currency's grid, as bank data and #1847's migration hold them: whole cents, and
    whole yen."""
    currency = draw(st.sampled_from(CURRENCIES))
    places = minor_exponent(currency)
    on_grid = st.integers(min_value=-10**9, max_value=10**9).map(lambda minor: minor / 10**places)
    category_id = draw(st.sampled_from(_SPLIT_CATEGORIES))
    kind = draw(st.sampled_from(["unsplit", "empty", "split"]))
    if kind == "unsplit":
        return currency, draw(on_grid), None, category_id
    if kind == "empty":
        # money_agg treats [] as "unsplit": whole amount → the parent category.
        return currency, draw(on_grid), [], category_id
    parts = draw(st.lists(on_grid, min_size=1, max_size=6))
    amount = math.fsum(parts)  # parent == Σ parts, exactly (the split invariant)
    splits = [
        {"category_id": draw(st.sampled_from(_SPLIT_CATEGORIES)), "amount": part}
        for part in parts
    ]
    return currency, amount, splits, category_id


@given(specs=st.lists(_txn_spec(), min_size=0, max_size=10))
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_category_totals_eur_conserves_grand_total(
    specs: list[tuple[str, float, list[dict] | None, str | None]],
) -> None:
    """Σ over the REAL money_agg.category_totals_in_base(...).values() == Σ FX-converted amounts.

    Split attribution redistributes a transaction across categories; the grand total is invariant.
    Drives the production SQL (split-IS-NULL vs split branch) + FX fold, not a mirror.

    EXACT SINCE #1849 (ADR-0045): each category's total is its amounts summed per currency in minor
    units and each currency's total converted once, which is computed here from the specs and held
    to exactly. These rates are the inverse of no ECB quote, so they are handed on as the euros per
    unit they hold (a price). The grand total then lies within half a cent per converted category and
    currency of the float fold (tolerance scaled with the magnitude under sign cancellation).
    """

    async def _body(session: AsyncSession) -> None:
        session.add_all(
            [
                Account(id="acc", iban="NL00PROP0000000001", name="Acc", balance=0.0,
                        currency="EUR", is_active=True, is_manual=False, is_own_account=True),
                *(ExchangeRate(currency=c, rate=r, source="prop") for c, r in _PROP_RATES.items()),
                Category(id="c1", name="C1"), Category(id="c2", name="C2"),
                Category(id="c3", name="C3"),
            ]
        )
        for i, (currency, amount, splits, category_id) in enumerate(specs):
            session.add(
                Transaction(
                    id=f"t{i}", account_id="acc", booking_date=date(2026, 6, 5),
                    value_date=date(2026, 6, 5), amount=amount, currency=currency,
                    category_id=category_id, splits=splits, counterparty_name="P",
                    is_internal_transfer=False,
                )
            )
        await session.commit()
        rates = await fx.load_rates(session)
        prices = {code: Decimal(repr(rate)) for code, rate in _PROP_RATES.items()}
        totals = await money_agg.category_totals_in_base(session, [], "EUR", {}, prices)
        natives: dict[str | None, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for currency, amount, splits, category_id in specs:
            parts = [(p["category_id"], p["amount"]) for p in splits or []] or [
                (category_id, amount)
            ]
            for part_category, part in parts:
                natives[part_category][currency] += to_minor(
                    round_money(Decimal(repr(part)), currency)
                )
        assert set(totals) == set(natives)
        for category, per_currency in natives.items():
            rule = [fx.to_base(from_minor(m, c), "EUR", {}, prices) for c, m in per_currency.items()]
            assert None not in rule
            total = totals[category]
            assert total is not None and total.amount == sum((r.amount for r in rule if r), Decimal(0))
        attributed = math.fsum(float(t.amount) for t in totals.values() if t is not None)
        reference = math.fsum(fx.to_eur(a, c, rates) for c, a, _, _ in specs)
        scale = math.fsum(abs(fx.to_eur(a, c, rates)) for c, a, _, _ in specs)
        rounded = sum(1 for per_currency in natives.values() for c in per_currency if c != "EUR")
        assert abs(attributed - reference) <= 0.005 * rounded + 1e-9 * scale + 1e-6

    _run_on_fresh_db(_body)


# ── Sum-conservation across transfers (real match_internal_transfers) ──────────
@given(amount=POSITIVE_CENTS, drift=DRIFT)
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_matcher_links_own_account_legs_within_tolerance(amount: float, drift: float) -> None:
    """The REAL transfer matcher links a debit/credit pair between two own accounts whenever the
    amounts agree within :data:`MONEY_EPSILON` — driving match_internal_transfers, not a math
    identity. A legitimate pair with sub-cent FX/fee drift must still link (net worth conserved).
    """
    assume(amount >= 1.0)  # skip degenerate zero/near-zero legs
    _a_iban, _b_iban = "NL00PROPA000000001", "NL00PROPB000000002"

    async def _body(session: AsyncSession) -> None:
        session.add_all(
            [
                Account(id="A", iban=_a_iban, name="A", balance=0.0, currency="EUR",
                        is_active=True, is_manual=False, is_own_account=True),
                Account(id="B", iban=_b_iban, name="B", balance=0.0, currency="EUR",
                        is_active=True, is_manual=False, is_own_account=True),
            ]
        )
        await session.flush()
        d = date(2026, 1, 15)
        session.add(
            Transaction(id="D", account_id="A", booking_date=d, value_date=d, amount=-amount,
                        currency="EUR", counterparty_iban=_b_iban, counterparty_name="B",
                        is_internal_transfer=False, is_manual_override=False)
        )
        session.add(
            Transaction(id="C", account_id="B", booking_date=d, value_date=d, amount=amount + drift,
                        currency="EUR", counterparty_iban=_a_iban, counterparty_name="A",
                        is_internal_transfer=False, is_manual_override=False)
        )
        await session.commit()
        await match_internal_transfers(session, adjust_manual_balances=False)
        await session.commit()
        debit = await session.get(Transaction, "D")
        credit = await session.get(Transaction, "C")
        assert debit is not None and credit is not None
        # Within the tolerance band the legs pair (each references the other).
        assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("C", "D")

    _run_on_fresh_db(_body)


# ── Rounding-tolerance bands ──────────────────────────────────────────────────
@given(expected=CENT_ALIGNED, drift=DRIFT)
@settings(deadline=None)
def test_tolerance_band_cent_buckets_cover_every_match(expected: float, drift: float) -> None:
    """The matcher gathers three cent buckets {E-0.01, E, E+0.01} and then filters exactly.

    Every candidate within :data:`MONEY_EPSILON` of a (cent-aligned) expected amount must
    fall in one of those buckets, or the optimisation in
    :func:`app.services.transfer_matcher.match_internal_transfers` would silently drop a
    legitimate within-tolerance pair. ``expected`` is cent-aligned because it is
    ``abs(debit.amount)`` on real 2-decimal bank data.
    """
    candidate = expected + drift
    assume(abs(candidate - expected) < MONEY_EPSILON)  # the matcher's exact predicate
    buckets = (round(expected - 0.01, 2), round(expected, 2), round(expected + 0.01, 2))
    assert round(candidate, 2) in buckets
