"""Curated merchant seed — a small, high-quality NL + global-giants list that replaces
the noisy 265k Wikidata dump for categorisation.

Validated (2026-06-26): on the owner's data this list in place of Wikidata lifted cold-start
top-category accuracy from ~70% to ~85%, the matcher meeting relevant merchants only.

The list lives in ``app/data/curated_merchants.json`` (grouped by leaf ``cat_*`` id) so it is
reviewable + maintainable. Generic single words are skipped (the OSM seed covers the long tail
of named local businesses); existing ``user`` aliases (manual corrections) are never overwritten.
"""
from __future__ import annotations

import hashlib
import json
import logging
from functools import cache, lru_cache
from pathlib import Path

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.region import categorisation_region, installation_country
from app.models.app_setting import AppSetting
from app.models.merchant import Merchant, MerchantAlias
from app.services.merchant_lookup import (
    alias_is_hygienic,
    alias_search_strings,
    bulk_upsert_aliases,
    normalize_name,
    prune_unhygienic_aliases,
    unhygienic_alias_ids,
)
from app.services.regional_categories import ensure_regional_categories, missing_regional_categories

logger = logging.getLogger(__name__)

_CURATED_PATH = Path(__file__).resolve().parents[1] / "data" / "curated_merchants.json"
# THE AMERICAN LIST (#1798), seeded beside the Dutch one on an installation in the United States or
# Canada (`core.region.categorisation_region`) and read FIRST, so a name both lists carry files under
# the American list's category there. A Dutch installation reads the Dutch list alone, as before.
_REGIONAL_PATHS = {"us": _CURATED_PATH.with_name("curated_merchants_us.json")}

# Pure generic words are skipped: under the n-gram matcher they barely match, and the long tail
# of named local businesses (restaurants, pharmacies, town councils, …) is the OSM seed's job.
_GENERIC = frozenset({
    "restaurant", "cafe", "café", "eetcafé", "brasserie", "lunchroom", "snackbar", "cafetaria",
    "ijssalon", "shoarma", "sushi", "wok", "slagerij", "bakkerij", "toko", "apotheek", "tandarts",
    "huisarts", "fysiotherapie", "dierenarts", "kapsalon", "kapper", "hairstudio", "nagelstudio",
    "schoonheidssalon", "beautysalon", "optiek", "tandartspraktijk", "gemeente", "waterschap",
    "hoogheemraadschap", "zwembad", "sportschool", "klimhal", "skidome", "bibliotheek",
    "tuincentrum", "ola",
})

_MIN_LEN = 3

#: The names the reader deleted on the Shops screen: no seed, reset or restore brings one back (#1967, #1889).
DELETED_KEY = "merchant_names.deleted"


def load_curated(path: Path = _CURATED_PATH) -> dict[str, list[str]]:
    """Return {cat_id: [merchant names]} from the shipped curated list (the Dutch one by default)."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if k.startswith("cat_") and isinstance(v, list)}


@lru_cache(maxsize=1)
def _mortgage_lenders() -> tuple[str, ...]:
    raw = json.loads(_CURATED_PATH.read_text(encoding="utf-8"))
    return tuple(ns for name in raw.get("_mortgage_lenders") or [] if (ns := normalize_name(str(name))))


def is_mortgage_lender(counterparty_name: str | None) -> bool:
    """Whether the name is one of the mortgage lenders the curated list names (`_mortgage_lenders`,
    a subset of its Wonen names). The owner's rule 3 (22 September 2026): money IN from the mortgage
    lender is the bouwdepot being paid out, where money in from a landlord or a housing corporation
    is not — the list can hold one category per name, so the lenders are named apart."""
    ns = normalize_name(counterparty_name)
    return bool(ns) and any(f" {lender} " in f" {ns} " for lender in _mortgage_lenders())


@cache
def _national_names(country: str) -> dict[str, str]:
    raw = json.loads(_CURATED_PATH.read_text(encoding="utf-8")).get("_national", {}).get(country, {})
    return {ns: cat_id for cat_id, names in raw.items() for name in names for ns in alias_search_strings(name)}


def national_name_category(normalized: str, country: str | None = None) -> str | None:
    """The category of a shop the curated list names for this country alone, by its whole name (#2131)."""
    return _national_names(country or installation_country()).get(normalized)


def _curated_entries(country: str | None = None) -> list[tuple[str, str, str, str]]:
    """The shipped curated list as upsert tuples — one row per surviving normalized name.

    Single source for both the seed and ``curated_seed_gap``: a detector that recomputed the
    filtering itself would drift from the seed and start reporting gaps that are not gaps.
    The installation's country (``country`` when given) decides whether the American list comes
    first (#1798); the Dutch list follows it either way.
    """
    entries: list[tuple[str, str, str, str]] = []
    seen: set[str] = set()
    region = categorisation_region(country)
    lists = [load_curated(_REGIONAL_PATHS[region])] if region in _REGIONAL_PATHS else []
    for cat_id, names in (pair for curated in [*lists, load_curated()] for pair in curated.items()):
        for name in names:
            for ns in alias_search_strings(name):
                if len(ns) < _MIN_LEN or ns in _GENERIC or ns in seen or not alias_is_hygienic(ns, "curated"):
                    continue
                seen.add(ns)
                entries.append((name, cat_id, ns, "name"))
    return entries


def curated_fingerprint(country: str | None = None) -> str:
    """The names of the installation's curated lists as a fingerprint, for the places marker (#2173)."""
    names = "\n".join(sorted(ns for _name, _cat, ns, _type in _curated_entries(country)))
    return hashlib.sha256(names.encode()).hexdigest()[:16]


async def deleted_names(db: AsyncSession) -> frozenset[str]:
    """The search strings on record as deleted; none when the record cannot be read."""
    row = await db.get(AppSetting, DELETED_KEY)
    try:
        names = json.loads(row.value) if row is not None else []
    except ValueError:
        logger.warning("Merchant names: the deleted names on record could not be read; none are assumed.")
        return frozenset()
    return frozenset(n for n in names if isinstance(n, str)) if isinstance(names, list) else frozenset()


async def record_deleted_name(db: AsyncSession, search_string: str) -> None:
    """Write down for good that the reader deleted this name. The caller commits."""
    held = await deleted_names(db)
    if search_string in held:
        return
    value = json.dumps(sorted(held | {search_string}), ensure_ascii=False)
    row = await db.get(AppSetting, DELETED_KEY)
    if row is None:
        db.add(AppSetting(key=DELETED_KEY, value=value))
    else:
        row.value = value
    await db.flush()


async def _placeable_entries(db: AsyncSession) -> list[tuple[str, str, str, str]]:
    """The shipped list minus the names the reader deleted and those whose category this database lacks.

    THE SAME RULE THE PLACES LOADER HAS (#1293): a category the database lacks made the whole seed
    die on a foreign key at its first name, at every start, with nothing landing after it. Skipped
    names are logged once per run; the gap is measured over what can be placed, so a missing
    category is not a seed that is asked for at every start and never finishes.
    """
    from app.models.category import Category

    known = set((await db.execute(select(Category.id))).scalars().all())
    deleted = await deleted_names(db)
    entries = [entry for entry in _curated_entries() if entry[2] not in deleted]
    placeable = [e for e in entries if e[1] in known]
    if len(placeable) < len(entries):
        logger.warning(
            "Curated merchant seed: %d of %d names skipped — their category is not in this database.",
            len(entries) - len(placeable), len(entries),
        )
    return placeable


async def _unlisted_curated(db: AsyncSession) -> list[tuple[int, int]]:
    """``(alias id, merchant id)`` of each curated alias whose name the installation's lists do not
    carry (#2152): the American list's after a move to Europe. A name the reader corrected is `user`."""
    listed = {ns for _name, _cat, ns, _type in _curated_entries()}
    rows = await db.execute(select(MerchantAlias.id, MerchantAlias.merchant_id, MerchantAlias.search_string).where(
        MerchantAlias.source == "curated", MerchantAlias.alias_type == "name"))
    return [(alias_id, merchant_id) for alias_id, merchant_id, ns in rows.all() if ns not in listed]


async def retire_unlisted_curated(db: AsyncSession) -> int:
    """Delete those aliases and the curated merchants no alias points at any more, before the places
    load too, so a name the American list held is the places' again. Returns the aliases. Caller commits."""
    unlisted = await _unlisted_curated(db)
    for i in range(0, len(unlisted), 500):
        chunk = unlisted[i:i + 500]
        await db.execute(delete(MerchantAlias).where(MerchantAlias.id.in_([alias_id for alias_id, _m in chunk])))
        await db.execute(delete(Merchant).where(
            Merchant.id.in_([merchant_id for _a, merchant_id in chunk]), Merchant.source == "curated",
            ~exists(select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id))))
    return len(unlisted)


async def curated_seed_gap(db: AsyncSession) -> int:
    """How many curated aliases the shipped list expects that this database does not have.

    THE OWNER'S CONDITION ON BATCHING (#426). Batched commits trade a guaranteed 41-66s writer
    stall on every fresh install for a rare half-finished seed, and that trade only holds while
    the half state is visible. It needs no marker table and no migration: the curated list is a
    file in the repo, so the expected count is knowable and the gap is a subtraction.

    Counted by search string across every source, because a curated alias the reader has since
    edited (source becomes ``user``) is present, not missing.
    """
    expected = {ns for _name, _cat, ns, _type in await _placeable_entries(db)}
    if not expected:
        return 0
    present = set(
        (
            await db.execute(
                select(MerchantAlias.search_string).where(
                    MerchantAlias.alias_type == "name",
                    MerchantAlias.search_string.in_(expected),
                )
            )
        ).scalars().all()
    )
    return len(expected - present)


async def curated_seed_needed(db: AsyncSession) -> bool:
    """Whether the start should run the curated seed: the list has names this database lacks or
    files under another category, or the table holds seeded aliases the hygiene rule now refuses.

    THE START FIRES ON THE GAP, NOT ON AN EMPTY TABLE (#1295): a seed that died after a few batches
    leaves a table that is not empty, and would never run again. The seed is an upsert; asking
    whether it is complete costs one query over the expected names, and a list that grows with an
    update answers the same question the same way.

    The second half (R2) is the same idea for the rows that must GO: an alias an earlier seed wrote
    and `alias_is_hygienic` refuses today ("c a", "h m", "bus") stays in the table until something
    removes it, so its presence is a gap of the other sign. One indexed read of the short search
    strings answers it.

    The third half (#1528) is a name the table FILES ELSEWHERE: a seeded alias of a curated name
    under another category than the list's. The list moved the name, or a new places version retired
    the row the seed had re-filed and loaded it back under the fixture's category; the seed re-files
    it (curated wins over every source but ``user``), so it is asked for. The three halves together
    say whether the seed would change any alias, which is what lets ``init_db`` skip it when it
    would not. It is asked of the table and never of a marker beside the database, so a restored
    copy answers for itself (#1383). The first and the third half are one read over the list's
    names.
    """
    wanted = {ns: cat_id for _name, cat_id, ns, _type in await _placeable_entries(db)}
    held = (
        await db.execute(
            select(
                MerchantAlias.search_string, MerchantAlias.category_id, MerchantAlias.source
            ).where(
                MerchantAlias.alias_type == "name",
                MerchantAlias.search_string.in_(list(wanted)),
            )
        )
    ).all()
    missing = wanted.keys() - {ns for ns, _cat_id, _source in held}
    refiled = any(source != "user" and cat_id != wanted[ns] for ns, cat_id, source in held)
    # A fourth (#1798): the country's own categories, which the names above wait for; a fifth (#2152):
    # a curated name the installation's lists no longer carry, which the seed retires.
    return (
        bool(missing) or refiled or bool(await unhygienic_alias_ids(db))
        or bool(await missing_regional_categories(db)) or bool(await _unlisted_curated(db))
    )


async def seed_curated_merchants(db: AsyncSession, *, commit_every: int | None = None) -> int:
    """Upsert the curated merchant→category aliases (source='curated'). Caller commits.

    Returns the number of newly inserted aliases. Existing ``user`` aliases are preserved by
    ``bulk_upsert_aliases``; existing builtin/osm/wikidata aliases for the same name are updated
    to the curated category (curated wins).

    ``commit_every`` batches the commits (#426) — passed by the first-run installer, left unset
    by ``curated_categorisation_refresh``, whose delete-then-reseed must stay one unit.

    The country's own categories (#1798) are added first, so its names have somewhere to go, and
    a curated merchant no alias points at after it (an earlier seed made one per name, #2173) goes.
    """
    await ensure_regional_categories(db)
    pruned = await prune_unhygienic_aliases(db)
    if pruned:
        logger.info("Merchant alias hygiene: %d seeded alias(es) removed (letter soup or a short word).", pruned)
    retired = await retire_unlisted_curated(db)
    if retired:
        logger.info("Curated merchant seed: %d name(s) the installation's lists no longer carry removed.", retired)
    inserted = await bulk_upsert_aliases(
        db, await _placeable_entries(db), source="curated", commit_every=commit_every
    )
    await db.flush()
    await db.execute(delete(Merchant).where(
        Merchant.source == "curated", ~exists(select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id))))
    if commit_every:
        gap = await curated_seed_gap(db)
        if gap:
            logger.warning(
                "Curated merchant seed is incomplete: %d of %d aliases missing. "
                "Re-run the seed to close the gap (it is an upsert).",
                gap, len(_curated_entries()),
            )
    return inserted
