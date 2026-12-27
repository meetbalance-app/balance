#!/usr/bin/env python3
"""The demo seed builds a category tree the API would accept.

WHY THIS EXISTS. The review and screenshot instance is seeded by
``app.services.demo_data``, and for a while it wrote a tree no installation could reach: `Salary`
and `Freelance` stood at top level carrying 3850 and 700 as budgets, there was no `cat_income` to
hang them under, and seven subcategories carried a budget of their own. `POST /categories` and
`PATCH /categories/{id}` both refuse a budget under a parent that carries one, so those rows were
written around the API rather than through it.

THE FIRST RULE MOVED WITH THE API. It used to read "no budget on a subcategory"; the rule is now
one budget per BRANCH, so a group carrying nothing with budgeted envelopes inside it is a tree the
API would accept -- and it is the tree the designer's Budgets screen is built on.

WHAT THAT COST, which is the reason for a gate rather than a repair. Two bug reports came out of
that instance in one afternoon. #906 was filed against "the envelope board budgets income" —
measured entirely on figures no install can produce — and had to be withdrawn. #907's defect was
real and half its evidence had to be replaced. A fixture the product would refuse is not a fixture;
it is a different product, and every screenshot and design round taken on it inherits the risk.

HOW IT MEASURES. It RUNS the seeder against an in-memory database and reads the rows back, rather
than reading the source. The rows live in a local variable inside ``_seed_categories``, so a regex
over the file would be measuring the text that describes the tree instead of the tree — and the
first version of the fix is exactly the kind of change that leaves the comment behind.

WHAT IT DOES NOT CHECK: the database file an instance is actually serving. A box seeded before the
repair keeps its old tree until it is re-seeded, and that is operational rather than a property of
this repository. Pass ``--db <path>`` to judge one.

Run: cd backend && uv run --no-sync python scripts/check_demo_category_tree.py
     …                                    scripts/check_demo_category_tree.py --probe
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.data.shipped_categories import (  # noqa: E402 — after the path is set
    REGIONAL_CATEGORIES,
    SHIPPED_CATEGORIES,
)

#: The root every income category hangs under, and the two the shipped taxonomy puts there.
INCOME_ROOT = "cat_income"
INCOME_CHILDREN = ("cat_salary", "cat_freelance")

Row = tuple[str, str, str | None, float]


def seeded_rows(household: str = "nl") -> list[Row]:
    """(id, name, parent_id, monthly_budget) as the seeder itself writes them, for one of the
    demo's households (#1822): the Dutch one, or the American one in dollars."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.timezone import today_local
    from app.models.base import Base
    from app.models.category import Category
    from app.services.demo_data import _seed_categories
    from app.services.demo_household_us import seed_us_categories

    engine = create_engine("sqlite://")  # in memory, thrown away with the process
    Base.metadata.create_all(engine, tables=[Category.__table__])
    with Session(engine) as session:
        if household == "us":
            seed_us_categories(session, today_local())
        else:
            _seed_categories(session)
        session.commit()
        return [
            (c.id, c.name, c.parent_id, float(c.monthly_budget or 0.0))
            for c in session.query(Category).order_by(Category.id).all()
        ]


def file_rows(path: Path) -> list[Row]:
    """The same four columns out of a database an instance is serving."""
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        return [
            (r[0], r[1], r[2], float(r[3] or 0.0))
            for r in db.execute(
                "SELECT id, name, parent_id, monthly_budget FROM categories ORDER BY id"
            )
        ]


def judge(rows: list[Row], regional: tuple[tuple[str, str, str | None, str, bool], ...] = ()) -> list[str]:
    """The three rules, in the order the issue states them. Empty means the tree holds.

    ``regional`` is what the household's country adds to the shipped tree (#1798): the American
    household is an installation in the United States, and its set is held whole and in place the
    way the shipped tree is."""
    found: list[str] = []
    ids = {r[0] for r in rows}

    # ONE BUDGET PER BRANCH, which is what the API enforces since groups arrived. It used to read
    # "no budget on a subcategory", and that refused the very arrangement the designer's Budgets
    # screen is built on: a GROUP carrying no money, holding envelopes that carry theirs. What
    # cannot stand is a parent and its child both claiming, because the dashboard rolls the child's
    # spending into the parent's ceiling and reads the same euro in each.
    budget_of = {r[0]: r[3] for r in rows}
    doubled = [
        (r[0], r[2], r[3])
        for r in rows
        if r[2] is not None and r[3] > 0 and budget_of.get(r[2], 0.0) > 0
    ]
    if doubled:
        found.append(
            f"{len(doubled)} categor{'y' if len(doubled) == 1 else 'ies'} carr"
            f"{'ies' if len(doubled) == 1 else 'y'} a budget under a parent that carries one too, "
            f"which the API refuses on both POST and PATCH:\n"
            + "\n".join(f"      {cid} under {parent}: {amount:g}" for cid, parent, amount in doubled)
        )

    if INCOME_ROOT not in ids:
        found.append(f"there is no `{INCOME_ROOT}` — income has no root to hang under")
    else:
        parent_of = {r[0]: r[2] for r in rows}
        loose = [c for c in INCOME_CHILDREN if c in ids and parent_of[c] != INCOME_ROOT]
        if loose:
            found.append(
                f"{', '.join(loose)} do(es) not hang under `{INCOME_ROOT}`; the shipped taxonomy puts them there"
            )

    dangling = [(r[0], r[2]) for r in rows if r[2] is not None and r[2] not in ids]
    if dangling:
        found.append(
            "a parent_id names no row:\n"
            + "\n".join(f"      {cid} -> {parent}" for cid, parent in dangling)
        )
    # THE SHIPPED TREE, WHOLE AND IN PLACE (#1293). The seed wrote its own tree for a year — ids no
    # install has, eleven shipped ids missing — and the places fixture, loaded per category,
    # skipped 2,937 names on the review instance. Every shipped id must be a row, under the
    # parent the migrations give it; the reader's own extra categories beside them are fine.
    parent_of = {r[0]: r[2] for r in rows}
    absent = [cid for cid, _n, _p, _i, _s in (*SHIPPED_CATEGORIES, *regional) if cid not in ids]
    misplaced = [
        (cid, parent_of[cid], parent)
        for cid, _n, parent, _i, _s in (*SHIPPED_CATEGORIES, *regional)
        if cid in ids and parent_of[cid] != parent
    ]
    if absent:
        found.append(f"{len(absent)} shipped categor{'y is' if len(absent) == 1 else 'ies are'} not seeded: {', '.join(absent)}")
    if misplaced:
        found.append(
            "shipped categories under another parent than the migrations give them:\n"
            + "\n".join(f"      {cid}: seeded under {got}, shipped under {want}" for cid, got, want in misplaced)
        )
    return found


def probe() -> int:
    """Each rule, against a tree that breaks exactly it. A gate that cannot fail measures nothing."""
    us = REGIONAL_CATEGORIES["us"]
    cases: list[tuple[str, list[Row], tuple[tuple[str, str, str | None, str, bool], ...]]] = [
        (
            "a budget on a child whose parent is budgeted too",
            [("cat_income", "Income", None, 500.0), ("cat_salary", "Salary", "cat_income", 3850.0)],
            (),
        ),
        (
            "a shipped category that the seed leaves out",
            [(cid, n, p, 0.0) for cid, n, p, _i, _s in SHIPPED_CATEGORIES if cid != "cat_pets"],
            (),
        ),
        (
            "a shipped category under the wrong parent",
            [(cid, n, ("cat_wonen" if cid == "cat_insurance" else p), 0.0) for cid, n, p, _i, _s in SHIPPED_CATEGORIES],
            (),
        ),
        ("no income root", [("cat_salary", "Salary", None, 0.0)], ()),
        (
            "an American category the American household leaves out",
            [(cid, n, p, 0.0) for cid, n, p, _i, _s in (*SHIPPED_CATEGORIES, *us) if cid != "cat_card_payment"],
            us,
        ),
        ("a parent that is not there", [("cat_income", "Income", None, 0.0), ("cat_x", "X", "cat_gone", 0.0)], ()),
    ]
    bad = 0
    for name, rows, regional in cases:
        if judge(rows, regional):
            print(f"  [probe] caught: {name}")
        else:
            print(f"  [probe] MISSED: {name} — this gate would pass a tree that breaks it", file=sys.stderr)
            bad += 1
    return 1 if bad else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, help="judge a served database file instead of the seeder")
    ap.add_argument("--probe", action="store_true", help="prove each rule can fail")
    args = ap.parse_args()

    if args.probe:
        return probe()

    if args.db:
        if not args.db.is_file():
            print(f"[demo-tree] no database at {args.db}", file=sys.stderr)
            return 1
        judged = [(file_rows(args.db), str(args.db), ())]
    else:
        # BOTH HOUSEHOLDS (#1822): the Dutch seeder and the American one each lay their own budgets
        # and targets on the shipped tree, and either can break it on its own. The American one is
        # an installation in the United States, so the American set is held too (#1798).
        judged = [
            (seeded_rows("nl"), "the seeder (app/services/demo_data.py)", ()),
            (seeded_rows("us"), "the American seeder (app/services/demo_household_us.py)", REGIONAL_CATEGORIES["us"]),
        ]

    failed = False
    for rows, where, regional in judged:
        findings = judge(rows, regional)
        if findings:
            failed = True
            print(f"[demo-tree] {where} builds a tree the API would refuse:", file=sys.stderr)
            for f in findings:
                print(f"  - {f}", file=sys.stderr)
            continue
        print(f"[demo-tree] {len(rows)} categories from {where} — no branch carrying a budget at two levels, "
              f"income has its root, every parent resolves.")
    if failed:
        print(
            "\nThe demo instance is where screenshots, design rounds and bug reports are measured.\n"
            "A tree no installation can reach makes every figure taken from it unfalsifiable.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
