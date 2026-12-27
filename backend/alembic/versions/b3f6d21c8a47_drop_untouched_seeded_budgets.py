"""drop the seeded monthly budgets, on an install that never expressed a budget of its own

Revision ID: b3f6d21c8a47
Revises: a9c17e40b2f5
Create Date: 2026-08-30

NOBODY EVER CHOSE THESE. Migration 001 seeds eight categories with a `monthly_budget` — Groceries
400, Transport 200, Dining 150, and five more, 1,200 in total. They are invisible while the ledger
is empty (the card shows "start with one category, groceries is the easiest"), and the moment a
single transaction lands in one of them the card says **"113 of 600 budgeted, 487 left"** — a
sentence about a decision the reader never made. Measured on a fresh install, 30 August 2026
(#750). A ceiling nobody set is not a budget.

The seed in 001 is deliberately left alone: an applied migration is not rewritten. A new install
runs 001 and then this, and ends with no ceilings; an existing install runs only this.

THE TEST IS AT INSTALL LEVEL, AND THE PER-ROW VERSION IS WHY. The first draft asked, per category,
"is this row still untouched": value still equal to the seed, `updated_at` not later than
`created_at`, no envelope posting. Run against three real databases it cleared NOTHING — including
a virgin one, where it should have cleared all eight. The reason is worth keeping, because both
signals look sound and neither measures anything:

  - `updated_at` is already later than `created_at` on 29 of 30 categories in a database that has
    just been created. The later migrations (the taxonomy slim, the renames) rewrite those rows
    during the first `alembic upgrade head`, so "the row was edited" is true from birth.
  - there are 16 envelope postings in a database holding zero transactions, and on both real
    databases inspected every posting carries `source_type` `system` or `month_close`. Not one was
    made by a person, so "a posting exists" says nothing about adoption.

What can be measured without guessing is whether the reader has EVER expressed a budget of their
own: a ceiling that differs from its seeded amount, or a ceiling on a category that was never
seeded. Either is proof of an opinion, and then every ceiling stays — including the ones still
sitting at their default, because somebody who budgets has adopted the set they budget within.

Per-row was unanswerable for the opposite reason: "still 400" and "chose 400" are the same row.

MEASURED BEFORE IT WAS WRITTEN, on four databases:
    fresh (empty)      8 ceilings, no opinion  -> all 8 cleared
    day one            8 ceilings, no opinion  -> all 8 cleared
    synthetic demo    18 ceilings, opinion     -> nothing cleared (cat_salary 3850 is not seeded)
    a real install    10 ceilings, opinion     -> nothing cleared (Groceries sits at 1000)

THE COST, stated rather than discovered later: an install that has data and has never touched a
budget keeps its eight phantom ceilings. After the first transaction there is no signal that tells
a default from a choice, and this refuses to guess in the direction that deletes.

Expand-only: no schema is written. The downgrade restores the seeded amounts, and only on rows
that are still at zero — a reader who set their own ceiling after the upgrade must not have it
overwritten on the way back.
"""
import sqlalchemy as sa

from alembic import op

revision = "b3f6d21c8a47"
down_revision = "a9c17e40b2f5"
branch_labels = None
depends_on = None

# The eight, as a freshly migrated database actually holds them (read off one on 2026-08-30, not
# off the literal in 001 — that predates the taxonomy rename and would not match).
SEEDED = {
    "cat_groceries": 400.0,
    "cat_transport": 200.0,
    "cat_dining": 150.0,
    "cat_health": 100.0,
    "cat_shopping": 100.0,
    "cat_home": 100.0,
    "cat_clothing": 100.0,
    "cat_personal_care": 50.0,
}

# Half a cent — wide enough to survive a float round-trip, far too narrow to catch a ceiling
# anyone chose. Money is Float by settled decision (ADR-0003), so this is a tolerance and never
# an `=`, which that decision forbids on a money path.
TOLERANCE = 0.005


def _has_own_budget(conn) -> str | None:
    """The one thing that can be established: has this reader ever set a budget themselves?

    Returns the evidence (for the log) or ``None`` when there is none.
    """
    rows = conn.execute(
        sa.text(
            "SELECT id, monthly_budget FROM categories "
            "WHERE monthly_budget IS NOT NULL AND monthly_budget > 0"
        )
    )
    for cid, amount in rows:
        if cid not in SEEDED:
            return f"{cid} carries a budget and was never seeded with one"
        if abs(float(amount) - SEEDED[cid]) > TOLERANCE:
            return f"{cid} is set to {float(amount):.2f}, not its seeded {SEEDED[cid]:.2f}"
    return None


def upgrade() -> None:
    conn = op.get_bind()
    evidence = _has_own_budget(conn)
    if evidence is not None:
        print(
            f"[b3f6d21c8a47] budgets left untouched — this install sets its own ({evidence})."
        )
        return
    result = conn.execute(
        sa.text("UPDATE categories SET monthly_budget = 0 WHERE id IN :ids").bindparams(
            sa.bindparam("ids", expanding=True)
        ),
        {"ids": list(SEEDED)},
    )
    print(
        f"[b3f6d21c8a47] cleared {result.rowcount} seeded budget(s) — this install never set one "
        "of its own, so every ceiling present was the seed."
    )


def downgrade() -> None:
    """Put the seeded amounts back, but only on rows still at zero.

    A reader who set their own ceiling AFTER the upgrade must not have it overwritten by a
    downgrade — the same asymmetry as the upgrade, pointing the other way.
    """
    conn = op.get_bind()
    for cid, amount in SEEDED.items():
        conn.execute(
            sa.text(
                "UPDATE categories SET monthly_budget = :amount "
                "WHERE id = :cid AND (monthly_budget IS NULL OR monthly_budget = 0)"
            ),
            {"amount": amount, "cid": cid},
        )
