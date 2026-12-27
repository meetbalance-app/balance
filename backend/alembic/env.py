from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection
from logging.config import fileConfig

from alembic.runtime.migration import MigrationContext
from alembic.script.revision import RevisionError
from alembic.util import CommandError
from sqlalchemy import inspect, pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

import app.models  # noqa: F401 — registers all ORM models against Base.metadata
from alembic import context

# Load app settings and all models before Alembic inspects metadata
from app.core.config import get_settings
from app.models.app_setting import NEWEST_CONTRACTION_KEY
from app.models.base import Base

settings = get_settings()

# ── Alembic Config ────────────────────────────────────────────────────────────

config = context.config

# Override sqlalchemy.url with the value from app settings
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL)

# Configure logging from alembic.ini ONLY for standalone CLI runs (`alembic ...`), where the
# app hasn't set up logging yet. When migrations run IN-PROCESS at app startup the root logger
# already has the app's handlers — calling fileConfig() there would tear down the structured
# JSON logging, the sensitive-data redaction filter and the rotating file handler (and, with
# disable_existing_loggers, silence every app logger). So skip it when logging is already set up.
if config.config_file_name is not None and not logging.getLogger().handlers:
    fileConfig(config.config_file_name)

# Tell Alembic which metadata to compare against for autogenerate
target_metadata = Base.metadata


# ── Migration runners ─────────────────────────────────────────────────────────

def run_migrations_offline() -> None:
    """
    Run migrations in 'offline' mode (no live DB connection).
    Generates raw SQL that can be applied manually.
    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        # Required for SQLite: Alembic uses batch mode to emulate ALTER TABLE
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def refuse_a_jump_past_an_upgrade_floor() -> None:
    """A CONTRACTION WAITS FOR ITS RELEASE (#1320). A migration that removes what earlier code still
    read declares `upgrade_floor`: the first revision written after that code stopped reading it. A
    database that comes from before the floor was last run by code that still reads it, and the
    updater's code-only rollback would put that code back on a schema without it. So a run that
    would apply such a migration to such a database is refused HERE, before its first migration: in
    the migration itself the ones before it would already have run, each committed on its own
    (SQLite's DDL is not transactional to Alembic). A new database has no earlier code and passes;
    a downgrade, or a run that stops short of the migration, applies nothing that removes."""
    migration_context = context.get_context()
    current = migration_context.get_current_heads()
    destination = migration_context.opts.get("destination_rev")
    script = migration_context.script
    if not current or destination is None or script is None:
        return
    try:
        pending = list(script.iterate_revisions(destination, current))
    except RevisionError:
        return  # a downgrade, or a revision Alembic itself refuses below
    passed = {sc.revision for sc in script.iterate_revisions(current, "base")}
    for sc in reversed(pending):  # oldest first, so the refusal names the step that goes through (#2224)
        floor = getattr(sc.module, "upgrade_floor", None)
        if floor is not None and floor not in passed:
            raise CommandError(sc.module.upgrade_floor_refusal)


def record_the_newest_contraction(ctx: MigrationContext, heads: Collection[str]) -> None:
    """THE DATABASE KEEPS WHAT IT LOST (#1953). Code rolled back past a contraction cannot see it in
    migration files it does not have, so the database says it: the newest revision with an
    `upgrade_floor` among its revisions, an `app_settings` row `scripts.init_db` reads when the
    database is ahead of the code. Called after every step, up or down, inside that step's own
    transaction, so a run that fails after the contraction still leaves the row; and once at the end
    of a run, so a database that went through one before this was written gets the row at its next
    start. Written only when it changes."""
    connection, script = ctx.connection, ctx.script
    if connection is None or script is None or not inspect(connection).has_table("app_settings"):
        return
    newest = next(
        (sc.revision for sc in script.iterate_revisions(tuple(heads), "base")
         if getattr(sc.module, "upgrade_floor", None) is not None),
        None,
    )
    key = {"key": NEWEST_CONTRACTION_KEY}
    if connection.scalar(text("SELECT value FROM app_settings WHERE key = :key"), key) == newest:
        return
    connection.execute(text("DELETE FROM app_settings WHERE key = :key"), key)
    if newest is not None:
        connection.execute(text("INSERT INTO app_settings (key, value) VALUES (:key, :value)"), {**key, "value": newest})


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        on_version_apply=lambda ctx, step, heads, run_args: record_the_newest_contraction(ctx, heads),
    )
    refuse_a_jump_past_an_upgrade_floor()
    with context.begin_transaction():
        context.run_migrations()
    migration_context = context.get_context()
    if migration_context.opts.get("destination_rev") is not None:  # `alembic current` only reads
        record_the_newest_contraction(migration_context, migration_context.get_current_heads())
        connection.commit()


async def run_async_migrations() -> None:
    """Run migrations against a live async SQLite connection."""
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


# ── Entry point ───────────────────────────────────────────────────────────────

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
