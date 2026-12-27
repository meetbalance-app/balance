"""Read-side internal-transfer reconciliation (#47, step (c)).

Observability only — this NEVER changes classification. It reads the matcher's output and surfaces
*orphan* one-sided internals: a transaction flagged ``is_internal_transfer`` with no reconciling
counterpart, i.e. a real transaction that may have been silently dropped from cashflow when the
matcher classified it on an attacker/counterparty-influenceable name/free-text signal.

The invariant it checks: every internal transfer on the user's own accounts is either (a) part of a
matched pair, (b) a leg of a cross-currency transfer whose EUR-converted counterpart offsets it, or
(c) a one-sided leg to a *manual* account (a balance-adjust, not a transaction counterpart). Anything
else, older than a grace window, is an orphan worth review.

Design constraints:
- Read-only: reuses the matcher's leaf resolution helpers and re-expresses the account-map build +
  IBAN->name->text order here. ``test_resolution_matches_matcher`` guards this copy against drift.
- Never fires on legitimate transfers: manual-account legs, cross-currency pairs (FX band),
  imported statements (``imp_stmt_``), and still-within-grace legs are all excluded.
- Currency-correct: each leg is converted on its own, into the base (never raw-added).

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). :func:`reconciliation_in_base` reads each
leg's ``amount_minor`` twin, whole minor units of its own currency, and converts it once into the
base `fx.get_base_currency` reads (`fx.to_base`, rounded once, a half away from zero). Two legs
offset within the band when the offset, in whole minor units of the base, is at most ``FX_TOL_PCT``
of the larger leg, compared exactly. The band is about a rate difference (a bank's spread, or a
fee), not float noise, so it stays relative; its floor of half a cent stood for float noise, and in
whole minor units it admits only an offset of zero, which the band admits anyway. The residual is
each currency's total of the orphans' sizes converted once (`fx.sum_to_base`), never a sum of
per-row conversions nor a signed one (#1956). A leg with no quote or no twin cannot be weighed.
`test_reconciliation_parity.py` holds the verdicts to the float ones they replaced.

Calibration constants below are PROVISIONAL — to be set from real-data evidence before any UI ships.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import exact_figures, fx
from app.services.transfer_matcher import (
    _normalize_iban,
    _normalize_name,
    _resolve_target_accounts_from_text,
)

# ── Calibration constants (PROVISIONAL — set from evidence, #47) ──────────────
RECON_WINDOW_DAYS = 90   # how far back to reconcile
RECON_GRACE_DAYS = 14    # a one-sided leg younger than this is "pending" (counterpart may still sync)
FX_TOL_PCT = 0.03        # offset tolerated as a bank's FX spread: a share of the larger converted leg


@dataclass(frozen=True)
class _Maps:
    iban_to_account_id: dict[str, str]
    account_ibans: dict[str, str]
    account_names: dict[str, str | None]
    name_to_account_ids: dict[str, list[str]]
    manual_account_ids: set[str]
    own_account_ids: set[str]


@dataclass
class MethodBreakdown:
    """Over the one-sided internal legs — how their counterpart account was resolved. ``name`` and
    ``text`` are the soft signals option (a) would downgrade to needs-confirmation."""
    iban: int = 0
    name: int = 0
    text: int = 0
    manual_target: int = 0  # resolved to a manual account -> legit balance-adjust, excluded
    unresolved: int = 0     # target no longer resolves (renamed/removed account) -> reported, not orphaned


@dataclass(frozen=True)
class OrphanInBase:
    """An orphan, exactly (#1849): its amount in its own currency and converted once into the base.
    `currency` is the row's own, as stored."""

    txn_id: str
    account_id: str | None
    amount: Money
    amount_base: Money
    currency: str
    #: How the (missing) counterpart's account was resolved: "iban" | "name" | "text".
    method: str
    resolved_target_id: str | None
    age_days: int


@dataclass
class ReconciliationInBase:
    """The reconciliation, exactly, in the installation's base (#1849); see the module docstring."""

    residual: Money
    orphans: list[OrphanInBase]
    paired_total: int
    one_sided_total: int
    breakdown: MethodBreakdown = field(default_factory=MethodBreakdown)
    downgrade_candidates: int = 0  # breakdown.name + breakdown.text (the (a) prompt-frequency measure)
    #: Legs that could not be weighed at all because a currency has no rate — neither reconciled
    #: nor orphaned, because both of those are claims and this is the absence of one.
    unconvertible_count: int = 0
    unconvertible_currencies: list[str] = field(default_factory=list)


async def _build_account_maps(session: AsyncSession) -> _Maps:
    """Read-only mirror of ``transfer_matcher.match_internal_transfers`` steps 1 (lines 132-163).

    Kept in sync by ``test_resolution_matches_matcher``. Only active own accounts with a valid IBAN
    participate; manual accounts are recorded so their legs can be excluded as legitimate.
    """
    rows = (
        await session.execute(
            select(Account.id, Account.iban, Account.name, Account.is_manual).where(
                Account.is_active.is_(True),
                Account.is_own_account.is_(True),
            )
        )
    ).all()
    iban_to_account_id: dict[str, str] = {}
    account_ibans: dict[str, str] = {}
    account_names: dict[str, str | None] = {}
    name_to_account_ids: dict[str, list[str]] = {}
    manual_account_ids: set[str] = set()
    for account_id, iban, account_name, is_manual in rows:
        if is_manual:
            manual_account_ids.add(account_id)
        normalized = _normalize_iban(iban)
        if not normalized:
            continue
        iban_to_account_id[normalized] = account_id
        account_ibans[account_id] = normalized
        normalized_name = _normalize_name(account_name)
        account_names[account_id] = normalized_name
        if normalized_name is not None:
            name_to_account_ids.setdefault(normalized_name, []).append(account_id)
    return _Maps(
        iban_to_account_id=iban_to_account_id,
        account_ibans=account_ibans,
        account_names=account_names,
        name_to_account_ids=name_to_account_ids,
        manual_account_ids=manual_account_ids,
        own_account_ids=set(account_ibans.keys()),
    )


def _resolve_target(txn: Transaction, maps: _Maps) -> tuple[str | None, str]:
    """Read-only mirror of the matcher's one-sided target resolution (transfer_matcher.py:395-421):
    IBAN -> unique name -> unique free-text (the last only when there is no counterparty IBAN).
    One deliberate difference (#1625): the matcher reads the name only without a counterparty IBAN,
    and this copy still reads it beside a foreign one, so a flag an earlier run set that way counts
    under ``name`` instead of vanishing into ``unresolved``.
    Returns ``(target_account_id | None, method)`` where method is iban|name|text|none."""
    norm_iban = _normalize_iban(txn.counterparty_iban)
    target: str | None = None
    method = "none"
    if norm_iban is not None:
        target = maps.iban_to_account_id.get(norm_iban)
        if target is not None:
            method = "iban"
    if target is None:
        norm_name = _normalize_name(txn.counterparty_name)
        if norm_name is not None:
            ids = maps.name_to_account_ids.get(norm_name, [])
            if len(ids) == 1:
                target, method = ids[0], "name"
    if target is None and norm_iban is None:
        text_ids = _resolve_target_accounts_from_text(
            counterparty_name=txn.counterparty_name,
            description=txn.description,
            account_ibans=maps.account_ibans,
            account_names=maps.account_names,
        )
        if len(text_ids) == 1:
            target, method = next(iter(text_ids)), "text"
    if target is None or target == txn.account_id:
        return None, "none"
    return target, method


async def reconciliation_in_base(
    session: AsyncSession,
    *,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    today: date | None = None,
    window_days: int = RECON_WINDOW_DAYS,
    grace_days: int = RECON_GRACE_DAYS,
    fx_tol_pct: float = FX_TOL_PCT,
) -> ReconciliationInBase:
    """The reconciliation, exactly, in `base` (#1849): see the module docstring. `quotes` and
    `coin_prices` are what `fx.to_base` converts with (`fx.load_quotes`, `fx.load_coin_prices`)."""
    today = today or today_local()
    maps = await _build_account_maps(session)
    non_manual_own = maps.own_account_ids - maps.manual_account_ids
    if not non_manual_own:
        return ReconciliationInBase(from_minor(0, base), [], 0, 0)

    window_start = today - timedelta(days=window_days)
    rows: list[Transaction] = list(
        (
            await session.execute(
                select(Transaction).where(
                    Transaction.is_internal_transfer.is_(True),
                    Transaction.duplicate_of_id.is_(None),
                    Transaction.is_manual_override.is_(False),
                    Transaction.account_id.in_(non_manual_own),
                    Transaction.booking_date >= window_start,
                )
            )
        )
        .scalars()
        .all()
    )
    # Imported-statement rows do not move the current balance and are out of scope (caveat).
    rows = [t for t in rows if not (t.id or "").startswith("imp_stmt_")]

    paired = [t for t in rows if t.matched_transfer_id is not None]
    one_sided = [t for t in rows if t.matched_transfer_id is None]

    breakdown = MethodBreakdown()
    # (txn, target_account_id, method) for one-sided legs that point at a NON-manual own account.
    resolved: list[tuple[Transaction, str, str]] = []
    for txn in one_sided:
        target, method = _resolve_target(txn, maps)
        if target is None:
            breakdown.unresolved += 1
            continue
        if target in maps.manual_account_ids:
            breakdown.manual_target += 1  # legit balance-adjust leg
            continue
        setattr(breakdown, method, getattr(breakdown, method) + 1)
        resolved.append((txn, target, method))

    # Cross-leg reconciliation: two one-sided internals that reference each other's account with
    # opposite signs and offsetting value in the base (within the FX band) are a real transfer the
    # matcher could not pair on native amount (typically cross-currency). Reconcile them, don't flag.
    by_account: dict[str | None, list[tuple[Transaction, str, str]]] = defaultdict(list)
    for entry in resolved:
        by_account[entry[0].account_id].append(entry)
    reconciled_ids: set[str] = set()
    # A leg whose currency has no loaded rate can be neither reconciled nor called an orphan: an
    # orphan alert about a cross-currency transfer that is very probably fine is the opposite of
    # what this file is for. It counts them separately instead, and names the currency that would
    # settle it. So is a leg whose twin is missing, or whose currency is no ISO 4217 code: it has no
    # exact amount to weigh.
    native_by_id = {txn.id: _native(txn, base) for txn, _t, _m in resolved}
    base_by_id = {
        tid: None if native is None else fx.to_base(native, base, quotes, coin_prices)
        for tid, native in native_by_id.items()
    }
    unconvertible_ids = {tid for tid, value in base_by_id.items() if value is None}
    unconvertible_codes = {
        txn.currency for txn, _t, _m in resolved if txn.id in unconvertible_ids
    }
    # A leg is just as uncheckable when the counterpart it references is the unconvertible one:
    # the band needs both sides. Tested against a snapshot so the outcome cannot depend on the
    # order `resolved` happens to be in.
    directly_unconvertible = frozenset(unconvertible_ids)
    for txn, target, _method in resolved:
        if txn.id in directly_unconvertible:
            continue
        for other, other_target, _om in by_account.get(target, []):
            if (
                other.id in directly_unconvertible
                and other_target == txn.account_id
                and (txn.amount < 0) != (other.amount < 0)
            ):
                unconvertible_ids.add(txn.id)
                break

    # The band, a share of the larger leg, as an exact ratio: 3 % is 3/100, not the float 0.03.
    tolerance = Fraction(repr(fx_tol_pct))
    for txn, target, _method in resolved:
        if txn.id in reconciled_ids or txn.id in unconvertible_ids:
            continue
        txn_minor = _minor_of(base_by_id[txn.id])
        for other, other_target, _om in by_account.get(target, []):
            if other.id in reconciled_ids or other.id == txn.id:
                continue
            if other.id in unconvertible_ids:
                continue
            if other_target != txn.account_id:  # must reference back
                continue
            if (txn.amount < 0) == (other.amount < 0):  # must be opposite directions
                continue
            other_minor = _minor_of(base_by_id[other.id])
            # In whole minor units of the base, exactly (#1849): within the larger leg's share.
            if abs(txn_minor + other_minor) <= tolerance * max(abs(txn_minor), abs(other_minor)):
                reconciled_ids.add(txn.id)
                reconciled_ids.add(other.id)
                break

    grace_cutoff = today - timedelta(days=grace_days)
    orphans: list[OrphanInBase] = []
    for txn, target, method in resolved:
        if txn.id in reconciled_ids or txn.id in unconvertible_ids:
            continue
        if txn.booking_date > grace_cutoff:  # pending: counterpart may still sync
            continue
        native, in_base = native_by_id[txn.id], base_by_id[txn.id]
        assert native is not None and in_base is not None  # an unconvertible leg was passed over
        orphans.append(
            OrphanInBase(
                txn_id=txn.id,
                account_id=txn.account_id,
                amount=native,
                amount_base=in_base,
                currency=txn.currency,
                method=method,
                resolved_target_id=target,
                age_days=(today - txn.booking_date).days,
            )
        )

    # Each currency's total of the orphans' sizes, converted once (ADR-0045): a signed total let two
    # opposite legs cancel (#1956). Every orphan's currency converted above, so the total converts.
    sizes = [from_minor(abs(to_minor(o.amount)), o.amount.currency) for o in orphans]
    total = fx.sum_to_base(sizes, base, quotes, coin_prices)
    assert total is not None
    return ReconciliationInBase(
        unconvertible_count=len(unconvertible_ids),
        unconvertible_currencies=sorted(unconvertible_codes),
        residual=total,
        orphans=orphans,
        paired_total=len(paired),
        one_sided_total=len(one_sided),
        breakdown=breakdown,
        downgrade_candidates=breakdown.name + breakdown.text,
    )


def _native(txn: Transaction, base: str) -> Money | None:
    """A leg's amount in its own currency, from its `amount_minor` twin: a row without a currency
    in the base, as the triggers read it. None where the twin is missing or the currency is no
    ISO 4217 code: such a leg cannot be weighed."""
    if txn.amount_minor is None:
        return None
    try:
        return from_minor(txn.amount_minor, (txn.currency or base).upper())
    except ValueError:
        return None


def _minor_of(figure: Money | None) -> int:
    """A converted leg in whole minor units of the base. Only legs that converted reach the band."""
    assert figure is not None
    return to_minor(figure)


logger = logging.getLogger(__name__)


async def run_orphan_monitor(session: AsyncSession, *, today: date | None = None) -> None:
    """Post-sync observability (#47 c). READ-ONLY and **guaranteed never to raise** — any failure is
    caught and logged so it can never break a sync (an observer must not gate the money path). Logs
    the orphan count every run, and nothing leaves the box."""
    try:
        conversion = await exact_figures.conversion(session)
        result = await reconciliation_in_base(
            session,
            base=conversion.base,
            quotes=conversion.quotes,
            coin_prices=conversion.coin_prices,
            today=today,
        )
        if result.unconvertible_count:
            # Not an orphan: nothing is known to be wrong. But "clean" would be the wrong
            # word for legs nobody weighed, so the operator gets the currency to load instead.
            logger.warning(
                "reconciliation: %d internal-transfer leg(s) could not be weighed — no rate into %s "
                "for %s; load the rate to include them",
                result.unconvertible_count, conversion.base, ", ".join(result.unconvertible_currencies),
            )
        if not result.orphans:
            logger.info(
                "reconciliation: 0 orphans (%d one-sided, %d paired internal legs, %d unweighable)",
                result.one_sided_total, result.paired_total, result.unconvertible_count,
            )
            return
        # The count, never the residual (#1722): the sum is the reader's money.
        logger.warning(
            "reconciliation: %d internal-transfer orphan(s) — a real transaction may be hidden "
            "from cashflow (#47)", len(result.orphans),
        )
    except Exception:  # noqa: BLE001 — the monitor must never break the sync (#47)
        logger.exception("reconciliation: orphan monitor failed (ignored; sync unaffected)")
