"""
scripts/init_db.py — Initialize the Balance database.

Runs all pending Alembic migrations and verifies WAL mode is active.
Safe to run multiple times (idempotent).

Usage:
    cd /opt/balance/backend
    python -m scripts.init_db
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Ensure the backend/ directory is on sys.path when run directly
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from alembic import command
from app.core.config import get_settings
from app.core.database import engine
from app.models.app_setting import NEWEST_CONTRACTION_KEY

BACKEND_DIR = Path(__file__).resolve().parents[1]


async def _stamped_revisions() -> set[str]:
    """The revision(s) the database says it is at; empty for a database never migrated."""
    try:
        async with engine.connect() as conn:
            rows = await conn.execute(text("SELECT version_num FROM alembic_version"))
            return {row[0] for row in rows}
    except OperationalError:
        return set()
    finally:
        await engine.dispose()


async def _newest_contraction() -> str | None:
    """The newest revision with an `upgrade_floor` the database went through, as `alembic/env.py`
    wrote it down; None when it went through none."""
    try:
        async with engine.connect() as conn:
            return await conn.scalar(
                text("SELECT value FROM app_settings WHERE key = :key"), {"key": NEWEST_CONTRACTION_KEY}
            )
    except OperationalError:
        return None
    finally:
        await engine.dispose()


def run_migrations() -> None:
    """Run all pending Alembic migrations — unless the database is AHEAD of this code.

    A DATABASE AHEAD OF THE CODE STARTS (#1361), UNLESS IT LOST SOMETHING THIS CODE READS (#1953).
    The unit runs this on every start, and `upgrade head` fails on a revision the code does not
    know: roll the code back after an update that migrated — the path ADR-0010 calls safe — and the
    backend did not start at all. A newer revision that only adds leaves everything this code
    reads, so that database is left alone and the start goes on; updating the code again brings the
    two level. A newer revision that removes (one with `upgrade_floor`, #1320) does not, and this
    code cannot tell from migration files it does not have: the run that applied it wrote the
    newest such revision into the database (`alembic/env.py`), and one this code does not know
    refuses the start, with the way back.
    """
    alembic_cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    known = {rev.revision for rev in ScriptDirectory.from_config(alembic_cfg).walk_revisions()}
    ahead = sorted(asyncio.run(_stamped_revisions()) - known)
    if ahead:
        contraction = asyncio.run(_newest_contraction())
        if contraction is not None and contraction not in known:
            print(
                f"✗  The database is at revision {', '.join(ahead)} and went through migration "
                f"{contraction}, which removed something this older code still reads, so this code "
                "does not start on it: update the code again, or restore the database copy from "
                "before the update (sudo bash scripts/restore_pre_update_snapshot.sh; "
                'docs/self-hosting/backup-and-recovery.md, "Finishing a rolled-back deploy").',
                file=sys.stderr,
            )
            sys.exit(1)
        print(
            f"⚠  The database is at revision {', '.join(ahead)}, which this code does not know: it "
            "is AHEAD of the code (the code was rolled back after an update that migrated). None of "
            "the migrations past this code removes anything, so it is left as it is and the start "
            "goes on. Update the code again to bring them level."
        )
        return
    print("▶  Running Alembic migrations…")
    command.upgrade(alembic_cfg, "head")
    print("✓  Migrations applied.")


async def verify_database() -> None:
    """
    Connect to the database and verify:
    1. WAL mode is active.
    2. All expected tables exist.
    """
    expected_tables = {
        "accounts",
        "categories",
        "transactions",
        "rules",
        "net_worth_snapshots",
    }

    async with engine.begin() as conn:
        # Check WAL mode
        result = await conn.execute(text("PRAGMA journal_mode"))
        journal_mode: str = result.scalar()
        if journal_mode != "wal":
            print(f"✗  WAL mode not active — got '{journal_mode}'", file=sys.stderr)
            sys.exit(1)
        print(f"✓  SQLite journal_mode = {journal_mode}")

        # Check tables
        result = await conn.execute(
            text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
        )
        existing_tables = {row[0] for row in result.all()}
        missing = expected_tables - existing_tables
        if missing:
            print(f"✗  Missing tables: {missing}", file=sys.stderr)
            sys.exit(1)
        print(f"✓  Tables verified: {', '.join(sorted(existing_tables))}")

        # Check seed categories
        result = await conn.execute(
            text("SELECT COUNT(*) FROM categories WHERE is_system = 1")
        )
        system_count: int = result.scalar()
        print(f"✓  System categories: {system_count}")

    await engine.dispose()


async def load_db_settings() -> None:
    """The settings kept in the database (`app_settings`), as the backend loads them at its start.

    THE COUNTRY IS ONE OF THEM (#1871). Chosen at the first start's setup or in Settings, it is a
    row in the database and not a line in `.env`, and this script runs before the backend at every
    start: read from the defaults it was the Netherlands, so every restart of an American
    installation loaded the European places the backend then retired, and filed the names both
    curated lists carry under the Dutch list's category until the backend's seed filed them back.
    A database that cannot be read keeps the `.env` settings, as the backend does."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.settings_store import load_settings_overrides

    try:
        async with AsyncSession(engine) as db:
            await load_settings_overrides(db)
    except Exception as exc:  # a start never fails over a preference
        print(f"⚠  The settings kept in the database could not be read ({type(exc).__name__}); the start goes on with .env.")
    finally:
        await engine.dispose()


async def seed_merchants_from_fixture() -> None:
    """Load the places fixture (Overture Maps + Foursquare chains, ``source='places'``) for every
    country it carries, and retire any OSM rows an older install still carries.

    The fixture holds all 31 supported countries and every one of them is loaded (owner,
    22 September 2026). Idempotent: ``merchant_fixture.adopt_places_seed`` skips what is there and
    never touches a curated or user alias. A fixture that cannot be read keeps the places already
    loaded and the start goes on (#1585): a broken deflate block went up through here, and the unit
    runs this before the backend, so systemd started it again and again.
    """
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker as _sessionmaker

    from app.services import merchant_fixture
    from app.services.merchant_seed import retire_unlisted_curated

    if not merchant_fixture.fixture_file().exists():
        print("  Merchant fixture not found — skipping (it ships with the release; see data/NOTICE-places.md).")
        return

    Session = _sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as db:
        # A curated name the lists no longer carry goes before the places load, so they take it (#2152).
        await retire_unlisted_curated(db)
        result = await merchant_fixture.adopt_places_seed(db)
        await db.commit()
    await engine.dispose()
    if merchant_fixture.fixture_state == "unreadable":
        print("⚠  Places fixture could not be read — the start goes on without it; the places already loaded are kept.")
        return
    if result["osm_aliases_removed"]:
        print(f"  Retired the OSM seed: {result['osm_aliases_removed']:,} aliases, {result['osm_merchants_removed']:,} merchants.")
    if result["places_replaced"]:
        print(f"  New fixture version: {result['places_replaced']:,} places merchants replaced.")
    if result["countries_loaded"]:
        print(f"✓  Places fixture loaded: {result['places_inserted']:,} new aliases for {result['countries_loaded']} country(ies).")
    else:
        print("  Places fixture already at this version for this install's countries — nothing to load.")


async def seed_curated_dictionary() -> None:
    """Seed the curated merchant dictionary from app/data/curated_merchants.json.

    Idempotent, run on every init. The curated list is the accurate cold-start brain
    and tracks the JSON directly, so additions flow to fresh installs without
    regenerating any fixture (OSM breadth is the offline fixture above; Wikidata is
    no longer used).

    ASKED FIRST, AND SEEDED ONLY WHEN THAT WOULD CHANGE SOMETHING (#1528). The whole upsert ran at
    every start: on production (25 September 2026) this script took 5.6-9.3 s of a 20 s restart,
    most of it here, for a list that had not changed. `curated_seed_needed` asks the table whether
    the list has names it lacks or files under another category, or an alias the hygiene rule
    refuses. A list or a normaliser that changed, a places reload that put its own category back
    on a curated name, a seed that died mid-way and a restored copy all answer yes; a restart
    where nothing changed costs that one read."""
    from sqlalchemy.ext.asyncio import AsyncSession
    from sqlalchemy.orm import sessionmaker as _sessionmaker

    from app.services.merchant_seed import curated_seed_needed, seed_curated_merchants

    Session = _sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with Session() as db:
        if await curated_seed_needed(db):
            # Batched: one transaction over the whole curated list held SQLite's single writer for
            # 41-66 seconds on every fresh install (#426). Committing in batches releases the lock
            # between them; a crash mid-seed leaves a gap that `curated_seed_gap` reports and a
            # re-run closes, because the seed is an upsert.
            added = await seed_curated_merchants(db, commit_every=50)
            await db.commit()
            print(f"✓  Curated merchant dictionary seeded ({added:,} new aliases).")
        else:
            print("  Curated merchant dictionary already matches the list — nothing to seed.")
    await engine.dispose()


async def record_no_earlier_reset() -> None:
    """A database made from nothing here had no categorisation reset by the code before #1889, so
    the first start's put-back (`main._restore_shipped_categorisation`) has nothing to bring back.
    Recorded as done, it leaves the places marker just written alone, and the start's loader does
    not walk the 213,071 names again (38 s inside the E2E suite, #2138)."""
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.services.start_jobs import mark_done_for_this_version

    async with AsyncSession(engine) as db:
        await mark_done_for_this_version(db, "restore_shipped_categorisation")
    await engine.dispose()


def main() -> None:
    settings = get_settings()
    print("\n  Balance Database Initializer")
    print(f"  Database : {settings.DATABASE_URL}")
    print(f"  Debug    : {settings.DEBUG}\n")

    made_from_nothing = not asyncio.run(_stamped_revisions())
    run_migrations()
    asyncio.run(verify_database())
    asyncio.run(load_db_settings())              # the installation's country decides what loads
    asyncio.run(seed_merchants_from_fixture())   # offline OSM breadth
    asyncio.run(seed_curated_dictionary())        # accurate brain (tracks curated_merchants.json)
    if made_from_nothing:
        asyncio.run(record_no_earlier_reset())

    print("\n  Database ready. Start the API with:\n")
    # Loopback-only: the backend is never bound to a public interface; the frontend proxies to it.
    print("    uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload\n")


if __name__ == "__main__":
    main()
