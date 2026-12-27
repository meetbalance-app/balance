"""#514 — an ordering nobody chose is not an answer: the five places it reached the reader.

An implicit ordering becomes user-visible behaviour the moment something reads it in order and
then TRUNCATES. ``category_totals_in_base`` returns a dict filled from a ``GROUP BY`` carrying no
``ORDER BY``, and Python's ``sorted`` is stable while ``max`` keeps the FIRST maximum, so a tie
between two categories was settled by whatever order the engine chose to emit groups in.

WHY EVERY TEST HERE HANDS THE ORDER IN RATHER THAN SEEDING IT. ``test_report_dataset_order.py``
records the trap and it applies word for word here: SQLite answers a ``GROUP BY`` through a sorter
keyed on the grouping expressions, so rows come back in group-key order whether or not an
``ORDER BY`` is written. A test that seeded rows and asserted the visible order would therefore
pass against the broken code — an assertion that cannot fail. So the reversal is handed in: the
same totals, the opposite insertion order. That is precisely the one thing the production query
does not promise, and therefore the one thing a caller must not read.

``test_a_deviating_insight_names_its_category`` is the exception and needs no reversal, because it
is not a tie at all but a plain defect: the insight looked up names for the first two categories
DISCOVERED while rendering the two with the highest ratio, so with three deviating categories it
printed a raw category id in the sentence where the category's name belongs.
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints.dashboard_reports import _build_annual_report
from app.api.v1.endpoints.dashboard_trends import get_insights, get_multi_category_trend
from app.core.money import Money, from_float
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import alerts as alerts_service
from app.services import copilot_digest, money_agg

pytestmark = pytest.mark.asyncio

# Ids and names run in OPPOSITE directions on purpose, so a test cannot pass by confusing which of
# the two a fix ordered by — the same guard `test_report_dataset_order.py` puts on its fixture.
# Every expectation below is therefore in ID order, which is the tiebreak `/dashboard/categories`
# already applies and the only one two surfaces can share: the client resolves a curated
# category's name through `categoryNames.<id>`, so "alphabetical" is a different order there.
_TIED = [("c_ord_1", "Zinc"), ("c_ord_2", "Mango"), ("c_ord_3", "Alpha")]
_YEAR = 2024


def _hand_in_exact(totals: dict[str | None, str]):
    """A stand-in for ``category_totals_in_base`` that hands back these totals as `Money` of the
    base it is asked for, in this order."""

    async def _totals(db, conditions, base, quotes, coin_prices=None, **_options):
        return {cid: Money(Decimal(text), base) for cid, text in totals.items()}

    return _totals


def _hand_in_by_month(totals: dict[str | None, str]):
    """A stand-in for ``category_totals_in_base_by_month``: these totals as `Money` of the base,
    all in January, in this order."""

    async def _totals(db, conditions, base, quotes, coin_prices=None, **_options):
        return {f"{_YEAR}-01": {cid: Money(Decimal(text), base) for cid, text in totals.items()}}

    return _totals


async def _seed_categories(db: AsyncSession, rows: list[tuple[str, str]]) -> None:
    db.add_all([Category(id=cid, name=name) for cid, name in rows])
    await db.flush()


# ── 1 · the annual report's category list ────────────────────────────────────


@pytest.mark.parametrize("reverse", [False, True])
async def test_the_annual_report_ranks_a_tie_the_same_way_round(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, reverse: bool
) -> None:
    """Three categories at one total: the printed order must not come from the input's."""
    await _seed_categories(db_session, _TIED)
    rows = list(reversed(_TIED)) if reverse else list(_TIED)
    monkeypatch.setattr(
        money_agg, "category_totals_in_base", _hand_in_exact({cid: "100.00" for cid, _n in rows})
    )

    report = await _build_annual_report(db_session, _YEAR)

    assert [c.name for c in report.categories] == ["Zinc", "Mango", "Alpha"], (
        "a tie is broken on the id, not on the order the rows happened to arrive in"
    )


# ── 2 · the multi-category trend card ────────────────────────────────────────


@pytest.mark.parametrize("reverse", [False, True])
async def test_the_multi_category_trend_ranks_a_tie_the_same_way_round(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, reverse: bool
) -> None:
    """The card slices this list to draw it, so its order decides which categories are drawn."""
    await _seed_categories(db_session, _TIED)
    rows = list(reversed(_TIED)) if reverse else list(_TIED)
    monkeypatch.setattr(
        money_agg,
        "category_totals_in_base_by_month",
        _hand_in_by_month({cid: "100.00" for cid, _n in rows}),
    )

    items = await get_multi_category_trend(year=_YEAR, db=db_session)

    assert [i.category_name for i in items] == ["Zinc", "Mango", "Alpha"]


# ── 3 · the digest's biggest category and its movers ─────────────────────────


def _hand_in_digest(current: list[tuple[str, str, float]], previous: list[tuple[str, str, float]]):
    """Stand in for ``copilot_digest._category_totals``, told apart by the window's start date."""
    cur_from = today_local() - timedelta(days=6)

    async def _totals(db, filters, start, end, *, excluded_category_ids=None):
        rows = current if start >= cur_from else previous
        return {cid: (name, from_float(total, "EUR")) for cid, name, total in rows}

    return _totals


@pytest.mark.parametrize("reverse", [False, True])
async def test_the_digest_names_the_same_biggest_category_either_way_round(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, reverse: bool
) -> None:
    """``max`` keeps the FIRST maximum it meets, so a tie was decided by the dict's order."""
    rows = [(cid, name, 100.0) for cid, name in _TIED]
    if reverse:
        rows.reverse()
    monkeypatch.setattr(copilot_digest, "_category_totals", _hand_in_digest(rows, []))

    digest = await copilot_digest.build_digest(db_session, period="week")

    assert digest.facts["top_category"] is not None
    assert digest.facts["top_category"]["name"] == "Zinc"


@pytest.mark.parametrize("reverse", [False, True])
async def test_the_digest_keeps_the_same_three_movers_either_way_round(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, reverse: bool
) -> None:
    """FOUR categories moved by the same amount and the digest names three: which three was
    decided by the iteration order of a `set`, whose order for strings is not even stable across
    processes. The ledger begins a month back, so it reaches the week the movers are set against
    (#1983)."""
    db_session.add(Account(id="a_ord", iban="NL00ORD0000000001", name="Main", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    begun = today_local() - timedelta(days=30)
    db_session.add(Transaction(id="t_ord_first", account_id="a_ord", booking_date=begun,
                               value_date=begun, amount=-1.0, currency="EUR"))
    await db_session.flush()
    four = [*_TIED, ("c_ord_4", "Cedar")]
    current = [(cid, name, 100.0) for cid, name in four]
    previous = [(cid, name, 50.0) for cid, name in four]
    if reverse:
        current.reverse()
        previous.reverse()
    monkeypatch.setattr(copilot_digest, "_category_totals", _hand_in_digest(current, previous))

    digest = await copilot_digest.build_digest(db_session, period="week")

    assert [m["category"] for m in digest.facts["movers"]] == ["Zinc", "Mango", "Alpha"]


# ── 4 · budget alerts ────────────────────────────────────────────────────────


async def test_budget_alerts_arrive_in_an_order_the_code_states(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two overruns of equal severity tie in `detect_alerts`' own stable sort, so their order fell
    through to a `SELECT` over budgeted categories that carries no `ORDER BY`. The digest reads
    `alerts[:3]` and the alert e-mail prints them in this order."""
    await _seed_categories(db_session, [])
    db_session.add_all(
        [
            # Inserted Zulu-first so row order and name order disagree.
            Category(id="c_alrt_1", name="Zulu bills", monthly_budget=100.0),
            Category(id="c_alrt_2", name="Alpha bills", monthly_budget=100.0),
        ]
    )
    await db_session.flush()
    # SIGNED, like the aggregation answers since spend went net (#1236): 95 out reads -95, and the
    # alert negates it. A stub handing in +95 is a 95 refund, which fires nothing.
    monkeypatch.setattr(
        money_agg,
        "category_totals_in_base",
        _hand_in_exact({"c_alrt_1": "-95", "c_alrt_2": "-95"}),
    )

    found = await alerts_service.detect_alerts(
        db_session, low_balance_threshold=0.0, reference=today_local()
    )

    overruns = [a.label for a in found if a.kind == "budget_overrun"]
    assert overruns == ["Alpha bills", "Zulu bills"]


# ── 5 · the deviating-category insight, which is a defect and not a tie ──────


async def _seed_deviation(db: AsyncSession) -> None:
    """Three categories, each spending 100 a month for three months and more this one. The RATIOS
    (1.9 / 1.3 / 1.2) run opposite to the ids, which is what separates the two slices below."""
    today = today_local()
    month_start = today.replace(day=1)
    db.add(
        Account(id="a_dev", iban="NL00DEV0000000001", name="Main", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    db.add_all([Category(id=f"c_dev_{k}", name=f"Category {k.upper()}") for k in "abc"])
    await db.flush()

    rows: list[Transaction] = []
    # Three trailing months at 100 each, on the 15th. `get_insights` averages the whole months
    # before this one that the ledger reaches from their 1st (#1568), so the first of them, where
    # this ledger begins, drops out and the average is taken over the other two.
    cursor = month_start
    for _ in range(3):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    for month in range(3):
        when = cursor.replace(day=15)
        for key in "abc":
            rows.append(
                Transaction(
                    id=f"t_hist_{key}_{month}", account_id="a_dev",
                    booking_date=when, value_date=when, amount=-100.0, currency="EUR",
                    category_id=f"c_dev_{key}", counterparty_name="Shop",
                    is_internal_transfer=False,
                )
            )
        cursor = date(cursor.year + cursor.month // 12, cursor.month % 12 + 1, 1)

    for key, spend in (("a", 120.0), ("b", 130.0), ("c", 190.0)):
        rows.append(
            Transaction(
                id=f"t_cur_{key}", account_id="a_dev",
                booking_date=today, value_date=today, amount=-spend, currency="EUR",
                category_id=f"c_dev_{key}", counterparty_name="Shop",
                is_internal_transfer=False,
            )
        )
    db.add_all(rows)
    await db.flush()


@pytest.mark.skipif(
    today_local().day < 2,
    reason="the current month needs a day of spending before it can deviate from its average",
)
async def test_a_deviating_insight_names_its_category(db_session: AsyncSession) -> None:
    """The two insights rendered are the two highest RATIOS; the names were fetched for the two
    categories DISCOVERED first. With three deviating categories those slices disagree and
    `cat_names.get(cid, cid)` fell through to its fallback — printing a raw id at the reader."""
    await _seed_deviation(db_session)

    insights = await get_insights(db=db_session)

    deviations = [i for i in insights if i.type == "avg_deviation"]
    assert len(deviations) == 2, "the rule renders the two strongest deviations"
    named = {str(d.params["category"]) for d in deviations}
    assert named == {"Category C", "Category B"}, (
        "the two strongest ratios are C (1.9) and B (1.3), and both must arrive named"
    )
    for deviation in deviations:
        assert not str(deviation.params["category"]).startswith("c_dev_"), (
            "a category id is not a category name"
        )
