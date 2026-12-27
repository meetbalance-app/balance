"""The running balance, derived beside the stored one, with no month ever closed (B1).

WHAT THESE HAVE TO PROVE IS A NEGATIVE: that the derivation does not consult the six columns the
close writes. An arithmetic test cannot show that -- it would pass just as well on a function that
read `opening_balance` and copied it -- so the case that decides it fills those columns with
figures no correct answer could contain and asks for the same series back.

The rest measure the OTHER direction: where stored and derived disagree, every gap must land in a
named rule of today's model, and `unexplained` must be a bucket that can actually fill. A bucket
nothing can reach is not a safety net.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.money_minor_triggers import BASE_CURRENCY_CACHE_KEY
from app.models.transaction import Transaction
from app.services import exact_figures, fx
from app.services.budget_envelopes import (
    PLANS_RECORDED_KEY,
    _sum_spending_for_month_in_base,
    close_month,
    ensure_month_envelopes,
    record_month_plan,
)
from app.services.budget_rollover import (
    compare_with_stored,
    derive_available_series_in_base,
    explain_opening_gap,
    month_range,
)
from tests.conftest import USD_QUOTE, USD_RATE, test_engine

# THE CLOSE-ERA CASES RECORD JANUARY AND FEBRUARY AS THEIR RECORDING DOES: in March, before it has
# run, so the plan it writes stands there. A recorded past month without its row reads 0 assigned
# (#2260), and a recording of one writes 0.
_IN_MARCH = "2026-03-15 12:00:00"


def _n(*figures: Any) -> tuple[float | None, ...]:
    """The walk's figures (`Money` of the base, None where withheld) as numbers to compare."""
    return tuple(None if figure is None else float(figure.amount) for figure in figures)


async def _walk(db: AsyncSession, **kwargs: Any) -> dict[str, list[Any]]:
    """`derive_available_series_in_base` at the conversion the database holds (#1849)."""
    conversion = await exact_figures.conversion(db)
    return await derive_available_series_in_base(db, **kwargs, **conversion._asdict())


async def _one_envelope_board(db: AsyncSession, **kwargs: object) -> None:
    """Seed an account and leave the board holding EXACTLY ONE envelope.

    The test database ships twenty categories and nine of them carry a budget, so a comparison run
    against the default seed would measure eight envelopes nobody in the test put there. Every
    other budget is zeroed rather than the categories deleted -- they are referenced elsewhere.
    """
    db.add(
        Account(
            id="acc_roll", iban="NL91SPNROLL000001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.rollover_enabled = False
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    for field, value in kwargs.items():
        setattr(groceries, field, value)
    await db.commit()


def _detached_groceries(**kwargs: object) -> Category:
    """An unattached row for the pure-function tests, where no database is involved."""
    fields: dict[str, object] = {
        "id": "cat_groceries", "name": "Groceries", "monthly_budget": 300.0,
        "is_archived": False, "is_hidden_from_budgets": False, "rollover_enabled": False,
    }
    fields.update(kwargs)
    return Category(**fields)


def _envelope(month: str, **kwargs: object) -> BudgetEnvelope:
    fields: dict[str, object] = {
        "id": f"env_roll_{month}", "month_key": month, "category_id": "cat_groceries",
        "opening_balance": 0.0, "budgeted_amount": 300.0, "spent_amount": 0.0,
        "rollover_in": 0.0, "rollover_out": 0.0, "closing_balance": 300.0, "status": "open",
    }
    fields.update(kwargs)
    return BudgetEnvelope(**fields)


def _spend(day: date, amount: float, suffix: str = "") -> Transaction:
    return Transaction(
        id=f"txn_roll_{day.isoformat()}{suffix}", account_id="acc_roll",
        booking_date=day, value_date=day, amount=-amount, currency="EUR",
        category_id="cat_groceries",
    )


@pytest.mark.asyncio
async def test_a_surplus_carries_without_anything_being_closed(db_session: AsyncSession) -> None:
    """Three open months, nothing closed, and February still opens at what January left."""
    await _one_envelope_board(db_session)
    for month in ("2026-01", "2026-02", "2026-03"):
        db_session.add(_envelope(month))
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    await db_session.commit()

    series = await _walk(
        db_session, category_ids=["cat_groceries"], first_month="2026-01", last_month="2026-03"
    )
    rows = series["cat_groceries"]

    assert [r.month_key for r in rows] == ["2026-01", "2026-02", "2026-03"]
    assert _n(rows[0].opening_balance, rows[0].spent_amount, rows[0].available) == (0.0, 100.0, 200.0)
    assert _n(rows[1].opening_balance, rows[1].available) == (200.0, 500.0)
    assert _n(rows[2].opening_balance, rows[2].available) == (500.0, 800.0)


@pytest.mark.asyncio
async def test_a_shortfall_does_not_open_the_next_month(db_session: AsyncSession) -> None:
    """A SURPLUS ROLLS; A SHORTFALL DOES NOT. Owner's decision of 9 September 2026: in the new
    month the envelope shows zero, and what it was short comes off Ready to assign instead.

    WHY IT IS NOT JUST A PREFERENCE. Ready to assign is a stock since B2 --
    `accounts_total - sum(available)` -- so an envelope sitting at -200 makes that sum 200 lower and
    the pool 200 HIGHER. The money has already left the account, and the pool offers it again;
    assign it and the envelope stays red for ever while the identity still balances. Flooring the
    carry at zero raises the sum by the same 200 and drops the pool by it, which is where the
    shortfall belongs: with the plan, not with next month's groceries.

    THE MONTH IT HAPPENED KEEPS ITS RED, and that is the half that makes this safe to do. Nothing
    is rewritten and no history is lost -- January still answers -200. Only February starts clean.

    MEASURED ON THE MAINTAINER'S INSTALL BEFORE THE CHANGE: zero opening balances move, because no
    envelope there is red. The rule turns over before it ever moves a figure.
    """
    await _one_envelope_board(db_session)
    for month in ("2026-01", "2026-02"):
        db_session.add(_envelope(month))
    db_session.add(_spend(date(2026, 1, 11), 500.0))
    await db_session.commit()

    rows = (
        await _walk(
            db_session, category_ids=["cat_groceries"], first_month="2026-01", last_month="2026-02"
        )
    )["cat_groceries"]

    assert _n(rows[0].available) == (-200.0,), "the month it happened keeps its red"
    assert _n(rows[1].opening_balance) == (0.0,), "and the next one does not inherit it"
    assert _n(rows[1].available) == (300.0,)


@pytest.mark.asyncio
async def test_a_month_without_a_row_still_carries_and_still_counts_its_spend(
    db_session: AsyncSession,
) -> None:
    """A hole in the stored model is not a hole in a running balance: February has no envelope, so
    it assigns nothing -- but the money spent there still leaves, and March opens lower for it."""
    await _one_envelope_board(db_session)
    db_session.add(_envelope("2026-01"))
    db_session.add(_envelope("2026-03"))
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    db_session.add(_spend(date(2026, 2, 14), 50.0))
    await db_session.commit()

    rows = (
        await _walk(
            db_session, category_ids=["cat_groceries"], first_month="2026-01", last_month="2026-03"
        )
    )["cat_groceries"]

    assert _n(rows[1].budgeted_amount, rows[1].spent_amount, rows[1].available) == (0.0, 50.0, 150.0)
    assert _n(rows[2].opening_balance, rows[2].available) == (150.0, 450.0)


@pytest.mark.asyncio
async def test_the_derivation_ignores_every_column_the_close_writes(
    db_session: AsyncSession,
) -> None:
    """THE CASE THAT DECIDES IT. The four carry columns and the status are filled with figures no
    correct answer can contain; the series must come back identical to the clean one above.

    Written this way because the arithmetic tests cannot tell a derivation from a lookup: a
    function that returned `opening_balance` would pass every one of them on well-formed rows.
    """
    await _one_envelope_board(db_session, rollover_enabled=True, target_amount=25.0)
    db_session.add(
        _envelope(
            "2026-01", opening_balance=9999.0, rollover_in=9999.0, rollover_out=8888.0,
            closing_balance=-7777.0, status="closed",
        )
    )
    db_session.add(
        _envelope(
            "2026-02", opening_balance=-4444.0, rollover_in=-4444.0, rollover_out=3333.0,
            closing_balance=2222.0, status="closed",
        )
    )
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    await db_session.commit()

    rows = (
        await _walk(
            db_session, category_ids=["cat_groceries"], first_month="2026-01", last_month="2026-02"
        )
    )["cat_groceries"]

    assert _n(rows[0].opening_balance, rows[0].available) == (0.0, 200.0)
    assert _n(rows[1].opening_balance, rows[1].available) == (200.0, 500.0)


def test_month_range_walks_across_a_year_and_refuses_a_span_that_is_a_mistake() -> None:
    assert month_range("2025-11", "2026-02") == ["2025-11", "2025-12", "2026-01", "2026-02"]
    assert month_range("2026-03", "2026-01") == []
    with pytest.raises(ValueError, match="spans more than"):
        month_range("1900-01", "2026-01")


def _explain(category: Category, previous: BudgetEnvelope | None) -> tuple[str, ...]:
    return explain_opening_gap(category, previous, base="EUR")


def test_explain_opening_gap_names_the_rule_that_was_in_force() -> None:
    """Each name is a rule of the stored model, checked against what that rule leaves behind on the
    previous month's row -- never against the switch, which decides nothing since #1774."""
    carried = _envelope("2026-01", spent_amount=100.0, status="closed", rollover_out=200.0)
    left_behind = _envelope(
        "2026-01", spent_amount=100.0, status="closed", rollover_out=0.0, closing_balance=200.0
    )

    assert _explain(_detached_groceries(rollover_enabled=True), None) == ("no_previous_row",)
    assert _explain(
        _detached_groceries(rollover_enabled=True), _envelope("2026-01", spent_amount=100.0)
    ) == ("previous_month_open",)
    # The switch off names nothing: a close that carried leaves no gap to explain, and an open
    # month is open whatever the switch says.
    assert _explain(_detached_groceries(), carried) == ()
    assert _explain(_detached_groceries(), _envelope("2026-01", spent_amount=100.0)) == (
        "previous_month_open",
    )
    # What a close before #1774 left with the switch off: the surplus behind, nothing carried.
    assert _explain(_detached_groceries(), left_behind) == ("surplus_not_carried",)
    # A target of 0 caps the whole surplus, and that is the cap's to name, not both.
    assert _explain(_detached_groceries(target_amount=0.0), left_behind) == (
        "target_cap",
    )
    assert _explain(
        _detached_groceries(rollover_enabled=True),
        _envelope("2026-01", spent_amount=350.0, status="closed", rollover_out=0.0),
    ) == ("deficit_not_carried",)
    assert _explain(
        _detached_groceries(rollover_enabled=True, target_amount=600.0),
        _envelope(
            "2026-01", opening_balance=700.0, spent_amount=100.0, status="closed",
            rollover_out=600.0,
        ),
    ) == ("target_cap",)


@pytest.mark.asyncio
@time_machine.travel(_IN_MARCH, tick=False)
async def test_a_month_closed_with_rollover_on_diverges_in_nothing(
    db_session: AsyncSession,
) -> None:
    """The equality claim, on the one configuration where today's model already IS a running
    balance: rollover on, no target, deficit carried, closed in order.

    THE EMPTY LIST IS ASSERTED TWICE OVER, because on its own it proves nothing -- a comparison
    that always returned nothing would pass it. So the same data is then moved by one euro and the
    comparison has to see that; only then does the empty result above mean the two agreed.
    """
    await _one_envelope_board(db_session, rollover_enabled=True)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2025-12"))
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    await db_session.commit()

    await record_month_plan(db_session, "2026-01")
    await close_month(db_session, month_key="2026-01", carry_deficit=True)
    # February's row, as its recording writes it: the close writes next month's row only while
    # that month is the one we are in (#1655).
    await record_month_plan(db_session, "2026-02")
    rows = await ensure_month_envelopes(db_session, "2026-02")
    await db_session.commit()

    assert await compare_with_stored(db_session, month_key="2026-02") == []

    rows[0].envelope.opening_balance = round(rows[0].envelope.opening_balance + 1.0, 2)
    await db_session.commit()
    assert [_n(d.opening_gap) for d in await compare_with_stored(db_session, month_key="2026-02")] == [
        (1.0,)
    ]


@pytest.mark.asyncio
async def test_a_surplus_an_earlier_close_left_behind_is_named(
    db_session: AsyncSession,
) -> None:
    """The shape the closed months of an install with `rollover_enabled` off everywhere are in: a
    close before #1774 handed the surplus back to the pool and February opened at nothing. No close
    does that since (`test_a_surplus_carries_through_the_close.py`), so the rows are written here as
    it left them. Under a running balance the same 200 euro stays in the envelope -- the gap, and
    its reason, is the whole finding."""
    await _one_envelope_board(db_session)
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    db_session.add(
        _envelope(
            "2026-01", spent_amount=100.0, status="closed", rollover_out=0.0, closing_balance=200.0
        )
    )
    db_session.add(_envelope("2026-02"))
    await db_session.commit()

    found = await compare_with_stored(db_session, month_key="2026-02")
    assert len(found) == 1
    assert found[0].reasons == ("surplus_not_carried",)
    assert _n(found[0].stored_opening, found[0].derived_opening) == (0.0, 200.0)
    assert _n(found[0].opening_gap, found[0].available_gap) == (-200.0, -200.0)


@pytest.mark.asyncio
@time_machine.travel(_IN_MARCH, tick=False)
async def test_a_gap_no_rule_explains_is_called_unexplained(db_session: AsyncSession) -> None:
    """The bucket has to be reachable. A close that carried correctly, then an opening balance
    moved by hand: every rule of today's model says this month should open at 200."""
    await _one_envelope_board(db_session, rollover_enabled=True)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2025-12"))
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    await db_session.commit()

    await record_month_plan(db_session, "2026-01")
    await close_month(db_session, month_key="2026-01", carry_deficit=True)
    await record_month_plan(db_session, "2026-02")  # February's row: the close writes none (#1655)
    rows = await ensure_month_envelopes(db_session, "2026-02")
    rows[0].envelope.opening_balance = 250.0
    await db_session.commit()

    found = await compare_with_stored(db_session, month_key="2026-02")
    assert len(found) == 1
    assert found[0].reasons == ("unexplained_opening",)
    assert _n(found[0].opening_gap, found[0].spend_gap) == (50.0, 0.0)
    assert found[0].decomposes


@pytest.mark.asyncio
@time_machine.travel(_IN_MARCH, tick=False)
async def test_spend_booked_after_a_close_is_named_as_frozen(db_session: AsyncSession) -> None:
    """The other half of the decomposition. A closed month keeps the spend it was closed with;
    a running balance has nothing to freeze it against, so the later invoice lands in January."""
    await _one_envelope_board(db_session, rollover_enabled=True)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2025-12"))
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    await db_session.commit()

    await record_month_plan(db_session, "2026-01")
    await close_month(db_session, month_key="2026-01", carry_deficit=True)
    db_session.add(_spend(date(2026, 1, 27), 50.0, suffix="_late"))
    await db_session.commit()

    found = await compare_with_stored(db_session, month_key="2026-01")
    assert len(found) == 1
    assert found[0].reasons == ("spend_frozen_by_close",)
    assert _n(found[0].stored_available, found[0].derived_available) == (200.0, 150.0)


@pytest.mark.asyncio
async def test_every_difference_on_the_demo_lands_in_a_named_bucket() -> None:
    """THE ACCEPTANCE FOR B1, on the only realistic dataset this repo can run against.

    The demo is seven months of six envelopes plus two put aside, and it is known to be internally
    inconsistent -- its closed months carry figures its own transactions do not produce. So the
    claim here is NOT that stored equals derived; it is the weaker one that actually has to hold
    before any reader is moved onto the derived figures: **every difference is accounted for by a
    rule that exists today.** An `unexplained` on this data is a rule we have not found yet.
    """
    from app.core.timezone import today_local
    from app.services import demo_data
    from app.services.budget_envelopes import month_key_for_date, shift_month_key
    from app.services.budget_rollover import board_categories

    maker = await demo_data.get_demo_sessionmaker()
    current = month_key_for_date(today_local())
    async with maker() as session:
        board = await board_categories(session)
        # Without this the whole test passes on an empty board — nothing to compare, nothing
        # unexplained, and a green run that measured no envelope at all.
        assert len(board) >= 5, f"demo board holds {len(board)} envelopes; nothing was compared"

        blank: list[str] = []
        undecomposed: list[str] = []
        seen: set[str] = set()
        counted: dict[str, int] = {}
        for month in (shift_month_key(current, -3), shift_month_key(current, -1), current):
            counted[month] = 0
            for divergence in await compare_with_stored(session, month_key=month):
                counted[month] += 1
                seen.update(divergence.reasons)
                where = f"{month} {divergence.category_name}"
                # Every `unexplained*` reason, `unexplained_opening` included (#1784).
                if not divergence.reasons or any(r.startswith("unexplained") for r in divergence.reasons):
                    blank.append(f"{where}: {divergence.reasons}")
                if not divergence.decomposes:
                    undecomposed.append(
                        f"{where}: available {_n(divergence.available_gap)} != opening "
                        f"{_n(divergence.opening_gap)} - spend {_n(divergence.spend_gap)}"
                    )

    assert not blank, "differences with no cause named:\n" + "\n".join(blank)
    assert not undecomposed, "differences with a third cause:\n" + "\n".join(undecomposed)
    # And the run has to have found SOMETHING, or all three claims above are statements about an
    # empty list. The demo's closed months carry nothing out, as a close before #1774 left them, so
    # `surplus_not_carried` must be among the reasons.
    # The floor is on the two CLOSED months, whose figures do not move with the day. The running
    # month's count grows through the month: on its first day the demo holds 6 there, and a floor
    # on the sum (30) went red every first of the month (#1862).
    closed = [shift_month_key(current, -3), shift_month_key(current, -1)]
    assert all(counted[m] >= 8 for m in closed), f"divergences per month {counted}; nothing was really compared"
    assert "surplus_not_carried" in seen, f"reasons seen: {sorted(seen)}"


@pytest.mark.asyncio
async def test_an_unexplained_opening_on_the_demo_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """The demo check above catches EVERY `unexplained*` reason, not only the bare word (#1784).

    It tested `"unexplained" in reasons`, an exact match, so `unexplained_opening` -- the reason
    `compare_with_stored` gives an opening gap no rule explains -- passed it. One divergence on the
    demo is given that reason here, and the check must fail on it.
    """
    import dataclasses
    import sys

    real = compare_with_stored
    injected: list[bool] = []

    async def one_unexplained_opening(session: AsyncSession, *, month_key: str) -> list:
        found = await real(session, month_key=month_key)
        if found and not injected:
            injected.append(True)
            found[0] = dataclasses.replace(found[0], reasons=("unexplained_opening",))
        return found

    monkeypatch.setattr(sys.modules[__name__], "compare_with_stored", one_unexplained_opening)
    with pytest.raises(AssertionError, match="differences with no cause named"):
        await test_every_difference_on_the_demo_lands_in_a_named_bucket()
    assert injected, "no divergence on the demo to give the reason to"


@pytest.mark.asyncio
async def test_a_category_the_app_never_budgeted_starts_at_the_month_asked_about(
    db_session: AsyncSession,
) -> None:
    """THE ANCHOR IS PER CATEGORY. Rent carries a budget and has never had an envelope row, so
    there is no earlier balance to run forward: what it shows is this month's spend against this
    month's assignment. Anchored on the board's earliest row instead -- which is what this did
    first -- it would arrive at three months of rent and a figure no reading of the data supports.
    """
    await _one_envelope_board(db_session)
    rent = await db_session.get(Category, "cat_housing")
    assert rent is not None
    rent.monthly_budget = 1200.0
    for month in ("2026-01", "2026-02", "2026-03"):
        db_session.add(_envelope(month))
    for day in (date(2026, 1, 3), date(2026, 2, 3), date(2026, 3, 3)):
        db_session.add(
            Transaction(
                id=f"txn_rent_{day.isoformat()}", account_id="acc_roll",
                booking_date=day, value_date=day, amount=-1200.0, currency="EUR",
                category_id="cat_housing",
            )
        )
    await db_session.commit()

    found = {d.category_id: d for d in await compare_with_stored(db_session, month_key="2026-03")}

    assert found["cat_housing"].reasons == ("no_stored_row",)
    assert _n(found["cat_housing"].derived_opening) == (0.0,)
    # A month with no row assigns nothing, so this is March's rent alone. Anchored on the board's
    # earliest row it would be three months of it, -3600.
    assert _n(found["cat_housing"].derived_budgeted, found["cat_housing"].derived_available) == (
        0.0, -1200.0
    )
    assert found["cat_housing"].decomposes


@pytest.mark.asyncio
async def test_one_stray_ancient_row_does_not_walk_fifty_years(
    db_session: AsyncSession,
) -> None:
    """FOUND BY LOOKING AT THE REVIEW INSTANCE, not by review. Its database carries eleven envelope
    rows dated 1974-02 -- a seeding artefact -- and the board answered 500: the walk asked for the
    620 calendar months between then and now, which is past `MAX_DERIVED_MONTHS`.

    The repair is that a month holding neither an envelope row nor any spending cannot move a
    running total, so it is not visited. That makes the span between a stray old row and today six
    real months instead of 620, and it is exact rather than an approximation -- which is only true
    because an empty month is worth zero. Under the standing-plan reading this same fixture put
    fifty years of budget into the balance.
    """
    await _one_envelope_board(db_session)
    db_session.add(_envelope("1974-02"))
    db_session.add(_envelope("2026-03"))
    await db_session.commit()

    series = await _walk(
        db_session, category_ids=["cat_groceries"], first_month="1974-02", last_month="2026-03"
    )

    months = [row.month_key for row in series["cat_groceries"]]
    assert months == ["1974-02", "2026-03"], months
    # 300 assigned in 1974 and nothing spent, then 300 more: the balance is the two rows and not
    # 626 months of anything.
    assert _n(series["cat_groceries"][-1].available) == (600.0,)


@pytest.mark.asyncio
@time_machine.travel(_IN_MARCH, tick=False)
async def test_an_unexplained_opening_is_not_silenced_by_an_explained_spend(
    db_session: AsyncSession,
) -> None:
    """The two gaps have different causes and are named separately.

    One fallback over the pair let an explained spend gap fill the list while the opening gap went
    unnamed -- found on the demo seed, not reasoned about. Both are moved here, and both must show.
    """
    await _one_envelope_board(db_session, rollover_enabled=True)
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2025-12"))
    db_session.add(_spend(date(2026, 1, 11), 100.0))
    await db_session.commit()

    await record_month_plan(db_session, "2026-01")
    await close_month(db_session, month_key="2026-01", carry_deficit=True)
    await record_month_plan(db_session, "2026-02")  # February's row: the close writes none (#1655)
    rows = await ensure_month_envelopes(db_session, "2026-02")
    rows[0].envelope.opening_balance = 250.0
    rows[0].envelope.spent_amount = 75.0
    await db_session.commit()

    found = await compare_with_stored(db_session, month_key="2026-02")
    assert len(found) == 1
    assert found[0].reasons == ("unexplained_opening", "spend_stale")
    assert _n(found[0].opening_gap, found[0].spend_gap) == (50.0, 75.0)
    assert found[0].decomposes


@pytest.mark.asyncio
async def test_the_walk_asks_as_many_questions_for_three_years_as_for_three_months(
    db_session: AsyncSession,
) -> None:
    """#1532: the walk read each month's spend with statements of its own, three a month, after a
    `SELECT DISTINCT` of the booking months over the whole table, so three years of history cost
    over a hundred per walk and the dashboard walked once for every month of its period. The months
    are one column of the same statements now."""
    await _one_envelope_board(db_session)
    for i in range(36):
        db_session.add(_spend(date(2023 + i // 12, i % 12 + 1, 10), 10.0 + i))
    await db_session.commit()

    async def walk(last_month: str) -> tuple[int, tuple[float | None, ...]]:
        selects = {"n": 0}
        db_session.info.pop(fx._RATE_ROWS_KEY, None)  # each walk reads the rates, as a new transaction does

        def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
            if statement.lstrip().upper().startswith("SELECT"):
                selects["n"] += 1

        event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
        try:
            series = await _walk(
                db_session, category_ids=["cat_groceries"], first_month="2023-01",
                last_month=last_month,
            )
        finally:
            event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
        return selects["n"], _n(*(row.spent_amount for row in series["cat_groceries"]))

    # The base currency is read once a session (#1849) and kept in its info; known up front here,
    # so the counts compare the spans and not that one first read.
    db_session.info[BASE_CURRENCY_CACHE_KEY] = "EUR"
    three_months, spent_short = await walk("2023-03")
    three_years, spent_long = await walk("2025-12")
    assert three_months == three_years, (
        f"{three_months} SELECTs for three months, {three_years} for three years"
    )
    assert spent_short == (10.0, 11.0, 12.0)
    assert spent_long == tuple(10.0 + i for i in range(36))


@pytest.mark.asyncio
async def test_the_walk_spends_what_the_month_by_month_sum_says(db_session: AsyncSession) -> None:
    """#1532: the walk reads its months in one pass, and `_sum_spending_for_month` -- the sum the
    walk asked month by month before -- one at a time, over the same filters. A split sending a
    part into the envelope from another category, a refund, a part in a category left out of the
    totals and a payment in dollars, over three months: both give the same spend."""
    await _one_envelope_board(db_session)
    db_session.add(
        Category(id="cat_left_out_1532", name="Left out 1532", is_excluded_from_cashflow=True)
    )
    await db_session.flush()
    in_dollars = _spend(date(2026, 3, 9), 25.0)
    in_dollars.currency = "USD"
    split = _spend(date(2026, 2, 14), 100.0, suffix="-split")
    split.category_id = "cat_dining"
    split.splits = [
        {"category_id": "cat_groceries", "amount": -60.0},
        {"category_id": "cat_left_out_1532", "amount": -40.0},
    ]
    refund = _spend(date(2026, 2, 7), -12.5)
    db_session.add_all([_spend(date(2026, 1, 5), 40.0), refund, in_dollars, split])
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db_session.commit()

    series = await _walk(
        db_session, category_ids=["cat_groceries"], first_month="2026-01", last_month="2026-03"
    )
    walked = _n(*(row.spent_amount for row in series["cat_groceries"]))
    one_by_one = [
        _n((await _sum_spending_for_month_in_base(
            db_session, month, ["cat_groceries"], *await exact_figures.conversion(db_session)
        ))["cat_groceries"])[0]
        for month in ("2026-01", "2026-02", "2026-03")
    ]
    assert walked == pytest.approx(one_by_one)
    # 40; then the split's 60 less the 12.50 back, its part left out counting nowhere; then $25 at 1.25.
    assert walked == (40.0, 47.5, 20.0)
