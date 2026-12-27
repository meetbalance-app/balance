#!/usr/bin/env python3
"""Every table the demo can show a visitor has rows in it, or says in writing why it does not.

WHY THIS EXISTS. The demo is where a visitor decides what Balance is. On 11 September 2026 it was
measured against the model list for the first time and thirty-two tables came back empty — among
them the whole report builder, which the comparison study calls the one axis where this product
stands alone. Nothing reported that. Every other demo gate asks whether the rows that ARE there are
shaped correctly (`check_demo_category_tree.py`); none of them asks whether they are there at all,
and a table nobody seeds is invisible in exactly the way an empty screen is: it looks finished.

The fault is structural rather than careless. A feature lands with its model, its endpoint, its
tests and its help section, and the seeder is a file in a different directory that no part of that
work touches. So the demo falls behind one feature at a time, and the gap is only ever found by
someone opening the demo and looking — which is the reader we are trying not to disappoint.

HOW IT MEASURES. It RUNS `_build_dataset` against an in-memory database and counts rows, the same
way `check_demo_category_tree.py` reads the tree it builds. Not the source: a seeder that imports a
model and never inserts one reads as covered to a regex, and that is precisely the shape of the
defect. Pass `--db <path>` to judge a database an instance is actually serving. The American
household (`demo_household_us`, #1822) is seeded and judged the same way, on its own (#1872): a
visitor meets either.

THE SCREENS BUILT ON THE ROWS (#1588). A table with rows can still leave its screen empty or wrong,
and the demo did both: it filed every row it booked, so the question screen had nothing to ask,
and its net-worth moments summed five accounts while the live figure summed everything, so every
net-worth screen showed a jump nobody made. So the seeder's database is also read through the code
that serves those screens (`measure_derived`, judged by `judge_derived`): at least one question, a
duplicate pair, a savings goal with a pace, no moment after today, the live figure closer to the
last moment than a typical month moves net worth, and the last two moments no further apart than
`JUMP_SHARE` of it. And no transaction after today (#1927): a bill booked on its day later in the
month is in the balance Safe to spend starts from and among the bills it sets apart as well.

THE TWO DIRECTIONS, and the second is what keeps the list honest:

    every mapped table            has rows, or an entry in EMPTY_BY_DESIGN saying why
    every EMPTY_BY_DESIGN entry   names a table that still exists

THE LIST ONLY EVER SHRINKS. That is the rule `check_help_ids.py` set and this one inherits: an
entry removed is a demo made richer, and the run prints how many are left. Never add an entry to
make a run pass — an entry is a decision that a visitor is not meant to see this, and it carries
the reason in its own text so the next reader can disagree with it. The rule was a sentence and the
list grew from 20 to 22 with every check green, so its names are pinned in `EMPTY_BY_DESIGN_PIN`
(#1594): an entry the pin does not hold fails, and so does a pinned name that left the list.

WHAT IT DOES NOT CHECK, because a gate that hides its reach goes blind:
  - Whether the rows are any GOOD, beyond the screens above. Ten identical placeholder rows pass the
    count. `check_demo_category_tree.py` is the one gate here that judges shape, and only for
    categories.
  - Whether a FILE behind a row exists. A report archive or an attachment is a row plus bytes on
    disk, and this counts the row.
  - Whether the demo instance is serving this seed. A box seeded last month keeps last month's
    tables until it is re-seeded; `--db` counts one's tables and reads none of its screens, and
    that is operational rather than a property of this repository.
  - Enumerations that are not stored. Auto-assign strategies are chosen at request time and leave
    no column behind, so no reading of the database can say whether the demo exercises all eight.
    The stored half — target kinds — IS checked below.

Run: cd backend && uv run --no-sync python scripts/check_demo_completeness.py
     …                                    scripts/check_demo_completeness.py --probe
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sqlite3
import statistics
import sys
from dataclasses import dataclass
from datetime import date
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

#: What a table name may look like before it is interpolated into a count. See `file_counts`.
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: Tables a visitor is not meant to meet, each with the reason a reader can argue with.
#:
#: THE LIST ONLY SHRINKS. An entry says one of two things and never a third: a visitor is better
#: off without this, or the product cannot put it there yet AND the line names what unblocks it.
#: It is never a way to make a red run green.
EMPTY_BY_DESIGN: dict[str, str] = {
    # ── Credentials and sessions. A demo that ships a session is a demo that ships a way in ──
    "auth_sessions": "a seeded session is a seeded way in",
    "auth_webauthn_credentials": "a passkey belongs to a device, and the demo has none",
    "auth_webauthn_challenges": "a challenge is valid for seconds and means nothing at rest",
    "auth_recovery_codes": "printing recovery codes into a public database is the fault they prevent",
    "auth_password_reset_tokens": "a reset link is a way in, minted on the host; the demo has no host side",
    "login_audit": "an audit trail of logins that never happened teaches a reader nothing",
    "activity_events": "the activity log is blurred behind 'Not available in demo' (registry.ts: "
    "demoLocked) because a public demo's access rows are other visitors' addresses — and rows of "
    "things nobody did teach nothing, the same reason as login_audit",
    "api_keys": "an API key in a public demo is a live credential",
    # ── The bank connection. The demo has no consent and must not look as though it has ──
    "enable_banking_sessions": "there is no PSD2 consent behind a demo, and a row saying otherwise "
    "is the one claim on this product that must never be faked",
    "enable_banking_session_accounts": "same consent, same reason",
    "push_subscriptions": "a push endpoint is a real browser's address",
    # ── Not the product. These belong to the marketing site and the operator ──
    "waitlist_signups": "the landing page's mailing list, not a feature of the app",
    "waitlist_unsubscribes": "the fingerprints that list's unsubscribes leave, not a feature of the app",
    "founding_surveys": "the founding round's questionnaire, not a feature of the app",
    # ── Cannot be seeded yet, and the line says what would change that ──
    "transaction_attachments": "a receipt is a row PLUS bytes, and the bytes belong under "
    "backend/storage/attachments/ — which the hardened unit mounts read-only (only backend/.env "
    "and backend/data are writable). Rows without files would give the demo an inbox whose every "
    "download is a 404, which is worse than an empty one. Unblocked by the parked delivery that "
    "moves attachments under backend/data/; remove this line the day it lands",
    # ── Derived or per-reader state, where an empty table IS the honest first-run state ──
    "reader_preferences": "what THIS reader chose; a seeded preference is someone else's choice",
    "dashboard_alert_acknowledgements": "an acknowledgement is a reader dismissing their own alert",
    "recurring_tab_overrides": "a reader's own correction to what the app detected",
    "account_hide_periods": "a period opens when the reader hides an account or switches one off "
    "(#1974); every demo account counts, so there is none",
    "city_coordinates": "places the reader's own transactions had Balance look up (Nominatim, before "
    "#1312) — somebody's location history, which a demo does not invent",
}

#: THE PIN (#1594). Edit ONLY by deleting a name, in the change that seeds its table. A new table a
#: visitor must never meet (a credential, a session) is the one reason to add one, and the diff
#: then shows the pin loosened — which is the point: an entry is a decision, not a way to go green.
EMPTY_BY_DESIGN_PIN = frozenset({
    "activity_events",
    "api_keys",
    "auth_password_reset_tokens",
    "auth_recovery_codes",
    "auth_sessions",
    "auth_webauthn_challenges",
    "auth_webauthn_credentials",
    "account_hide_periods",
    "city_coordinates",
    "dashboard_alert_acknowledgements",
    "enable_banking_session_accounts",
    "enable_banking_sessions",
    "founding_surveys",
    "login_audit",
    "push_subscriptions",
    "reader_preferences",
    "recurring_tab_overrides",
    "transaction_attachments",
    "waitlist_signups",
    "waitlist_unsubscribes",
})

#: THE DEMO'S HOUSEHOLDS (#1822), each judged on its own (#1872): its seeder, where a finding sends
#: the reader. The Dutch household is `_build_dataset`; the American one is an installation in the
#: United States in dollars, and a visitor meets either.
HOUSEHOLDS: dict[str, str] = {
    "nl": "app/services/demo_data.py",
    "us": "app/services/demo_household_us.py",
}

#: What the American household leaves empty beside EMPTY_BY_DESIGN: the accounts the designer named
#: for it (checking, savings, two cards, two debts, a 401(k) and a Roth IRA) hold no crypto wallet and
#: no broker account. Same rules as above: it only shrinks, and its names are pinned.
EMPTY_IN_THE_AMERICAN_HOUSEHOLD: dict[str, str] = {
    "crypto_wallets": "the designer's list of the American household's accounts holds no crypto wallet",
    "account_balance_snapshots": "the stands of a broker account, and the designer's list of the "
    "American household's accounts holds none (its 401(k) and Roth IRA are holdings with their own "
    "snapshots)",
}

EMPTY_IN_THE_AMERICAN_HOUSEHOLD_PIN = frozenset({
    "account_balance_snapshots",
    "crypto_wallets",
})

#: Every kind of target a category may carry, so the Budgets screen shows one of each rather than
#: the handful somebody happened to think of. Kept in step with `models.category.TARGET_TYPES` by
#: reading that tuple rather than repeating it.
TARGET_COLUMN = ("categories", "target_type")

#: THE LARGEST SHARE OF NET WORTH ONE MONTH MAY MOVE IT BY (#1588). A month moves net worth by what
#: it earned, spent and revalued, and the demo's largest is January's, when the house takes its new
#: valuation: some seven percent. The seed this was written against moved it by nearly three
#: quarters into the running month, because every moment but the live figure left the holdings out.
JUMP_SHARE = 0.10


@dataclass(frozen=True)
class Derived:
    """What the screens built on the seeded rows show, read through the code that serves them (#1588).

    A table with rows can still leave its screen empty or wrong. The demo filed every row it
    booked, so the question screen had nothing to ask; and its net-worth moments summed five
    accounts while the live figure summed everything, so every net-worth screen showed a jump
    nobody made.
    """

    today: date
    #: The stored net-worth moments, oldest first, as (day, EUR).
    moments: tuple[tuple[date, float], ...]
    #: `net_worth.compute_net_worth_traced`; None when the figure is withheld.
    live: float | None
    #: `questions.build_questions`: the open questions, trips included.
    questions: int
    #: `duplicate_suspects.offered_pairs`: the pairs the duplicates screen offers.
    duplicate_pairs: int
    #: `savings_goals_in_base`: the goals whose card names a monthly amount to save, the pace.
    goals_with_pace: int
    #: The transactions dated after today (#1927).
    rows_ahead: int


def seeded_counts(household: str = "nl") -> dict[str, int]:
    """Row counts per table after the seeder of `household` has run, in a database thrown away with
    the process."""
    from sqlalchemy import create_engine, func, select
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401 — registers every table on Base.metadata
    from app.models.auth import AuthUser
    from app.models.base import Base
    from app.services.demo_data import build_household

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        # THE USER COMES FIRST, and leaving it out cost this gate its first measurement. Parts of
        # the seeder belong to a user and return early without one — `_demo_user_id` documents
        # which caller that is. Run bare, `_build_dataset` therefore reports them as empty, and
        # they are seeded in the demo a visitor actually opens. `scripts/seed_demo_db.py` adds the user before it builds; so
        # does this, or the gate measures a demo nobody has.
        # The hash is deliberately not one: this database exists for the length of this process and
        # nothing ever authenticates against it. Hashing a real password here would only teach a
        # reader that the gate needs a credential, which it does not.
        session.add(AuthUser(username="demo", password_hash="unusable"))  # noqa: S106 — see above
        build_household(session, household)
        session.commit()
        return {
            table.name: session.execute(select(func.count()).select_from(table)).scalar_one()
            for table in Base.metadata.sorted_tables
        }


def file_counts(path: Path) -> dict[str, int]:
    """The same counts out of a database an instance is serving."""
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        names = [
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
            # A table name cannot be a bound parameter, so it is interpolated — and the only way
            # that is safe is to prove the string is an identifier before it goes in. The names
            # come from sqlite_master rather than from a caller, so this rejects nothing in
            # practice; it is here so the safety is visible instead of argued.
            if _IDENTIFIER.fullmatch(r[0])
        ]
        return {
            n: db.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0]  # noqa: S608 — see above
            for n in names
        }


def seeded_target_kinds(household: str = "nl") -> set[str]:
    """The distinct `target_type` values the seeded categories of `household` carry."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.core.timezone import today_local
    from app.models.base import Base
    from app.models.category import Category
    from app.services.demo_data import _seed_categories
    from app.services.demo_household_us import seed_us_categories

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[Category.__table__])
    with Session(engine) as session:
        if household == "us":
            seed_us_categories(session, today_local())
        else:
            _seed_categories(session)
        session.commit()
        return {c.target_type for c in session.query(Category).all() if c.target_type}


def judge(counts: dict[str, int], known: set[str], household: str = "nl") -> list[str]:
    """Empty means every table a visitor can reach has something in it."""
    found: list[str] = []
    # The lists a household's empty tables may stand on, each with its pin and its seeder (#1872).
    lists = [("EMPTY_BY_DESIGN", EMPTY_BY_DESIGN, EMPTY_BY_DESIGN_PIN, HOUSEHOLDS["nl"])]
    if household == "us":
        lists.append(("EMPTY_IN_THE_AMERICAN_HOUSEHOLD", EMPTY_IN_THE_AMERICAN_HOUSEHOLD,
                      EMPTY_IN_THE_AMERICAN_HOUSEHOLD_PIN, HOUSEHOLDS["us"]))
    allowed = {name for _label, entries, _pin, _seeder in lists for name in entries}

    empty = sorted(name for name, n in counts.items() if n == 0 and name not in allowed)
    for name in empty:
        found.append(f"{name}: no rows, and no entry saying that is deliberate")

    # THE OTHER DIRECTION. An entry that names a table nobody has any more is a decision about
    # something that no longer exists, and it hides the next one behind a stale line.
    stale = sorted(name for name in allowed if name not in known)
    for name in stale:
        found.append(f"{name}: excluded by name, but no such table exists any more")

    # AND AN ENTRY THAT IS NO LONGER TRUE. A table that was excluded and now has rows means the
    # decision was reversed and nobody removed the line — the list stops describing the demo.
    contradicted = sorted(
        name for name, n in counts.items() if n > 0 and name in allowed
    )
    for name in contradicted:
        found.append(
            f"{name}: has {counts[name]} row(s) but is still listed as empty by design — "
            f"remove the entry, the list only shrinks"
        )

    # AND THE PIN, both ways (#1594): the list only shrinks, and a shrink is locked in.
    for label, entries, pin, seeder in lists:
        for name in sorted(set(entries) - pin):
            found.append(f"{name}: a new {label} entry — the list only shrinks; seed it in {seeder}")
        for name in sorted(pin - set(entries)):
            found.append(f"{name}: left {label} — delete it from {label}_PIN too, so it cannot come back")

    return found


def judge_targets(seeded: set[str]) -> list[str]:
    """Every kind of target is on the board, so the column proves it reads the amount THROUGH it."""
    from app.models.category import TARGET_TYPES

    missing = [kind for kind in TARGET_TYPES if kind not in seeded]
    if missing:
        return [
            "categories.target_type: the demo shows "
            f"{len(seeded)} of {len(TARGET_TYPES)} kinds — missing {', '.join(missing)}. "
            "A kind nobody seeds is a kind no screenshot, design round or reader ever meets."
        ]
    unknown = sorted(seeded - set(TARGET_TYPES))
    if unknown:
        return [f"categories.target_type: seeds {', '.join(unknown)}, which TARGET_TYPES does not allow"]
    return []


async def measure_derived(session: AsyncSession) -> Derived:
    """Read the screens built on the rows, each through the code that serves it (#1588)."""
    from sqlalchemy import func, select

    from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base
    from app.core.timezone import today_local
    from app.models.net_worth_snapshot import NetWorthSnapshot
    from app.models.transaction import Transaction
    from app.services.duplicate_suspects import offered_pairs
    from app.services.net_worth import compute_net_worth_traced
    from app.services.questions import build_questions

    today = today_local()
    moments = await session.execute(
        select(NetWorthSnapshot.snapshot_date, NetWorthSnapshot.total_balance).order_by(
            NetWorthSnapshot.snapshot_date
        )
    )
    live, _trace = await compute_net_worth_traced(session)
    goals = await savings_goals_in_base(session, today)
    return Derived(
        today=today,
        moments=tuple((day, float(total)) for day, total in moments.all()),
        live=live,
        questions=len(await build_questions(session)),
        duplicate_pairs=len(await offered_pairs(session)),
        goals_with_pace=sum(1 for goal in goals if goal.required_monthly is not None),
        rows_ahead=(
            await session.execute(
                select(func.count()).select_from(Transaction).where(Transaction.booking_date > today)
            )
        ).scalar_one(),
    )


async def seeded_derived(household: str = "nl") -> Derived:
    """`measure_derived` over the demo's `household` seeded into a database thrown away afterwards."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    import app.models  # noqa: F401 — registers every table on Base.metadata
    from app.models.base import Base
    from app.services.demo_data import build_household

    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            # No demo user, unlike `seeded_counts`: the one part that needs one, the report
            # builder, feeds none of these screens.
            await session.run_sync(build_household, household)
            await session.commit()
            return await measure_derived(session)
    finally:
        await engine.dispose()


def judge_derived(derived: Derived) -> list[str]:
    """Empty means the screens built on the seeded rows show what a visitor should meet (#1588)."""
    found: list[str] = []
    ahead = [day for day, _total in derived.moments if day > derived.today]
    if ahead:
        found.append(
            f"net_worth_snapshots: {len(ahead)} moment(s) after today, the first on {ahead[0]} — "
            "a moment is a measurement, and none can lie ahead"
        )
    totals = [total for _day, total in derived.moments]
    if len(totals) < 2:
        found.append("net_worth_snapshots: fewer than two moments, so no month can be measured")
    else:
        # THE MONTHLY MOVEMENT: the median step between two moments, which one odd month cannot set.
        monthly = statistics.median([abs(later - earlier) for earlier, later in pairwise(totals)])
        if derived.live is None:
            found.append("net worth: the live figure is withheld, so the moments cannot be held to it")
        elif abs(derived.live - totals[-1]) >= monthly:
            found.append(
                "net_worth_snapshots: the last moment and the live figure are further apart than a "
                "typical month moves net worth — the moments leave out a part the live figure counts"
            )
        if abs(totals[-1] - totals[-2]) > JUMP_SHARE * abs(totals[-1]):
            found.append(
                f"net_worth_snapshots: the last two moments are more than {JUMP_SHARE:.0%} of net "
                "worth apart, which no month of the demo moves it by"
            )
    if derived.questions < 1:
        found.append(
            "questions: none to ask — the question screen opens on its closing card and the pill "
            "never shows"
        )
    if derived.duplicate_pairs < 1:
        found.append("duplicates: no pair for the duplicates screen to offer")
    if derived.goals_with_pace < 1:
        found.append("savings goals: none with a pace — every goal is reached or has no date")
    if derived.rows_ahead:
        found.append(
            f"transactions: {derived.rows_ahead} row(s) after today — a bill whose day has not come "
            "is not booked yet, or Safe to spend counts it in the balance and among the bills"
        )
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="judge a database an instance is serving")
    parser.add_argument(
        "--probe",
        action="store_true",
        help="prove the gate can fail: judge a run with one table forced empty",
    )
    args = parser.parse_args()

    if args.probe:
        counts = {"transactions": 0, "categories": 3, "auth_users": 0}
        findings = judge(counts, set(counts))
        if not findings:
            print("[demo-full] PROBE FAILED — an empty table went unreported", file=sys.stderr)
            return 1
        print(f"[demo-full] probe: an empty table is reported — {findings[0]}")
        return 0

    # `(household, counts, where, findings beside the counts)`, one per database judged.
    runs: list[tuple[str, dict[str, int], str, list[str]]] = []
    if args.db:
        if not args.db.exists():
            print(f"[demo-full] no database at {args.db}", file=sys.stderr)
            return 1
        runs.append(("nl", file_counts(args.db), str(args.db), []))
    else:
        # BOTH HOUSEHOLDS (#1872): a visitor meets either, so a screen the American one leaves empty
        # is as red as one the Dutch one does.
        for household, seeder in HOUSEHOLDS.items():
            where = f"the {'American ' if household == 'us' else ''}seeder ({seeder})"
            # The target kinds and the screens built on the rows are the seeder's, never a file's (#1588).
            runs.append((household, seeded_counts(household), where,
                         judge_targets(seeded_target_kinds(household))
                         + judge_derived(asyncio.run(seeded_derived(household)))))

    failed = False
    for household, counts, where, beside in runs:
        findings = judge(counts, set(counts), household) + beside
        if findings:
            failed = True
            seeder = HOUSEHOLDS[household]
            print(f"[demo-full] {where} leaves a visitor with empty screens:", file=sys.stderr)
            for f in findings:
                print(f"  - {f}", file=sys.stderr)
            print(
                f"\nFill it in {seeder}. A NEW table a visitor is better off without gets an\n"
                "EMPTY_BY_DESIGN entry saying why, and its name in EMPTY_BY_DESIGN_PIN. The list only\n"
                "shrinks; an entry is a decision, not a way to make this green.",
                file=sys.stderr,
            )
            continue
        filled = sum(1 for n in counts.values() if n > 0)
        by_design = len(EMPTY_BY_DESIGN) + (len(EMPTY_IN_THE_AMERICAN_HOUSEHOLD) if household == "us" else 0)
        print(
            f"[demo-full] {filled} of {len(counts)} tables carry rows from {where}; "
            f"{by_design} are empty by design and say why."
        )
    if failed:
        return 1
    print(
        "  NOT MEASURED: whether the rows are any good beyond the screens it reads, whether a file\n"
        "  behind a row exists, and what a running instance is serving (--db counts its tables and\n"
        "  reads none of its screens). Auto-assign strategies leave no column behind, so no reading\n"
        "  of the database can say the demo exercises all eight."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
