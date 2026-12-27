"""When two transaction rows are the same movement — one definition, two readers.

THE PREDICATE LIVED INSIDE THE DUPLICATES ENDPOINT, and that was fine while the endpoint was the
only thing asking. It is not any more: an import now reports how many of the rows it just wrote
match a row an earlier run wrote, and a second copy of this predicate would let the screen and the
import say different numbers about the same two rows. Two screens that disagree is the shape this
repository keeps having to clean up, so the rule sits here and both read it.

WHY A PREDICATE AND NOT A UNIQUE KEY. Measured 3 September 2026 on a 12,828-row ledger: the natural
key (account, date, amount, description, IBAN) collides in 47 groups covering 107 rows. Twenty-one
of those groups are internal transfers, which are SUPPOSED to exist twice. The remaining 26 all
share one ``created_at`` — one statement that listed the same payment twice, which the bank's own
ledger did move twice. So none of the 47 is a row a constraint should have refused, and building
the index on that database fails outright. A rule that cannot be a constraint can still be a
report, which is what this is for.

EXACT (#1849, ADR-0045). The band is two hundredths of a unit of the pair's currency,
and the pair is in one currency, so it is a whole number of that currency's minor units:
`duplicate_band_minor` (2 cents, 20 fils, 0 yen). `same_movement` compares the rows'
`amount_minor` twins #1847's triggers write, as integers, and `within_duplicate_band_minor` is the
same test for code that holds the twins, which the merge guard and the screen's day-apart pairs
(`duplicate_suspects`) read. `test_duplicate_pairs_parity.py` holds them to the float band they
replaced.
"""

from __future__ import annotations

from collections import defaultdict, deque

from sqlalchemy import ColumnElement, String, and_, case, cast, false, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import _MINOR_EXPONENTS
from app.models.transaction import Transaction

# A tolerance band, not exact equality: it catches a pending -> settled bank correction that shifts
# the amount by a cent or two (#165), which an exact match misses entirely.
#
# WIDER THAN MONEY_EPSILON ON PURPOSE. That one guards float-rounding noise on a single figure; this
# one tolerates a real bank correction of a cent or two (common on card-abroad FX rounding) while
# still refusing to merge two genuinely unrelated amounts. The merge endpoint's amount-mismatch
# guard reads the same value, because refusing a merge the duplicates screen had just offered would
# be two surfaces disagreeing about one number.
#
# In hundredths of a unit, so the merge guard's sentence and the minor units of
# `duplicate_band_minor` are one number (#1849).
_BAND_HUNDREDTHS = 2
DUPLICATE_AMOUNT_TOLERANCE = _BAND_HUNDREDTHS / 100


def duplicate_band_minor(currency: str | None) -> int:
    """The duplicate band in whole minor units of `currency` (#1849): two hundredths of its unit,
    so 2 cents, 20 fils, and 0 yen, where no part of a yen is a whole one.

    At the scale the triggers wrote the twins at (`money_minor_triggers.scale_sql`): the money
    core's exponent table, and two decimals for every code it does not name.
    """
    exponent = _MINOR_EXPONENTS.get((currency or "").strip().upper(), 2)
    return _BAND_HUNDREDTHS * 10**exponent // 100


def within_duplicate_band_minor(a: int | None, b: int | None, currency: str | None) -> bool:
    """True when two amounts of one `currency` in whole minor units, the twins, are within the
    duplicate band (#1849): exact, so the edge needs no allowance. A twin no trigger could write
    (None) is no amount, and within no band."""
    return a is not None and b is not None and abs(a - b) <= duplicate_band_minor(currency)


def _band_minor_sql(currency: ColumnElement[str]) -> ColumnElement[int]:
    """`duplicate_band_minor` of a currency column, in SQL. A code of two decimals is every code
    the table does not name, where the band is its hundredths themselves."""
    return case(
        {code: duplicate_band_minor(code) for code in sorted(_MINOR_EXPONENTS)},
        value=func.upper(currency),
        else_=_BAND_HUNDREDTHS,
    )



def moved_its_balance() -> ColumnElement[bool]:
    """The rows a walk over an account's balance must count (#1345).

    A row merged into ANOTHER row never moved a balance — its survivor did. A row the reader hid as
    its own survivor (`POST /transactions/{id}/hide`, #1234) is different: on a hand-kept account
    hiding reversed what it moved, so it no longer counts; but on a linked account the BANK booked
    it, and the bank's balance still holds it. Read as "never moved a balance", a snapshot or a past
    month's Ready to assign would roll back to a figure the bank never had, for every day before the
    hidden row. A hidden row on a linked account that an UNDONE import hid is the exception: an
    undone import was never in the bank's figure either. Only that row (#1574), not every hidden row
    that came from an import: a statement row the reader hid by hand still counts. A row an undo hid
    is known the way the re-import knows it (`source_line.hashes_an_undo_hid`): its own survivor,
    its run's `undone_at` set.

    A ROW THE BANK HAS NOT BOOKED MOVED NOTHING (#1743). The balance the sync stores is the bank's
    booked balance first (#1612), and a row listed as pending or on hold (`same_booking.is_pending`)
    is not in it, hidden or not: counted, it moved every day before it by its amount — 1050 where
    1000 was right. The status is read from `transactions.bank_pending`, which the database keeps
    equal to `is_pending` of the payload on every write (#2827, F1): the walk reads no row's
    payload, which cost every walk a search of every row's JSON text.
    """
    from app.models.account import Account
    from app.models.import_run import ImportRun

    manual_accounts = select(Account.id).where(Account.is_manual.is_(True))
    undone_runs = select(ImportRun.id).where(ImportRun.undone_at.is_not(None))
    return and_(
        Transaction.__table__.c.bank_pending == false(),
        or_(
            Transaction.duplicate_of_id.is_(None),
            and_(
                Transaction.duplicate_of_id == Transaction.id,
                or_(
                    Transaction.import_run_id.is_(None),
                    Transaction.import_run_id.notin_(undone_runs),
                ),
                Transaction.account_id.notin_(manual_accounts),
            ),
        ),
    )

def _not_reviewed(col):
    """Exclude transactions the user has already dismissed as non-duplicate."""
    return or_(
        col.is_(None),
        not_(cast(col, String).like('%"duplicate-reviewed"%')),
    )


def _descriptions_match(c1, c2):
    """True when both descriptions are present and equal: an absent description is no evidence of
    sameness, and as a wildcard it matched any same-amount, same-IBAN row within a day."""
    return and_(c1.is_not(None), c2.is_not(None), c1 == c2)


def _same_rows_in_scope(t1, t2):
    """What both paths share: one account, the amount within the band, neither side a transfer,
    a merged copy or a row the reader has dismissed. The band is in whole minor units of the
    pair's one currency, on the twins (#1849)."""
    return and_(
        t1.c.account_id == t2.c.account_id,
        func.abs(t1.c.amount_minor - t2.c.amount_minor) <= _band_minor_sql(t1.c.currency),
        # One currency: the same figure in two currencies is not the same money (#1344).
        func.upper(t1.c.currency) == func.upper(t2.c.currency),
        t1.c.is_internal_transfer.is_(False),
        t2.c.is_internal_transfer.is_(False),
        t1.c.duplicate_of_id.is_(None),
        t2.c.duplicate_of_id.is_(None),
        _not_reviewed(t1.c.tags),
        _not_reviewed(t2.c.tags),
    )


def _iban_path(t1, t2):
    # Strong path: IBAN known on both sides -> allow +/-1 day, descriptions must match
    return and_(
        t1.c.counterparty_iban.is_not(None),
        t1.c.counterparty_iban == t2.c.counterparty_iban,
        func.abs(func.julianday(t1.c.booking_date) - func.julianday(t2.c.booking_date)) <= 1.0,
        _descriptions_match(t1.c.description, t2.c.description),
    )


def _name_path(t1, t2):
    # Weak path: name only -> exact same booking_date + descriptions must match
    return and_(
        t1.c.counterparty_iban.is_(None),
        t2.c.counterparty_iban.is_(None),
        t1.c.counterparty_name.is_not(None),
        t1.c.counterparty_name == t2.c.counterparty_name,
        t1.c.booking_date == t2.c.booking_date,
        _descriptions_match(t1.c.description, t2.c.description),
    )


def same_movement(t1, t2):
    """The condition under which two transaction rows are the same movement.

    Takes two aliases of the transactions table so a caller can join it against itself, or against
    a restricted set of rows. It does NOT include ``t1.id < t2.id``: whether a pair should be
    counted once or twice is the caller's question, not this rule's.

    ONE `OR`, AND THE PLANNER MAY MISJUDGE IT (#847): SQLite picks a good plan or a catastrophic one
    depending on data shape. A caller that scans the WHOLE ledger uses `same_movement_halves`
    instead and unions the two results; a caller that joins a small set of rows against the table
    (the import's count, the screen's bounded scan) can afford this form.
    """
    return and_(_same_rows_in_scope(t1, t2), or_(_iban_path(t1, t2), _name_path(t1, t2)))


def same_movement_halves(t1, t2):
    """The same rule as `same_movement`, as two conditions with no `OR` between them.

    Each half joins on equalities an index can serve — `account_id`, `counterparty_iban`,
    `description`; and `account_id`, `booking_date`, `counterparty_name`, `description` — and
    keeps the amount tolerance and the day window as filters. The halves are disjoint (an IBAN is
    either known on both sides or absent on both), so the union of the two results is exactly the
    set `same_movement` describes: same rows, same answer, 0.33 s where the `OR` took 53 s.
    """
    scope = _same_rows_in_scope(t1, t2)
    return (and_(scope, _iban_path(t1, t2)), and_(scope, _name_path(t1, t2)))


async def count_rows_matching_earlier(db: AsyncSession, new_ids: set[str]) -> int:
    """Of the rows just written, how many match a row that was already here?

    THE ASYMMETRY IS THE WHOLE POINT, and it is what a unique key cannot express. The comparison
    runs against rows with a STRICTLY EARLIER ``created_at`` — a database default stamped at insert
    that no import path sets by hand, so it is the wall clock of the run that wrote the row. Two
    moments are two runs. Rows written in the SAME run are deliberately not compared with each
    other: one statement that lists a payment twice is a real repeat, and on the ledger this was
    measured against, every single one of the 26 non-transfer collisions was of exactly that kind.
    Counting those would make this number an accusation instead of a report.

    Returns how many of ``new_ids`` an older row answers for: "how many of the ones I just added were
    already here". A row matching three older rows is one, and an older row answers for one new row,
    so a second identical purchase is not counted with the first (#2115): a largest matching.
    """
    if not new_ids:
        return 0

    fresh = Transaction.__table__.alias("fresh")
    older = Transaction.__table__.alias("older")

    # Two rows written in the same run share a created_at, so `<` excludes them without needing to
    # know which ids belong to this run's siblings.
    q = (
        select(fresh.c.id, older.c.id)
        .select_from(fresh)
        .join(older, and_(same_movement(fresh, older), older.c.created_at < fresh.c.created_at))
        .where(fresh.c.id.in_(list(new_ids)))
    )
    older_of: dict[str, list[str]] = defaultdict(list)
    for new_id, old_id in (await db.execute(q)).all():
        older_of[str(new_id)].append(str(old_id))
    answers_for: dict[str, str] = {}  # older id -> the new row it answers for
    answered_by: dict[str, str] = {}  # new id -> its older row
    for start in sorted(older_of):
        reached_from: dict[str, str] = {}
        queue, free = deque([start]), None
        while queue and free is None:
            new_id = queue.popleft()
            for old_id in older_of[new_id]:
                if old_id in reached_from:
                    continue
                reached_from[old_id] = new_id
                if old_id not in answers_for:
                    free = old_id
                    break
                queue.append(answers_for[old_id])
        while free is not None:
            new_id = reached_from[free]
            given_up = answered_by.get(new_id)
            answers_for[free], answered_by[new_id] = new_id, free
            free = given_up
    return len(answered_by)
