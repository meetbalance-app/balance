"""The American demo household in dollars (#1822): the English demo, beside the Dutch one.

The designer's household: a checking account, a savings account, two credit cards, a 401(k) and a
Roth IRA among the investments, a car loan and a student loan among the debts. It is filed in the
American categories (#1798): the car payment and the student loan each an item of their own, and the
Visa's annual fee under card interest and fees. Most spending runs over the two cards. Checking pays
the rent, the utilities, the two loans and, every month, the settlement of each card: an internal
transfer between own accounts (#1553), its two legs linked the way the matcher links them (the debit
names the card's settlement identifier, the card holds the credit on the same day). Merchants are
named the way an American statement names them, and only named.

EVERY ACCOUNT HOLDS DOLLARS, AND SO DOES THE BASE (#1851, ADR-0045). The household is an
installation in the United States: its country is US and its base currency USD, the two settings a
first start there writes (`services/base_currency.py`), so every figure that folds accounts together
(net worth, cash flow, budgets, the savings goal, Insights, a report) is computed and shown in
dollars. Budgets, targets, envelopes, the savings goal and the net-worth moments are stored in the
base, so each is written as the round dollar amount it is. The ECB's rates are still seeded: an
amount in any other currency converts into dollars through the euro, as `fx.to_base` does.

THE STORIES are the Dutch household's (`demo_data._build_dataset`), each in its own version, and
`tests/test_the_american_demo_household.py` holds one assertion per story: a monthly paycheck and a
side income; the cards and their settlements; subscriptions with a contract that ends; fixed bills;
envelopes with an overspent one and two put aside; one target of every kind; a savings goal with a
date it has not reached; a month-end sweep into savings; the retirement accounts; two debts beside
the car they paid for; a week abroad; the rows the engine held back; one payment listed twice;
money in left out of income; forty months of net-worth moments that end on the live figure.

Its own fixed seed and forty months, like the Dutch one.
"""
from __future__ import annotations

import random
from datetime import date, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.constants import CAT_INTERNAL, CAT_SALARY, CAT_UNCATEGORIZED
from app.core.timezone import now_utc, today_local
from app.data.shipped_categories import REGIONAL_CATEGORIES
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_milestone import NetWorthMilestone
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.categorization_governance import STAGE_FALLBACK, STAGE_ML
from app.services.category_memory import normalize_name
from app.services.demo_data import (
    _MONTHS,
    GYM_CONTRACT_LEFT,
    _book_put_aside,
    _clamp_day,
    _month_anchor,
    _seed_assistant,
    _seed_balance_adjustments,
    _seed_budget_envelopes,
    _seed_categories,
    _seed_import_runs,
    _seed_learning,
    _seed_merchants,
    _seed_notification_channels,
    _seed_report_products,
    _seed_rules,
    _seed_subscription_profiles,
    _take_back_ahead,
)
from app.services.recurring_expenses import recurring_key

_SEED = 20260930

#: The ECB's reference rate the Dutch household seeds, 1.085 dollars to the euro. It is stored as
#: EUR per dollar, the way `fx.refresh_rates` stores a publication.
_USD_PER_EUR = 1.085
#: The installation's settings, as the first start of an installation in the United States writes
#: them (#1851): the country, and the base currency it brings.
_SETTINGS = {"INSTALLATION_COUNTRY": "US", "BASE_CURRENCY": "USD"}


# A US bank gives no IBAN, so each account carries the provider's own identifier in its place, as
# the sync stores one for a card (`demo_data._CARD_IBAN`); the accounts panel prints no number for it.
CHECKING_ID = "demo-us-checking"
_CHECKING_UID = "7c1f2a3b-1111-4a5b-8c9d-0e1f2a3b4c01"
SAVINGS_ID = "demo-us-savings"
_SAVINGS_UID = "7c1f2a3b-2222-4a5b-8c9d-0e1f2a3b4c02"
VISA_ID = "demo-us-card-visa"
_VISA_UID = "7c1f2a3b-3333-4a5b-8c9d-0e1f2a3b4c03"
MASTERCARD_ID = "demo-us-card-mastercard"
_MASTERCARD_UID = "7c1f2a3b-4444-4a5b-8c9d-0e1f2a3b4c04"
CAR_LOAN_ID = "demo-us-car-loan"
_CAR_LOAN_UID = "7c1f2a3b-5555-4a5b-8c9d-0e1f2a3b4c05"
STUDENT_LOAN_ID = "demo-us-student-loan"
_STUDENT_LOAN_UID = "7c1f2a3b-6666-4a5b-8c9d-0e1f2a3b4c06"
# Where each card is paid AT (`Account.settlement_iban`, #410): the issuer's, one per card.
_VISA_SETTLEMENT = "7c1f2a3b-7777-4a5b-8c9d-0e1f2a3b4c07"
_MASTERCARD_SETTLEMENT = "7c1f2a3b-8888-4a5b-8c9d-0e1f2a3b4c08"

_INV_401K_ID = "demo-us-inv-401k"
_INV_ROTH_ID = "demo-us-inv-roth-ira"
_CAR_ID = "demo-us-asset-car"

#: The paycheck, monthly: `recurring_income` knows weekly, monthly, quarterly and yearly, and a
#: paycheck every two weeks falls in none of them (#1822, reported rather than worked around).
SALARY_USD = 4950.0

#: `(counterparty, amount, category, description, day, jitter)`, paid from checking.
_FIXED: tuple[tuple[str, float, str, str, int, float], ...] = (
    ("Maple Court Apartments", -1850.0, "cat_housing", "Rent", 1, 0.0),
    ("GEICO", -142.0, "cat_insurance", "Car insurance", 3, 0.0),
    ("Duke Energy", -118.0, "cat_energy", "Electric bill", 6, 30.0),
    ("Xfinity", -80.0, "cat_telecom", "Internet", 10, 0.0),
    ("Charlotte Water", -52.0, "cat_energy", "Water & sewer", 12, 8.0),
    # A loan payment names the servicer and never the loan account's own name: the matcher's text
    # fallback would read "Student loan" in a description as a transfer to that account.
    ("Toyota Financial Services", -385.0, "cat_car_payment", "Loan payment", 15, 0.0),
    ("Nelnet", -310.0, "cat_student_loan", "Loan payment", 20, 0.0),
)

#: `(counterparty, amount, start, a contract that ends, category)`, all on the Visa on the 8th. Keyed
#: the way a recurring group is keyed, by name: a card row names no IBAN. The gym is a subscription
#: and filed as the gym it is, where both merchant lists put every gym (#1872).
_SUBSCRIPTIONS: tuple[tuple[str, float, date, bool, str], ...] = (
    ("Netflix", -15.49, date(2022, 3, 1), False, "cat_subscriptions"),
    ("Spotify", -11.99, date(2021, 8, 15), False, "cat_subscriptions"),
    ("Hulu", -17.99, date(2023, 1, 10), False, "cat_subscriptions"),
    ("Apple.com/Bill", -2.99, date(2023, 6, 1), False, "cat_subscriptions"),
    ("Planet Fitness", -24.99, date(2024, 1, 1), True, "cat_sport"),
)

_GROCERS = (("Trader Joe's", 35.0, 110.0), ("Costco", 90.0, 240.0), ("Harris Teeter", 25.0, 85.0),
            ("Whole Foods Market", 30.0, 95.0))
_DINING = (("Chipotle", 11.0, 28.0), ("Starbucks", 6.0, 14.0), ("DoorDash", 22.0, 55.0),
           ("Panera Bread", 12.0, 30.0), ("Chick-fil-A", 9.0, 24.0))
_GAS = ("Shell", "Exxon", "QuikTrip")

#: THE ROWS THE ENGINE HELD BACK (#1588), the American version of `demo_data._HELD`: four local
#: businesses no dictionary, lexicon or rule of the demo knows, answered by the model at or above
#: its floor, and a standing amount to a person, which is the pattern card. Same columns.
_HELD: tuple[tuple[str, str | None, str, str, str | None, float, int, int, float, float], ...] = (
    ("Bluebird Provisions", None, "Debit card purchase", STAGE_ML, "cat_shopping", 0.71, 8, 2, 6.0, 35.0),
    ("Hollis & Pine", None, "Debit card purchase", STAGE_ML, "cat_home", 0.66, 10, 1, 12.0, 90.0),
    ("Kestrel Point", None, "Debit card purchase", STAGE_ML, "cat_transport", 0.69, 12, 1, 4.5, 18.0),
    ("Wagtail & Co", None, "Debit card purchase", STAGE_ML, "cat_pets", 0.67, 8, 1, 15.0, 60.0),
    ("K. Brooks", None, "Zelle payment", STAGE_FALLBACK, None, 0.0, 12, 1, 60.0, 60.0),
)

#: A WEEK IN MEXICO CITY two months back, on the Visa, as an American card statement writes a
#: purchase abroad: the merchant, the city and the country's two letters. `(day, place, category,
#: amount)`. Insights and the question screen find no trip in it: both read the "…, Land: MEX" a
#: Dutch bank writes, against a Dutch home country (`questions._location`), and that is reported
#: with this issue rather than written in a Dutch bank's format here.
_TRIP: tuple[tuple[int, str, str, float], ...] = (
    (11, "Pasteleria Ideal", "cat_dining", 8.40),
    (11, "Oxxo Condesa", "cat_groceries", 23.65),
    (12, "Museo Frida Kahlo", "cat_other_entertainment", 17.50),
    (12, "Turibus", "cat_transport", 14.80),
    (13, "Mercado Roma", "cat_dining", 41.20),
    (14, "Libreria Porrua", "cat_shopping", 18.90),
    (15, "Contramar", "cat_dining", 96.50),
    (16, "Oxxo Roma Norte", "cat_groceries", 17.35),
    (17, "Cafe de Tacuba", "cat_dining", 22.60),
)

#: What checking keeps when a month closes; the rest goes to savings (the Dutch `_CHECKING_FLOOR`).
_CHECKING_FLOOR = 4000.0


def _budgets() -> dict[str, tuple[float, bool, bool]]:
    """`demo_data._seed_categories`'s budgets for this household: the same shapes (groups carrying
    nothing with budgeted envelopes inside, and Health as a budgeted parent), in round dollars."""
    usd: dict[str, tuple[float, bool]] = {   # id -> (monthly budget in dollars, rollover)
        "cat_housing": (1850.0, False),
        "cat_energy": (200.0, False),
        "cat_insurance": (160.0, False),
        "cat_subscriptions": (75.0, False),
        "cat_telecom": (170.0, False),
        "cat_car_payment": (385.0, False),
        "cat_student_loan": (310.0, False),
        "cat_groceries": (650.0, True),
        "cat_transport": (200.0, False),
        "cat_dining": (300.0, False),
        "cat_health": (80.0, False),
        "cat_other_entertainment": (100.0, False),
        "cat_travel": (300.0, True),
        "cat_education": (60.0, False),
        "cat_clothing": (120.0, False),
        "cat_internal": (0.0, False),
        "cat_savings": (0.0, False),
    }
    return {cid: (amount, False, rollover) for cid, (amount, rollover) in usd.items()}


def _targets(today: date) -> dict[str, tuple[str | None, float | None, date | None, str | None]]:
    """One target of every kind, as `demo_data._TARGETS`, with dates that stay ahead of today."""
    return {
        "cat_housing": ("monthly", 1850.0, None, "Rent, due on the 1st."),
        "cat_energy": ("monthly", 200.0, None, None),
        "cat_insurance": ("monthly", 160.0, None, "Car and renters insurance."),
        "cat_transport": ("weekly", 50.0, None, "Gas, mostly."),
        "cat_cash": ("weeklyRefill", 20.0, None, "Topped up every week."),
        "cat_groceries": ("refill", 700.0, None, "Target raised in August."),
        "cat_dining": ("monthly", 275.0, None, None),
        "cat_travel": ("byDate", 1500.0, _month_anchor(today, -3), "Flights home for the holidays."),
        "cat_education": ("yearly", 600.0, _month_anchor(today, -4), "One course a year."),
        "cat_health": ("balance", 3000.0, None, "The medical deductible, no deadline."),
        "cat_other_entertainment": ("refill", 250.0, None, None),
        "cat_clothing": ("yearlySetAside", 600.0, None, "Set aside every year, whatever is in it."),
    }


def seed_us_categories(session: Session, today: date) -> None:
    """The shipped tree and the American set an installation in the United States adds to it
    (#1798), with this household's budgets and targets on them, as the Dutch household's
    `demo_data._seed_categories` lays its own (`scripts/check_demo_category_tree.py` judges both)."""
    _seed_categories(session, budgets=_budgets(), targets=_targets(today), regional=REGIONAL_CATEGORIES["us"])


_RULES: list[tuple[str, str, str, int]] = [
    (r"(?i)trader.joe|costco|harris.teeter|whole.foods", "counterparty_name", "cat_groceries", 100),
    (r"(?i)apartments|property.management", "counterparty_name", "cat_housing", 110),
    (r"(?i)duke.energy|piedmont.natural|water", "counterparty_name", "cat_energy", 100),
    (r"(?i)xfinity|comcast|verizon|t-mobile", "counterparty_name", "cat_telecom", 100),
    (r"(?i)geico|state.farm|progressive|lemonade", "counterparty_name", "cat_insurance", 100),
    (r"(?i)netflix|spotify|hulu|apple\.com/bill", "counterparty_name", "cat_subscriptions", 105),
    (r"(?i)shell|exxon|quiktrip|chevron", "counterparty_name", "cat_transport", 100),
    (r"(?i)chipotle|starbucks|doordash|panera|chick-fil-a", "counterparty_name", "cat_dining", 100),
    (r"(?i)cvs|walgreens", "counterparty_name", "cat_health", 100),
    (r"(?i)toyota.financial", "counterparty_name", "cat_car_payment", 105),
    (r"(?i)nelnet", "counterparty_name", "cat_student_loan", 105),
    (r"(?i)acme.corp|payroll", "counterparty_name", "cat_salary", 110),
    (r"(?i)freelance|project.invoice", "description", "cat_income_other", 105),
]

_ASSISTANT: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "demo-conv-subscriptions",
        "What am I paying every month without noticing?",
        [
            ("user", "What am I paying every month without noticing?"),
            (
                "assistant",
                "Five charges repeat every month on this ledger, all of them on the Rewards Visa: "
                "Netflix, Spotify, Hulu, iCloud+ and Planet Fitness. The gym is the one with a "
                "contract that ends, so its end date is on the Subscriptions card. Open Recurring "
                "on the dashboard to see them beside each other.",
            ),
        ],
    ),
    (
        "demo-conv-cards",
        "Why doesn't my card payment count as spending?",
        [
            ("user", "Why doesn't my card payment count as spending?"),
            (
                "assistant",
                "Because the purchases already did. Every purchase on the Rewards Visa and the "
                "Cash Back Mastercard counts on the day you make it. The payment from checking "
                "each month moves money between two of your own accounts, so it is a transfer and "
                "counts nowhere; open it and it shows the card's side of the same payment.",
            ),
        ],
    ),
]


def build_us_dataset(session: Session) -> None:  # noqa: C901 — one month's bookings, in order
    """Seed the American household into `session`, as `demo_data._build_dataset` seeds the Dutch one."""
    rng = random.Random(_SEED)  # noqa: S311 — non-crypto: seeded demo data
    today = today_local()

    session.add_all(AppSetting(key=key, value=value) for key, value in _SETTINGS.items())
    seed_us_categories(session, today)
    _seed_rules(session, _RULES)
    _seed_subscription_profiles(session, [
        (*key, start, today + GYM_CONTRACT_LEFT if ends else None, 30, "monthly")
        for name, _amount, start, ends, _category in _SUBSCRIPTIONS
        if (key := recurring_key(None, name)) is not None
    ])
    for currency, per_eur in [
        ("USD", _USD_PER_EUR), ("GBP", 0.846), ("CAD", 1.482), ("CHF", 0.963), ("JPY", 163.2),
        ("MXN", 21.35),
    ]:
        # EUR per unit, as `fx.refresh_rates` turns the ECB's "units per euro" around.
        session.add(ExchangeRate(currency=currency, rate=1.0 / per_eur, source="demo", updated_at=now_utc()))
        session.add(ExchangeRateHistory(currency=currency, day=today, rate=1.0 / per_eur, source="demo"))
    _seed_budget_envelopes(session, today, [
        ("cat_groceries", 650.0),
        ("cat_dining", 300.0),
        ("cat_transport", 200.0),
        ("cat_entertainment", 460.0),
        ("cat_clothing", 120.0),
        ("cat_travel", 300.0),
    ], seed=_SEED + 777)

    session.add(NetWorthMilestone(date=date(2024, 1, 1), label="First $25,000 saved", icon="trophy"))
    session.add(NetWorthMilestone(date=date(2024, 9, 1), label="Cards paid in full for a year", icon="credit-card"))
    session.add(NetWorthMilestone(date=date(2025, 6, 1), label="Car loan under $20,000", icon="car"))

    session.add(Account(
        id=CHECKING_ID, iban=_CHECKING_UID, name="Everyday Checking", balance=0.0, currency="USD",
        last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind=None, savings_goal=None,
    ))
    session.add(Account(
        # The goal is stored in the base currency (`Account.savings_goal`): $70,000. A date a
        # year and a half out, which the sweep has not reached, so the goals card has a pace (#1588).
        id=SAVINGS_ID, iban=_SAVINGS_UID, name="High-Yield Savings", balance=0.0, currency="USD",
        last_synced=None, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="savings", savings_goal=70000.0,
        savings_target_date=_month_anchor(today, -18),
    ))
    for card_id, uid, name, settlement in (
        (VISA_ID, _VISA_UID, "Rewards Visa", _VISA_SETTLEMENT),
        (MASTERCARD_ID, _MASTERCARD_UID, "Cash Back Mastercard", _MASTERCARD_SETTLEMENT),
    ):
        session.add(Account(
            # ANSWERED, as the Dutch card is: the settled flow is the story (#410, #1553).
            id=card_id, iban=uid, name=name, balance=0.0, currency="USD",
            last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="card", account_kind_source="bank", settlement_iban=settlement,
        ))
    # The two debts, kept by hand and typed as money owed (#1021, #1332). Each is stated today; the
    # moments below carry it down from what it was when the demo opens.
    loans = {CAR_LOAN_ID: (22600.0, -14200.0), STUDENT_LOAN_ID: (27000.0, -18750.0)}
    for loan_id, uid, name in (
        (CAR_LOAN_ID, _CAR_LOAN_UID, "Car loan"),
        (STUDENT_LOAN_ID, _STUDENT_LOAN_UID, "Student loan"),
    ):
        session.add(Account(
            id=loan_id, iban=uid, name=name, balance=loans[loan_id][1], currency="USD",
            last_synced=None, is_active=True, is_manual=True, is_own_account=True,
            manual_account_kind="debt", balance_source="user", savings_goal=None,
        ))

    # The car the loan paid for, next to it: the pair the net-worth legs exist for, as the Dutch
    # house beside its mortgage. Its value falls with each yearly valuation.
    car = ManualAsset(
        id=_CAR_ID, name="Car", kind="vehicle", current_value=24500.0, currency="USD",
        is_active=True, last_valued=now_utc().replace(tzinfo=None),
    )
    session.add(car)
    car_values = [(_month_anchor(today, _MONTHS - 1), 31000.0)] + [
        (date(today.year - years_ago, 1, 1), value)
        for years_ago, value in ((2, 29000.0), (1, 26800.0), (0, 24500.0))
    ]
    for idx, (as_of, value) in enumerate(car_values):
        session.add(ManualAssetValuation(
            id=f"demo-us-car-value-{idx}", asset_id=car.id, as_of=as_of, value=value,
            source="manual", created_at=now_utc().replace(tzinfo=None),
        ))

    # The retirement accounts among the investments. The contributions are withheld from the
    # paycheck, so no bank row moves them; each value runs from where it started to its own figure.
    k401 = Investment(
        id=_INV_401K_ID, name="401(k)", kind="fund", quantity=1.0, current_value=48300.0,
        cost_basis=39000.0, currency="USD", is_active=True, last_valued=now_utc(),
    )
    roth = Investment(
        id=_INV_ROTH_ID, name="Roth IRA", kind="fund", quantity=1.0, current_value=21600.0,
        cost_basis=17500.0, currency="USD", is_active=True, last_valued=now_utc(),
    )
    session.add_all([k401, roth])

    counter = 0

    def add_txn(**kwargs: object) -> Transaction:
        nonlocal counter
        counter += 1
        t = Transaction(id=f"demo-us-txn-{counter:05d}", currency="USD", **kwargs)
        session.add(t)
        return t

    def pair(out_account: str, in_account: str, day: date, amount: float, *, out_party: str,
             out_iban: str | None, in_party: str, text: str, category: str | None) -> None:
        """Both legs of a move between own accounts, linked both ways as the matcher links them."""
        out_leg = add_txn(
            account_id=out_account, booking_date=day, amount=-amount, counterparty_name=out_party,
            counterparty_iban=out_iban, description=text, category_id=category, is_internal_transfer=True,
        )
        in_leg = add_txn(
            account_id=in_account, booking_date=day, amount=amount, counterparty_name=in_party,
            description=text, category_id=category, is_internal_transfer=True,
        )
        out_leg.matched_transfer_id = in_leg.id
        in_leg.matched_transfer_id = out_leg.id

    outstanding = {VISA_ID: 0.0, MASTERCARD_ID: 0.0}
    checking = 4200.0
    savings = 6000.0
    snapshots: list[tuple[date, float]] = [(_month_anchor(today, _MONTHS - 1), checking + savings)]
    rng_held = random.Random(_SEED + 1588)  # noqa: S311 — non-crypto: seeded demo data

    def card(card_id: str, day: date, amount: float, party: str, text: str, category: str, **extra: object) -> None:
        add_txn(account_id=card_id, booking_date=day, amount=-amount, counterparty_name=party,
                description=text, category_id=category, **extra)
        outstanding[card_id] += amount

    for m in range(_MONTHS - 1, -1, -1):
        anchor = _month_anchor(today, m)

        # THE CARDS' MONTH: each card's last statement is paid in full from checking, the Visa on
        # the 5th and the Mastercard on the 12th (#1553). The debit names the card's settlement
        # identifier and the card holds the credit on the same day, which is what the matcher pairs.
        for card_id, due, settlement in ((VISA_ID, 5, _VISA_SETTLEMENT), (MASTERCARD_ID, 12, _MASTERCARD_SETTLEMENT)):
            if outstanding[card_id] > 0:
                settle = round(outstanding[card_id], 2)
                pair(CHECKING_ID, card_id, _clamp_day(anchor, due), settle,
                     out_party="Card Services", out_iban=settlement, in_party="Payment - Thank You",
                     text="Credit card autopay", category=None)
                checking -= settle
                outstanding[card_id] = 0.0

        # Paid on the first, so the running month has its income from its first day on (#2198).
        salary = round(SALARY_USD + rng.uniform(-60, 90), 2)
        add_txn(account_id=CHECKING_ID, booking_date=_clamp_day(anchor, 1), amount=salary,
                counterparty_name="Acme Corp", description="Payroll direct deposit",
                category_id=CAT_SALARY, tags=["income", "salary"])
        checking += salary

        if rng.random() < 0.7:
            side = round(rng.uniform(350, 1100), 2)
            add_txn(account_id=CHECKING_ID, booking_date=_clamp_day(anchor, rng.randint(5, 20)),
                    amount=side, counterparty_name="Freelance Client LLC", description="Project invoice",
                    category_id="cat_income_other", tags=["income", "freelance"])
            checking += side

        for name, amount, cat_id, text, day, jitter in _FIXED:
            paid = round(amount + (rng.uniform(-jitter, jitter) if jitter else 0.0), 2)
            add_txn(account_id=CHECKING_ID, booking_date=_clamp_day(anchor, day), amount=paid,
                    counterparty_name=name, description=text, category_id=cat_id)
            checking += paid

        for name, amount, _start, _end, category in _SUBSCRIPTIONS:
            card(VISA_ID, _clamp_day(anchor, 8), -amount, name, "Subscription", category, is_subscription=True)
        # THE CARD'S OWN COST (#1798): the Rewards Visa's annual fee, once a year, an item of its own.
        if anchor.month == 3:
            card(VISA_ID, _clamp_day(anchor, 9), 95.0, "Annual Membership Fee", "Annual membership fee",
                 "cat_card_fees")
        card(MASTERCARD_ID, _clamp_day(anchor, 14), 85.0, "Verizon Wireless", "Phone", "cat_telecom")
        card(MASTERCARD_ID, _clamp_day(anchor, 2), 14.0, "Lemonade", "Renters insurance", "cat_insurance")

        for week in range(rng.randint(4, 5)):
            name, low, high = rng.choice(_GROCERS)
            card(VISA_ID, _clamp_day(anchor, 2 + week * 6 + rng.randint(0, 3)),
                 round(rng.uniform(low, high), 2), name, "Groceries", "cat_groceries")
        for _ in range(rng.randint(4, 7)):
            name, low, high = rng.choice(_DINING)
            card(VISA_ID, _clamp_day(anchor, rng.randint(3, 28)), round(rng.uniform(low, high), 2),
                 name, "Food & drinks", "cat_dining")
        for _ in range(rng.randint(2, 3)):
            card(VISA_ID, _clamp_day(anchor, rng.randint(4, 27)), round(rng.uniform(35, 62), 2),
                 rng.choice(_GAS), "Gas", "cat_transport")
        if rng.random() < 0.5:
            card(VISA_ID, _clamp_day(anchor, rng.randint(6, 25)), round(rng.uniform(8, 55), 2),
                 "CVS Pharmacy", "Pharmacy", "cat_health")
        for _ in range(rng.randint(2, 4)):
            card(MASTERCARD_ID, _clamp_day(anchor, rng.randint(3, 27)), round(rng.uniform(15, 120), 2),
                 "Amazon", "Online purchase", "cat_shopping")
        for _ in range(rng.randint(1, 3)):
            card(MASTERCARD_ID, _clamp_day(anchor, rng.randint(3, 27)), round(rng.uniform(20, 150), 2),
                 "Target", "Card purchase", "cat_shopping")
        if rng.random() < 0.4:
            card(MASTERCARD_ID, _clamp_day(anchor, rng.randint(8, 25)), round(rng.uniform(25, 160), 2),
                 rng.choice(["Old Navy", "Nordstrom Rack", "Gap", "Kohl's"]), "Clothing", "cat_clothing")
        # Summer, Thanksgiving and Christmas.
        if anchor.month in (6, 7, 8, 11, 12):
            for _ in range(rng.randint(1, 3)):
                card(MASTERCARD_ID, _clamp_day(anchor, rng.randint(5, 25)), round(rng.uniform(80, 420), 2),
                     rng.choice(["Delta Air Lines", "Southwest Airlines", "Airbnb", "Marriott"]),
                     "Travel", "cat_travel", tags=["holiday"])
        if rng.random() < 0.2:
            card(MASTERCARD_ID, _clamp_day(anchor, rng.randint(5, 20)), round(rng.uniform(29, 120), 2),
                 rng.choice(["Coursera", "Udemy", "MasterClass"]), "Online course", "cat_education")

        # THE ROWS THE ENGINE HELD BACK (#1588), over the past year and never in the running month:
        # `_HELD`, paid by debit card or Zelle from checking.
        n_held = 0
        for party, party_iban, text, stage, answer, confidence, months, per_month, low, high in _HELD:
            if not 1 <= m <= months:
                continue
            for _ in range(per_month):
                price = round(rng_held.uniform(low, high), 2)
                session.add(Transaction(
                    id=f"demo-us-held-{anchor:%Y%m}-{n_held}", account_id=CHECKING_ID,
                    booking_date=_clamp_day(anchor, rng_held.randint(3, 26)), amount=-price,
                    currency="USD", counterparty_name=party, counterparty_iban=party_iban,
                    description=text, category_id=CAT_UNCATEGORIZED,
                    default_category_id=CAT_UNCATEGORIZED,
                    categorization_source=None if answer else stage,
                    categorization_confidence=confidence,
                ))
                checking -= price
                n_held += 1

        # A WEEK IN MEXICO CITY two months back: `_TRIP`.
        if m == 2:
            for index, (day, place, cat_id, price) in enumerate(_TRIP):
                session.add(Transaction(
                    id=f"demo-us-trip-{index}", account_id=VISA_ID,
                    booking_date=_clamp_day(anchor, day), amount=-price, currency="USD",
                    counterparty_name=f"{place} Mexico City MX", description="Purchase abroad",
                    category_id=cat_id,
                ))
                outstanding[VISA_ID] += price
        savings -= _book_put_aside(
            session, m, anchor, "USD", (CHECKING_ID, "Everyday Checking", _CHECKING_UID),
            (SAVINGS_ID, "High-Yield Savings", _SAVINGS_UID),
        )

        # ONE PAYMENT LISTED TWICE: the pending hold and the posted charge, a cent apart (#165), on one
        # day, while the card's balance moved once.
        if m == 1:
            for state, day, price in (("pending", 20, 64.21), ("booked", 20, 64.20)):
                session.add(Transaction(
                    id=f"demo-duplicate-{state}", account_id=VISA_ID,
                    booking_date=_clamp_day(anchor, day), amount=-price, currency="USD",
                    counterparty_name="Trader Joe's", description="Groceries",
                    category_id="cat_groceries",
                ))
            outstanding[VISA_ID] += 64.20

        # MONEY IN, LEFT OUT OF INCOME (#604): a friend paying back through Venmo last month, and the
        # tax refund on the first of this one, never after today. The refund is filed with the tax it
        # gives back, where the merchant list files the IRS (#1872): a category the totals count.
        left_out = {
            1: (12, "Venmo", "Paid back for concert tickets", 86.40, "cat_income_other"),
            0: (1, "IRS TREAS 310", "Tax refund", 1247.00, "cat_tax"),
        }.get(m)
        if left_out is not None:
            day, party, text, price, category = left_out
            session.add(Transaction(
                id=f"demo-us-left-out-{anchor:%Y%m}", account_id=CHECKING_ID,
                booking_date=_clamp_day(anchor, day), amount=price, currency="USD",
                counterparty_name=party, description=text, category_id=category,
                excluded_from_reports=True,
            ))
            checking += price

        deposit = round(rng.uniform(300, 600), 2)
        pair(CHECKING_ID, SAVINGS_ID, _clamp_day(anchor, 27), deposit, out_party="High-Yield Savings",
             out_iban=_SAVINGS_UID, in_party="Everyday Checking", text="Savings deposit",
             category=CAT_INTERNAL)
        checking -= deposit
        savings += deposit

        # THE SWEEP: what a closed month left above `_CHECKING_FLOOR` goes to savings on its last day.
        surplus = round(checking - _CHECKING_FLOOR, 2)
        if m >= 1 and surplus > 0:
            pair(CHECKING_ID, SAVINGS_ID, _clamp_day(anchor, 31), surplus, out_party="High-Yield Savings",
                 out_iban=_SAVINGS_UID, in_party="Everyday Checking", text="Month-end sweep",
                 category=CAT_INTERNAL)
            checking -= surplus
            savings += surplus

        # THE RUNNING MONTH STOPS AT TODAY (#1927), as in the Dutch household.
        if m == 0:
            moved = _take_back_ahead(session, today)
            checking -= moved.get(CHECKING_ID, 0.0)
            savings -= moved.get(SAVINGS_ID, 0.0)
            for card_id in outstanding:
                outstanding[card_id] += moved.get(card_id, 0.0)

        # THE MONTH'S MOMENT: the cash accounts less what the cards owe; the loans, the holdings and
        # the car are added below, each at its value that day. The running month's is today.
        snapshots.append((min(_clamp_day(anchor, 31), today), checking + savings - sum(outstanding.values())))

    # THE MOMENTS HOLD WHAT THE LIVE FIGURE HOLDS (#1588), in the base currency, and the last is today.
    last = len(snapshots) - 1

    def along(start: float, now: float, idx: int, wobble: float) -> float:
        return now if idx == last else start + (now - start) * idx / last + wobble

    for idx, (snap_date, cash) in enumerate(snapshots):
        values = [
            ("401k", k401, round(along(28000.0, k401.current_value, idx,
                                       random.Random(_SEED + idx).uniform(-400, 500)), 2)),  # noqa: S311 — non-crypto: seeded demo data
            ("roth", roth, round(along(11000.0, roth.current_value, idx,
                                       random.Random(_SEED + idx + 99).uniform(-250, 300)), 2)),  # noqa: S311 — non-crypto: seeded demo data
        ]
        for kind, holding, value in values:
            # `value_eur` is in the holding's own currency; the name is historical.
            session.add(InvestmentSnapshot(
                id=f"demo-us-snap-{kind}-{idx:02d}", investment_id=holding.id,
                snapshot_date=snap_date, value_eur=value, source="manual",
            ))
        owed = sum(along(-start, now, idx, 0.0) for start, now in loans.values())
        car_value = next(value for as_of, value in reversed(car_values) if as_of <= snap_date)
        total_usd = cash + owed + sum(value for _kind, _holding, value in values) + car_value
        session.add(NetWorthSnapshot(snapshot_date=snap_date, total_balance=round(total_usd, 2)))

    # The holdings predate these snapshots (#1559), as in the Dutch household.
    session.flush()
    since = datetime.combine(_month_anchor(today, _MONTHS - 1), datetime.min.time())
    for model in (Account, ManualAsset, Investment):
        session.execute(update(model).values(created_at=since))
    session.execute(
        update(Account)
        .where(Account.is_manual.is_(True), Account.balance_as_of.is_(None))
        .values(balance_as_of=today)
    )

    for acct_id, final_balance in [
        (CHECKING_ID, checking),
        (SAVINGS_ID, savings),
        (VISA_ID, -round(outstanding[VISA_ID], 2)),
        (MASTERCARD_ID, -round(outstanding[MASTERCARD_ID], 2)),
    ]:
        acct = session.get(Account, acct_id)
        if acct is not None:
            acct.balance = round(final_balance, 2)
            acct.balance_source = "provider"

    _seed_merchants(session, [
        ("Shell", "cat_transport", None),
        ("Costco", "cat_groceries", None),
        ("Trader Joe's", "cat_groceries", None),
        ("Chipotle", "cat_dining", None),
        ("Amazon", "cat_shopping", None),
        ("Target", "cat_shopping", None),
        ("Netflix", "cat_subscriptions", None),
        ("Spotify", "cat_subscriptions", None),
        ("Duke Energy", "cat_energy", None),
    ])
    _seed_assistant(session, today, _ASSISTANT, [
        "Pays the rent on the first of the month.",
        "Pays both credit cards in full every month.",
    ])
    _seed_report_products(session, today)
    _seed_learning(session, today, [
        (kind, memory_key, cat_id, hits)
        for kind, raw, cat_id, hits in (
            ("name", "Trader Joe's", "cat_groceries", 58),
            ("name", "Costco", "cat_groceries", 34),
            ("name", "Spotify", "cat_subscriptions", 40),
            ("name", "Shell", "cat_transport", 22),
            ("name", "Chipotle", "cat_dining", 27),
            ("name", "Amazon", "cat_shopping", 31),
        )
        if (memory_key := normalize_name(raw)) is not None
    ], held=_HELD)
    _seed_balance_adjustments(session, today, (
        (SAVINGS_ID, 2, 41180.0, 41312.66, "Interest posted after the last sync."),
        (SAVINGS_ID, 5, 38000.0, 38120.0, "Counted against the bank's own statement."),
    ))
    _seed_import_runs(session, today, SAVINGS_ID)
    _seed_notification_channels(session)
