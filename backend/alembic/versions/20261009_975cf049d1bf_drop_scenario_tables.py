"""drop the scenario tables and report_archives.is_scenario/scenario_name — nothing has read them since #1392

Revision ID: 975cf049d1bf
Revises: 69ed0036918c
Create Date: 2026-10-09

#1911. #1392 (in v0.4.0) took scenario planning out of the app: nothing reads or writes `scenarios`,
`scenario_events` or `scenario_run_cache` since, nor the two columns only a scenario export wrote.
They stayed one release because the code before #1392 still read them, and the updater's code-only
rollback would have put that code back on a schema without them (`scripts/check_migration_expand_only.py`).
The owner's go-ahead of 5 October 2026 waited on a count on production: no archived report there is
a simulation (7 October), so no title changes here.

THE FLOOR, as `0e946cf7605d` (#1320) has it. An update fetches `main`, so an installation last
migrated before #1392 could jump straight here, with the code that reads the tables as its rollback
target. `upgrade_floor` names the first revision written after #1392, `77dbe0b419fe`, which v0.4.0
carries; `0e946cf7605d` is older than #1392 and is the head of its commit. `alembic/env.py` refuses
a database from before the floor before the run's first migration, with `upgrade_floor_refusal`.
Every version from the floor on still maps the tables (the account takeover, the category delete,
the archive's two columns), but also keeps the newest contraction (#1953, in before the floor): rolled
back onto this schema, it refuses to start, naming the way back, rather than failing at those places.

ONE TRANSACTION. The driver opens one only before its first INSERT/UPDATE/DELETE, so the first write
is a row that changes nothing, as in `77dbe0b419fe`: a failure in the archive's rebuild then takes
the three drops back with it. The rebuild copies every other column, index and key of
`report_archives`; the send log's `archive_id` keeps pointing at the same ids.

The downgrade puts the tables back as `034_add_scenarios_foundation` made them, with `amount_minor`
and its two triggers as `4f7a2c9e1b85` added them (its own trigger text), and the two columns, empty.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "975cf049d1bf"
down_revision: str | None = "69ed0036918c"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

upgrade_floor = "77dbe0b419fe"
upgrade_floor_refusal = (
    "This database was last updated by a Balance older than v0.4.0, which still reads tables this\n"
    "version removes, so the update stopped before its first migration: the database is unchanged.\n"
    "Update to v0.4.0 first and let it bring the database to v0.4.0, then update again\n"
    '(docs/self-hosting/updating.md, "An update that asks for v0.4.0 first").'
)

MONEY_MIGRATION = "4f7a2c9e1b85"
TWIN_TRIGGERS = ("money_minor_scenario_events_amount_ins", "money_minor_scenario_events_amount_upd")


def upgrade() -> None:
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.drop_table("scenario_run_cache")  # balance:allow-contract readers gone since #1392 (v0.4.0); refused from before it by upgrade_floor
    op.drop_table("scenario_events")  # balance:allow-contract readers gone since #1392 (v0.4.0); refused from before it by upgrade_floor
    op.drop_table("scenarios")  # balance:allow-contract readers gone since #1392 (v0.4.0); refused from before it by upgrade_floor
    with op.batch_alter_table("report_archives") as batch_op:
        batch_op.drop_column("is_scenario")  # balance:allow-contract readers gone since #1392 (v0.4.0); refused from before it by upgrade_floor
        batch_op.drop_column("scenario_name")  # balance:allow-contract readers gone since #1392 (v0.4.0); refused from before it by upgrade_floor


def downgrade() -> None:
    op.add_column("report_archives", sa.Column("is_scenario", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("report_archives", sa.Column("scenario_name", sa.String(length=255), nullable=True))
    op.create_table(
        "scenarios",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("auth_users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_scenarios_user", "scenarios", ["user_id"])
    op.create_table(
        "scenario_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("scenario_id", sa.String(), sa.ForeignKey("scenarios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="EUR"),
        sa.Column("category_id", sa.String(), sa.ForeignKey("categories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("account_id", sa.String(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("note", sa.String(length=1000), nullable=True),
        sa.Column("recurrence_rule", sa.String(length=120), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "event_type IN ('income','expense','transfer','investment')",
            name="ck_scenario_events_event_type",
        ),
        sa.CheckConstraint("amount > 0", name="ck_scenario_events_amount_gt_zero"),
    )
    op.create_index("ix_scenario_events_scenario_date", "scenario_events", ["scenario_id", "event_date"])
    op.add_column("scenario_events", sa.Column("amount_minor", sa.Integer(), nullable=True))
    script = op.get_context().script
    if script is None:
        raise RuntimeError("the downgrade reads the money migration's triggers through alembic/env.py")
    ddl = script.get_revision(MONEY_MIGRATION).module.trigger_ddl()
    for name in TWIN_TRIGGERS:
        op.execute(ddl[name])
    op.create_table(
        "scenario_run_cache",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("scenario_id", sa.String(), sa.ForeignKey("scenarios.id", ondelete="CASCADE"), nullable=False),
        sa.Column("from_date", sa.Date(), nullable=False),
        sa.Column("to_date", sa.Date(), nullable=False),
        sa.Column("output_json", sa.JSON(), nullable=False),
        sa.Column("generated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("json_valid(output_json)", name="ck_scenario_run_cache_output_json"),
        sa.UniqueConstraint("scenario_id", "from_date", "to_date", name="uq_scenario_run_cache_window"),
    )
    op.create_index("ix_scenario_run_cache_scenario", "scenario_run_cache", ["scenario_id"])
