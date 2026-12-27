"""The read paths refuse rather than estimate, and only where the missing rate actually reaches.

``fx.to_eur`` yields not-a-number for a currency with no loaded rate, and that travels through
every sum it lands in. ``FiniteJSONResponse`` turns whatever survives into ``null`` so a page can
never break on invalid JSON — but a bare null carries no reason, and three things it cannot catch
at all: a number interpolated into a sentence, a comparison that silently fails, and a ranking.

Each test below pins one surface's own refusal: what it withholds, what it *keeps* (a count, a
name, a calendar month — facts that remain facts), and the currency it names as the reason.
"""
import math
from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction


async def _account(db: AsyncSession, *, currency: str = "EUR", **kw) -> Account:
    acc = Account(
        id=kw.pop("id", f"acc_{currency.lower()}"),
        iban=kw.pop("iban", f"NL00FXRP{currency}0000001"),
        name=kw.pop("name", f"{currency} account"),
        balance=kw.pop("balance", 0.0),
        currency=currency,
        is_active=True,
        is_manual=False,
        is_own_account=True,
        **kw,
    )
    db.add(acc)
    await db.flush()
    return acc


async def _txn(db: AsyncSession, *, id: str, amount: float, currency: str, day: date, **kw) -> None:
    db.add(
        Transaction(
            id=id,
            account_id=kw.pop("account_id", f"acc_{currency.lower()}"),
            booking_date=day,
            value_date=day,
            amount=amount,
            currency=currency,
            counterparty_name=kw.pop("counterparty_name", "Someone"),
            is_internal_transfer=kw.pop("is_internal_transfer", False),
            **kw,
        )
    )
    await db.flush()


# ── Savings goals ─────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_savings_goal_progress_is_withheld_not_full(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The loudest lie of the lot, and it was silent: ``min(1.0, nan)`` is ``1.0``, so a goal held
    in a currency with no rate rendered a FULL ring — indistinguishable from one actually reached.

    The row survives with everything that is still true: its name, its EUR-denominated target and
    the months left on the calendar."""
    await _account(
        db_session, currency="AED", id="acc_aed", name="Dubai savings",
        balance=50_000.0, savings_goal=10_000.0,
        savings_target_date=date.today() + timedelta(days=365),
    )
    await db_session.commit()

    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()
    assert len(goals) == 1
    goal = goals[0]
    assert goal["progress"] is None, "a full ring was the one answer nobody would question"
    assert goal["current_balance"] is None
    assert goal["on_track"] is None
    assert goal["required_monthly"] is None
    assert goal["unconvertible_currency"] == "AED"
    assert goal["goal"] == 10_000.0, "the target is stored in EUR and is not in doubt"
    assert goal["name"] == "Dubai savings"
    assert goal["months_remaining"] is not None, "a calendar is a calendar"


@pytest.mark.asyncio
async def test_savings_goal_is_untouched_when_the_rate_is_there(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The control: the refusal reaches only what the missing rate actually touches."""
    db_session.add(ExchangeRate(currency="USD", rate=0.5, source="test"))
    await _account(
        db_session, currency="USD", id="acc_usd", name="US savings",
        balance=4_000.0, savings_goal=10_000.0,
    )
    await db_session.commit()

    goal = (await client.get("/api/v1/dashboard/savings-goals")).json()[0]
    assert goal["current_balance"] == 2_000.0  # 4000 USD x 0.5
    assert goal["progress"] == 0.2
    assert goal["unconvertible_currency"] is None


# ── Income sources ────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_an_unconvertible_income_source_keeps_its_name_and_sorts_last(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A ranking is a claim about order, and an unknown amount has no place in one. It sorts last
    on an explicit key rather than wherever not-a-number happened to leave it."""
    await _account(db_session, currency="EUR", id="acc_eur")
    await _account(db_session, currency="AED", id="acc_aed")
    today = today_local()
    await _txn(db_session, id="inc_eur", amount=3_000.0, currency="EUR", day=today,
               account_id="acc_eur", counterparty_name="Employer BV")
    await _txn(db_session, id="inc_aed", amount=99_000.0, currency="AED", day=today,
               account_id="acc_aed", counterparty_name="Dubai client")
    await db_session.commit()

    sources = (await client.get("/api/v1/dashboard/income-sources")).json()
    by_name = {s["name"]: s for s in sources}
    assert by_name["Employer BV"]["total"] == 3_000.0
    assert by_name["Dubai client"]["total"] is None
    assert by_name["Dubai client"]["count"] == 1, "how many times they paid is still a fact"
    assert by_name["Dubai client"]["unconvertible_currencies"] == ["AED"]
    assert sources[-1]["name"] == "Dubai client", "unknown ranks last, never first"


# ── Insights ──────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_no_insight_ever_contains_the_word_nan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """``Insight.detail`` is a ``str``, so the JSON boundary cannot help it: a figure folded into
    an f-string arrives at the reader as the literal text ``nan``, inside a fluent English
    sentence — "ACME now charges EUR nan per month, up nan% from EUR nan a year ago". An insight
    is a claim about a figure; with no figure there is no claim, so none is made."""
    await _account(db_session, currency="AED", id="acc_aed")
    db_session.add(Category(id="cat_fx", name="Overseas"))
    today = date.today()
    for i in range(24):  # a long, obviously-rising history in an unconvertible currency
        day = today - timedelta(days=30 * i)
        await _txn(db_session, id=f"aed_{i}", amount=-(500.0 + i * 50), currency="AED", day=day,
                   account_id="acc_aed", counterparty_name="Dubai gym", category_id="cat_fx")
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/insights")).text.lower()
    assert "nan" not in body.replace("financial", "").replace("finance", "")


# ── Reconciliation ────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_an_unweighable_transfer_leg_is_not_reported_as_an_orphan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """This monitor exists to never fire on a legitimate transfer, and it emails the operator when
    it does fire. The cross-currency band test is a comparison, so a missing rate made it False and
    both legs of a healthy transfer became orphans. Unweighable is its own state now."""
    await _account(db_session, currency="EUR", id="acc_eur", iban="NL00FXRPEUR0000001")
    await _account(db_session, currency="AED", id="acc_aed", iban="NL00FXRPAED0000001")
    old_day = date.today() - timedelta(days=60)
    await _txn(db_session, id="leg_out", amount=-1_000.0, currency="EUR", day=old_day,
               account_id="acc_eur", counterparty_iban="NL00FXRPAED0000001",
               is_internal_transfer=True)
    await _txn(db_session, id="leg_in", amount=4_000.0, currency="AED", day=old_day,
               account_id="acc_aed", counterparty_iban="NL00FXRPEUR0000001",
               is_internal_transfer=True)
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/internal-transfer-reconciliation")).json()
    assert body["orphan_count"] == 0, "nothing is known to be wrong here"
    assert body["unconvertible_count"] == 2, "both legs go unweighed — the band needs both"
    assert body["unconvertible_currencies"] == ["AED"], "and only one of them is the rate to load"
    assert body["residual_eur"] == 0.0


# ── The assistant ─────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_the_assistant_names_the_currency_instead_of_answering_zero(
    db_session: AsyncSession,
) -> None:
    """Every intent passes through one refusal, so a figure that could not be converted leaves as
    null with the currency beside it. Without the codes the client had nothing to say and printed
    the sentence template around a zero — a complete, fluent, confident wrong answer."""
    from app.schemas.assistant import AssistantQuery
    from app.services import assistant

    await _account(db_session, currency="AED", id="acc_aed", balance=25_000.0)
    today = date.today()
    await _txn(db_session, id="aed_spend", amount=-900.0, currency="AED", day=today,
               account_id="acc_aed")
    await db_session.commit()

    answer = await assistant.execute_query(
        db_session,
        AssistantQuery(
            intent="expense_total",
            date_from=today - timedelta(days=30),
            date_to=today,
            period_label="last_30_days",
        ),
        source="local",
    )

    assert answer.value is None
    assert answer.unconvertible_currencies == ["AED"]


# ── The shared JSON boundary ──────────────────────────────────────────────────
def test_the_json_boundary_has_one_definition_of_finite() -> None:
    """Two callers — the HTTP response and the copilot's tool results — and one walk, because a
    second copy of this rule would drift. Python's ``json.dumps`` writes ``NaN`` as a bare token by
    default, which is invalid JSON to a browser and reads as a number to a language model."""
    from app.core import jsonsafe

    payload = {"total": math.nan, "rows": [{"amount": math.inf}, {"amount": 12.5}], "n": 3}
    assert jsonsafe.finite(payload) == {
        "total": None,
        "rows": [{"amount": None}, {"amount": 12.5}],
        "n": 3,
    }


# ── Recurring charges ─────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_recurring_charge_keeps_its_cadence_and_loses_only_its_price(
    db_session: AsyncSession,
) -> None:
    """That a charge repeats is established by booking dates, and an exchange rate has no opinion
    about a calendar. What it costs is a conversion, and without a rate there is no answer.

    The amounts used to be not-a-number instead of absent, and that is worse than it sounds: the
    amount-stability gate that decides *is this actually recurring* evaluated to 0.0 and was passed
    without ever being applied."""
    from app.services.recurring_expenses import detect_recurring_expenses

    await _account(db_session, currency="AED", id="acc_aed")
    today = date.today()
    for i in range(8):  # eight monthly charges — unmistakably recurring, unmistakably unpriceable
        day = today - timedelta(days=30 * i)
        await _txn(db_session, id=f"gym_{i}", amount=-299.0, currency="AED", day=day,
                   account_id="acc_aed", counterparty_name="Dubai Fitness Club")
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=today)
    gym = next(g for g in groups if "Dubai" in g.label)

    assert gym.cadence == "monthly", "the dates say monthly and they still do"
    assert gym.occurrences == 8
    assert gym.figures is None
    assert gym.unconvertible_currency == "AED"


def test_an_unpriceable_bill_takes_the_daily_allowance_with_it() -> None:
    """The bills side reaching the card as not-a-number withheld the headline but left `per_day`
    at a confident 0.00 — `safe > 0` is False for not-a-number, so the else branch answered "you
    can spend nothing today" beside a dash for the very figure it divides.

    A daily allowance of zero is a real answer, and this was not one. `remaining_days` stays: the
    calendar is not in question, and neither is the runway, which divides the buffer by the burn
    and needs no bill at all."""
    from app.services import exact_figures
    from app.services.safe_to_spend import build_safe_to_spend_in_base

    res = build_safe_to_spend_in_base(
        base="EUR", buffer=exact_figures.read(2_500.0, "EUR"),
        upcoming_bills=exact_figures.read(math.nan, "EUR"), remaining_days=12,
        monthly_burn=exact_figures.read(1_800.0, "EUR"),
        card_balances_due=exact_figures.read(0.0, "EUR"),
    )
    assert res.safe_to_spend is None
    assert res.per_day is None, "a daily allowance of 0 is an answer, and there was none"
    assert res.upcoming_bills is None
    assert res.buffer == exact_figures.read(2_500.0, "EUR"), "the buffer was measured and is not in doubt"
    assert res.remaining_days == 12
    assert res.runway_months == 1.4, "buffer / burn needs neither the bills nor their currency"


@pytest.mark.asyncio
async def test_the_safe_to_spend_endpoint_survives_a_buffer_it_cannot_convert(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A REGRESSION, and it predates the withholding: the card's derivation traces typed every
    input as a plain float, so the moment a figure was withheld the trace explaining it raised —
    and the endpoint returned 500 to the one reader who most needed the explanation. The trace was
    stricter than the figure it explains. All-EUR fixtures never reached it."""
    await _account(db_session, currency="AED", id="acc_aed", balance=50_000.0)
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/safe-to-spend")
    assert resp.status_code == 200, "a withheld figure must not take the page down with it"
    body = resp.json()
    assert body["buffer"] is None
    assert body["safe_to_spend"] is None
    assert body["per_day"] is None
    assert body["remaining_days"] > 0


def test_a_missing_rate_is_not_a_verdict_on_how_you_live() -> None:
    """`ratio = monthly_recurring / income` is not-a-number when the recurring side could not be
    converted, and every band in the cascade is a comparison — so it fell to the final `else` and
    scored 2 out of 25, the band meaning "fixed costs above 65% of income". The component has no
    input; it does not have a bad one."""
    from decimal import Decimal

    from app.core.money import Money
    from app.services.financial_health import compute_financial_health, from_unconverted

    # `recurring_count=2` on purpose: charges WERE detected, so the component is not withheld for
    # want of history — the only thing wrong with it is the missing rate, which is what this
    # asserts. With the count at zero the assertions below would pass for the other reason. The
    # NaN total is read as withheld where the endpoint hands it over (#1849).
    result = compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=from_unconverted(math.nan, "EUR"),
        recurring_count=2, net_worth_delta_pct=1.0, net_worth=Money(Decimal("50000.00"), "EUR"),
        observed_month_income=Money(Decimal("4000.00"), "EUR"), nw_balances=[],
        net_worth_delta_spans_time=True, trend_spans_a_month=True,
    )
    fixed = next(c for c in result.components if c.key == "fixed_costs")
    assert fixed.available is False
    assert fixed.score == 0.0
    assert fixed.measured is None
