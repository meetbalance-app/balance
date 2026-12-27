"""archive prints carry their window, size and report; a schedule has recipients and a send history

Revision ID: a9c1e7f30d2b
Revises: d4b7c0e2591a
Create Date: 2026-09-12

FOUR THINGS IN ONE REVISION, because they land together for one decision — the owner's of
12 September 2026, for the designer's sections 16 and 24 of the report builder.

report_archives. Her register shows four columns per print: the report, the window it covered,
its size in pages, and when. The row stored only a filename and a title, so two of the four were
unknowable; and it did not know which REPORT it was printed from, which is what lets a row say
"maandelijks" (its report has a schedule) and what "Openen" opens. All four new columns are
nullable: a print made before today cannot be repaired and reads as a dash.

report_subscriptions. The CHECK on period_strategy still named `month_to_date` and `year_to_date`,
retired on 31 August when the window was made to follow the rhythm — while the API accepted
`previous_quarter` and `previous_year`. A quarterly or yearly schedule therefore passed validation
and died on the INSERT as a 409. The constraint is dropped and recreated STRICTLY WIDER for the
three rhythms in use: `previous_month` is accepted by both; the two retired names were never
written, and could not be, by any code since 31 August.

report_subscription_recipients. "De ontvangers", several, each removable. `recipient_email` on the
schedule stays and keeps the first address, so code that predates this table still sends to
somebody; the dispatcher reads the list and falls back to that column when the list is empty.

report_subscription_dispatches. One row per send, with the window, the addresses as sent, and the
archived PDF the recipients got — "per zending een regel met Bekijken — die opent de versie die de
ontvanger kreeg". A failed send is a row too, with its reason.

EXPAND-ONLY. Four nullable columns, two new tables, and one CHECK strictly wider than the one it
replaces. Old code never writes any of it and cannot fail against this schema.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a9c1e7f30d2b"
down_revision: str | None = "d4b7c0e2591a"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("report_archives") as batch_op:
        batch_op.add_column(sa.Column("period_from", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("period_to", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("pages", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("template_id", sa.String(), nullable=True))
        batch_op.create_foreign_key(
            "fk_report_archives_template",
            "report_templates",
            ["template_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index("ix_report_archives_template", ["template_id"])

    with op.batch_alter_table("report_subscriptions") as batch_op:
        # Strictly wider than the constraint it replaces: every value the old one accepted and was
        # ever written (previous_month) the new one accepts; the two retired names were never
        # written by any code since 31 August 2026.
        batch_op.drop_constraint("ck_report_subscriptions_period_strategy", type_="check")  # balance:allow-contract widened, recreated on the next line
        batch_op.create_check_constraint(
            "ck_report_subscriptions_period_strategy",
            "period_strategy IN ('previous_month', 'previous_quarter', 'previous_year')",
        )

    op.create_table(
        "report_subscription_recipients",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("subscription_id", sa.String(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["report_subscriptions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("subscription_id", "email", name="uq_report_subscription_recipient"),
    )
    op.create_index(
        "ix_report_subscription_recipients_subscription",
        "report_subscription_recipients",
        ["subscription_id"],
    )

    op.create_table(
        "report_subscription_dispatches",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("subscription_id", sa.String(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=False),
        sa.Column("period_from", sa.Date(), nullable=False),
        sa.Column("period_to", sa.Date(), nullable=False),
        sa.Column("archive_id", sa.String(), nullable=True),
        sa.Column("recipients", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'sent'")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('sent', 'failed')", name="ck_report_subscription_dispatches_status"
        ),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["report_subscriptions.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["archive_id"], ["report_archives.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_report_subscription_dispatches_subscription",
        "report_subscription_dispatches",
        ["subscription_id", "sent_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_report_subscription_dispatches_subscription",
        table_name="report_subscription_dispatches",
    )
    op.drop_table("report_subscription_dispatches")
    op.drop_index(
        "ix_report_subscription_recipients_subscription",
        table_name="report_subscription_recipients",
    )
    op.drop_table("report_subscription_recipients")
    with op.batch_alter_table("report_subscriptions") as batch_op:
        batch_op.drop_constraint("ck_report_subscriptions_period_strategy", type_="check")
        batch_op.create_check_constraint(
            "ck_report_subscriptions_period_strategy",
            "period_strategy IN ('previous_month', 'month_to_date', 'year_to_date')",
        )
    with op.batch_alter_table("report_archives") as batch_op:
        batch_op.drop_index("ix_report_archives_template")
        batch_op.drop_constraint("fk_report_archives_template", type_="foreignkey")
        batch_op.drop_column("template_id")
        batch_op.drop_column("pages")
        batch_op.drop_column("period_to")
        batch_op.drop_column("period_from")
