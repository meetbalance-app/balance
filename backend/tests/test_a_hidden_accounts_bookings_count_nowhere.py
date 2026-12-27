"""A hidden account's bookings count nowhere; only the transaction list still shows them (#1621).

#1638 took a hidden account out of every figure that filters on accounts. The owner's ruling of
27 September 2026 takes its bookings out of the rest: the envelopes, the subscriptions and the list
of merchants, and every other reader that made a figure of them — one counterparty's page and the
copilot's answers about it, the salary day and the salary warning, recurring income,
 the forecast's income categories, a trip on Insights, the two floors that say where the
ledger begins, and the copilot's list of rows. Those readers take bookings from every account, so
the linked-account list the cashflow scope reads was never theirs. They ask
`Account.booking_counts_in_totals()` now. Each test below was red before they did, and each carries
a control — an account in view, a hand-kept one, or the ledger before the hide — so it measures the
flag and not an empty ledger.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import dashboard_trends
from app.api.v1.endpoints._dashboard_helpers import detect_income_categories
from app.api.v1.endpoints.counterparties import counterparty_overview
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.assistant import AssistantQuery
from app.services import (
    alerts,
    assistant,
    budget_envelopes,
    recurring_expenses,
    report_planner,
    salary_cycle,
)
from app.services.assistant_agent import _recent_transactions
from app.services.report_scope import SCOPE_ACTIVITY, SCOPE_SPEND, ReportScopeName, build_scope
from app.services.trips import trips_between

pytestmark = pytest.mark.asyncio

VISIBLE = "acc_1621_open"
HIDDEN = "acc_1621_away"
HAND = "acc_1621_hand"
CARD = "acc_1621_card"
STREAM = "acc_1621_stream"

#: A bill paid from the account in view, and one paid from the account the reader hides.
SPOTIFY = "NL44SPOT0000016210"
NETFLIX = "NL55NFLX0000016210"
#: Rent that comes in every month.
RENT = "NL66RENT0000016210"
#: A subscription paid only from the account in view, and a gym paid once from the hidden one.
DISNEY = "NL00DSNY0000016210"
GYM = "NL77GYMM0000016210"


def _account(
    account_id: str, *, hidden: bool = False, manual: bool = False, kind: str = "checking"
) -> Account:
    """An own, active EUR account: synced unless `manual`, in view unless `hidden`."""
    short = account_id.removeprefix("acc_1621_")
    return Account(
        id=account_id,
        iban=f"NL00BOOK{short.upper():0>10}",
        name=f"{short.title()} 1621",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=manual,
        is_own_account=True,
        hidden_by_user=hidden,
        manual_account_kind=kind,
    )


def _txn(
    txn_id: str,
    account_id: str,
    day: date,
    amount: float,
    *,
    name: str,
    iban: str | None = None,
    category: str | None = None,
    subscription: bool = False,
) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        counterparty_iban=iban,
        category_id=category,
        is_internal_transfer=False,
        is_subscription=subscription,
    )


def _bills(account_id: str, iban: str, name: str, amount: float) -> list[Transaction]:
    """Six monthly debits up to today: a subscription the detector finds."""
    today = today_local()
    return [
        _txn(
            f"t1621_{iban}_{n}", account_id, today - timedelta(days=30 * n), amount,
            name=name, iban=iban,
        )
        for n in range(6)
    ]


def _salaries(account_id: str, days: list[date]) -> list[Transaction]:
    """A salary of 2,500 in the salary category on each of `days`."""
    return [
        _txn(
            f"t1621_pay_{account_id}_{day:%Y%m%d}", account_id, day, 2500.0,
            name="Werkgever BV", category="cat_salary",
        )
        for day in days
    ]


async def _two_bills(db: AsyncSession, *, hidden: bool) -> None:
    """Spotify from the account in view; Netflix from the other one, hidden when `hidden`."""
    db.add_all([_account(VISIBLE), _account(HIDDEN, hidden=hidden)])
    await db.flush()
    db.add_all([
        *_bills(VISIBLE, SPOTIFY, "Spotify AB", -9.99),
        *_bills(HIDDEN, NETFLIX, "Netflix International B.V.", -12.99),
    ])
    await db.commit()


async def _listed_bills(client: AsyncClient) -> set[str]:
    """The IBANs the subscriptions card lists: `GET /dashboard/recurring`."""
    response = await client.get("/api/v1/dashboard/recurring")
    assert response.status_code == 200, response.text
    return {item["counterparty_iban"] for item in response.json()}


async def _flags(db: AsyncSession) -> dict[str, tuple[bool, bool]]:
    """Each row's (is_subscription, is_fixed_cost), as the table holds them."""
    rows = await db.execute(
        select(Transaction.id, Transaction.is_subscription, Transaction.is_fixed_cost)
    )
    return {row_id: (bool(sub), bool(fixed)) for row_id, sub, fixed in rows.all()}


async def _spending(db: AsyncSession) -> date:
    """Today: 25 at a bakery in view, 15 at a market on a hand-kept account, 60 hidden."""
    today = today_local()
    db.add_all([_account(VISIBLE), _account(HAND, manual=True), _account(HIDDEN, hidden=True)])
    await db.flush()
    db.add_all([
        _txn("t1621_bakery", VISIBLE, today, -25.0, name="Bakker Oost"),
        _txn("t1621_market", HAND, today, -15.0, name="Markt Noord"),
        _txn("t1621_butcher", HIDDEN, today, -60.0, name="Slager West"),
    ])
    await db.commit()
    return today


def _question(intent: str, entity: str) -> AssistantQuery:
    """A copilot question about `entity` over all time up to today."""
    return AssistantQuery(
        intent=intent, entity=entity, date_from=date(2000, 1, 1), date_to=today_local(),
        period_label="custom",
    )


# ── the envelopes ────────────────────────────────────────────────────────────────────────────────


async def test_its_purchases_spend_no_envelope(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The board read 85 spent on Groceries, the hidden 60 in it, while every cashflow figure had
    left the account out since #1638. The board's alerts and the copilot's category answers read
    the same filters (`_cashflow_spend_filters`)."""
    today = today_local()
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 300.0
    db_session.add_all([_account(VISIBLE), _account(HIDDEN, hidden=True)])
    await db_session.flush()
    db_session.add_all([
        _txn("t1621_bread", VISIBLE, today, -25.0, name="Bakker Oost", category="cat_groceries"),
        _txn("t1621_meat", HIDDEN, today, -60.0, name="Slager West", category="cat_groceries"),
    ])
    await db_session.commit()

    response = await client.get(
        "/api/v1/budgets/envelopes", params={"month_key": today.strftime("%Y-%m")}
    )
    assert response.status_code == 200, response.text
    board = response.json()
    row = next(item for item in board["items"] if item["category_id"] == "cat_groceries")

    assert row["spent_amount"] == pytest.approx(25.0)
    assert board["total_spent"] == pytest.approx(25.0)


@pytest.mark.parametrize(("hidden", "named"), [(True, False), (False, True)])
async def test_a_hidden_card_is_not_said_to_count_twice(
    db_session: AsyncSession, hidden: bool, named: bool
) -> None:
    """A card without a settlement IBAN is named because its purchases and the payment settling
    them both count. A hidden card's purchases count nowhere now, so nothing on it counts twice and
    the board sends no one to fix an account they put away; the alert read `is_active` alone."""
    db_session.add(_account(CARD, hidden=hidden, kind="card"))
    await db_session.flush()
    db_session.add(_txn("t1621_card", CARD, today_local(), -30.0, name="Winkel Zuid"))
    await db_session.commit()

    found = await alerts._card_settlement_unknown_alerts(db_session)

    assert (CARD in {alert.account_id for alert in found}) is named


@pytest.mark.parametrize(
    ("hidden", "floor", "observed_from"), [(True, "2026-08", 8), (False, "2026-03", 3)]
)
async def test_its_first_booking_is_not_where_the_ledger_begins(
    client: AsyncClient,
    db_session: AsyncSession,
    hidden: bool,
    floor: str,
    observed_from: int,
) -> None:
    """Two floors read the first booking of all: the month picker's on the budgets screen
    (`first_month_with_data`, which the envelope trend starts from too) and the category ribbon's
    `observed_from_month`. A March on the hidden account opened five empty months on the board and
    drew March to July on the ribbon as months measured at zero."""
    db_session.add_all([_account(VISIBLE), _account(HIDDEN, hidden=hidden)])
    await db_session.flush()
    db_session.add_all([
        _txn("t1621_aug", VISIBLE, date(2026, 8, 28), -25.0, name="Bakker Oost",
             category="cat_groceries"),
        _txn("t1621_mar", HIDDEN, date(2026, 3, 10), -60.0, name="Slager West",
             category="cat_groceries"),
    ])
    await db_session.commit()

    assert await budget_envelopes.first_month_with_data(db_session) == floor
    response = await client.get("/api/v1/dashboard/multi-category-trend", params={"year": 2026})
    assert response.status_code == 200, response.text
    rows = response.json()
    assert rows, "the account in view has to draw a row for this case to say anything"
    assert {row["observed_from_month"] for row in rows} == {observed_from}


# ── the subscriptions ────────────────────────────────────────────────────────────────────────────


async def test_its_bills_are_no_subscription(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The recurring detector read every debit in its window, so a bill paid from the hidden
    account stood on the subscriptions card, in its totals, and in the bills Safe to spend and the
    forecast take off."""
    await _two_bills(db_session, hidden=True)

    assert await _listed_bills(client) == {SPOTIFY}


@pytest.mark.parametrize("hide", ["patch", "delete"])
async def test_hiding_it_takes_its_bills_off_at_once(
    client: AsyncClient, db_session: AsyncSession, hide: str
) -> None:
    """The detector keeps an answer for ten minutes. A hide — the panel's switch, or Delete on a
    bank account — now clears it as a sync does, so the card the board reads again right after the
    hide has lost the bill instead of showing it for ten more minutes."""
    await _two_bills(db_session, hidden=False)
    assert await _listed_bills(client) == {SPOTIFY, NETFLIX}

    if hide == "patch":
        response = await client.patch(f"/api/v1/accounts/{HIDDEN}", json={"hidden_by_user": True})
    else:
        response = await client.delete(f"/api/v1/accounts/{HIDDEN}")
    assert response.status_code in (200, 204), response.text

    assert await _listed_bills(client) == {SPOTIFY}


async def test_the_list_still_judges_its_rows_which_decide_nothing_in_view(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The flags on a row are the transaction list's — its subscription filter and the panel's two
    buttons read them — and the list still shows a hidden account's rows, so the refresh judges
    those rows over every account, the reader's pins included, and a row in view on the accounts
    that count. It judged every row over every account, so five Spotify payments from the hidden
    account made the sixth, paid from the account in view, a subscription. Skipping those rows would
    freeze them instead: a bill booked after the hide would stay unflagged, and the panel's Fixed
    costs button on such a row would save a pin the row never shows."""
    db_session.add_all([_account(VISIBLE), _account(HIDDEN, hidden=True)])
    await db_session.flush()
    netflix = _bills(HIDDEN, NETFLIX, "Netflix International B.V.", -12.99)
    spotify = _bills(HIDDEN, SPOTIFY, "Spotify AB", -9.99)
    spotify[0].account_id = VISIBLE  # the latest payment, from the account in view
    disney = _bills(VISIBLE, DISNEY, "Disney Plus", -8.99)
    gym = _txn("t1621_gym", HIDDEN, today_local(), -30.0, name="Sportschool Oost", iban=GYM)
    db_session.add_all([*netflix, *spotify, *disney, gym])
    await db_session.commit()

    await recurring_expenses._refresh_flags(db_session)
    await db_session.commit()
    flags = await _flags(db_session)

    in_the_list = [*netflix, *spotify[1:]]
    assert all(flags[bill.id][0] for bill in in_the_list), "judged as the list shows it"
    assert flags[spotify[0].id][0] is False, "a hidden account's payments decide nothing in view"
    assert all(flags[bill.id][0] for bill in disney), "the account in view is judged as ever"

    pinned = await client.post(
        "/api/v1/dashboard/recurring/pin", json={"tab": "fixed", "counterparty_iban": GYM}
    )
    assert pinned.status_code == 204, pinned.text
    assert (await _flags(db_session))[gym.id][1] is True, "a pin from the panel shows on its row"
    unpinned = await client.delete(f"/api/v1/dashboard/recurring/overrides/iban/{GYM}")
    assert unpinned.status_code == 204, unpinned.text
    assert (await _flags(db_session))[gym.id][1] is False, "and so does taking it off"


@pytest.mark.parametrize(("hidden", "alerted"), [(True, False), (False, True)])
async def test_a_price_change_on_it_raises_no_alert(
    db_session: AsyncSession, hidden: bool, alerted: bool
) -> None:
    """The subscription-anomaly alert reads the rows flagged as a subscription, and a hidden
    account's rows keep their flag, which is the transaction list's. Three charges of 10 and then
    one of 20 are a price change on an account in view, and nothing on one the reader hid."""
    today = today_local()
    db_session.add(_account(STREAM, hidden=hidden))
    await db_session.flush()
    db_session.add_all([
        _txn(
            f"t1621_stream_{n}", STREAM, today - timedelta(days=30 * n), -20.0 if n == 0 else -10.0,
            name="Stream West", iban=NETFLIX, subscription=True,
        )
        for n in range(4)
    ])
    await db_session.commit()

    found = await alerts._subscription_anomaly_alerts(db_session, today)

    assert bool(found) is alerted


# ── the merchants ────────────────────────────────────────────────────────────────────────────────


async def test_its_payees_are_no_top_merchant(db_session: AsyncSession) -> None:
    """The report's top merchants and the copilot's ranking, one reading since #1453, put the
    hidden account's 60 first. The hand-kept account's 15 stays: a purchase there is spending."""
    today = await _spending(db_session)
    first = today.replace(day=1)

    report = await report_planner._dataset_for_widget(
        db=db_session, datasource_key="top_merchants", from_date=first, to_date=today,
        dimensions=["merchant"], metrics=["amount", "transaction_count"], merged_filters={},
    )
    ranking = await assistant._merchant_ranking_in_base(db_session, date_from=first, date_to=today)

    assert {row["merchant"]: row["amount"] for row in report} == pytest.approx(
        {"Bakker Oost": 25.0, "Markt Noord": 15.0}
    )
    assert [None if paid is None else float(paid.amount) for _name, paid, _count in ranking] == [25.0, 15.0]


@pytest.mark.parametrize("scope_name", [SCOPE_SPEND, SCOPE_ACTIVITY])
async def test_the_report_scopes_over_every_account_read_every_account_that_counts(
    db_session: AsyncSession, scope_name: ReportScopeName
) -> None:
    """`spend` and `activity` drop the payment-account list on purpose — a hand-kept card is
    spending, and activity — so they read a hidden account's rows too: in a report's fixed costs,
    subscriptions, budget block and count of bookings as well as its top merchants."""
    await _spending(db_session)
    scoped = await build_scope(db_session, scope_name)
    rows = await db_session.execute(select(Transaction.id).where(*scoped.conditions))

    assert set(rows.scalars()) == {"t1621_bakery", "t1621_market"}


# ── one counterparty ─────────────────────────────────────────────────────────────────────────────


async def test_its_rows_leave_a_counterpartys_figures_and_the_page_stays(
    db_session: AsyncSession,
) -> None:
    """The counterparty page added the hidden account's 60 to what was paid to the butcher, and the
    copilot's answers about one counterparty read the same rows (`counterparty_conditions`). Both
    count the 25 from the account in view now. A fishmonger paid only from the hidden account still
    has its page, every figure at zero: the transaction list under it still shows the row."""
    today = today_local()
    db_session.add_all([_account(VISIBLE), _account(HIDDEN, hidden=True)])
    await db_session.flush()
    db_session.add_all([
        _txn("t1621_cp_open", VISIBLE, today, -25.0, name="Slager West"),
        _txn("t1621_cp_away", HIDDEN, today, -60.0, name="Slager West"),
        _txn("t1621_cp_only", HIDDEN, today, -40.0, name="Visboer Noord"),
    ])
    await db_session.commit()

    page = await counterparty_overview(name="Slager West", months=12, db=db_session)
    spent = await assistant.execute_query(
        db_session, _question("spend_at_merchant", "Slager West"), source="test"
    )
    often = await assistant.execute_query(
        db_session, _question("payment_frequency", "Slager West"), source="test"
    )
    only = await counterparty_overview(name="Visboer Noord", months=12, db=db_session)

    assert page.paid_total is not None
    assert (page.transaction_count, float(page.paid_total.amount)) == (1, pytest.approx(25.0))
    assert spent.value is not None and float(spent.value.amount) == pytest.approx(25.0)
    assert often.value == 1
    assert only.name == "Visboer Noord"
    assert (only.transaction_count, only.first_date) == (0, None)
    assert only.paid_total is not None and only.paid_total.amount == 0


async def test_the_copilot_lists_none_of_its_rows(db_session: AsyncSession) -> None:
    """The copilot's transactions tool listed a named shop's rows from every account, so a payment
    from the hidden account stood in an answer while the transaction list is the one place left
    that shows it."""
    today = today_local()
    db_session.add_all([_account(VISIBLE), _account(HIDDEN, hidden=True)])
    await db_session.flush()
    db_session.add_all([
        _txn("t1621_list_open", VISIBLE, today, -25.0, name="Slager West"),
        _txn("t1621_list_away", HIDDEN, today, -60.0, name="Slager West"),
    ])
    await db_session.commit()

    listed = await _recent_transactions(db_session, merchant="Slager West")

    assert [float(row["amount"].amount) for row in listed] == pytest.approx([-25.0])


# ── income: the salary, recurring credits, the forecast's categories ─────────────────────────────


@pytest.mark.parametrize("hidden", [True, False])
async def test_its_salary_sets_no_pay_day(db_session: AsyncSession, hidden: bool) -> None:
    """Salary detection read every deposit in the salary category: five months paid into the hidden
    account set the pay day on the 25th, and a deposit there inside June's window moved the start
    of June's salary month to the 22nd. Neither counts now."""
    db_session.add(_account(HIDDEN, hidden=hidden))
    await db_session.flush()
    db_session.add_all(
        _salaries(HIDDEN, [*(date(2026, month, 25) for month in range(1, 6)), date(2026, 6, 22)])
    )
    await db_session.commit()

    profile = await salary_cycle.detect_salary_profile(db_session, today=date(2026, 7, 1))
    anchor = await salary_cycle.effective_anchor(db_session, 2026, 6, salary_day=25, window=5)

    assert profile.detected is not hidden
    assert anchor == (date(2026, 6, 25) if hidden else date(2026, 6, 22))


@pytest.mark.parametrize(("hidden", "late"), [(True, True), (False, False)])
async def test_a_salary_paid_into_it_is_not_received(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, hidden: bool, late: bool
) -> None:
    """The salary warning looked for this month's deposit on every account, so August's salary,
    paid into the hidden account, kept it quiet while no figure counted that money."""
    db_session.add_all([_account(VISIBLE), _account(HIDDEN, hidden=hidden)])
    await db_session.flush()
    db_session.add_all([
        *_salaries(VISIBLE, [date(2026, month, 25) for month in range(3, 8)]),
        *_salaries(HIDDEN, [date(2026, 8, 25)]),
    ])
    await db_session.commit()
    monkeypatch.setattr(dashboard_trends, "today_local", lambda: date(2026, 8, 31))

    insights = await dashboard_trends.get_insights(db=db_session)

    assert any(insight.type == "salary_delay" for insight in insights) is late


@pytest.mark.parametrize("hidden", [True, False])
async def test_its_credits_are_no_recurring_income(
    client: AsyncClient, db_session: AsyncSession, hidden: bool
) -> None:
    """`GET /dashboard/recurring-income` read every credit, so rent paid into the hidden account
    stood as income that recurs."""
    today = today_local()
    db_session.add(_account(HIDDEN, hidden=hidden))
    await db_session.flush()
    db_session.add_all([
        _txn(f"t1621_rent_{n}", HIDDEN, today - timedelta(days=30 * n), 800.0,
             name="Huurder Oost", iban=RENT)
        for n in range(4)
    ])
    await db_session.commit()

    response = await client.get("/api/v1/dashboard/recurring-income")
    assert response.status_code == 200, response.text

    assert {item["counterparty_iban"] for item in response.json()} == (set() if hidden else {RENT})


@pytest.mark.parametrize("hidden", [True, False])
async def test_its_salary_makes_no_forecast_income_category(
    db_session: AsyncSession, hidden: bool
) -> None:
    """The forecast keeps one-off receipts out by counting only the income categories that recur,
    and it found them on every account: a salary paid into the hidden account made its category
    the forecast's income, and `income_basis` said "detected" over months holding none of it."""
    today = today_local()
    db_session.add(_account(HIDDEN, hidden=hidden))
    await db_session.flush()
    db_session.add_all(_salaries(HIDDEN, [today - timedelta(days=31 * n) for n in range(4)]))
    await db_session.commit()

    assert await detect_income_categories(db_session) == ([] if hidden else ["cat_salary"])


@pytest.mark.parametrize(("hidden", "trips"), [(True, 0), (False, 1)])
async def test_its_payments_abroad_make_no_trip(
    db_session: AsyncSession, hidden: bool, trips: int
) -> None:
    """Insights names a trip from eight card payments abroad within three weeks, and it counted a
    card the reader hid: the trip stood on the page with its days and its number of payments."""
    db_session.add(_account(CARD, hidden=hidden, kind="card"))
    await db_session.flush()
    db_session.add_all([
        _txn(f"t1621_rome_{n}", CARD, date(2026, 6, 3) + timedelta(days=2 * n), -30.0,
             name="TRATTORIA | ROMA, Land: ITA")
        for n in range(8)
    ])
    await db_session.commit()

    assert len(await trips_between(db_session, date(2026, 6, 1), date(2026, 6, 30))) == trips
