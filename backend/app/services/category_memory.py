"""Counterparty-based categorisation memory.

Stores associations between counterparties (IBAN or name) and categories,
fed by user overrides via ``PATCH /transactions/{id}``. Used by the
categorisation engine as the strongest learnable signal (layer 3 in the
priority model), heavier than regex rules but lighter than
``is_internal_transfer``.

Keys are normalised via :func:`normalize_iban` (UPPER, no
spaces) or :func:`normalize_name` (lowercase, only [a-z0-9]). Short name
keys (< 4 chars) are rejected to avoid false positives
(account names like "AB" or "ING" would otherwise match too much).
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.timezone import now_utc
from app.models.category_memory import CategoryMemory
from app.models.transaction import Transaction

logger = logging.getLogger(__name__)

# System categories we never want to store as "learned preference".
# Internal follows from transfer_matcher; uncategorized is not a preference.
_EXCLUDED_CATEGORIES = {CAT_INTERNAL, CAT_UNCATEGORIZED}


async def _is_shared_iban(
    session: AsyncSession,
    raw_iban: str,
    cache: dict[str, bool] | None = None,
) -> bool:
    """Return True if this IBAN is used by more than one distinct counterparty name.

    Payment processors (Adyen, Buckaroo, MultiSafepay, Deutsche Bank iDEAL, etc.)
    share a single IBAN across many unrelated merchants. Using these IBANs as
    memory keys would cause cross-merchant contamination (fixing Picnic would be
    overwritten when Wehkamp is categorised, because they share the same Adyen IBAN).
    Shared IBANs are detected by counting distinct counterparty names.

    When ``cache`` is supplied the per-IBAN result is memoized so a batch run does
    not recompute the same ``count(distinct ...)`` for every occurrence of an IBAN.

    NORMALISED ON BOTH SIDES, because the key beside it is. This counted distinct names against
    the RAW column while the memory key it guards is stripped and upper-cased, so
    `NL91 ABNA 0417 1643 00` and `NL91ABNA0417164300` were two IBANs to this test and one key to
    everything else. Each spelling was then measured against only its own half of the history, and
    the answer to "is this shared?" could differ between two spellings of one account.

    IT HAS AN INDEX OF ITS OWN SINCE #1530. A function over the column cannot use the index on
    `counterparty_iban`, so this was a full scan, once per IBAN per answer and per re-sort, under
    the write lock. `ix_transactions_counterparty_iban_normalized` is built on the expression the
    count compares (`merchant_lookup.distinct_merchants_on_iban` asks it through
    `normalized_counterparty_iban`), so it is an index search again.

    (`normalize_iban` strips every kind of whitespace and SQL `replace` only removes the space
    character. A tab inside an IBAN is not a shape any feed produces, and treating one as a
    mismatch is the safe direction: it declines to call an IBAN shared rather than inventing it.)
    """
    from app.services.merchant_lookup import distinct_merchants_on_iban

    normalized = normalize_iban(raw_iban)
    if normalized is None:
        return False
    if cache is not None and normalized in cache:
        return cache[normalized]
    # MERCHANTS, NOT RAW NAMES (R7, 22 September 2026). "AH 5678 DORP" and "AH 1234 VOORBEELDSTAD"
    # on one IBAN made that IBAN look shared, so the one key that generalises across a chain's
    # stores was never written for it; the identity drops the store numbers first.
    is_shared = await distinct_merchants_on_iban(session, normalized) > 1
    if cache is not None:
        cache[normalized] = is_shared
    return is_shared

# Minimum length of a name key. Shorter gives too many accidental matches.
_MIN_NAME_KEY_LENGTH = 4


def normalize_iban(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(value.split()).upper()
    return normalized or None


def normalize_name(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = "".join(ch for ch in value.lower() if ch.isalnum())
    if len(normalized) < _MIN_NAME_KEY_LENGTH:
        return None
    return normalized


def derive_keys(
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
) -> list[tuple[str, str]]:
    """Return all (kind, value) keys derivable from this counterparty.

    IBAN wins over name — it is tried first in ``lookup_category``.
    For BEA/PIN transactions the real store name is extracted.

    A PAYMENT CHANNEL HAS NO KEY OF ITS OWN (R6, 22 September 2026). Tikkie, Mollie, PayPal: the
    counterparty is the rail and its IBAN a collection account, so a key on either would hand one
    reader's choice to every later payment through that rail. The key is the party the description
    names (`merchant_lookup.channel_party`), and when it names none there is no key — nothing is
    remembered and nothing is recalled, and the engine asks.
    """
    from app.services.categorization_ml import extract_bea_merchant
    from app.services.merchant_lookup import channel_party, is_payment_channel

    if is_payment_channel(counterparty_name):
        counterparty_name = channel_party(counterparty_name, description)
        counterparty_iban = None

    keys: list[tuple[str, str]] = []
    iban_key = normalize_iban(counterparty_iban)
    if iban_key is not None:
        keys.append(("iban", iban_key))
    # For BEA/PIN transactions extract the real merchant name
    effective_name = extract_bea_merchant(counterparty_name) or counterparty_name
    name_key = normalize_name(effective_name)
    if name_key is not None:
        keys.append(("name", name_key))
    return keys


def question_key(
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
) -> str | None:
    """The one key a question is asked under: the counterparty, as the memory already knows it.

    The name wins over the IBAN here, the other way round from ``lookup_category``: a payment
    processor puts many shops behind one IBAN, and a question is about a shop. A payment channel
    with no named party has no key, exactly as it has no memory key — nothing groups it, so it is
    asked about as a row of its own.
    """
    keys = derive_keys(counterparty_iban, counterparty_name, description)
    for kind, value in keys:
        if kind == "name":
            return f"name:{value}"
    for kind, value in keys:
        return f"{kind}:{value}"
    return None


async def preload_memory_index(session: AsyncSession) -> dict[tuple[str, str], str]:
    """Load the winning category per memory key into an in-memory index.

    Returns a ``{(key_kind, key_value): category_id}`` map where the value is the
    same row :func:`lookup_category` would pick per key — highest ``hit_count``,
    then most recent ``last_seen``. Used by the batch recategorize path to avoid a
    per-row ``CategoryMemory`` SELECT.
    """
    rows = (
        await session.execute(
            select(
                CategoryMemory.key_kind,
                CategoryMemory.key_value,
                CategoryMemory.category_id,
                CategoryMemory.hit_count,
                CategoryMemory.last_seen,
            )
        )
    ).all()

    # Track the best (hit_count, last_seen) seen per key so the chosen category
    # matches the per-key ORDER BY in lookup_category exactly.
    best: dict[tuple[str, str], tuple[int, datetime]] = {}
    index: dict[tuple[str, str], str] = {}
    for key_kind, key_value, category_id, hit_count, last_seen in rows:
        key = (key_kind, key_value)
        rank = (hit_count or 0, last_seen or datetime.min)
        if key not in best or rank > best[key]:
            best[key] = rank
            index[key] = category_id
    return index


async def lookup_category(
    session: AsyncSession,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    *,
    description: str | None = None,
    memory_index: dict[tuple[str, str], str] | None = None,
    shared_iban_cache: dict[str, bool] | None = None,
) -> str | None:
    """Find the most likely category for this counterparty.

    Order:
      1. IBAN key (strongest signal — unique per account).
      2. Name key (weaker — names can overlap).

    With multiple categories for the same key, the highest hit_count wins,
    then the most recent ``last_seen``.

    When ``memory_index`` (from :func:`preload_memory_index`) is supplied the
    per-key SELECT is replaced by an in-memory lookup; ``shared_iban_cache``
    memoizes the shared-IBAN check. Both are optional and only affect performance,
    not the result.

    Returns ``None`` if there is no memory entry.
    """
    keys = derive_keys(counterparty_iban, counterparty_name, description)
    if not keys:
        return None

    for kind, value in keys:
        # Skip IBAN keys for payment processor IBANs that are shared across
        # multiple merchants — using them causes cross-merchant contamination.
        if kind == "iban" and counterparty_iban and await _is_shared_iban(
            session, counterparty_iban, shared_iban_cache
        ):
            continue
        if memory_index is not None:
            category_id = memory_index.get((kind, value))
            if category_id is not None:
                return category_id
            continue
        result = await session.execute(
            select(CategoryMemory)
            .where(
                CategoryMemory.key_kind == kind,
                CategoryMemory.key_value == value,
            )
            .order_by(
                CategoryMemory.hit_count.desc(),
                CategoryMemory.last_seen.desc(),
            )
            .limit(1)
        )
        memory = result.scalar_one_or_none()
        if memory is not None:
            return memory.category_id
    return None


async def memory_keys(
    session: AsyncSession,
    transaction: Transaction,
    shared_iban_cache: dict[str, bool] | None = None,
) -> list[tuple[str, str]]:
    """The keys a correction of this row is remembered under: every key it derives, less an IBAN
    that more than one merchant uses.

    ``remember_override`` writes exactly these. A bulk answer reads them too, to know which keys an
    earlier row of the same answer has written already (#1531): one definition, so the two cannot
    drift apart.
    """
    keys: list[tuple[str, str]] = []
    for kind, value in derive_keys(transaction.counterparty_iban, transaction.counterparty_name, transaction.description):
        # Skip IBAN keys for payment processor IBANs shared across multiple
        # merchants. Saving such a key would cause other merchants with the same
        # IBAN to inherit this category, and vice versa.
        # THE CACHE SAVES A COUNT PER ROW: a bootstrap meets one IBAN on many rows.
        if kind == "iban" and transaction.counterparty_iban and await _is_shared_iban(
            session, transaction.counterparty_iban, shared_iban_cache
        ):
            continue
        keys.append((kind, value))
    return keys


async def remember_override(
    session: AsyncSession,
    transaction: Transaction,
    category_id: str | None,
    shared_iban_cache: dict[str, bool] | None = None,
    keys: list[tuple[str, str]] | None = None,
) -> int:
    """Process a user override: build up memory for this counterparty.

    Only stores when the category is meaningful (not internal /
    uncategorized) and the counterparty has a usable key.

    On category change: any other category entries for the
    same key are removed so the new choice immediately and
    permanently wins — without previously learned categories interfering.

    ``keys`` names which of this row's keys (`memory_keys`) to write, for a bulk answer in which an
    earlier row wrote the others (#1531). Omitted, every key is written.

    Returns: number of new or updated memory rows (0, 1 or 2).
    """
    if category_id is None or category_id in _EXCLUDED_CATEGORIES:
        return 0
    if keys is None:
        keys = await memory_keys(session, transaction, shared_iban_cache)
    if not keys:
        return 0

    now = now_utc()
    touched = 0
    for kind, value in keys:
        await session.execute(
            delete(CategoryMemory).where(
                CategoryMemory.key_kind == kind,
                CategoryMemory.key_value == value,
                CategoryMemory.category_id != category_id,
            )
        )

        result = await session.execute(
            select(CategoryMemory).where(
                CategoryMemory.key_kind == kind,
                CategoryMemory.key_value == value,
                CategoryMemory.category_id == category_id,
            )
        )
        existing = result.scalar_one_or_none()
        if existing is None:
            session.add(
                CategoryMemory(
                    key_kind=kind,
                    key_value=value,
                    category_id=category_id,
                    hit_count=1,
                    last_seen=now,
                )
            )
            # Flush immediately so a subsequent remember_override call within
            # the same session sees the just-added row instead of doing another
            # INSERT that breaks on the UNIQUE constraint.
            await session.flush()
            touched += 1
            continue
        await session.execute(
            update(CategoryMemory)
            .where(CategoryMemory.id == existing.id)
            .values(hit_count=existing.hit_count + 1, last_seen=now)
        )
        touched += 1

    return touched


async def forget_keys(
    session: AsyncSession,
    counterparty_iban: str | None,
    counterparty_name: str | None,
    description: str | None = None,
) -> int:
    """Remove all memory rows for this counterparty.

    Intended for the 'reset learning' flow: after a wrongly learned override
    the UI can explicitly request this. Returns the number of removed
    rows.
    """
    keys = derive_keys(counterparty_iban, counterparty_name, description)
    if not keys:
        return 0
    total = 0
    for kind, value in keys:
        result = await session.execute(
            delete(CategoryMemory).where(
                CategoryMemory.key_kind == kind,
                CategoryMemory.key_value == value,
            )
        )
        total += int(result.rowcount or 0)
    return total


def split_keys(rows: Sequence[Transaction]) -> set[tuple[str, str]]:
    """The memory keys these hand-filed rows carry under more than one category (R8, #1354).

    A split is not a habit: the memory holds one category per key, and which one the reader meant is
    not in the rows. `remember_override` clears a key before it writes, so a pass that wrote such
    rows in turn left whichever it read last. The passes that rebuild the memory from hand-filed
    rows write none of these keys, as the alias rebuild learns no split name.
    """
    categories: dict[tuple[str, str], set[str]] = {}
    for tx in rows:
        if tx.category_id is None or tx.category_id in _EXCLUDED_CATEGORIES:
            continue
        for key in derive_keys(tx.counterparty_iban, tx.counterparty_name, tx.description):
            categories.setdefault(key, set()).add(tx.category_id)
    return {key for key, found in categories.items() if len(found) > 1}


async def bootstrap_from_overrides(session: AsyncSession) -> dict[str, int]:
    """One-time seed: learn from all existing ``is_manual_override=True`` rows.

    Idempotent: hit_count increases on repeated calls. Intended to fill the
    memory when introducing the feature or after a DB restore.

    Returns dict with ``{"transactions_scanned", "memory_rows_touched"}``.
    """
    result = await session.execute(
        select(Transaction).where(
            Transaction.is_manual_override.is_(True),
            Transaction.duplicate_of_id.is_(None),
            # NOT WHAT THE READER SAID NOT TO REMEMBER (#1354). The choice was honoured at the
            # moment of filing and forgotten after it, so this pass re-learned every such row.
            Transaction.memory_declined.is_(False),
        )
    )
    overrides = result.scalars().all()

    # A SPLIT IS NOT A HABIT (R8, #1354). This wrote every hand-filed row in turn, and
    # `remember_override` clears a key before it writes, so for a counterparty the reader filed by
    # hand under two categories whichever row it read last won. Such a key is left as the reader's
    # latest correction left it.
    split = split_keys(overrides)
    rows_touched = 0
    shared_iban_cache: dict[str, bool] = {}
    for tx in overrides:
        if tx.category_id is None or tx.category_id in _EXCLUDED_CATEGORIES:
            continue
        keys = [key for key in await memory_keys(session, tx, shared_iban_cache) if key not in split]
        rows_touched += await remember_override(session, tx, tx.category_id, shared_iban_cache, keys=keys)

    await session.flush()
    logger.info(
        "category_memory.bootstrap: %d overrides processed, %d memory rows touched.",
        len(overrides),
        rows_touched,
    )
    return {
        "transactions_scanned": len(overrides),
        "memory_rows_touched": rows_touched,
    }


async def prune_derived_memory(session: AsyncSession) -> int:
    """Remove every memory row that no hand-filed transaction supports. Returns rows removed.

    THE ONE-TIME REPAIR BESIDE THE CLOSED LOOP. Filtering `bootstrap_from_consistent_history` stops
    new derived rows; it does nothing about the ones already in the table, and those are the rows
    answering ahead of the reader's rules today.

    IT ASKS THE QUESTION BACKWARDS, because the obvious way is not available: `CategoryMemory` has
    no `source` column, and `created_at` is useless as a proxy since `remember_override` updates a
    surviving row and deletes-then-reinserts one whose category changed. So instead of "who wrote
    this row", it asks "is there a transaction the reader filed BY HAND that says this" — and that
    truth was never missing, it lives in `Transaction.is_manual_override`. Both halves have to
    agree: a key the reader filed but with a DIFFERENT category on it is exactly the shape the loop
    produced, since `remember_override` clears a key before writing its own answer.

    SUBTRACTIVE ON PURPOSE. It never adds a row, so a bulk edit saved with "don't remember" stays
    unremembered — re-seeding from every override would have overruled that choice — and every row
    a person taught keeps standing, because each one has a hand-filed transaction behind it by
    definition. Since #1354 the choice is stored (`Transaction.memory_declined`): such a row is not
    support here, and the two bootstrap passes below do not learn from it either — before, they did.

    Idempotent: a second run removes nothing, which is what makes it safe to reach from a migration.
    """
    filed = (
        await session.execute(
            select(Transaction).where(
                Transaction.is_manual_override.is_(True),
                Transaction.duplicate_of_id.is_(None),
                Transaction.category_id.is_not(None),
                # A row filed with "don't remember" supports no memory row (#1354).
                Transaction.memory_declined.is_(False),
            )
        )
    ).scalars().all()

    supported: set[tuple[str, str, str]] = set()
    for tx in filed:
        for kind, key in derive_keys(tx.counterparty_iban, tx.counterparty_name, tx.description):
            supported.add((kind, key, str(tx.category_id)))

    rows = (await session.execute(select(CategoryMemory))).scalars().all()
    removed = 0
    for row in rows:
        if (row.key_kind, row.key_value, str(row.category_id)) in supported:
            continue
        await session.delete(row)
        removed += 1

    if removed:
        await session.flush()
        logger.info("category_memory.prune_derived: %d unsupported row(s) removed.", removed)
    return removed


async def bootstrap_from_consistent_history(
    session: AsyncSession,
    min_occurrences: int = 2,
) -> dict[str, int]:
    """Seed category memory from categorized transactions with consistent history.

    For every counterparty (IBAN or normalized name) where ≥ ``min_occurrences``
    transactions all agree on the same non-system category, add that
    counterparty → category mapping to memory.

    This is safe to run repeatedly (idempotent). User manual overrides always
    win because ``remember_override`` deletes conflicting entries.

    Returns dict with ``{"counterparties_scanned", "memory_rows_touched"}``.
    """
    _EXCLUDED = {"cat_uncategorized", "cat_internal", None}

    # ONLY WHAT A PERSON DECIDED, which is the filter its neighbour `bootstrap_from_overrides` has
    # always had and this one never did. Without it the query returned the engine's own verdicts —
    # and the output of the reader's own rules — and fed them back in as evidence. Since this runs
    # after every sync that touched rows, one payee whose traffic is 80% one thing taught that key,
    # `remember_override` deleted the rows that disagreed, and from then on the memory answered
    # before any rule was reached. A memory row is a rule about the next transaction; only a person
    # gets to write one.
    stmt = select(Transaction).where(
        Transaction.category_id.not_in(["cat_uncategorized", "cat_internal"]),
        Transaction.category_id.is_not(None),
        Transaction.duplicate_of_id.is_(None),
        Transaction.is_manual_override.is_(True),
        # And not a row the reader filed with "don't remember" (#1354), like the pass above.
        Transaction.memory_declined.is_(False),
    )
    result = await session.execute(stmt)
    all_txns = result.scalars().all()
    # A KEY IS WRITTEN ONLY FOR THE CATEGORY ITS OWN ROWS HOLD (#1742). Each pass below writes a
    # group's majority under the keys of one sample row, which may be filed otherwise: of five rows
    # through one payment IBAN, a restaurant under dining and four shops under shopping, the
    # restaurant's name was remembered as shopping. NOR A SPLIT (R8, #1354): a key these rows carry
    # under two categories is written by neither pass, whatever the majority — four rows of one
    # category taught it over the reader's latest correction to another, which `remember_override`
    # then deleted.
    held: dict[tuple[str, str], set[str | None]] = {}
    for row in all_txns:
        for key in derive_keys(row.counterparty_iban, row.counterparty_name, row.description):
            held.setdefault(key, set()).add(row.category_id)

    # Group by IBAN (preferred) then by normalized name
    iban_groups: dict[str, dict[str, int]] = {}  # iban → {cat_id: count}
    name_groups: dict[str, dict[str, int]] = {}  # norm_name → {cat_id: count}
    iban_sample: dict[str, Transaction] = {}
    name_sample: dict[str, Transaction] = {}

    for tx in all_txns:
        if tx.counterparty_iban:
            iban = normalize_iban(tx.counterparty_iban)
            if iban:
                iban_groups.setdefault(iban, {})
                cat = tx.category_id
                if cat:
                    iban_groups[iban][cat] = iban_groups[iban].get(cat, 0) + 1
                iban_sample.setdefault(iban, tx)
        effective_name = None
        if tx.counterparty_name:
            from app.services.categorization_ml import extract_bea_merchant
            effective_name = extract_bea_merchant(tx.counterparty_name) or tx.counterparty_name
        if effective_name:
            nname = normalize_name(effective_name)
            if nname:
                name_groups.setdefault(nname, {})
                cat = tx.category_id
                if cat:
                    name_groups[nname][cat] = name_groups[nname].get(cat, 0) + 1
                name_sample.setdefault(nname, tx)

    rows_touched = 0
    counterparties_seeded = 0
    shared_iban_cache: dict[str, bool] = {}

    for iban, cat_counts in iban_groups.items():
        total = sum(cat_counts.values())
        if total < min_occurrences:
            continue
        top_cat, top_count = max(cat_counts.items(), key=lambda x: x[1])
        if top_cat in _EXCLUDED:
            continue
        if top_count / total < 0.8:
            continue
        tx = iban_sample[iban]
        old_cat = tx.category_id
        tx.category_id = top_cat
        keys = [key for key in await memory_keys(session, tx, shared_iban_cache) if held.get(key) == {top_cat}]
        n = await remember_override(session, tx, top_cat, shared_iban_cache, keys=keys)
        tx.category_id = old_cat
        rows_touched += n
        if n:
            counterparties_seeded += 1

    # Seed from name groups (for transactions without IBAN)
    for nname, cat_counts in name_groups.items():
        total = sum(cat_counts.values())
        if total < min_occurrences:
            continue
        top_cat, top_count = max(cat_counts.items(), key=lambda x: x[1])
        if top_cat in _EXCLUDED:
            continue
        if top_count / total < 0.8:
            continue
        tx = name_sample[nname]
        old_cat = tx.category_id
        tx.category_id = top_cat
        keys = [key for key in await memory_keys(session, tx, shared_iban_cache) if held.get(key) == {top_cat}]
        n = await remember_override(session, tx, top_cat, shared_iban_cache, keys=keys)
        tx.category_id = old_cat
        rows_touched += n
        if n:
            counterparties_seeded += 1

    await session.flush()
    logger.info(
        "category_memory.bootstrap_consistent: %d counterparties seeded, %d memory rows touched.",
        counterparties_seeded,
        rows_touched,
    )
    return {
        "counterparties_scanned": len(iban_groups) + len(name_groups),
        "memory_rows_touched": rows_touched,
    }
