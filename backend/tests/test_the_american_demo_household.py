"""The English demo is an American household in dollars (#1822).

The designer's household (30 September 2026): checking, a savings account, two credit cards, a
401(k) and a Roth IRA among the investments, a car loan and a student loan among the debts. Most
spending runs over the cards; checking pays the rent, the utilities and, every month, the
settlement of each card, an internal transfer between own accounts (#1553) linked the way the
matcher links it. Merchants are named as an American statement names them.

The Dutch household (`demo_data._build_dataset`) tells a set of stories on the board, and this one
tells its own version of each; one test per story below. Two stories the product cannot tell from
American data yet are measured as they stand and reported with the issue rather than faked: the
week abroad is in the ledger, but the trip detection reads only the "…, Land: MEX" a Dutch bank
writes. The amounts are in dollars, and so is every figure that folds them together: the
household's base currency is USD (#1851, `test_base_currency_per_installation.py`).

The screens built on the rows are read on three days of the year with the clock moved, the way
`test_the_demo_fills_the_screens_built_on_its_rows.py` reads the Dutch household's.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
import time_machine
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.api.v1.endpoints.dashboard import get_summary
from app.api.v1.endpoints.dashboard_trends import savings_goals_in_base
from app.core.config import apply_db_overrides
from app.core.constants import CAT_SALARY
from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import TARGET_TYPES, Category
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services import business_lexicon, demo_data, demo_household_us, exact_figures, questions
from app.services.buffer import compute_buffer_in_base
from app.services.duplicate_suspects import offered_pairs
from app.services.merchant_fixture import iter_fixture_records
from app.services.merchant_lookup import alias_search_strings, normalize_name, phrase_windows
from app.services.merchant_seed import _curated_entries
from app.services.transfer_matcher import match_internal_transfers
from scripts import check_demo_completeness as gate
from tests.schema_template import create_schema

US = demo_household_us
_CARDS = (US.VISA_ID, US.MASTERCARD_ID)


@pytest.fixture
async def household() -> AsyncIterator[AsyncSession]:
    """The American household, seeded into a database of its own that the test may write to."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            await session.run_sync(demo_data.build_household, "us")
            await session.commit()
            yield session
    finally:
        await engine.dispose()


async def _rows(session: AsyncSession, *where: object) -> list[Transaction]:
    return list((await session.execute(select(Transaction).where(*where))).scalars())


def _months() -> list[date]:
    return [demo_data._month_anchor(today_local(), m) for m in range(demo_data._MONTHS - 1, -1, -1)]


# ── The accounts the designer named ───────────────────────────────────────────


async def test_the_household_holds_the_accounts_the_designer_named(household: AsyncSession) -> None:
    accounts = {a.id: a for a in (await household.execute(select(Account))).scalars()}
    kinds = sorted((a.manual_account_kind or "checking") for a in accounts.values())
    assert kinds == ["card", "card", "checking", "debt", "debt", "savings"]
    assert {a.currency for a in accounts.values()} == {"USD"}

    checking = accounts[US.CHECKING_ID]
    assert (checking.name, checking.is_manual) == ("Everyday Checking", False)
    assert accounts[US.SAVINGS_ID].name == "High-Yield Savings"
    for card_id, name in ((US.VISA_ID, "Rewards Visa"), (US.MASTERCARD_ID, "Cash Back Mastercard")):
        card = accounts[card_id]
        assert card.name == name
        assert card.settlement_iban, "an answered card: the settled flow is the story (#410)"
        assert card.balance < 0, "what the card owes since its last statement"
    debts = {a.name: a for a in accounts.values() if a.manual_account_kind == "debt"}
    assert set(debts) == {"Car loan", "Student loan"}
    assert all(a.balance < 0 and a.is_manual for a in debts.values())

    holdings = {i.name: i for i in (await household.execute(select(Investment))).scalars()}
    assert set(holdings) == {"401(k)", "Roth IRA"}
    assert {i.currency for i in holdings.values()} == {"USD"}


async def test_the_card_settlements_are_matched_internal_transfers(household: AsyncSession) -> None:
    """Each card is paid in full from checking once a month, and the two legs are linked both
    ways. With the links taken off, the transfer matcher over the whole household puts back exactly
    the links the seed wrote: the seed shows a visitor the pairing the product makes (#1553)."""
    cards = {
        a.id: a
        for a in (await household.execute(select(Account).where(Account.id.in_(_CARDS)))).scalars()
    }
    credits = await _rows(household, Transaction.account_id.in_(_CARDS), Transaction.amount > 0)
    seeded = {row.id: row.matched_transfer_id for row in credits}
    debits = {row.id: row for row in await _rows(household, Transaction.id.in_(seeded.values()))}

    for card_id, due in ((US.VISA_ID, 5), (US.MASTERCARD_ID, 12)):
        settled = [row for row in credits if row.account_id == card_id]
        # One a month, from the second month on (the first month has no statement yet), and the
        # running month's once its day has come (#1927).
        assert len(settled) == sum(1 for m in _months()[1:] if demo_data._clamp_day(m, due) <= today_local()), card_id
    for credit in credits:
        debit = debits[seeded[credit.id]]
        assert credit.is_internal_transfer and debit.is_internal_transfer
        assert debit.account_id == US.CHECKING_ID
        assert debit.matched_transfer_id == credit.id
        assert debit.amount == pytest.approx(-credit.amount)
        assert debit.counterparty_iban == cards[credit.account_id].settlement_iban

    for row in [*credits, *debits.values()]:
        row.is_internal_transfer = False
        row.matched_transfer_id = None
    await household.flush()
    await match_internal_transfers(household)

    relinked = {
        row.id: row.matched_transfer_id
        for row in await _rows(household, Transaction.id.in_(list(seeded)))
        if row.is_internal_transfer
    }
    assert relinked == seeded


# ── The stories, one test each ─────────────────────────────────────────────────


async def test_story_a_paycheck_every_month_and_a_side_income(household: AsyncSession) -> None:
    pay = await _rows(household, Transaction.category_id == CAT_SALARY)
    # Paid on the first (#2198), so every month carries its paycheck, the running one included.
    assert {(row.booking_date.year, row.booking_date.month) for row in pay} == {
        (m.year, m.month) for m in _months()
    }
    assert all(row.counterparty_name == "Acme Corp" and row.amount > 0 for row in pay)
    side = await _rows(household, Transaction.counterparty_name == "Freelance Client LLC")
    assert len(side) > demo_data._MONTHS // 2


async def test_story_most_spending_runs_over_the_cards(household: AsyncSession) -> None:
    spending = await _rows(
        household, Transaction.amount < 0, Transaction.is_internal_transfer.is_(False)
    )
    on_cards = [row for row in spending if row.account_id in _CARDS]
    assert len(on_cards) > 2 * (len(spending) - len(on_cards))
    names = {row.counterparty_name for row in on_cards}
    for merchant in ("Trader Joe's", "Costco", "Target", "Shell", "CVS Pharmacy", "Chipotle", "Amazon", "Netflix"):
        assert merchant in names, merchant


async def test_story_checking_pays_the_rent_the_utilities_and_the_loans(household: AsyncSession) -> None:
    for party, category in (
        ("Maple Court Apartments", "cat_housing"),
        ("Duke Energy", "cat_energy"),
        ("Charlotte Water", "cat_energy"),
        ("Toyota Financial Services", "cat_car_payment"),
        ("Nelnet", "cat_student_loan"),
    ):
        rows = await _rows(household, Transaction.counterparty_name == party)
        day = next(day for name, _amount, _category, _text, day, _jitter in US._FIXED if name == party)
        assert len(rows) == sum(1 for m in _months() if demo_data._clamp_day(m, day) <= today_local()), party
        assert {(row.account_id, row.category_id) for row in rows} == {(US.CHECKING_ID, category)}


async def test_the_household_is_filed_in_the_american_categories(household: AsyncSession) -> None:
    """The tree an installation in the United States has (#1798): the shipped one and the American
    set beside it, the card payment out of cash flow, and the household's rows filed under them —
    the car payment, the student loan, the Visa's annual fee."""
    from app.data.shipped_categories import REGIONAL_CATEGORIES, SHIPPED_CATEGORIES

    tree = {c.id: c for c in (await household.execute(select(Category))).scalars()}
    for cid, _name, parent, _icon, _system in (*SHIPPED_CATEGORIES, *REGIONAL_CATEGORIES["us"]):
        assert cid in tree and tree[cid].parent_id == parent, cid
    assert tree["cat_card_payment"].is_excluded_from_cashflow and tree["cat_transfers"].is_excluded_from_cashflow
    used = {row.category_id for row in await _rows(household)}
    assert {"cat_car_payment", "cat_student_loan", "cat_card_fees"} <= used
    fees = await _rows(household, Transaction.category_id == "cat_card_fees")
    assert fees and {(row.account_id, row.amount) for row in fees} == {(US.VISA_ID, -95.0)}


async def test_the_demo_files_the_gym_and_the_tax_refund_as_the_list_does() -> None:
    """The demo and the merchant list say the same (#1872). Their rows, with the demo's filing
    taken off, are filed by a fresh American installation (`scripts/measure_us_ledger.py`: the
    lists, no rule of the demo's), and every one lands where the demo files it: Planet Fitness a
    gym like every other in both lists, the tax refund with the tax it gives back."""
    from scripts.measure_us_ledger import Ledger, build_ledger, score_ledger

    ledger = build_ledger()
    rows = [row for row in ledger.rows if row.counterparty_name in ("Planet Fitness", "IRS TREAS 310")]
    assert {row.counterparty_name for row in rows} == {"Planet Fitness", "IRS TREAS 310"}
    score = await score_ledger(Ledger(accounts=ledger.accounts, rows=rows), country="US")
    assert score.misses == []


async def test_story_subscriptions_with_a_contract_that_ends(household: AsyncSession) -> None:
    rows = await _rows(household, Transaction.is_subscription.is_(True))
    assert {row.counterparty_name for row in rows} == {name for name, *_rest in US._SUBSCRIPTIONS}
    assert {row.account_id for row in rows} == {US.VISA_ID}
    profiles = list((await household.execute(select(SubscriptionProfile))).scalars())
    assert len(profiles) == len(US._SUBSCRIPTIONS)
    assert {p.key_kind for p in profiles} == {"name"}, "a card row names no IBAN"
    assert [p.contract_end_date for p in profiles if p.contract_end_date], "no contract that ends"


async def test_story_an_overspent_envelope_and_two_put_aside(household: AsyncSession) -> None:
    envelopes = list((await household.execute(select(BudgetEnvelope))).scalars())
    closed = [e for e in envelopes if e.status == "closed"]
    assert any(e.spent_amount > e.budgeted_amount + e.rollover_in for e in closed), "none overspent"
    hidden = {
        c.id for c in (await household.execute(select(Category))).scalars() if c.is_hidden_from_budgets
    }
    assert hidden == {"cat_wedding", "cat_moving"}
    assert hidden <= {e.category_id for e in closed}


async def test_story_one_target_of_every_kind(household: AsyncSession) -> None:
    categories = list((await household.execute(select(Category))).scalars())
    assert {c.target_type for c in categories if c.target_type} == set(TARGET_TYPES)
    assert [c for c in categories if (c.monthly_budget or 0) > 0 and c.target_type is None]
    dated = [c.target_date for c in categories if c.target_date is not None]
    assert dated and min(dated) > today_local(), "a dated target already in the past"


async def test_story_a_savings_goal_with_a_date_and_a_pace(household: AsyncSession) -> None:
    goals = await savings_goals_in_base(household, today_local())
    assert [goal.required_monthly is not None for goal in goals] == [True]


async def test_story_a_month_end_sweep_into_savings(household: AsyncSession) -> None:
    sweeps = await _rows(household, Transaction.description == "Month-end sweep")
    assert sweeps and all(row.matched_transfer_id for row in sweeps)
    assert {row.account_id for row in sweeps} == {US.CHECKING_ID, US.SAVINGS_ID}


async def test_story_the_retirement_accounts_grow(household: AsyncSession) -> None:
    for holding_id in ("demo-us-inv-401k", "demo-us-inv-roth-ira"):
        values = [
            snap.value_eur
            for snap in (
                await household.execute(
                    select(InvestmentSnapshot)
                    .where(InvestmentSnapshot.investment_id == holding_id)
                    .order_by(InvestmentSnapshot.snapshot_date)
                )
            ).scalars()
        ]
        assert len(values) == demo_data._MONTHS + 1
        assert values[-1] > values[0]


async def test_story_two_debts_beside_the_car_they_paid_for(household: AsyncSession) -> None:
    car = (await household.execute(select(ManualAsset))).scalar_one()
    assert (car.kind, car.currency) == ("vehicle", "USD")
    values = [
        v.value
        for v in (
            await household.execute(select(ManualAssetValuation).order_by(ManualAssetValuation.as_of))
        ).scalars()
    ]
    assert values == sorted(values, reverse=True) and values[-1] == car.current_value


async def test_story_a_week_abroad(household: AsyncSession) -> None:
    trip = await _rows(household, Transaction.id.like("demo-us-trip-%"))
    days = sorted(row.booking_date for row in trip)
    assert len(trip) >= 8 and days[-1] - days[0] <= timedelta(days=7)
    assert all(row.counterparty_name.endswith("Mexico City MX") for row in trip)


async def test_story_the_rows_the_engine_held_back_are_asked_about(household: AsyncSession) -> None:
    asked = await questions.build_questions(household)
    assert {"category", "pattern"} <= {q["kind"] for q in asked}
    assert {q["party"] for q in asked} == {party for party, *_rest in US._HELD}


async def test_story_one_payment_listed_twice(household: AsyncSession) -> None:
    assert ("demo-duplicate-booked", "demo-duplicate-pending") in await offered_pairs(household)


async def test_story_money_in_left_out_of_income(household: AsyncSession) -> None:
    left_out = await _rows(household, Transaction.excluded_from_reports.is_(True))
    assert {row.counterparty_name for row in left_out} == {"Venmo", "IRS TREAS 310"}
    assert all(row.amount > 0 and row.booking_date <= today_local() for row in left_out)


async def test_story_forty_months_of_moments_that_end_on_the_live_figure(household: AsyncSession) -> None:
    derived = await gate.measure_derived(household)
    assert gate.judge_derived(derived) == []
    assert len(derived.moments) == demo_data._MONTHS + 1
    assert derived.moments[-1][0] == today_local()


async def test_the_surfaces_beside_the_ledger_are_not_empty(household: AsyncSession) -> None:
    """The copilot, the report builder, the learning history, a counted balance, an import and the
    channels: the Dutch household's helpers, run for this one too."""
    from app.models.assistant import AssistantConversation
    from app.models.categorization_governance import CategorizationDecision
    from app.models.import_run import ImportRun
    from app.models.merchant import Merchant
    from app.models.net_worth_milestone import NetWorthMilestone
    from app.models.notification_channel import NotificationChannel
    from app.models.rule import Rule

    for model in (
        AssistantConversation, CategorizationDecision, ImportRun, Merchant, NetWorthMilestone,
        NotificationChannel, Rule,
    ):
        count = (await household.execute(select(func.count()).select_from(model))).scalar_one()
        assert count > 0, model.__tablename__


# ── The screens built on the rows, on three days of the year ──────────────────


@pytest.mark.parametrize("day", ["2026-01-20", "2026-03-01", "2026-07-31"])
async def test_a_fresh_american_demo_fills_the_screens_built_on_its_rows(day: str) -> None:
    today = date.fromisoformat(day)
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        with time_machine.travel(f"{day} 12:00:00", tick=False):
            async with engine.begin() as conn:
                await conn.run_sync(create_schema)
            maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
            async with maker() as session:
                await session.run_sync(demo_data.build_household, "us")
                await session.commit()

                derived = await gate.measure_derived(session)
                summary = await get_summary(db=session)
                strip = await questions.strip(session)
                asked = await questions.build_questions(session)
                pairs = await offered_pairs(session)
                buffer, _trace = await compute_buffer_in_base(session, *await exact_figures.conversion(session))
    finally:
        await engine.dispose()

    assert gate.judge_derived(derived) == []
    assert derived.moments[-1][0] == today
    assert summary.net_worth is not None and summary.net_worth_delta_month is not None
    assert abs(summary.net_worth_delta_month.amount) <= Decimal(repr(gate.JUMP_SHARE)) * abs(
        summary.net_worth.amount
    )
    assert strip["state"] == "begin", strip
    assert {"category", "pattern"} <= {q["kind"] for q in asked}
    assert all(q["reason"].get("category_id") for q in asked if q["kind"] == "category"), asked
    assert ("demo-duplicate-booked", "demo-duplicate-pending") in pairs
    assert summary.left_out_bookings >= 1
    # Safe to spend starts from checking, which the sweep keeps to a working size: in dollars, the
    # base, as every figure that folds accounts together is (#1851).
    assert buffer is not None
    assert buffer.amount < 3 * Decimal(repr(US.SALARY_USD))


def test_the_held_rows_name_parties_no_trusted_stage_knows() -> None:
    """As the Dutch household's (`test_the_demo_fills_the_screens_built_on_its_rows.py`): a held
    row for a name the dictionary or the lexicon knows is a state the engine never produces — on an
    American installation too, which reads the American list and words beside the Dutch (#1798)."""
    phrases = {
        party: {phrase for phrase in phrase_windows(normalize_name(party)) if len(phrase) >= 3}
        for party, *_rest in US._HELD
    }
    wanted = set().union(*phrases.values())
    known = {entry[2] for entry in _curated_entries("US")} & wanted
    records = 0
    for record in iter_fixture_records():
        records += 1
        for raw in (record.get("clean_name") or "", *(record.get("aliases") or [])):
            if not raw.isascii() or any(phrase in raw.lower() for phrase in wanted):
                known.update(set(alias_search_strings(raw)) & wanted)
    assert records, "no places fixture to compare with, so nothing was measured"
    for party, _iban, text, *_rest in US._HELD:
        assert not phrases[party] & known, f"{party} is a dictionary name, which files itself"
        assert business_lexicon.lookup(party, text, -1.0) is None, f"{party} holds a lexicon word"
    apply_db_overrides({"INSTALLATION_COUNTRY": "US"})
    try:
        for party, _iban, text, *_rest in US._HELD:
            assert business_lexicon.lookup(party, text, -1.0) is None, f"{party} holds an American word"
    finally:
        apply_db_overrides({})


def test_the_household_is_the_same_every_time() -> None:
    """Its own fixed seed: two builds give the same ledger, amount for amount."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.models.auth import AuthUser

    ledgers = []
    for _ in range(2):
        engine = create_engine("sqlite://")
        create_schema(engine)
        with Session(engine) as session:
            session.add(AuthUser(username="demo", password_hash="unusable"))  # noqa: S106 — never authenticates
            demo_data.build_household(session, "us")
            session.commit()
            ledgers.append(
                session.execute(
                    select(Transaction.id, Transaction.amount).order_by(Transaction.id)
                ).all()
            )
    assert ledgers[0] == ledgers[1]
    assert len(ledgers[0]) > 1000
