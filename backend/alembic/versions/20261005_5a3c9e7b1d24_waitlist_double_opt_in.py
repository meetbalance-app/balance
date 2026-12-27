"""waitlist double opt-in — the confirmation, the language, the launch mail and the fingerprints

Revision ID: 5a3c9e7b1d24
Revises: baf6fcf69c55
Create Date: 2026-10-05

#2080, the owner's decisions of 5 October 2026. A signup waits for the reader's own click in a
confirmation mail before it is on the list, an unsubscribe leaves only a keyed fingerprint of the
address, and the rows go on fixed terms.

WHAT IT ADDS, all of it nullable, so nothing the previous code writes is refused:
- on `waitlist_signups`: `locale` (the language the mails and pages speak), `confirmed_at` (set
  only by the reader's click), `confirmation_sent_at` (one mail per address a day, and the seven
  days a pending row waits are counted from it) and `launch_mailed_at` (a second launch run mails
  nobody twice);
- `waitlist_unsubscribes`: one fingerprint (an HMAC of the address under the waitlist's own key)
  and the moment, per unsubscribed address.

THE ROWS ALREADY THERE never confirmed, and nothing confirms them here: they keep a NULL
`confirmed_at`, so they are on no list. The daily job sends each one confirmation mail once a
mailer is set (the owner's answer 2a), and a row not clicked within seven days goes.

EXPAND-ONLY. `source` stays: the code of this build neither reads nor writes it, and the drop comes a
release later with an upgrade floor on this revision, as a contraction must (#1933).
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5a3c9e7b1d24"
down_revision: str | None = "baf6fcf69c55"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_NEW_COLUMNS = (
    ("locale", sa.String(length=8)),
    ("confirmed_at", sa.DateTime()),
    ("confirmation_sent_at", sa.DateTime()),
    ("launch_mailed_at", sa.DateTime()),
)


def upgrade() -> None:
    for name, kind in _NEW_COLUMNS:
        op.add_column("waitlist_signups", sa.Column(name, kind, nullable=True))
    op.create_table(
        "waitlist_unsubscribes",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False, unique=True),
        sa.Column("unsubscribed_at", sa.DateTime(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("waitlist_unsubscribes")  # balance:allow-contract: the downgrade of this revision's own table
    with op.batch_alter_table("waitlist_signups") as batch_op:
        for name, _kind in reversed(_NEW_COLUMNS):
            batch_op.drop_column(name)  # balance:allow-contract: the downgrade of this revision's own columns
