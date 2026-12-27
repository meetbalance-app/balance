"""One named scope per report figure — and a descriptor that says which one was applied.

WHY THIS IS ITS OWN MODULE. Two named scopes already existed and neither lived anywhere a report
could reach: `_external_cashflow_filter` sits in an endpoints module
(`api/v1/endpoints/_dashboard_helpers.py`) and `budget_envelopes._cashflow_spend_filters` is private
to envelopes. `report_planner.py` therefore restated a third, weaker scope eleven times, and #642
measured what that cost: a credit-card repayment counted as EUR 20,000 of income across eight
months, on the number a report carries out of the house. #659 measured the other half — the
categories a reader switched off are honoured on every dashboard surface and in no report figure.

Two readers disagreeing about one definition is a signal to go one layer down rather than repair
both, which is the move `own_account_ibans` already made for the IBAN membership these scopes share.

A SCOPE IS RETURNED, NOT ONLY APPLIED. Conditions alone would correct the arithmetic and leave the
page silent about it, which is how the two definitions drifted in the first place. Every figure now
carries the NAME of the scope it was measured under, so the question stamp (#655) shows it, the
cover can state the accounts covered when — and only when — every widget agrees (#658), and a wrong
assignment becomes visible on the page instead of buried in eleven condition lists.

WHAT THIS MODULE DELIBERATELY DOES NOT DO. It does not touch `_dashboard_helpers` or
`budget_envelopes`: those are dashboard money paths, and converging them onto this builder is a
separate, approved step. Until that happens `_payment_account_ids` below is a SECOND copy of one
predicate, which is the fault class this module exists to end — so a test pins the two together
rather than trusting them to stay equal.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from typing import Any, Literal

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.own_account_ibans import own_iban_select

ReportScopeName = Literal["cashflow", "spend", "activity"]


@dataclass(frozen=True)
class ReportFilter:
    """The report-wide filter — the designer's section 23.

    TWO AXES AND NO MORE: accounts and categories. Her section rules the rest out by name — no
    counterparty, no amount threshold, no search term — with the reason that decides it: whatever
    changes every figure on every page has to fit in one sentence on paper. A filter a reader cannot
    read back off the page is a filter that silently changes every figure.

    EXCLUSION, NOT INCLUSION, and that is her other ruling: the list starts fully ticked and you tick
    things off, so the neutral state is also the complete one. Empty tuples therefore mean the full
    report, which is what a report nobody has filtered must mean — and what a stored payload from
    before this field must mean too.

    IT BELONGS TO THE REPORT, NEVER TO A BLOCK. Her section 23 puts one line on page 1 and one word
    in every footer; a per-block filter would need one line per block and could not be summarised at
    all. Her own inspector sheet lists a per-block filter under what deliberately does not exist.
    """

    exclude_account_ids: tuple[str, ...] = ()
    exclude_category_ids: tuple[str, ...] = ()

    @property
    def is_active(self) -> bool:
        """Whether this filter can change any figure. The neutral filter is the full report."""
        return bool(self.exclude_account_ids or self.exclude_category_ids)

    def as_dict(self) -> dict[str, Any]:
        """JSON-safe form, for the question stamp and for config_json."""
        return {
            "exclude_account_ids": list(self.exclude_account_ids),
            "exclude_category_ids": list(self.exclude_category_ids),
        }

    @classmethod
    def from_config(cls, raw: Any) -> ReportFilter:
        """Read one off a stored `config_json["filters"]`, tolerating anything.

        A config is data on disk that predates this field, was hand-edited, or came back from an
        older client. Nothing here raises: an unreadable filter means the FULL report, which is the
        only safe direction to fail in — the other one silently drops rows out of every figure.
        """
        if not isinstance(raw, dict):
            return cls()

        def ids(key: str) -> tuple[str, ...]:
            value = raw.get(key)
            if not isinstance(value, list):
                return ()
            seen: list[str] = []
            for item in value:
                if isinstance(item, str) and item.strip() and item not in seen:
                    seen.append(item.strip())
            return tuple(seen)

        return cls(
            exclude_account_ids=ids("exclude_account_ids"),
            exclude_category_ids=ids("exclude_category_ids"),
        )


NO_FILTER = ReportFilter()


async def report_filter_label(db: AsyncSession, report_filter: ReportFilter) -> str | None:
    """`without Business account · without Holiday` — the filter as one readable clause.

    For the surfaces the BACKEND writes: the Excel tab and anything else that leaves the house
    without a browser. The screen and the PDF compose their own line in the reader's language, from
    the same two lists; this one is English, like the rest of that workbook.

    AN ID THAT NO LONGER RESOLVES IS DROPPED rather than printed raw. A deleted account leaves its
    id in a saved config, and `without acc_9f2b1c` in a workbook is worse than silence: the figures
    are still correct (the planner still excludes it) and the reader is shown a word they cannot
    recognise. Null when nothing is excluded, or when nothing excluded still exists.
    """
    if not report_filter.is_active:
        return None

    names: list[str] = []
    if report_filter.exclude_account_ids:
        rows = await db.execute(
            select(Account.id, Account.name).where(
                Account.id.in_(report_filter.exclude_account_ids)
            )
        )
        by_id = {row[0]: row[1] for row in rows.all()}
        names += [by_id[i] for i in report_filter.exclude_account_ids if i in by_id]
    if report_filter.exclude_category_ids:
        rows = await db.execute(
            select(Category.id, Category.name).where(
                Category.id.in_(report_filter.exclude_category_ids)
            )
        )
        by_id = {row[0]: row[1] for row in rows.all()}
        names += [by_id[i] for i in report_filter.exclude_category_ids if i in by_id]

    if not names:
        return None
    return " · ".join(f"without {name}" for name in names)

#: Money that entered or left the household. The dashboard's definition, verbatim
#: (`_dashboard_helpers._external_cashflow_filter`): payment accounts only, own-IBAN counterparties
#: dropped, categories the reader excluded from cashflow dropped.
SCOPE_CASHFLOW: ReportScopeName = "cashflow"

#: Money the household committed. `cashflow` MINUS the account restriction, because a purchase on a
#: hand-kept credit card is a real purchase — the reasoning `budget_envelopes` already wrote down,
#: and the reason PSD2's silence about that card must not delete its spending.
SCOPE_SPEND: ReportScopeName = "spend"

#: Things that happened. Internal transfers out (not an event) and duplicates out (written down
#: twice), and nothing else but an account the reader hid (#1621): activity on a hand-kept account
#: is still activity, and a transaction in a category excluded from cashflow still occurred.
SCOPE_ACTIVITY: ReportScopeName = "activity"


class ReportScopeMissingError(RuntimeError):
    """A datasource that reads transactions resolved no scope.

    RAISED, NOT DEFAULTED. An empty condition tuple is the unscoped figure this module exists to
    end, and it would look exactly like a correct one on the page. `DATASOURCE_SCOPES` carries an
    entry for every allow-listed key, so this is unreachable through the planner — it fires only
    when a new datasource is added to `_ALLOWED_DATASOURCES` and not to the map below, which is a
    build-time mistake and must sound like one.
    """


#: Which scope answers which datasource's question (#642).
#:
#: EVERY key of `report_templates._ALLOWED_DATASOURCES` appears here, including the three that read
#: no `Transaction` row at all and therefore carry `None` — `net_worth_history`,
#: `investment_value_history` and `balance_statement`. `None` is an ASSIGNMENT, not an absence: an
#: account scope on `balance_statement` would delete the hand-kept card from the balance sheet, a
#: liability line it must carry (#594). `test_report_scope` pins the two key sets equal, so a new
#: datasource cannot arrive with no decision taken.
#:
#: `top_merchants_by_volume` is listed BESIDE `top_merchants` and carries the same value. The two
#: normalise to one function (`report_planner._DATASOURCE_ALIASES`), and most shipped presets use
#: the alias — keying only the normalised name would give them all `None` while the key nobody can
#: reach got a scope.
DATASOURCE_SCOPES: dict[str, ReportScopeName | None] = {
    # Cashflow — the dashboard definition, which #642 ruled is the correct one.
    "income_vs_expense_trend": SCOPE_CASHFLOW,
    "cashflow_by_category": SCOPE_CASHFLOW,
    "cashflow_by_account": SCOPE_CASHFLOW,
    "top_categories_by_spend": SCOPE_CASHFLOW,
    "money_flow": SCOPE_CASHFLOW,
    "profit_loss": SCOPE_CASHFLOW,
    "cashflow_statement": SCOPE_CASHFLOW,
    "formula": SCOPE_CASHFLOW,
    # Age of money is cashflow read as a queue rather than as a sum: it asks when the money that
    # left arrived, and both halves of that are the household's money in and out. Under `spend` the
    # inflows would be missing from the very queue the figure is made of.
    "age_of_money": SCOPE_CASHFLOW,
    # The Insights table (#1668) is the dashboard's cashflow over the whole ledger, as on the
    # Insights page it comes from; the report's account filter does not narrow it, and the block
    # says so under itself.
    "insights_years": SCOPE_CASHFLOW,
    # Spend — budgeted spend on a hand-kept account is legitimate and must still count, the
    # decision `budget_envelopes._cashflow_spend_filters` already carries in its docstring.
    "budget_vs_actual_envelope": SCOPE_SPEND,
    "top_merchants": SCOPE_SPEND,
    "top_merchants_by_volume": SCOPE_SPEND,
    # Fixed costs and subscriptions are SPEND for the same reason budgeted spend is: a
    # standing order paid from a hand-kept account is still a fixed cost of the household,
    # and dropping it would understate the one figure these two exist to state. The report
    # filter still applies, which is the whole reason they are here rather than in a service
    # that answers the same question without one.
    "fixed_costs": SCOPE_SPEND,
    "subscriptions": SCOPE_SPEND,
    # Activity — a count of things that happened. Every account counts, including the hand-kept
    # ones, which is what makes a volume chart worth drawing at all.
    "transaction_volume_trend": SCOPE_ACTIVITY,
    # No transaction scope, because these read no transaction. NOT "all accounts": both of the
    # first two depend heavily on WHICH ACCOUNTS EXIST (`_net_worth_breakdown_in_base` sums every
    # counted account, hand-kept ones emphatically included). A cover page must render this as "not
    # a transaction figure" and never as a claim about coverage.
    "net_worth_history": None,
    "investment_value_history": None,
    "balance_statement": None,
}

#: Dataset/variable names a datasource emits that its scope does NOT cover, so the stamp can say so
#: instead of over-claiming. `formula` is the only one today: five of its eight variables are
#: transaction aggregates and three (`assets`, `liabilities`, `net_worth`) are point-in-time balances
#: from `_net_worth_breakdown_in_base`, which reads accounts and has no transaction scope. A bare
#: `scope: cashflow` on a formula widget would be a half-truth.
DATASOURCE_UNSCOPED_FIELDS: dict[str, tuple[str, ...]] = {
    "formula": ("assets", "liabilities", "net_worth"),
}


@dataclass(frozen=True)
class ReportScope:
    """What a figure was measured over, in a form a client can compare rather than infer.

    EVERY CLAUSE IS A SEPARATE FLAG, not a version number. A cover page that wants to say "these
    accounts" needs to know the account restriction applied AND which accounts; a reader comparing
    two widgets needs to see WHICH clause they disagree about. One opaque name would make both of
    those a lookup against a table that lives somewhere else and ages separately.
    """

    name: ReportScopeName
    excludes_internal_transfers: bool
    excludes_duplicates: bool
    excludes_own_counterparties: bool
    excludes_cashflow_excluded_categories: bool
    restricts_accounts: bool
    #: Account IDs the figure could draw from, or None when it was not restricted. Materialised (not
    #: a subquery) precisely so a cover page can name them without asking a second endpoint.
    account_ids: tuple[str, ...] | None
    #: The same accounts by name, in the same order, less one closed before the block reads
    #: (#2172) — a cover line is prose, not identifiers. Frozen into the payload on purpose: an
    #: archived report should read as it did when it was rendered, even after an account is renamed.
    account_names: tuple[str, ...] | None
    #: Fields of this datasource's own output that the scope does not cover (see
    #: DATASOURCE_UNSCOPED_FIELDS). Empty for every datasource but `formula`.
    unscoped_fields: tuple[str, ...] = ()
    #: What the REPORT FILTER (§23) took out, as ids, or empty when no filter was applied. On the
    #: stamp for the same reason every other clause is: a figure that was measured over less than
    #: the whole must say so where a reader can compare two blocks, and "the report was filtered"
    #: is the one clause that changes every figure on every page at once.
    excluded_account_ids: tuple[str, ...] = ()
    excluded_category_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        """JSON-safe form for the question stamp.

        This is persisted verbatim into `report_runs.output_json`, so it must contain nothing
        `json.dumps` cannot carry — hence lists rather than tuples and no `date` anywhere.
        """
        return {
            "name": self.name,
            "excludes_internal_transfers": self.excludes_internal_transfers,
            "excludes_duplicates": self.excludes_duplicates,
            "excludes_own_counterparties": self.excludes_own_counterparties,
            "excludes_cashflow_excluded_categories": self.excludes_cashflow_excluded_categories,
            "restricts_accounts": self.restricts_accounts,
            "account_ids": None if self.account_ids is None else list(self.account_ids),
            "account_names": None if self.account_names is None else list(self.account_names),
            "unscoped_fields": list(self.unscoped_fields),
            "excluded_account_ids": list(self.excluded_account_ids),
            "excluded_category_ids": list(self.excluded_category_ids),
        }


@dataclass(frozen=True)
class ScopedConditions:
    """The WHERE clauses of a scope, plus the scope that produced them.

    A TUPLE, so a caller splices (`[*scoped.conditions, ...]`) instead of appending to a list it does
    not own. Two datasources sharing one scope object and one of them mutating it is the silent
    version of the fault this module replaces.
    """

    conditions: tuple[ColumnElement[bool], ...]
    scope: ReportScope


#: Per-render memo. `build_scope` issues one account query for the cashflow scope, and a report has
#: up to twelve widgets — without this a fourteen-widget render pays fourteen round trips for an
#: answer that cannot change inside one render. Keyed on everything that varies.
#: A memo for ONE render. The filter is part of the key: without it a second report rendered in the
#: same process could read the first one's exclusions, which is the quietest possible wrong number.
ScopeCache = dict[
    tuple[ReportScopeName, bool, tuple[str, ...], tuple[str, ...], date | None], ScopedConditions
]


def _external_counterparty_clause() -> ColumnElement[bool]:
    """The cashflow scope's own-counterparty test, as one expression.

    A FUNCTION FOR THE SAME REASON AS `_excluded_category_clause`: `for_own_transfers` removes it by
    comparing compiled text, and an expression written out in two places would let one of them
    change while the lift went on quietly matching nothing.
    """
    return or_(
        Transaction.counterparty_iban.is_(None),
        Transaction.counterparty_iban.notin_(own_iban_select()),
    )


def _excluded_category_clause() -> ColumnElement[bool]:
    """The cashflow scope's category net, as one expression.

    IT IS A FUNCTION SO THAT LIFTING IT CANNOT DRIFT FROM BUILDING IT. `for_own_transfers` removes
    this clause by comparing compiled text; with the expression written out in two places, a change
    to one of them would silently stop the lift from finding it, and the money-flow transfer row
    would go back to reading zero with nothing failing.
    """
    return or_(
        Transaction.category_id.is_(None),
        Transaction.category_id.notin_(
            select(Category.id).where(Category.is_excluded_from_cashflow.is_(True))
        ),
    )


async def _payment_account_ids(db: AsyncSession) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(ids, names) of the accounts the cashflow scope draws from — active, not hidden or left out
    (#1621, #1078) and not hand-kept; a closed one up to its closing day (`booked_while_open`).

    The predicate of `_dashboard_helpers._eb_account_ids`, restated because a service must not
    import an endpoints module; `test_report_scope` asserts the two select the same ids.

    Ordered by name so `account_names` is stable across renders and an archived cover reads the same
    twice.
    """
    rows = await db.execute(
        select(Account.id, Account.name)
        .where(Account.is_manual.is_(False), Account.counts_while_open())
        .order_by(Account.name, Account.id)
    )
    pairs = [(str(account_id), str(name or account_id)) for account_id, name in rows.all()]
    return tuple(pair[0] for pair in pairs), tuple(pair[1] for pair in pairs)


async def category_family(db: AsyncSession, category_ids: tuple[str, ...]) -> tuple[str, ...]:
    """`category_ids` and every category below one of them, at any depth: what a report filter that
    leaves them out leaves out. The ids named come first, in their order; the rest sorted.

    A FAMILY IS LEFT OUT WHOLE. The filter panel offers the top-level categories only and the tree
    files a booking on its leaves, so unticking "Vakantie" left every booking on its subcategories in
    each figure, under a head that said "without Vakantie". Every block of a filtered report asks
    this one walk (`build_scope`, `insights_years`), so no two blocks answer differently.
    """
    family = set(category_ids)
    frontier = set(category_ids)
    while frontier:
        below = await db.execute(select(Category.id).where(Category.parent_id.in_(frontier)))
        frontier = set(below.scalars()) - family
        family |= frontier
    return (*category_ids, *sorted(family - set(category_ids)))


async def build_scope(
    db: AsyncSession,
    name: ReportScopeName,
    *,
    include_internal_transfers: bool = False,
    unscoped_fields: tuple[str, ...] = (),
    report_filter: ReportFilter = NO_FILTER,
    cache: ScopeCache | None = None,
    period_from: date | None = None,
) -> ScopedConditions:
    """Conditions for one named scope, together with a descriptor of what they exclude.

    `include_internal_transfers` is the builder's `exclude_internal: false` — the one filter the
    widget UI exposes that can loosen a scope. It is REFLECTED IN THE DESCRIPTOR rather than
    silently obeyed or silently ignored: a figure drawn with transfers left in is not the same figure
    as one drawn without, and a cover that reads the stamp must decline to summarise a report whose
    widgets disagree about it.

    NO DATE WINDOW HERE, deliberately. A scope answers which rows count, not which period; each
    datasource already owns its window and the question stamp already carries it. That is also what
    lets `profit_loss` and `cashflow_statement` measure their current AND comparison windows under
    one scope object. `period_from`, the first day a block reads, only drops closed accounts' names.
    """
    cache_key = (
        name,
        include_internal_transfers,
        report_filter.exclude_account_ids,
        report_filter.exclude_category_ids,
        period_from,
    )
    if cache is not None and unscoped_fields == () and cache_key in cache:
        return cache[cache_key]

    excludes_own_counterparties = name in (SCOPE_CASHFLOW, SCOPE_SPEND)
    excludes_excluded_categories = name in (SCOPE_CASHFLOW, SCOPE_SPEND)
    restricts_accounts = name == SCOPE_CASHFLOW

    conditions: list[ColumnElement[bool]] = [Transaction.duplicate_of_id.is_(None)]
    if not include_internal_transfers:
        conditions.append(Transaction.is_internal_transfer.is_(False))

    if excludes_own_counterparties:
        # A NULL counterparty is EXTERNAL, matching both existing scopes: an unknown party is not
        # evidence of an own account, and treating it as one would delete real spending. This is
        # also why scope B does not remove #642's rows — a hand-typed card credit has no
        # counterparty IBAN at all — and why only A's account clause can.
        conditions.append(_external_counterparty_clause())

    if excludes_excluded_categories:
        # THE SAFETY NET FOR A TRANSFER THAT IS NOT FLAGGED AS ONE (#659). It overlaps
        # `is_internal_transfer` almost everywhere, and precisely not in the case that matters: a row
        # the matcher did not recognise, that the reader filed under a category which says it is a
        # transfer. That is #642's repayment, word for word. Deliberately NOT overridable — see the
        # module docstring and #659's own "elfde plek" argument.
        conditions.append(_excluded_category_clause())
        # AND A BOOKING LEFT OUT ON ITS OWN (#604, F13), as its own clause and not inside the
        # category net: `for_own_transfers` lifts that net by its compiled text, and a loan payout
        # the reader left out is no transfer the lift should bring back.
        conditions.append(Transaction.excluded_from_reports.is_(False))

    if not restricts_accounts:
        # EVERY ACCOUNT THAT COUNTS, NOT EVERY ACCOUNT (#1621, the owner's ruling of 27 September
        # 2026). The cashflow scope's list already leaves out an account the reader hid; these two
        # read the rest, a hand-kept card included, and a hidden account's bookings reach no
        # merchant, recurring charge, envelope or count of bookings. No descriptor flag: a reader
        # sees a hidden account nowhere, so "not restricted" still reads true to them.
        conditions.append(Account.booking_counts_in_totals())

    account_ids: tuple[str, ...] | None = None
    account_names: tuple[str, ...] | None = None
    if restricts_accounts:
        account_ids, account_names = await _payment_account_ids(db)
        if report_filter.exclude_account_ids:
            # THE FILTER NARROWS THE SET THE SCOPE ALREADY CHOSE, rather than adding a clause beside
            # it. That keeps `account_ids` on the descriptor true — a cover page names the accounts
            # this report covers, and after a filter that list is shorter, not annotated.
            excluded = set(report_filter.exclude_account_ids)
            kept = [
                (aid, aname)
                # `strict=True`: the two tuples are built by one query in `_payment_account_ids`
                # and a length mismatch would silently drop an account from the cover line.
                for aid, aname in zip(account_ids, account_names or account_ids, strict=True)
                if aid not in excluded
            ]
            account_ids = tuple(aid for aid, _ in kept)
            account_names = tuple(aname for _, aname in kept)
        # `in_(())` selects nothing, which is exactly what an install with no linked account already
        # sees on its dashboard. Same definition, same emptiness — not a new failure mode.
        conditions.append(Transaction.account_id.in_(account_ids))
        conditions.append(Account.booked_while_open())
        if period_from is not None:
            closed_before = set(
                (
                    await db.execute(
                        select(Account.id).where(
                            Account.id.in_(account_ids), Account.closed_on < period_from
                        )
                    )
                ).scalars()
            )
            account_names = tuple(
                aname
                for aid, aname in zip(account_ids, account_names or account_ids, strict=True)
                if aid not in closed_before
            )
    elif report_filter.exclude_account_ids:
        # A scope that does not restrict accounts still has to honour the report filter (§23: "Het
        # filter wint van de blokbron"), so the exclusion goes on as its own clause. A row with no
        # account cannot be one of the excluded ones and stays.
        conditions.append(
            or_(
                Transaction.account_id.is_(None),
                Transaction.account_id.notin_(report_filter.exclude_account_ids),
            )
        )

    # The whole family (`category_family`); the descriptor carries it, so a split part filed under a
    # subcategory is skipped per part as well (`report_planner`).
    excluded_categories = await category_family(db, report_filter.exclude_category_ids)
    if excluded_categories:
        # AN UNCATEGORISED ROW SURVIVES an exclusion by category, for the same reason a NULL
        # counterparty survives the own-account clause above: absence of a label is not evidence of
        # that label. Switching off "Vakantie" must not also delete everything nobody has filed yet.
        conditions.append(
            or_(
                Transaction.category_id.is_(None),
                Transaction.category_id.notin_(excluded_categories),
            )
        )

    scoped = ScopedConditions(
        conditions=tuple(conditions),
        scope=ReportScope(
            name=name,
            excludes_internal_transfers=not include_internal_transfers,
            excludes_duplicates=True,
            excludes_own_counterparties=excludes_own_counterparties,
            excludes_cashflow_excluded_categories=excludes_excluded_categories,
            restricts_accounts=restricts_accounts,
            account_ids=account_ids,
            account_names=account_names,
            unscoped_fields=unscoped_fields,
            excluded_account_ids=report_filter.exclude_account_ids,
            excluded_category_ids=excluded_categories,
        ),
    )
    if cache is not None and unscoped_fields == ():
        cache[cache_key] = scoped
    return scoped


async def scope_for_datasource(
    db: AsyncSession,
    normalized_datasource_key: str,
    *,
    include_internal_transfers: bool = False,
    report_filter: ReportFilter = NO_FILTER,
    cache: ScopeCache | None = None,
    period_from: date | None = None,
) -> ScopedConditions | None:
    """The scope for one datasource, or None when that datasource reads no transactions.

    Takes the NORMALIZED key (`report_planner._normalize_datasource_key` /
    `reports._normalized_drilldown_key`) — but `DATASOURCE_SCOPES` also carries the alias, so a
    caller that forgets to normalise still gets the right answer instead of a silent None.

    An unknown key raises `KeyError` rather than returning None, so a datasource added to
    `_ALLOWED_DATASOURCES` without a scope decision fails on its first render instead of quietly
    shipping the unscoped figure.
    """
    name = DATASOURCE_SCOPES[normalized_datasource_key]
    if name is None:
        return None
    return await build_scope(
        db,
        name,
        include_internal_transfers=include_internal_transfers,
        unscoped_fields=DATASOURCE_UNSCOPED_FIELDS.get(normalized_datasource_key, ()),
        report_filter=report_filter,
        cache=cache,
        period_from=period_from,
    )


def for_own_transfers(scoped: ScopedConditions) -> ScopedConditions:
    """The same scope, able to SEE transfers — for a query that is looking for them.

    ONE CALLER, AND IT NEEDS EXACTLY THIS. The money-flow sankey draws transfers to your own
    savings accounts as a destination of money — her `cijfers die kloppen` puts that column beside
    the spending one, with a footnote saying why it is not spending. Those rows are, by definition,
    the rows every cashflow scope throws away —
    and it throws them away THREE times, through three independent clauses:

      1. `is_internal_transfer IS false`
      2. the category net: a row filed under a category marked `is_excluded_from_cashflow`
      3. the own-counterparty clause: `counterparty_iban NOT IN (your own IBANs)`

    All three are lifted here, and the REST of the scope still applies: the same accounts, the same
    duplicate rule, and — untouched — the reader's own `exclude_account_ids` and
    `exclude_category_ids`. Rebuilding a scope from scratch in the planner would be a second
    definition of "which rows count", which is the fault this module exists to remove.

    WHY THREE. It is not three exceptions; it is one question asked backwards. Removing transfers
    between your own accounts IS this scope's job, and it does it three independent ways so a row
    missing one signal is still caught. A query looking FOR those transfers therefore has to lift
    all three, and each one measured as the sole remaining cause in turn: the row set stayed empty
    after the first lift, and after the second.

    WHY THAT IS NOT A HOLE IN #659, whose comment calls (2) deliberately unoverridable. That net
    exists so a transfer the matcher did not recognise cannot be counted as SPENDING, and for every
    cashflow figure it stays exactly as unoverridable as it says. The caller here asks the opposite
    question, and carries its own proof: it selects only rows that are `is_internal_transfer IS
    TRUE` **and** have a matched counterpart sitting on an account whose kind is `savings`. That
    pair is strictly stronger than any of the three clauses, so nothing they were built to keep out
    can enter.

    Without it a transfer to your own savings account reads 0,00 under (2) and again under (3),
    because it carries that account's own IBAN as its counterparty.

    IT LIVES HERE BECAUSE THE CLAUSES ARE BUILT HERE. Recognising a condition by its compiled text
    is only safe in the module that wrote it; anywhere else it is a guess about someone else's SQL.
    `test_report_scope` asserts that exactly these three go and that everything else stays.
    """
    dropped = {
        str(Transaction.is_internal_transfer.is_(False)),
        str(_excluded_category_clause()),
        str(_external_counterparty_clause()),
    }
    kept = tuple(c for c in scoped.conditions if str(c) not in dropped)
    return ScopedConditions(
        conditions=kept,
        # THE DESCRIPTOR FOLLOWS THE CONDITIONS. A stamp that still claimed to exclude transfers
        # while the rows were kept is the exact shape of untruth the stamp exists to prevent.
        scope=replace(
            scoped.scope,
            excludes_internal_transfers=False,
            excludes_cashflow_excluded_categories=False,
            excludes_own_counterparties=False,
        ),
    )


async def left_out_in_window(
    db: AsyncSession, scoped: ScopedConditions, *, date_from: date, date_to: date
) -> dict[str, bool] | None:
    """What the scope's two exclusion nets dropped in this window, for the block's stamp.

    Her answer of 24 September: the stamp says "categories excluded", "single bookings excluded" or
    both — and only when it is true of THIS block, so a booking left out in another month, or a
    category nobody filed anything under, is not named. Everything else the scope asks stays in
    force; only the two nets are turned round, one at a time. A booking left out AND filed under an
    excluded category counts for the category, which already says it.

    None for a scope that does not exclude categories (`activity`): it has nothing to name. Here and
    not in the planner, because only the module that builds a clause may recognise it by its text.
    """
    if not scoped.scope.excludes_cashflow_excluded_categories:
        return None
    dropped = {str(_excluded_category_clause()), str(Transaction.excluded_from_reports.is_(False))}
    rest = [c for c in scoped.conditions if str(c) not in dropped]
    window = (Transaction.booking_date >= date_from, Transaction.booking_date <= date_to)
    excluded = select(Category.id).where(Category.is_excluded_from_cashflow.is_(True))
    in_category = await db.scalar(
        select(Transaction.id).where(*rest, *window, Transaction.category_id.in_(excluded)).limit(1)
    )
    on_its_own = await db.scalar(
        select(Transaction.id)
        .where(
            *rest,
            *window,
            Transaction.excluded_from_reports.is_(True),
            or_(Transaction.category_id.is_(None), Transaction.category_id.notin_(excluded)),
        )
        .limit(1)
    )
    return {"categories": in_category is not None, "single_bookings": on_its_own is not None}


def categories_per_part(scoped: ScopedConditions) -> ScopedConditions:
    """The scope without its category net, for a sum that leaves those categories out PER PART.

    The net judges a whole row by the category it is filed under, so a split filed under a category
    excluded from totals lost its parts filed elsewhere, which the envelope board counts (#1342). A
    caller that lifts it skips `budget_envelopes.cashflow_excluded_category_ids` part by part itself
    (#1578). The descriptor stays as it is: those categories are still left out, one part at a
    time. Here and not in the caller, because only the module that builds a clause may recognise it
    by its text.
    """
    dropped = str(_excluded_category_clause())
    return replace(scoped, conditions=tuple(c for c in scoped.conditions if str(c) != dropped))


def require_scope(scoped: ScopedConditions | None, datasource_key: str) -> ScopedConditions:
    """Narrow an optional scope for a datasource that reads transactions, loudly.

    The eleven transaction datasources call this instead of each repeating a guard, and instead of
    treating a missing scope as "no conditions" — which would return the very number this module
    exists to remove, wearing a stamp that says it was scoped.
    """
    if scoped is None:
        raise ReportScopeMissingError(
            f"Datasource '{datasource_key}' reads transactions but resolved no scope; "
            "add it to report_scope.DATASOURCE_SCOPES."
        )
    return scoped
