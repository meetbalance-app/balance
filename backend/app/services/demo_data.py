"""
Demo mode — deterministic synthetic data overlay.

When ``DEMO_INSTANCE`` is on (see ``app.core.config``) the
dashboard/transactions/accounts/categories endpoints read from a separate,
file-backed SQLite database (``backend/data/balance_demo.db``) filled
deterministically here and reset nightly. The real
database and all configuration stay completely untouched; write actions in
demo mode land in the throwaway demo DB and disappear on restart.

The goal is realistic **fake data** for screenshots/demos without showing real
financial figures. One fixed seed → stable, repeatable dataset.
"""
from __future__ import annotations

import asyncio
import random
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  — registers all tables on Base.metadata
from app.core.config import get_settings
from app.core.constants import CAT_INTERNAL, CAT_SALARY, CAT_UNCATEGORIZED, PAYMENT_SERVICE_KIND
from app.core.sql_functions import register_unicode_lower
from app.core.timezone import now_utc, today_local
from app.data.shipped_categories import (
    EXCLUDED_FROM_CASHFLOW,
    REGIONAL_EXCLUDED_FROM_CASHFLOW,
    SHIPPED_CATEGORIES,
)
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.app_setting import AppSetting
from app.models.assistant import AssistantConversation, AssistantMemory, AssistantMessage
from app.models.auth import AuthUser
from app.models.base import Base
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.categorization_governance import (
    CategorizationDecision,
    CategorizationFeedback,
    CategorizationPolicyVersion,
    ModelTrainingRun,
)
from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.import_run import ImportRun
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.merchant import Merchant, MerchantAlias
from app.models.money_minor_triggers import BASE_CURRENCY_KEY
from app.models.net_worth_milestone import NetWorthMilestone
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.notification_channel import NotificationChannel
from app.models.report_template import (
    ReportArchive,
    ReportRun,
    ReportSubscription,
    ReportSubscriptionDispatch,
    ReportSubscriptionRecipient,
    ReportTemplate,
    ReportTemplateVersion,
)
from app.models.rule import Rule
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.services.automatic_filing import HELD_OUTSIDE_CUT
from app.services.categorization_governance import (
    DEFAULT_POLICY_LABEL,
    DEFAULT_STAGE_ORDER,
    DEFAULT_THRESHOLDS,
    STAGE_DICTIONARY,
    STAGE_FALLBACK,
    STAGE_MEMORY,
    STAGE_ML,
)
from app.services.category_memory import normalize_iban, normalize_name
from app.services.category_palette import color_for

_SEED = 20260602
# FORTY MONTHS, so the demo spans more than 1,095 days, where her bucket rule for the spending
# strip switches to quarters (§D). The owner's own data does not go into a demo, so the synthetic
# ledger has to reach that far by itself.
_MONTHS = 40

_demo_sessionmaker: async_sessionmaker[AsyncSession] | None = None
_build_lock = asyncio.Lock()

_CHECKING_ID = "demo-acct-checking"
_CHECKING_IBAN = "NL42DEMO0000000001"
_CHECKING_NAME = "Betaalrekening"  # allow-dutch: the Dutch household's own name for its account (#2128)
_VASTE_ID = "demo-acct-vaste"
_VASTE_IBAN = "NL42DEMO0000000002"
_SAVINGS_ID = "demo-acct-savings"
_SAVINGS_IBAN = "NL42DEMO0000000003"
_EMERGENCY_ID = "demo-acct-emergency"
_EMERGENCY_IBAN = "NL42DEMO0000000004"
_INVEST_ID = "demo-acct-invest"
_INVEST_IBAN = "NL42DEMO0000000005"
_CARD_ID = "demo-acct-card"
# A real card arrives from Enable Banking with a UUID where the IBAN would be — the demo mirrors
# that, because the tile's IBAN column and the matcher both have to cope with it.
_CARD_IBAN = "1d1d1d1d-2222-3333-4444-555555555555"
_ISSUER_IBAN = "NL66DEMO0000000099"
_PAYPAL_ID = "demo-acct-paypal"
# PayPal gives no IBAN either: the sync stores the provider's uid in its place, as for the card.
_PAYPAL_UID = "5f5f5f5f-6666-7777-8888-999999999999"
# PayPal's collection account, as the bank's line to it names it. No own account holds it, so the
# pair path finds nothing there; the payment-service pass is what links the line (#1395).
_PAYPAL_COLLECTION_IBAN = "LU00PPEU0000000000001"
_PAYPAL_COUNTERPARTY = "PayPal Europe S.a r.l. et Cie, S.C.A."
# Shops the demo pays through PayPal, filed as shopping like the card's purchases.
_PAYPAL_SHOPS = ("Etsy", "Vinted", "AliExpress")

_INV_ETF_ID = "demo-inv-etf"
_INV_STOCK_ID = "demo-inv-stock"
_INV_PENSION_ID = "demo-inv-pension"

_EMPLOYER_IBAN = "NL00WERK0000000099"
_FREELANCE_IBAN = "NL00SIDE0000000001"

_GROCERS = [
    ("Albert Heijn", "NL00RABO0001000001"),
    ("Lidl", "DE00INGB0001000002"),
    ("Jumbo", "NL00ABNA0001000003"),
    ("Aldi", "DE00ABNA0001000004"),
    ("Dirk van den Broek", "NL00RABO0001000005"),
]
_DINING = [
    ("Uber Eats", "NL00INGB0002000001"),
    ("Starbucks", "NL00RABO0002000002"),
    ("Thuisbezorgd", "NL00ABNA0002000003"),
    ("Restaurant De Kas", "NL00INGB0002000004"),
    ("Domino's Pizza", "NL00ABNA0002000005"),
]
_TRANSPORT = [
    ("Shell", "NL00INGB0003000001"),
    ("BP", "NL00RABO0003000002"),
    ("NS Reisproducten", "NL00ABNA0003000003"),
    ("OV-chipkaart", "NL00INGB0003000004"),
    ("Bolt", "EE00ABNA0003000005"),
]
_SUBSCRIPTIONS = [
    ("Netflix", "NL00ENTM0000000001", -17.99),
    ("Spotify", "NL00ENTM0000000002", -11.99),
    ("Disney+", "NL00ENTM0000000003", -13.99),
    ("Adobe Creative Cloud", "NL00SFTW0000000001", -65.40),
    ("Gym Membership", "NL00FITN0000000001", -32.50),
]
_FIXED = [
    ("Amsterdam Mortgage", "NL00HYPO0000000001", -1420.0, "cat_housing", "Mortgage"),
    ("Vattenfall Energie", "NL00ENRG0000000001", -168.0, "cat_energy", "Energy bill"),
    ("Vitens Water", "NL00WTRL0000000001", -28.0, "cat_energy", "Water bill"),
    ("Ziggo Internet", "NL00TELE0000000001", -52.0, "cat_telecom", "Internet & TV"),
    ("Health Insurance CZ", "NL00ZORG0000000001", -182.0, "cat_insurance", "Health premium"),
    ("Interpolis Home Insurance", "NL00ZORG0000000002", -22.0, "cat_insurance", "Home insurance"),
]

#: THE ROWS THE ENGINE HELD BACK (#1588), so the question screen has rows to ask about: they wait
#: in Uncategorised with the stage that gave the engine's answer, the way the cut of #1310 keeps an
#: answer it may not file.
#:
#: NAMES NO STAGE THE CUT TRUSTS CAN KNOW. The dictionary and the business lexicon file what they
#: know without asking (`automatic_filing.TRUSTED_PAIRS`), and the demo loads the curated list and
#: the places fixture at start, so a held row for a chain such as Action or Gamma is a state the
#: engine never produces. These names are in no rule or memory of the demo, in neither list, and
#: carry no lexicon word, so the first answer is the model's, at or above its 0.65 floor
#: (`DEFAULT_THRESHOLDS`). The person gets no answer at all, and a standing amount to a person is
#: the pattern card. Enough rows that a round moves the share by more than the two points the pill
#: asks for (`questions.MIN_GAIN`).
#:
#: `(counterparty, iban, description, stage, the engine's answer, its confidence, how many past
#: months, payments a month, lowest, highest)`
_HELD: tuple[tuple[str, str | None, str, str, str | None, float, int, int, float, float], ...] = (
    ("Lindeboom", None, "Card payment", STAGE_ML, "cat_shopping", 0.71, 8, 2, 6.0, 35.0),
    ("Brinkhuis", None, "Card payment", STAGE_ML, "cat_home", 0.66, 10, 1, 12.0, 90.0),
    ("Noordpunt", None, "Card payment", STAGE_ML, "cat_transport", 0.69, 12, 1, 4.5, 18.0),
    ("Kwikstaart", None, "Card payment", STAGE_ML, "cat_pets", 0.67, 8, 1, 15.0, 60.0),
    ("S. de Boer", "NL00PRSN0000000001", "Babysitting", STAGE_FALLBACK, None, 0.0, 12, 1, 45.0, 45.0),
)

#: A WEEK IN LISBON (#1588), as a Dutch bank writes a card payment abroad ("… | CITY, Land: PRT"):
#: close enough together to be a trip on Insights (`trips.detect_trips`, eight in 21 days) and a
#: trip to label on the question screen (`questions._trips`). `(day, place, category, amount)`
_TRIP: tuple[tuple[int, str, str, float], ...] = (
    (11, "Pastelaria Versailles", "cat_dining", 8.40),
    (11, "Pingo Doce Chiado", "cat_groceries", 23.65),
    (12, "Museu Nacional do Azulejo", "cat_other_entertainment", 10.00),
    (12, "Metropolitano de Lisboa", "cat_transport", 6.80),
    (13, "Time Out Market", "cat_dining", 41.20),
    (14, "Livraria Bertrand", "cat_shopping", 18.90),
    (15, "Cervejaria Ramiro", "cat_dining", 64.50),
    (16, "Pingo Doce Belem", "cat_groceries", 17.35),
    (17, "Fabrica Coffee Roasters", "cat_dining", 7.60),
)

#: What the checking account keeps when a month closes (#1588); the rest goes to the emergency fund,
#: so Safe to spend starts from a sum a household on this income keeps on its current account.
_CHECKING_FLOOR = 3000.0


def _seed_categories(
    session: Session,
    budgets: dict[str, tuple[float, bool, bool]] | None = None,
    targets: dict[str, tuple[str | None, float | None, date | None, str | None]] | None = None,
    regional: tuple[tuple[str, str, str | None, str, bool], ...] = (),
) -> None:
    # `budgets` and `targets` are another household's (#1822, `demo_household_us`); left out, the
    # Dutch household's below. `regional` is the rows that household's country adds to the shipped
    # tree (#1798, `REGIONAL_CATEGORIES`), laid in after it with the same exclusions a real
    # installation of that country starts with.
    #
    # THE SHIPPED TREE, NOT A TREE OF ITS OWN (#1293): the places fixture is loaded per category,
    # so ids no install has would leave its names out. The rows are
    # `app/data/shipped_categories.py` (pinned to the migrations by a test), and this seed lays the
    # designer's budgets on top of them:
    #
    #   a GROUP with budgeted envelopes inside it -- her Budgets screen: Wonen, Vaste Lasten and
    #   Vrije tijd carry nothing and their envelopes carry their own figures;
    #
    #   a BUDGETED PARENT with unbudgeted children -- Gezondheid keeps one ceiling over its
    #   subcategory, and the dashboard rolls the child's spending into it.
    #
    # WHAT MAY NOT HAPPEN IS BOTH AT ONCE: a parent and its child both claiming reads the same euro
    # twice. The figures are hers, from her fixture.
    budgets = dict(budgets) if budgets is not None else {   # id -> (monthly_budget, excluded, rollover)
        "cat_housing": (1420.0, False, False),
        "cat_energy": (250.0, False, False),
        "cat_insurance": (210.0, False, False),
        "cat_subscriptions": (145.0, False, False),
        "cat_telecom": (55.0, False, False),
        "cat_groceries": (480.0, False, True),
        "cat_transport": (200.0, False, False),
        "cat_dining": (200.0, False, False),
        "cat_health": (80.0, False, False),
        "cat_other_entertainment": (90.0, False, False),
        "cat_travel": (250.0, False, True),
        "cat_education": (60.0, False, False),
        "cat_clothing": (100.0, False, False),
        "cat_internal": (0.0, False, False),
        "cat_savings": (0.0, False, False),
    }
    # THE SAME EXCLUSIONS AS A REAL INSTALL (#1360), or the demo shows figures no real install would.
    for excluded_id in EXCLUDED_FROM_CASHFLOW | (REGIONAL_EXCLUDED_FROM_CASHFLOW if regional else frozenset()):
        budget, _excluded, rollover = budgets.get(excluded_id, (0.0, False, False))
        budgets[excluded_id] = (budget, True, rollover)
    rows = [
        (cid, name, budgets.get(cid, (0.0, False, False))[0], icon, is_system, parent,
         budgets.get(cid, (0.0, False, False))[1], budgets.get(cid, (0.0, False, False))[2])
        for cid, name, parent, icon, is_system in (*SHIPPED_CATEGORIES, *regional)
    ] + [
        # PUT ASIDE (her V5): two, so the plural of her line is on the screen as well. HER OWN CASE
        # is the wedding: over, not empty, and a late invoice can still be filed against it --
        # which is what tells hiding apart from archiving.
        #
        # THEIR STANDING BUDGET IS ZERO ON PURPOSE: a category put aside gets no new money, and a
        # budget would put a permanently unspent row on the DASHBOARD's list, which does not know
        # about hiding (local to the Budgets screen).
        ("cat_wedding", "Wedding", 0.0, "heart", False, None, False, False),
        ("cat_moving", "Moving house", 0.0, "truck", False, None, False, False),
    ]
    # Colour is DERIVED, never seeded, so a palette change reaches the demo too: color_for() is
    # the same mapping the frontend computes and the recolour migration writes.
    targets = _targets(today_local()) if targets is None else targets
    for cid, name, budget, icon, is_system, parent_id, is_excluded, rollover in rows:
        kind, target, due, note = targets.get(cid, (None, None, None, None))
        hidden = cid in _PUT_ASIDE
        session.add(Category(
            id=cid, name=name, color=color_for(cid), monthly_budget=budget, icon=icon,
            is_system=is_system, parent_id=parent_id,
            is_excluded_from_cashflow=is_excluded, rollover_enabled=rollover,
            is_hidden_from_budgets=hidden,
            target_type=kind, target_amount=target, target_date=due, note=note,
        ))


#: A TARGET ON EVERY KIND, ONE OF EACH OF THE SIX, so the target column proves it reads the amount
#: THROUGH the kind rather than subtracting it from a balance. A seventh row is left deliberately
#: without one, so the em-dash and "no target yet" are on the screen too.
#:
#: `(target_type, target_amount, target_date, note)`. Only categories that HAVE an envelope are in
#: here — a target belongs where a budget is, and the API refuses one anywhere else.
#: The envelopes put aside on the Budgets screen (her V5). Screen-local and NOT `is_archived`:
#: they are gone from every figure and filter THERE, while the category stays choosable everywhere
#: else — a late invoice against a finished wedding still has somewhere to go.
_PUT_ASIDE: frozenset[str] = frozenset({"cat_wedding", "cat_moving"})
#: (category, month it ended, given, bookings as (day, payee, amount)): her case, over, not empty.
_PUT_ASIDE_SPENT: tuple[tuple[str, int, float, tuple[tuple[int, str, float], ...]], ...] = (
    ("cat_wedding", 5, 4200.0, ((6, "Wedding venue", 2450.0), (13, "Photographer", 1180.0),
                                (20, "Florist", 338.40))),
    ("cat_moving", 3, 1500.0, ((9, "Moving company", 1265.0), (16, "Hardware store", 147.75))),
)

def _targets(today: date) -> dict[str, tuple[str | None, float | None, date | None, str | None]]:
    """The Dutch household's targets; a dated one stays ahead of `today` (#2003)."""
    return {
        "cat_housing": ("monthly", 1420.0, None, "Direct debit around the 1st."),
        "cat_energy": ("monthly", 250.0, None, None),
        "cat_insurance": ("monthly", 210.0, None, "Health, contents, liability."),
        "cat_transport": ("weekly", 48.0, None, "Fuel and the train, together."),
        "cat_cash": ("weeklyRefill", 20.0, None, "Back up to 20 a week."),
        "cat_groceries": ("refill", 500.0, None, "Target raised in August."),
        "cat_dining": ("monthly", 180.0, None, None),
        "cat_travel": ("byDate", 1200.0, _month_anchor(today, -2), "A week in Lisbon."),
        "cat_education": ("yearly", 720.0, _month_anchor(today, -3), "The course fee, once a year."),
        "cat_health": ("balance", 5000.0, None, "Rainy-day buffer, no deadline."),
        "cat_other_entertainment": ("refill", 300.0, None, None),
        "cat_clothing": ("yearlySetAside", 600.0, None, "600 aside each year, whatever is in it."),
    }


def _seed_rules(session: Session, rules: list[tuple[str, str, str, int]] | None = None) -> None:
    rules = rules if rules is not None else [
        (r"(?i)albert.heijn|jumbo|lidl|aldi|dirk", "counterparty_name", "cat_groceries", 100),
        (r"(?i)hypotheek|mortgage", "description", "cat_housing", 110),
        (r"(?i)vattenfall|eneco|nuon|energie", "counterparty_name", "cat_energy", 100),
        (r"(?i)vitens|waternet|water", "counterparty_name", "cat_energy", 100),
        (r"(?i)ziggo|kpn|t-mobile|vodafone", "counterparty_name", "cat_telecom", 100),
        (r"(?i)zorgverzekering|cz|vgz|menzis|achmea", "counterparty_name", "cat_insurance", 100),
        (r"(?i)interpolis|centraal.beheer|aegon", "counterparty_name", "cat_insurance", 95),
        (r"(?i)netflix", "counterparty_name", "cat_subscriptions", 105),
        (r"(?i)spotify", "counterparty_name", "cat_subscriptions", 105),
        (r"(?i)disney", "counterparty_name", "cat_subscriptions", 105),
        (r"(?i)adobe", "counterparty_name", "cat_subscriptions", 105),
        (r"(?i)shell|bp|esso|total|tankstation", "counterparty_name", "cat_transport", 100),
        (r"(?i)ns reisproducten|ov.chip|connexxion|arriva", "counterparty_name", "cat_transport", 105),
        (r"(?i)uber.eats|thuisbezorgd|deliveroo|domino", "counterparty_name", "cat_dining", 100),
        (r"(?i)apotheek|pharmacy|etos|kruidvat", "counterparty_name", "cat_health", 100),
        (r"(?i)gym|fitness|sporten", "counterparty_name", "cat_health", 95),
        (r"(?i)acme.corp|werkgever|salaris", "counterparty_name", "cat_salary", 110),
        (r"(?i)freelance|project.invoice|zzp", "description", "cat_income_other", 105),
    ]
    for pattern, field, cat_id, priority in rules:
        session.add(Rule(
            pattern=pattern, match_field=field, category_id=cat_id,
            priority=priority, is_active=True,
        ))


#: The gym contract's time left on the day the demo is built: its cancel-by day, 30 days' notice
#: before the end, is then a month away, inside the window the notice warning shows in (#2003).
GYM_CONTRACT_LEFT = timedelta(days=60)


def _seed_subscription_profiles(
    session: Session,
    profiles: list[tuple[str, str, date, date | None, int, str]] | None = None,
) -> None:
    profiles = profiles if profiles is not None else [
        ("iban", "NL00ENTM0000000001", date(2022, 3, 1), None, 30, "monthly"),
        ("iban", "NL00ENTM0000000002", date(2021, 8, 15), None, 30, "monthly"),
        ("iban", "NL00ENTM0000000003", date(2023, 1, 10), None, 30, "monthly"),
        ("iban", "NL00SFTW0000000001", date(2023, 6, 1), None, 30, "monthly"),
        ("iban", "NL00FITN0000000001", date(2024, 1, 1), today_local() + GYM_CONTRACT_LEFT, 30, "monthly"),
    ]
    for key_kind, key_value, start, end, notice, cycle in profiles:
        session.add(SubscriptionProfile(
            key_kind=key_kind, key_value=key_value, start_date=start,
            contract_end_date=end, notice_period_days=notice,
            billing_cycle=cycle, status="active",
        ))


def _seed_exchange_rates(session: Session) -> None:
    today = today_local()
    for currency, per_eur in [
        ("USD", 1.085), ("GBP", 0.846), ("CHF", 0.963),
        ("JPY", 163.2), ("SEK", 11.28), ("NOK", 11.54), ("DKK", 7.46),
    ]:
        # The ECB publishes units per euro; the table holds EUR per unit, as `fx.refresh_rates`
        # turns a publication around (#1828).
        rate = 1.0 / per_eur
        session.add(ExchangeRate(
            currency=currency, rate=rate, source="demo",
            updated_at=now_utc(),
        ))
        # The same rate as today's publication (#1642): a visitor's install keeps its history as a
        # real one does, and a day before it takes the current rate, as `fx.rates_on` answers.
        session.add(ExchangeRateHistory(currency=currency, day=today, rate=rate, source="demo"))


def _demo_user_id(session: Session) -> int | None:
    """The demo user's id — flushing first, because until then it has none. None if there is none.

    THIS BUILDER HAS TWO CALLERS AND THEY DISAGREE ABOUT USERS, which is the whole reason this
    returns an option rather than an int:

      * `scripts/seed_demo_db.py` writes the FILE-backed demo — the one a visitor to the demo box
        actually opens. It adds the demo user before calling this, so there is an id.
      * `get_demo_sessionmaker` builds an EPHEMERAL in-memory copy and adds no user at all. Nothing
        in `app/` calls it; it is the fixture three test modules read the demo through.

    The flush is what turns the first case from None into an id: that session runs with
    `autoflush=False`, so the pending user has no autoincrement id until something asks. Hard-coding
    1 would work on a fresh database and quietly attach the demo's what-if to a stranger on any
    other.

    So a row that BELONGS to a user is seeded only where a user exists, and the caller says so at
    its own site rather than this raising. That is not a workaround: a user-scoped row in a database
    with no users would be the anomaly.
    """
    session.flush()
    user_id = session.query(AuthUser.id).order_by(AuthUser.id).limit(1).scalar()
    return int(user_id) if user_id is not None else None


def _seed_merchants(
    session: Session, merchants: list[tuple[str, str, str | None]] | None = None
) -> None:
    """The merchant register, keyed to the counterparties this demo actually books against.

    THREE SURFACES READ IT and all three were empty for every demo visitor: the merchant statistics
    in Settings, the logo beside a transaction row, and the categorisation engine, which consults
    this table before it consults a rule. A demo that shows the rule engine but not the register it
    reads first shows half the machine.

    ONLY NAMES THE DEMO REALLY BOOKS. An alias whose search string never occurs in the ledger is a
    row that proves nothing — the point is that a reader clicking a Shell transaction sees the
    register answer for it. Each of these appears 40 to 62 times in the seeded transactions.
    """
    merchants = merchants if merchants is not None else [
        ("Shell", "cat_transport", "https://www.shell.nl"),
        ("Aldi", "cat_groceries", "https://www.aldi.nl"),
        ("Thuisbezorgd", "cat_dining", "https://www.thuisbezorgd.nl"),
        ("Bol.com", "cat_shopping", "https://www.bol.com"),
        ("Coolblue", "cat_shopping", "https://www.coolblue.nl"),
        ("Netflix", "cat_subscriptions", "https://www.netflix.com"),
        ("Spotify", "cat_subscriptions", "https://www.spotify.com"),
        ("Vattenfall Energie", "cat_energy", "https://www.vattenfall.nl"),
    ]
    for index, (name, category_id, website) in enumerate(merchants, start=1):
        session.add(Merchant(
            id=index, clean_name=name, category_id=category_id,
            source="demo", website=website, osm_id=None,
            created_at=now_utc(), updated_at=now_utc(),
        ))
        # The alias is what the engine matches on, and it is the NORMALISED counterparty — lower
        # case, which is the form `search_string` carries everywhere else in this table.
        session.add(MerchantAlias(
            merchant_id=index, category_id=category_id,
            search_string=name.lower(), alias_type="name", source="demo",
            created_at=now_utc(),
        ))


def _seed_assistant(
    session: Session,
    today: date,
    exchanges: list[tuple[str, str, list[tuple[str, str]]]] | None = None,
    facts: list[str] | None = None,
) -> None:
    """Two conversations and two remembered facts, so the copilot is not a blank panel.

    THE LARGEST EMPTY SURFACE IN THE DEMO, measured 10 September 2026: the assistant is on the
    landing page's feature list and in the comparison table, and every visitor met it with no
    history, no memory and nothing to read. The engine itself needs a key the demo box does not
    hand out, so a live answer is not on offer — but the SHAPE of the feature is, and that is what
    a demo is for.

    THE ANSWERS ARE CONSISTENT WITH THE SEEDED LEDGER rather than invented, because a reader who
    checks one against the board and finds it wrong learns the wrong thing about the product. They
    are deliberately qualitative for the same reason: a figure quoted here would go stale the day
    the seed's arithmetic moves, and nothing would fail.
    """
    exchanges = exchanges if exchanges is not None else [
        (
            "demo-conv-subscriptions",
            "What am I paying every month without noticing?",
            [
                ("user", "What am I paying every month without noticing?"),
                (
                    "assistant",
                    "Six charges repeat every month on this ledger: Netflix, Spotify, Disney+, "
                    "Adobe Creative Cloud, the gym and your health insurance. The first four sit "
                    "in Subscriptions and the other two in Fixed costs, which is why the "
                    "Subscriptions card shows a smaller figure than the recurring total. Open "
                    "Recurring on the dashboard to see them beside each other.",
                ),
            ],
        ),
        (
            "demo-conv-holiday",
            "Can I afford the holiday in August?",
            [
                ("user", "Can I afford the holiday in August?"),
                (
                    "assistant",
                    "The Holiday envelope carries a target and has been funded every month, so the "
                    "question is really whether the rest of August still balances once you spend "
                    "it. Ready to assign is the figure to watch: while it stays at or above zero "
                    "every euro already has a job and the holiday is one of them.",
                ),
                ("user", "And if I move some of it to Groceries?"),
                (
                    "assistant",
                    "Moving money between envelopes never changes what is on your accounts, only "
                    "which envelope may spend it. Use Move money on the Holiday envelope; the "
                    "amount comes pre-filled and the move is recorded on both envelopes, so you "
                    "can read back later where it went.",
                ),
            ],
        ),
    ]
    for conversation_id, title, messages in exchanges:
        started = datetime(today.year, today.month, 1) - timedelta(days=9)
        session.add(AssistantConversation(
            id=conversation_id, title=title, created_at=started, updated_at=started,
        ))
        for index, (role, content) in enumerate(messages):
            session.add(AssistantMessage(
                id=f"{conversation_id}-{index}",
                conversation_id=conversation_id,
                role=role,
                content=content,
                # `source` marks which engine answered; a seeded answer was answered by nothing,
                # and saying "local" would claim a run that never happened.
                source="demo" if role == "assistant" else None,
                actions=None,
                answer=None,
                created_at=started + timedelta(minutes=index),
            ))

    for index, fact in enumerate(facts if facts is not None else [
        "Pays the mortgage on the first working day of the month.",
        "Keeps the holiday envelope topped up rather than saving for a trip afterwards.",
    ]):
        session.add(AssistantMemory(
            id=f"demo-memory-{index}",
            content=fact,
            created_at=datetime(today.year, today.month, 1) - timedelta(days=30 + index),
        ))


def _seed_budget_envelopes(
    session: Session,
    today: date,
    envelope_cats: list[tuple[str, float]] | None = None,
    seed: int = _SEED + 777,
) -> None:
    rng_env = random.Random(seed)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
    # EVERY ONE OF THESE MUST BE A BUDGETED PARENT. `ensure_month_envelopes` drops a category
    # whose parent already carries a budget (#907): its envelope would be written to the database
    # and then filtered out of the board.
    envelope_cats = envelope_cats if envelope_cats is not None else [
        ("cat_groceries", 480.0),
        ("cat_dining", 200.0),
        ("cat_transport", 220.0),
        ("cat_entertainment", 235.0),
        ("cat_clothing", 100.0),
        ("cat_travel", 250.0),
    ]
    for m in range(6, -1, -1):
        anchor = _month_anchor(today, m)
        mk = anchor.strftime("%Y-%m")
        is_open = m == 0
        for cat_id, budget in envelope_cats:
            spent = round(budget * rng_env.uniform(0.55, 1.12), 2) if m > 0 else round(budget * rng_env.uniform(0.2, 0.65), 2)
            rollover_in = round(rng_env.uniform(0, 25), 2) if m < 6 else 0.0
            closing = round(budget + rollover_in - spent, 2)
            eid = f"demo-env-{mk}-{cat_id}"
            session.add(BudgetEnvelope(
                id=eid, month_key=mk, category_id=cat_id,
                opening_balance=0.0, budgeted_amount=budget,
                spent_amount=spent, rollover_in=rollover_in,
                rollover_out=0.0,
                closing_balance=closing if not is_open else 0.0,
                status="open" if is_open else "closed",
            ))
            n_post = rng_env.randint(1, 3) if m > 0 else 1
            for p in range(n_post):
                session.add(BudgetEnvelopePosting(
                    id=f"demo-post-{mk}-{cat_id}-{p}",
                    envelope_id=eid,
                    posting_type="allocate" if p == 0 else "spend",
                    amount=budget if p == 0 else -round(spent / n_post, 2),
                    source_type="system", source_id=None,
                    posted_at=datetime(anchor.year, anchor.month, 1),
                ))

    _seed_put_aside_envelopes(session, today)


def _seed_put_aside_envelopes(session: Session, today: date) -> None:
    """The two envelopes put aside (her V5), and the balance each one kept.

    WHAT THIS HAS TO PRODUCE is one line on the Budgets screen — *Show 2 hidden envelopes*, the
    sentence saying their balance is kept, and *Bring back* on each — with a real balance beside
    each name: `hidden_envelopes()` walks on from a category's rows, and one with none shows nothing.

    EVERY ROW IS CLOSED AND EVERY ROW IS IN THE PAST, like every past month this seeds, and that is
    a correctness requirement rather than a style. A close takes a put-aside envelope's row with
    the rest of its month (#1659), so a closed month holds no open one. Seeded OPEN, the row would
    be a past month left open that the automatic close on each boot does not reach back to, and
    `close_month` would refuse every month after it. No current-month row is made: a category put
    aside gets no new money.
    """
    for cat_id, months_ago, budget, bookings in _PUT_ASIDE_SPENT:
        spent = round(sum(price for _day, _party, price in bookings), 2)
        anchor = _month_anchor(today, months_ago)
        mk = anchor.strftime("%Y-%m")
        eid = f"demo-env-{mk}-{cat_id}"
        session.add(BudgetEnvelope(
            id=eid, month_key=mk, category_id=cat_id,
            opening_balance=0.0, budgeted_amount=budget,
            spent_amount=spent, rollover_in=0.0, rollover_out=0.0,
            closing_balance=round(budget - spent, 2),
            status="closed",
        ))
        session.add(BudgetEnvelopePosting(
            id=f"demo-post-{mk}-{cat_id}-0",
            envelope_id=eid,
            posting_type="allocate",
            amount=budget,
            source_type="system", source_id=None,
            posted_at=datetime(anchor.year, anchor.month, 1),
        ))


def _book_put_aside(
    session: Session, months_ago: int, anchor: date, currency: str,
    checking: tuple[str, str, str], savings: tuple[str, str, str],
) -> float:
    """The envelopes put aside that ended ``months_ago``: paid from checking with what savings held
    for them (each account as id, name, IBAN); what savings gave. The walk reads these (#2117)."""
    paid = 0.0
    for cat_id, ended, _given, bookings in _PUT_ASIDE_SPENT:
        if ended != months_ago:
            continue
        total = round(sum(price for _day, _party, price in bookings), 2)
        day = _clamp_day(anchor, bookings[0][0])
        out_leg = Transaction(
            id=f"demo-put-aside-{cat_id}-from", account_id=savings[0], booking_date=day, amount=-total,
            currency=currency, counterparty_name=checking[1], counterparty_iban=checking[2],
            description="Transfer", category_id=CAT_INTERNAL, is_internal_transfer=True,
        )
        in_leg = Transaction(
            id=f"demo-put-aside-{cat_id}-into", account_id=checking[0], booking_date=day, amount=total,
            currency=currency, counterparty_name=savings[1], counterparty_iban=savings[2],
            description="Transfer", category_id=CAT_INTERNAL, is_internal_transfer=True,
            matched_transfer_id=out_leg.id,
        )
        out_leg.matched_transfer_id = in_leg.id
        session.add_all([out_leg, in_leg])
        session.add_all(
            Transaction(
                id=f"demo-put-aside-{cat_id}-{index}", account_id=checking[0],
                booking_date=_clamp_day(anchor, pay_day), amount=-price, currency=currency,
                counterparty_name=party, description=party, category_id=cat_id,
            )
            for index, (pay_day, party, price) in enumerate(bookings)
        )
        paid += total
    return paid


def _month_anchor(today: date, months_ago: int) -> date:
    total = today.year * 12 + (today.month - 1) - months_ago
    year, month = divmod(total, 12)
    return date(year, month + 1, 1)


def _clamp_day(anchor: date, day: int) -> date:
    next_month = _month_anchor(anchor, -1)
    last_day = (next_month - timedelta(days=1)).day
    return anchor.replace(day=min(day, last_day))


def _take_back_ahead(session: Session, today: date) -> dict[str | None, float]:
    """Take the pending rows after `today` out of `session`, each pair whole, and return what they
    moved each account by (#1927): some twenty places book a row and move a balance, and one place
    takes back what lies ahead. A purchase on PayPal waits with the bank's payment for it."""
    rows = [obj for obj in session.new if isinstance(obj, Transaction)]
    ahead = {row.id for row in rows if row.booking_date > today}
    gone = ahead | {row.matched_transfer_id for row in rows if row.id in ahead} | {
        row.id for row in rows if row.matched_transfer_id in ahead
    }
    moved: dict[str | None, float] = {}
    for row in rows:
        if row.id in gone:
            moved[row.account_id] = moved.get(row.account_id, 0.0) + row.amount
            session.expunge(row)
    return moved


def _seed_report_products(session: Session, today: date) -> None:
    """The report builder with something in it — templates, their versions, runs, archive, a schedule.

    TWO TEMPLATES RATHER THAN ONE, because a single row cannot show that templates are a LIST you
    choose from. The first carries two versions so the version picker has a second entry — the
    feature is "your template changed and the old one is still there", and one version cannot say
    it. `config_json` is the same shape the renderer resolves (`layout` + `widgets` with a
    `datasource`), not a plausible-looking dictionary: a fixture in a shape nobody sends is not a
    fixture.

    THE ARCHIVE ROWS NAME FILES THIS FUNCTION DOES NOT WRITE. A data seeder that touches the disk
    is a data seeder with a side effect, and `scripts/seed_demo_db.py` already owns the filesystem
    half of seeding. It writes the bytes; this writes the rows, and the two agree on the names
    through `DEMO_ARCHIVE_FILES`.
    """
    user_id = _demo_user_id(session)
    if user_id is None:
        return

    monthly_config: dict[str, Any] = {
        "layout": [
            {"widgetId": "w_cat", "x": 0, "y": 0, "w": 12, "h": 5},
            {"widgetId": "w_net", "x": 0, "y": 5, "w": 6, "h": 4},
        ],
        "widgets": [
            {
                "id": "w_cat",
                "type": "table",
                "datasource": {
                    "key": "cashflow_by_category",
                    "dimensions": ["category"],
                    "metrics": ["income", "expense", "net"],
                    "filters": {},
                },
                "style": {"title": "Where the month went"},
            },
            {
                "id": "w_net",
                "type": "kpi",
                "datasource": {
                    "key": "cashflow_by_category",
                    "dimensions": [],
                    "metrics": ["net"],
                    "filters": {},
                },
                "style": {"title": "Net for the month"},
            },
        ],
    }
    year_config: dict[str, Any] = {
        "layout": [{"widgetId": "w_year", "x": 0, "y": 0, "w": 12, "h": 6}],
        "widgets": [
            {
                "id": "w_year",
                "type": "table",
                "datasource": {
                    "key": "cashflow_by_category",
                    "dimensions": ["category"],
                    "metrics": ["expense"],
                    "filters": {},
                },
                "style": {"title": "A year of spending"},
            }
        ],
    }

    session.add(ReportTemplate(
        id="demo-tpl-monthly", user_id=user_id, name="Monthly overview",
        description="Where the month went, and what was left of it.",
        category="cashflow", config_json=monthly_config, is_system=False, is_favorite=True,
    ))
    session.add(ReportTemplate(
        id="demo-tpl-year", user_id=user_id, name="Year in review",
        description="Twelve months of spending, by category.",
        category="annual", config_json=year_config, is_system=False, is_favorite=False,
    ))

    # The first version is the template as it started; the second is the template as it is. The
    # picker needs both or it is a control with one option.
    first_pass = {
        "layout": [{"widgetId": "w_cat", "x": 0, "y": 0, "w": 12, "h": 5}],
        "widgets": monthly_config["widgets"][:1],
    }
    session.add(ReportTemplateVersion(
        id="demo-tplv-monthly-1", template_id="demo-tpl-monthly", version_no=1,
        config_json=first_pass, created_by_user_id=user_id,
        created_at=datetime.combine(_month_anchor(today, 3), datetime.min.time()),
    ))
    session.add(ReportTemplateVersion(
        id="demo-tplv-monthly-2", template_id="demo-tpl-monthly", version_no=2,
        config_json=monthly_config, created_by_user_id=user_id,
        created_at=datetime.combine(_month_anchor(today, 1), datetime.min.time()),
    ))
    session.add(ReportTemplateVersion(
        id="demo-tplv-year-1", template_id="demo-tpl-year", version_no=1,
        config_json=year_config, created_by_user_id=user_id,
        created_at=datetime.combine(_month_anchor(today, 2), datetime.min.time()),
    ))

    for months_back in (1, 2):
        anchor = _month_anchor(today, months_back)
        session.add(ReportRun(
            id=f"demo-run-{anchor:%Y%m}", template_id="demo-tpl-monthly",
            params_json={"period": {"from": anchor.isoformat(),
                                    "to": _month_anchor(today, months_back - 1).isoformat()}},
            output_json={"widgets": [{"id": "w_cat", "rows": 9}, {"id": "w_net", "value": 412.55}]},
            generated_at=datetime.combine(_month_anchor(today, months_back - 1), datetime.min.time()),
        ))

    archive_dir = get_settings().REPORT_ARCHIVE_DIR
    for months_back, title in DEMO_ARCHIVE_FILES:
        anchor = _month_anchor(today, months_back)
        sent_on = _month_anchor(today, months_back - 1)
        filename = f"monthly-overview-{anchor:%Y%m}-demo.pdf"
        # THE REGISTER'S FOUR COLUMNS (her section 16): the window the print covered, its size in
        # pages, and the report it came from — so the archive shows a visitor values, not dashes.
        session.add(ReportArchive(
            id=f"demo-arc-{anchor:%Y%m}", user_id=user_id, filename=filename,
            title=title, storage_path=str(archive_dir / filename),
            created_at=datetime.combine(sent_on, datetime.min.time()),
            period_from=anchor, period_to=sent_on - timedelta(days=1), pages=3,
            template_id="demo-tpl-monthly",
        ))
        # AND THE SEND THAT MADE IT (her section 24): each monthly print was mailed on the first
        # of the month after, so the schedule's history has a row per print with `Bekijken`.
        session.add(ReportSubscriptionDispatch(
            id=f"demo-disp-{anchor:%Y%m}", subscription_id="demo-sub-monthly",
            sent_at=datetime.combine(sent_on, datetime.min.time().replace(hour=6)),
            period_from=anchor, period_to=sent_on - timedelta(days=1),
            archive_id=f"demo-arc-{anchor:%Y%m}",
            recipients="demo@example.invalid, partner@example.invalid", status="sent", error=None,
        ))

    session.add(ReportSubscription(
        id="demo-sub-monthly", user_id=user_id, name="Monthly overview by email",
        recipient_email="demo@example.invalid", report_format="pdf",
        template_id="demo-tpl-monthly", period_strategy="previous_month",
    ))
    # TWO ADDRESSES ON THE LIST, each removable (section 24) — the first is the one the column
    # above still carries for code that predates the table.
    for index, email in enumerate(("demo@example.invalid", "partner@example.invalid")):
        session.add(ReportSubscriptionRecipient(
            id=f"demo-recipient-{index + 1}", subscription_id="demo-sub-monthly", email=email,
        ))


#: `(months_back, title)` for each archived report. `scripts/seed_demo_db.py` writes a file per
#: entry and `_seed_report_products` writes the row, so the two cannot disagree about how many
#: there are. The filename is derived from the month in both places, identically.
DEMO_ARCHIVE_FILES: tuple[tuple[int, str], ...] = (
    (1, "Monthly overview"),
    (2, "Monthly overview"),
    (3, "Monthly overview"),
)


def _seed_learning(
    session: Session,
    today: date,
    learned: list[tuple[str, str, str, int]] | None = None,
    held: tuple[tuple[str, str | None, str, str, str | None, float, int, int, float, float], ...] = _HELD,
) -> None:
    """How Balance learns, with a history to show — the policy, its decisions, corrections, training.

    FIVE TABLES BEHIND THREE BUILT SURFACES: the explanation drawer on a transaction, the
    governance page's policy card, and the training history. All three read from rows that no demo
    ever had, so all three showed a reader an empty state that looks exactly like a feature that
    does nothing.

    THE DECISIONS ARE ATTACHED TO REAL TRANSACTIONS, not to invented ids: a decision whose
    `transaction_id` matches nothing is a row the drawer can never reach, which is a full table and
    an empty screen at the same time. The ones chosen are the recurring counterparties the rules
    already name, so the explanation a reader opens agrees with the category they can see.
    """
    policy_id = "demo-policy-v1"
    session.add(CategorizationPolicyVersion(
        # THE ENGINE'S OWN ORDER AND THRESHOLDS, imported rather than typed: a fixture the product
        # would not produce is a different product.
        id=policy_id, version_label=DEFAULT_POLICY_LABEL,
        stage_order_json=list(DEFAULT_STAGE_ORDER),
        thresholds_json=dict(DEFAULT_THRESHOLDS),
        is_active=True,
        created_at=datetime.combine(_month_anchor(today, 4), datetime.min.time()),
        activated_at=datetime.combine(_month_anchor(today, 4), datetime.min.time()),
    ))

    # The counterparties the demo's own rules key on, so a decision explains a category the reader
    # can actually see on the row it belongs to. Each key is the one the engine looks the row up
    # under (#1828), never written by hand.
    learned = learned if learned is not None else [
        (kind, key, cat_id, hits)
        for kind, raw, cat_id, hits in (
            ("iban", _GROCERS[0][1], "cat_groceries", 34),
            ("name", "Albert Heijn", "cat_groceries", 61),
            ("name", "Spotify", "cat_subscriptions", 40),
            ("name", "Shell", "cat_transport", 22),
            ("name", "NS Reisproducten", "cat_transport", 17),
            ("name", "Bol.com", "cat_shopping", 9),
        )
        if (key := normalize_iban(raw) if kind == "iban" else normalize_name(raw)) is not None
    ]
    for kind, value, cat_id, hits in learned:
        session.add(CategoryMemory(
            key_kind=kind, key_value=value, category_id=cat_id, hit_count=hits,
            last_seen=now_utc(),
        ))

    txns = (
        session.query(Transaction)
        # Filed rows only, by steps that file; the model never does (#1982). Held rows: below (#1588).
        .filter(Transaction.category_id.isnot(None), Transaction.category_id != CAT_UNCATEGORIZED)
        .order_by(Transaction.booking_date.desc())
        .limit(12)
        .all()
    )
    for i, txn in enumerate(txns):
        stage, confidence = (STAGE_MEMORY, 0.94) if i % 3 else (STAGE_DICTIONARY, 0.90)
        session.add(CategorizationDecision(
            id=f"demo-catdec-{i:02d}", transaction_id=txn.id, policy_version_id=policy_id,
            stage_name=stage, chosen_category_id=txn.category_id, confidence=confidence,
            explanation_json={
                "stage": stage,
                "matched_on": "counterparty name",
                "hits": 61 if stage == "memory" else None,
            },
            decided_at=now_utc(),
        ))

    # THE ENGINE'S ANSWER FOR EACH ROW IT HELD BACK (#1588), from the table the rows came from: the
    # question screen offers it first, and the decision says why the row was not filed. The
    # person's rows have no answer: the fallback decided them, as it would on a real install.
    for party, _iban, _text, stage, answer, confidence, *_rest in held:
        waiting = (
            session.query(Transaction)
            .filter(Transaction.counterparty_name == party, Transaction.category_id == CAT_UNCATEGORIZED)
            .all()
        )
        for txn in waiting:
            session.add(CategorizationDecision(
                id=f"demo-catdec-{txn.id}", transaction_id=txn.id, policy_version_id=policy_id,
                stage_name=stage, chosen_category_id=answer or CAT_UNCATEGORIZED,
                confidence=confidence,
                explanation_json={"stage": stage, "held": HELD_OUTSIDE_CUT if answer else None},
                decided_at=now_utc(),
            ))

    # Two corrections a reader made, one already folded back into the engine and one still waiting.
    # Both states exist on the real screen and a demo showing only one teaches half the feature.
    for i, (txn, status) in enumerate(zip(txns[:2], ("approved", "pending"), strict=False)):
        session.add(CategorizationFeedback(
            id=f"demo-catfb-{i}", transaction_id=txn.id,
            previous_category_id="cat_uncategorized", corrected_category_id=txn.category_id,
            feedback_source="user_override", status=status,
            reviewed_at=now_utc() if status == "approved" else None,
        ))

    for i, (months_back, size, accuracy) in enumerate(((3, 1840, 0.881), (1, 2310, 0.904))):
        started = datetime.combine(_month_anchor(today, months_back), datetime.min.time())
        session.add(ModelTrainingRun(
            id=f"demo-train-{i}", model_name="counterparty-classifier", model_version=f"1.{i + 2}.0",
            dataset_size=size,
            metrics_json={"accuracy": accuracy, "macro_f1": round(accuracy - 0.03, 3)},
            # `completed`, not `succeeded`: the check constraint names running/failed/completed.
            status="completed", created_at=started,
            finished_at=started + timedelta(minutes=7),
        ))


def _seed_balance_adjustments(
    session: Session,
    today: date,
    adjustments: tuple[tuple[str, int, float, float, str], ...] | None = None,
) -> None:
    """Two counted balances, so the account's timeline has the correction it records.

    A manual account is a STATED balance rather than the sum of its rows, and when a reader counts
    it and it disagrees, the difference is written here.
    """
    for account_id, months_back, old, new, reason in adjustments if adjustments is not None else (
        (_SAVINGS_ID, 2, 6180.0, 6205.40, "Interest posted after the last sync."),
        (_EMERGENCY_ID, 5, 4000.0, 4250.0, "Counted against the bank's own statement."),
    ):
        session.add(AccountBalanceAdjustment(
            account_id=account_id, old_balance=old, new_balance=new,
            delta=round(new - old, 2), reason=reason,
            created_at=datetime.combine(_month_anchor(today, months_back), datetime.min.time()),
        ))


def _seed_import_runs(session: Session, today: date, account_id: str = _SAVINGS_ID) -> None:
    """One statement import in the history (#1041), so the runs list has a row.

    The savings account is hand-kept, and its rows for one month three months back are the ones a
    reader would have imported from the bank's CSV rather than typed. The run is stamped on exactly
    those rows, so undoing it from the app would hide them and nothing else.
    """
    anchor = _month_anchor(today, 3)
    end = _month_anchor(today, 2)
    rows = list(
        session.execute(
            select(Transaction).where(
                Transaction.account_id == account_id,
                Transaction.booking_date >= anchor,
                Transaction.booking_date < end,
            )
        ).scalars()
    )
    if not rows:
        return
    run = ImportRun(
        id=f"demo-import-{anchor:%Y%m}",
        created_at=datetime.combine(end, datetime.min.time()),
        filename=f"savings-{anchor:%Y-%m}.csv",
        account_id=account_id,
        source_format="csv",
        imported=len(rows),
    )
    session.add(run)
    for row in rows:
        row.import_run_id = run.id


def _seed_notification_channels(session: Session) -> None:
    """Two Apprise channels, one live and one switched off, so the list shows both states.

    THE TARGET IS ENCRYPTED THE WAY THE ENDPOINT ENCRYPTS IT, through the same helper, because a
    row written past that helper is a row the settings screen cannot read back — it would decrypt
    to nothing and the channel would show as broken. The URLs are `example.invalid`, which is
    reserved by RFC 2606 and can never resolve, so nothing the demo does can reach a real inbox.
    """
    from app.services.notification_channels import encrypt_channel_target

    session.add(NotificationChannel(
        name="Household Slack", channel_type="apprise",
        target_encrypted=encrypt_channel_target("slack://demo/demo/demo@example.invalid"),
        triggers="budget_exceeded,low_balance", is_active=True,
    ))
    session.add(NotificationChannel(
        name="Monthly report by email", channel_type="apprise",
        target_encrypted=encrypt_channel_target("mailto://demo@example.invalid"),
        triggers="monthly_report", is_active=False,
    ))


def _build_dataset(session: Session) -> None:  # noqa: C901
    rng = random.Random(_SEED)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
    today = today_local()

    # THE BASE CURRENCY, STATED (#1851), as the American household does (`demo_household_us._SETTINGS`).
    # The country is left unset: a Dutch demo that never chose one writes in its reader's notation.
    session.add(AppSetting(key=BASE_CURRENCY_KEY, value="EUR"))
    _seed_categories(session)
    _seed_rules(session)
    _seed_subscription_profiles(session)
    _seed_exchange_rates(session)
    _seed_budget_envelopes(session, today)

    session.add(NetWorthMilestone(date=date(2024, 1, 1), label="Eerste 10.000 euro vermogen", icon="trophy"))  # allow-dutch: the Dutch household's own milestone (#2159)
    session.add(NetWorthMilestone(date=date(2024, 9, 1), label="Extra afgelost op de hypotheek", icon="home"))  # allow-dutch: as above
    session.add(NetWorthMilestone(date=date(2025, 6, 1), label="Vakantiedoel bereikt", icon="plane"))  # allow-dutch: as above

    session.add(Account(
        id=_CHECKING_ID, iban=_CHECKING_IBAN, name=_CHECKING_NAME, balance=0.0, currency="EUR",
        last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind=None, savings_goal=None,
    ))
    session.add(Account(
        id=_VASTE_ID, iban=_VASTE_IBAN, name="Vaste lasten", balance=0.0, currency="EUR",
        last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind=None, savings_goal=None,
    ))
    session.add(Account(
        # A GOAL WITH A DATE THAT IS NOT REACHED YET (#1588): the pace on the goals card needs both.
        id=_SAVINGS_ID, iban=_SAVINGS_IBAN, name="Vakantiesparen", balance=0.0, currency="EUR",
        last_synced=None, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="savings", savings_goal=18000.0,
        savings_target_date=_month_anchor(today, -12),
    ))
    session.add(Account(
        # What a closed month leaves on the checking account comes here (`_CHECKING_FLOOR`), so its
        # goal is one the sweep has not reached yet rather than one it passed four times over.
        id=_EMERGENCY_ID, iban=_EMERGENCY_IBAN, name="Noodbuffer", balance=0.0, currency="EUR",
        last_synced=None, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="savings", savings_goal=50000.0,
    ))
    session.add(Account(
        # Broker, no goal (#416): a goal ring on a self-moving value reports the market. Not named
        # "Investments": broker CASH is not the holdings feature.
        id=_INVEST_ID, iban=_INVEST_IBAN, name="Broker", balance=0.0, currency="EUR",
        last_synced=None, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="broker", savings_goal=None,
    ))

    session.add(Account(
        # ANSWERED, deliberately: the demo's story is the settled flow — purchases on the card,
        # one monthly payment that the matcher pairs, and money that leaves the household once.
        id=_CARD_ID, iban=_CARD_IBAN, name="Platinum Card", balance=0.0, currency="EUR",
        last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind="card", account_kind_source="bank", settlement_iban=_ISSUER_IBAN,
    ))

    car_loan = Account(
        # A LOAN ACCOUNT, THE FIFTH KIND (#1021), so a visitor reaches the debt card (#1360). Kept
        # by hand and typed as money owed, the way the account form asks for it (#1332).
        id="demo-account-car-loan", iban="NL32DEMO0000000777", name="Autolening", balance=-9400.0,
        currency="EUR", last_synced=None, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="debt", balance_source="user", savings_goal=None,
    )
    session.add(car_loan)

    session.add(Account(
        # A PAYMENT SERVICE, THE SIXTH KIND (#1395), so a visitor reaches the link between a PayPal
        # purchase and the bank's payment for it (#1535). LINKED, because only a linked service
        # proves a payment; typed by the reader,
        # because the kind is chosen on the account's card. Its balance is zero, as a payment
        # service's is on an ordinary day: every purchase is paid from the checking account.
        id=_PAYPAL_ID, iban=_PAYPAL_UID, name="PayPal", balance=0.0, currency="EUR",
        last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind=PAYMENT_SERVICE_KIND, account_kind_source="user",
        balance_source="provider", savings_goal=None,
    ))

    wallet = CryptoWallet(
        id="demo-wallet-btc", label="Cold wallet", blockchain="BTC",
        address="bc1qdemo000000000000000000000000000000demo",
        balance_native=0.15, balance_eur=8150.0, is_active=True,
        last_synced_at=now_utc().replace(tzinfo=None),
    )
    session.add(wallet)

    # A house next to its mortgage: the pair the net-worth legs, the statement and the
    # assets tab exist for — and the reason the KPI's ± line is a figure here, not a door.
    house = ManualAsset(
        id="demo-asset-house", name="Woning", kind="property",
        current_value=385000.0, currency="EUR", is_active=True,
        last_valued=now_utc().replace(tzinfo=None),
    )
    car = ManualAsset(
        id="demo-asset-car", name="Auto", kind="vehicle",
        current_value=11200.0, currency="EUR", is_active=True,
        last_valued=now_utc().replace(tzinfo=None),
    )
    mortgage = ManualAsset(
        id="demo-liability-mortgage", name="Hypotheek", kind="mortgage",
        current_value=243500.0, currency="EUR", is_active=True,
        last_valued=now_utc().replace(tzinfo=None),
    )
    session.add_all([house, car, mortgage])
    # THE VALUE IT CAME IN WITH, THEN THE YEARLY LETTERS (#1588). Every net-worth moment counts the
    # house at the valuation in force that day, and the demo opens months before the first letter.
    woz = [(_month_anchor(today, _MONTHS - 1), 340000.0)] + [
        (date(today.year - years_ago, 1, 1), value)
        for years_ago, value in ((2, 352000.0), (1, 368000.0), (0, 385000.0))
    ]
    for idx, (as_of, value) in enumerate(woz):
        session.add(ManualAssetValuation(
            id=f"demo-woz-{idx}", asset_id=house.id,
            as_of=as_of, value=value, source="manual",
            created_at=now_utc().replace(tzinfo=None),
        ))
    session.add(ManualAssetValuation(
        id="demo-mortgage-stand", asset_id="demo-liability-mortgage",
        as_of=_clamp_day(today, 1), value=243500.0, source="manual",
        created_at=now_utc().replace(tzinfo=None),
    ))

    etf = Investment(
        id=_INV_ETF_ID, name="Vanguard FTSE All-World ETF", kind="etf",
        quantity=112.0, current_value=15680.0, cost_basis=13240.0,
        currency="EUR", is_active=True, last_valued=now_utc(),
    )
    # A share, not a second bitcoin: the demo's coins are the wallet above, and a holding of kind
    # crypto beside it counted the same thing twice (#1221).
    stock = Investment(
        id=_INV_STOCK_ID, name="ASML Holding", kind="stock",
        quantity=7.0, current_value=4850.0, cost_basis=3600.0,
        currency="EUR", is_active=True, last_valued=now_utc(),
    )
    pension = Investment(
        id=_INV_PENSION_ID, name="Pensioen (ABP)", kind="fund",
        quantity=1.0, current_value=28400.0, cost_basis=22000.0,
        currency="EUR", is_active=True, last_valued=now_utc(),
    )
    session.add_all([etf, stock, pension])

    counter = 0

    def add_txn(**kwargs: object) -> Transaction:
        nonlocal counter
        counter += 1
        t = Transaction(id=f"demo-txn-{counter:05d}", **kwargs)
        session.add(t)
        return t

    card_outstanding = 0.0
    checking_balance = 5200.0
    vaste_balance = 3100.0
    savings_balance = 4800.0
    emergency_balance = 7200.0
    # Broker CASH, not holdings: the kind's whole ruling is that the tile shows only the money
    # standing ready (#416) — the portfolio itself lives in the Investment rows above.
    invest_balance = 5350.0
    # THE OPENING MOMENT (#1588): the demo's first day, at the balances it opens with. Without it
    # the days before the first month-end are calculated from what the rows and valuations know,
    # which is neither the wallet nor the mortgage. A moment holds the accounts here; the rest of
    # the live figure is added after the loop.
    snapshots: list[tuple[date, float]] = [(
        _month_anchor(today, _MONTHS - 1),
        checking_balance + vaste_balance + savings_balance + emergency_balance + invest_balance
        + car_loan.balance,
    )]
    # PayPal's own generator (#1535), so every figure the demo had before keeps its value: a draw
    # from `rng` inside the loop would shift every amount after it. The held rows (#1588) and the
    # card's purchase on the 2nd (#2033) have their own for the same reason.
    rng_paypal = random.Random(_SEED + 1395)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
    rng_held = random.Random(_SEED + 1588)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
    rng_card = random.Random(_SEED + 2033)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter

    for m in range(_MONTHS - 1, -1, -1):
        anchor = _month_anchor(today, m)

        # The card month: settle LAST month's outstanding on the 5th (both legs, paired as the
        # matcher pairs them), then this month's purchases from the 2nd: the card always owes (#2033).
        if card_outstanding > 0:
            settle = round(card_outstanding, 2)
            out_leg = add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, 5),
                amount=-settle, currency="EUR",
                counterparty_name="International Card Services",
                counterparty_iban=_ISSUER_IBAN,
                description="Card settlement", category_id=None,
                is_internal_transfer=True,
            )
            in_leg = add_txn(
                account_id=_CARD_ID,
                booking_date=_clamp_day(anchor, 5),
                amount=settle, currency="EUR",
                counterparty_name="Betaling ontvangen",
                description="Card settlement", category_id=None,
                is_internal_transfer=True,
            )
            out_leg.matched_transfer_id = in_leg.id
            in_leg.matched_transfer_id = out_leg.id
            checking_balance -= settle
            card_outstanding = 0.0
        early = round(rng_card.uniform(20.0, 90.0), 2)
        session.add(Transaction(
            id=f"demo-card-{anchor:%Y%m}", account_id=_CARD_ID, booking_date=_clamp_day(anchor, 2),
            amount=-early, currency="EUR", counterparty_name="Zalando",
            description="Card purchase", category_id="cat_shopping",
        ))
        card_outstanding += early
        for day, merchant, low, high in (
            (9, "Bol.com", 35.0, 120.0),
            (16, "Shell", 45.0, 85.0),
            (23, "Coolblue", 25.0, 240.0),
        ):
            spend = round(rng.uniform(low, high), 2)
            add_txn(
                account_id=_CARD_ID,
                booking_date=_clamp_day(anchor, day),
                amount=-spend, currency="EUR",
                counterparty_name=merchant,
                description="Card purchase", category_id="cat_shopping",
            )
            card_outstanding += spend

        # Salary, on the first, so the running month has its income from its first day on (#2198)
        salary = round(3850 + rng.uniform(-60, 80), 2)
        add_txn(
            account_id=_CHECKING_ID,
            booking_date=_clamp_day(anchor, 1),
            amount=salary, currency="EUR",
            counterparty_name="Acme Corp B.V.",
            counterparty_iban=_EMPLOYER_IBAN,
            description="Salaris",  # allow-dutch: the demo bank's own words
            category_id=CAT_SALARY,
            tags=["income", "salary"],
        )
        checking_balance += salary

        # Freelance (a 70% chance)
        if rng.random() < 0.7:
            side = round(rng.uniform(350, 1100), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, rng.randint(5, 20)),
                amount=side, currency="EUR",
                counterparty_name="Freelance Client B.V.",
                counterparty_iban=_FREELANCE_IBAN,
                description="Project invoice",
                category_id="cat_income_other",
                tags=["income", "freelance"],
            )
            checking_balance += side

        # Top-up of the fixed-costs account (internal), sized to the bills it pays (#1588).
        vaste_topup = 1900.0
        date_topup = _clamp_day(anchor, 25)
        out_vl = add_txn(
            account_id=_CHECKING_ID, booking_date=date_topup,
            amount=-vaste_topup, currency="EUR",
            counterparty_name="Vaste lasten", counterparty_iban=_VASTE_IBAN,
            description="Fixed-costs top-up",
            category_id=CAT_INTERNAL, is_internal_transfer=True,
        )
        in_vl = add_txn(
            account_id=_VASTE_ID, booking_date=date_topup,
            amount=vaste_topup, currency="EUR",
            counterparty_name=_CHECKING_NAME, counterparty_iban=_CHECKING_IBAN,
            description="Overboeking ontvangen",  # allow-dutch: as above
            category_id=CAT_INTERNAL, is_internal_transfer=True,
        )
        out_vl.matched_transfer_id = in_vl.id
        in_vl.matched_transfer_id = out_vl.id
        checking_balance -= vaste_topup
        vaste_balance += vaste_topup

        # Fixed costs (from the Fixed Costs account)
        for idx_f, (name, iban, amount, cat_id, desc) in enumerate(_FIXED):
            jitter = round(rng.uniform(-8, 8), 2)
            paid = round(amount + jitter, 2)
            add_txn(
                account_id=_VASTE_ID,
                booking_date=_clamp_day(anchor, 1 + idx_f),
                amount=paid, currency="EUR",
                counterparty_name=name, counterparty_iban=iban,
                description=desc, category_id=cat_id,
            )
            vaste_balance += paid

        # Subscriptions (`is_subscription=True`)
        for sub_name, sub_iban, sub_amount in _SUBSCRIPTIONS:
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, 8),
                amount=sub_amount, currency="EUR",
                counterparty_name=sub_name, counterparty_iban=sub_iban,
                description="Subscription", category_id="cat_subscriptions",
                is_subscription=True,
            )
            checking_balance += sub_amount

        # Groceries (4-5x per month)
        for week in range(rng.randint(4, 5)):
            name, iban = rng.choice(_GROCERS)
            amount = round(-rng.uniform(35, 110), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, 2 + week * 6 + rng.randint(0, 3)),
                amount=amount, currency="EUR",
                counterparty_name=name, counterparty_iban=iban,
                description="Boodschappen", category_id="cat_groceries",  # allow-dutch: as above
            )
            checking_balance += amount

        # Food & drinks
        for _ in range(rng.randint(3, 6)):
            name, iban = rng.choice(_DINING)
            amount = round(-rng.uniform(18, 75), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, rng.randint(4, 28)),
                amount=amount, currency="EUR",
                counterparty_name=name, counterparty_iban=iban,
                description="Food & drinks", category_id="cat_dining",
            )
            checking_balance += amount

        # Transport
        for _ in range(rng.randint(2, 4)):
            name, iban = rng.choice(_TRANSPORT)
            cat = "cat_transport"
            amount = round(-rng.uniform(15, 90), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, rng.randint(4, 27)),
                amount=amount, currency="EUR",
                counterparty_name=name, counterparty_iban=iban,
                description="Transport", category_id=cat,
            )
            checking_balance += amount

        # Pharmacy / health
        if rng.random() < 0.5:
            amount = round(-rng.uniform(8, 55), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, rng.randint(6, 25)),
                amount=amount, currency="EUR",
                counterparty_name=rng.choice(["Etos Apotheek", "Boots Pharmacy", "DA Drogist"]),
                counterparty_iban="NL00APTH0000000001",
                description="Pharmacy", category_id="cat_health",
            )
            checking_balance += amount

        # Clothing (a 40% chance)
        if rng.random() < 0.4:
            amount = round(-rng.uniform(25, 180), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, rng.randint(8, 25)),
                amount=amount, currency="EUR",
                counterparty_name=rng.choice(["Zara", "H&M", "Zalando", "Uniqlo"]),
                counterparty_iban="NL00KLDR0000000001",
                description="Clothing", category_id="cat_clothing",
                notes="Clothing purchase" if rng.random() < 0.3 else None,
            )
            checking_balance += amount

        # Holiday (peaks in summer and at Christmas)
        month_nr = anchor.month
        if month_nr in (6, 7, 8, 12):
            for _ in range(rng.randint(1, 3)):
                amount = round(-rng.uniform(80, 420), 2)
                add_txn(
                    account_id=_CHECKING_ID,
                    booking_date=_clamp_day(anchor, rng.randint(5, 25)),
                    amount=amount, currency="EUR",
                    counterparty_name=rng.choice(["Booking.com", "KLM", "Ryanair", "Airbnb", "TUI"]),
                    counterparty_iban="NL00VAKN0000000001",
                    description="Holiday", category_id="cat_travel",
                    tags=["holiday"],
                )
                checking_balance += amount

        # Education (a 20% chance)
        if rng.random() < 0.2:
            amount = round(-rng.uniform(29, 120), 2)
            add_txn(
                account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, rng.randint(5, 20)),
                amount=amount, currency="EUR",
                counterparty_name=rng.choice(["Udemy", "Coursera", "O'Reilly", "Pluralsight"]),
                counterparty_iban="NL00EDUC0000000001",
                description="Online course", category_id="cat_education",
            )
            checking_balance += amount

        # PayPal (#1395, #1535): a purchase or two a month over the last six months, the reach of
        # a payment service's feed rather than the bank's. The purchase on PayPal is the spend,
        # filed under the shop. The checking account's payment to PayPal a day to three later is
        # the money that paid for it: a transfer, linked ONE way to the purchase, the way the
        # matcher links it, so the purchase is counted once and keeps its category.
        if m < 6:
            for n in range(rng_paypal.randint(1, 2)):
                price = round(rng_paypal.uniform(9, 65), 2)
                bought = _clamp_day(anchor, rng_paypal.randint(3, 22))
                purchase = Transaction(
                    id=f"demo-paypal-{anchor:%Y%m}-{n}", account_id=_PAYPAL_ID,
                    booking_date=bought, amount=-price, currency="EUR",
                    counterparty_name=rng_paypal.choice(_PAYPAL_SHOPS),
                    description="PayPal purchase", category_id="cat_shopping",
                )
                session.add(purchase)
                session.add(Transaction(
                    id=f"demo-paypal-funding-{anchor:%Y%m}-{n}", account_id=_CHECKING_ID,
                    booking_date=bought + timedelta(days=rng_paypal.randint(1, 3)),
                    amount=-price, currency="EUR",
                    counterparty_name=_PAYPAL_COUNTERPARTY,
                    counterparty_iban=_PAYPAL_COLLECTION_IBAN,
                    description="PayPal payment", category_id=CAT_INTERNAL,
                    is_internal_transfer=True, matched_transfer_id=purchase.id,
                ))
                checking_balance -= price

        # THE ROWS THE ENGINE HELD BACK (#1588): `_HELD`, over the past year and never in the month
        # still running. Each waits where the engine leaves an answer it may not file, its default
        # included, and its decision is written with the others (`_seed_learning`). A held answer
        # leaves the row no source; the fallback's verdict is the fallback's, as the engine writes it.
        n_held = 0
        for party, party_iban, text, stage, answer, confidence, months, per_month, low, high in _HELD:
            if not 1 <= m <= months:
                continue
            for _ in range(per_month):
                price = round(rng_held.uniform(low, high), 2)
                session.add(Transaction(
                    id=f"demo-held-{anchor:%Y%m}-{n_held}", account_id=_CHECKING_ID,
                    booking_date=_clamp_day(anchor, rng_held.randint(3, 26)),
                    amount=-price, currency="EUR",
                    counterparty_name=party, counterparty_iban=party_iban, description=text,
                    category_id=CAT_UNCATEGORIZED, default_category_id=CAT_UNCATEGORIZED,
                    categorization_source=None if answer else stage,
                    categorization_confidence=confidence,
                ))
                checking_balance -= price
                n_held += 1

        # A WEEK IN LISBON two months back (#1588): `_TRIP`.
        if m == 2:
            for index, (day, place, cat_id, price) in enumerate(_TRIP):
                session.add(Transaction(
                    id=f"demo-trip-{index}", account_id=_CHECKING_ID,
                    booking_date=_clamp_day(anchor, day), amount=-price, currency="EUR",
                    counterparty_name=f"{place} | LISBOA, Land: PRT",
                    description="Card payment abroad", category_id=cat_id,
                ))
                checking_balance -= price
        emergency_balance -= _book_put_aside(
            session, m, anchor, "EUR", (_CHECKING_ID, _CHECKING_NAME, _CHECKING_IBAN),
            (_EMERGENCY_ID, "Noodbuffer", _EMERGENCY_IBAN),
        )

        if m == 1:
            for state, day, price in (("pending", 19, 64.21), ("booked", 20, 64.20)):
                session.add(Transaction(
                    id=f"demo-duplicate-{state}", account_id=_CHECKING_ID,
                    booking_date=_clamp_day(anchor, day), amount=-price, currency="EUR",
                    counterparty_name="Albert Heijn", counterparty_iban=_GROCERS[0][1],
                    description="Boodschappen", category_id="cat_groceries",  # allow-dutch: as above
                ))
            checking_balance -= 64.20

        # MONEY IN, LEFT OUT OF INCOME (#604, #1588), so the eye on the Income figure has a booking
        # to count: last month's sale, and this month's refund on its first day, never after today.
        # In a category the totals count, or the category's own exclusion would hide it first. The
        # refund is filed with the tax it gives back, where the merchant list files the Belastingdienst.
        left_out = {
            1: (12, "Marktplaats", "Sold: old bicycle", 180.0, "cat_income_other"),
            0: (1, "Belastingdienst", "Tax refund", 412.0, "cat_tax"),
        }.get(m)
        if left_out is not None:
            day, party, text, price, category = left_out
            session.add(Transaction(
                id=f"demo-left-out-{anchor:%Y%m}", account_id=_CHECKING_ID,
                booking_date=_clamp_day(anchor, day), amount=price, currency="EUR",
                counterparty_name=party, description=text, category_id=category,
                excluded_from_reports=True,
            ))
            checking_balance += price

        # Savings deposit → holiday savings
        sav_transfer = round(rng.uniform(150, 350), 2)
        date_sav = _clamp_day(anchor, 27)
        out_sav = add_txn(
            account_id=_CHECKING_ID, booking_date=date_sav,
            amount=-sav_transfer, currency="EUR",
            counterparty_name="Vakantiesparen", counterparty_iban=_SAVINGS_IBAN,
            description="Inleg vakantiesparen", category_id=CAT_INTERNAL, is_internal_transfer=True,  # allow-dutch: as above
        )
        in_sav = add_txn(
            account_id=_SAVINGS_ID, booking_date=date_sav,
            amount=sav_transfer, currency="EUR",
            counterparty_name=_CHECKING_NAME, counterparty_iban=_CHECKING_IBAN,
            description="Overboeking ontvangen", category_id=CAT_INTERNAL, is_internal_transfer=True,  # allow-dutch: as above
        )
        out_sav.matched_transfer_id = in_sav.id
        in_sav.matched_transfer_id = out_sav.id
        checking_balance -= sav_transfer
        savings_balance += sav_transfer

        # Emergency fund (40% chance)
        if rng.random() < 0.4:
            em_transfer = round(rng.uniform(100, 300), 2)
            date_em = _clamp_day(anchor, 28)
            out_em = add_txn(
                account_id=_CHECKING_ID, booking_date=date_em,
                amount=-em_transfer, currency="EUR",
                counterparty_name="Noodbuffer", counterparty_iban=_EMERGENCY_IBAN,
                description="Aanvulling noodbuffer", category_id=CAT_INTERNAL, is_internal_transfer=True,  # allow-dutch: the household's own words
            )
            in_em = add_txn(
                account_id=_EMERGENCY_ID, booking_date=date_em,
                amount=em_transfer, currency="EUR",
                counterparty_name=_CHECKING_NAME, counterparty_iban=_CHECKING_IBAN,
                description="Storting noodbuffer", category_id=CAT_INTERNAL, is_internal_transfer=True,  # allow-dutch: as above
            )
            out_em.matched_transfer_id = in_em.id
            in_em.matched_transfer_id = out_em.id
            checking_balance -= em_transfer
            emergency_balance += em_transfer

        # Investment return
        invest_balance += round(rng.uniform(80, 320), 2)

        # THE SWEEP (#1588): what a closed month left above `_CHECKING_FLOOR` goes to the emergency
        # fund on its last day, the pair linked as the matcher links it. The running month has not
        # closed, so it keeps its surplus.
        surplus = round(checking_balance - _CHECKING_FLOOR, 2)
        if m >= 1 and surplus > 0:
            swept_on = _clamp_day(anchor, 31)
            out_sweep = Transaction(
                id=f"demo-sweep-{anchor:%Y%m}", account_id=_CHECKING_ID, booking_date=swept_on,
                amount=-surplus, currency="EUR",
                counterparty_name="Noodbuffer", counterparty_iban=_EMERGENCY_IBAN,
                description="Maandoverschot", category_id=CAT_INTERNAL, is_internal_transfer=True,  # allow-dutch: as above
            )
            in_sweep = Transaction(
                id=f"demo-sweep-in-{anchor:%Y%m}", account_id=_EMERGENCY_ID, booking_date=swept_on,
                amount=surplus, currency="EUR",
                counterparty_name=_CHECKING_NAME, counterparty_iban=_CHECKING_IBAN,
                description="Maandoverschot", category_id=CAT_INTERNAL, is_internal_transfer=True,  # allow-dutch: as above
                matched_transfer_id=out_sweep.id,
            )
            out_sweep.matched_transfer_id = in_sweep.id
            session.add_all([out_sweep, in_sweep])
            checking_balance -= surplus
            emergency_balance += surplus

        # THE RUNNING MONTH STOPS AT TODAY (#1927): a bill whose day has not come is not booked yet.
        if m == 0:
            moved = _take_back_ahead(session, today)
            checking_balance -= moved.get(_CHECKING_ID, 0.0)
            vaste_balance -= moved.get(_VASTE_ID, 0.0)
            savings_balance -= moved.get(_SAVINGS_ID, 0.0)
            emergency_balance -= moved.get(_EMERGENCY_ID, 0.0)
            card_outstanding += moved.get(_CARD_ID, 0.0)

        # THE MONTH'S MOMENT (#1588): the accounts, the card's debt and the loan included; the rest
        # of the live figure is added after the loop. The running month's is today, a measurement.
        snapshots.append((
            min(_clamp_day(anchor, 31), today),
            checking_balance + vaste_balance + savings_balance + emergency_balance + invest_balance
            - card_outstanding + car_loan.balance,
        ))

    # THE MOMENTS HOLD WHAT THE LIVE FIGURE HOLDS (#1588): each counts every part
    # `net_worth.compute_net_worth_in_base` counts, at its value that day. A holding runs from
    # where it started to its own figure, which the last moment holds exactly, and the house carries
    # the valuation in force. The last moment is today, so it IS the live figure, and
    # `scripts/check_demo_completeness.py` holds the two to each other.
    last = len(snapshots) - 1

    def along(start: float, now: float, idx: int, wobble: float) -> float:
        return now if idx == last else start + (now - start) * idx / last + wobble

    for idx, (snap_date, accounts_total) in enumerate(snapshots):
        etf_wobble = random.Random(_SEED + idx).uniform(-90, 120)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
        stock_wobble = random.Random(_SEED + idx + 99).uniform(-200, 250)  # noqa: S311 — non-crypto: seeded demo data / retry-backoff jitter
        values = [
            ("etf", etf, round(along(13240.0, etf.current_value, idx, etf_wobble), 2)),
            ("stock", stock, round(along(2800.0, stock.current_value, idx, stock_wobble), 2)),
            ("pension", pension, round(along(22000.0, pension.current_value, idx, 0.0), 2)),
        ]
        for kind, holding, value in values:
            session.add(InvestmentSnapshot(
                id=f"demo-snap-{kind}-{idx:02d}", investment_id=holding.id,
                snapshot_date=snap_date, value_eur=value, source="manual",
            ))
        house_value = next(value for as_of, value in reversed(woz) if as_of <= snap_date)
        session.add(NetWorthSnapshot(
            snapshot_date=snap_date,
            total_balance=round(
                accounts_total + sum(value for _kind, _holding, value in values)
                + wallet.balance_eur + house_value + car.current_value - mortgage.current_value,
                2,
            ),
        ))
    # THE HOLDINGS PREDATE THESE SNAPSHOTS (#1559). A real install only ever writes today's
    # snapshot, after its accounts exist; the demo writes forty months of them in one go, at a
    # moment when every row it holds was created "now". Read as they stand, every account would be
    # a late entry on every snapshot and be counted a second time. Dated to the first demo month,
    # the rows read the way an install that has been syncing all along reads. Flushed first: this
    # session does not autoflush, and an UPDATE before the INSERT reaches nothing.
    session.flush()
    since = datetime.combine(_month_anchor(today, _MONTHS - 1), datetime.min.time())
    for model in (Account, CryptoWallet, ManualAsset, Investment):
        session.execute(update(model).values(created_at=since))
    # Stated today: the transfer pass bounds on `balance_as_of or created_at`, and that stays put.
    session.execute(
        update(Account)
        .where(Account.is_manual.is_(True), Account.balance_as_of.is_(None))
        .values(balance_as_of=today)
    )

    # THE BROKER'S STANDS — real revaluations so the points band has points (#416, ref nr. 21).
    # Anchored to the closing balance so the last stand IS the tile's figure; the gaps between
    # them stay gaps, which is the band's whole argument.
    final_broker = round(invest_balance, 2)
    for days_ago, offset in ((84, -812.5), (63, -563.0), (45, -617.25), (20, -205.0), (6, 0.0)):
        session.add(AccountBalanceSnapshot(
            account_id=_INVEST_ID,
            snapshot_date=today - timedelta(days=days_ago),
            balance=round(final_broker + offset, 2),
        ))

    # Closing balances
    session.flush()
    for acct_id, final_balance in [
        (_CHECKING_ID, checking_balance),
        (_VASTE_ID, vaste_balance),
        (_SAVINGS_ID, savings_balance),
        (_EMERGENCY_ID, emergency_balance),
        (_INVEST_ID, invest_balance),
        # Outstanding purchases: what a card is for. Negative and verified (synced + settled).
        (_CARD_ID, -round(card_outstanding, 2)),
    ]:
        acct = session.get(Account, acct_id)
        if acct is not None:
            acct.balance = round(final_balance, 2)
            # The demo models a SYNCED install, so its balances are provider-stated (#412) — the
            # same reason `account_kind_source` is seeded as "bank" above.
            acct.balance_source = "provider"

    # SURFACES EVERY DEMO VISITOR MET EMPTY, and they are LAST: they read the accounts written
    # just above, and the user whose row is added by `seed_demo_db` before this function runs
    # but has no id until something flushes. To count what the seed writes, seed a THROWAWAY
    # database from this function: the `balance_demo.db` on a box is an old run of this
    # date-relative seed.
    _seed_merchants(session)
    _seed_assistant(session, today)
    # FIVE MORE SURFACES THAT WERE EMPTY, found the same way and for the same reason: nothing
    # compared the model list with what the seeder writes until `check_demo_completeness.py`
    # did. Same placement rule as the two above — they need the accounts, the transactions
    # and the user, and all three are in place by here.
    _seed_report_products(session, today)
    _seed_learning(session, today)
    _seed_balance_adjustments(session, today)
    _seed_import_runs(session, today)
    _seed_notification_channels(session)


#: THE DEMO'S HOUSEHOLDS (#1822): the Dutch one, for Dutch and every other visitor who does not read
#: English, and the American one in dollars (`demo_household_us`) for every English reader. Each
#: has a demo backend and a database of its own (`main.DEMO_BACKENDS`), and the demo frontend sends
#: a visitor to one of them (`frontend/lib/demo-household.mjs`).
DEMO_HOUSEHOLDS: tuple[str, ...] = ("nl", "us")
#: And one more that no live demo serves: the family on a tight budget, recorded for the demo on the
#: website (`scripts/static_demo/build.sh`).
RECORDED_HOUSEHOLDS: tuple[str, ...] = (*DEMO_HOUSEHOLDS, "tight")


def build_household(session: Session, household: str = "nl") -> None:
    """Seed `household` into `session`: `_build_dataset` for the Dutch one, a builder of its own for
    "us" and for "tight". Anything else is refused rather than read as the Dutch household."""
    if household == "nl":
        _build_dataset(session)
    elif household == "us":
        from app.services.demo_household_us import build_us_dataset

        build_us_dataset(session)
    elif household == "tight":
        from app.services.demo_household_tight import build_tight_dataset

        build_tight_dataset(session)
    else:
        raise ValueError(f"no demo household {household!r}; the households are {RECORDED_HOUSEHOLDS}")


async def get_demo_sessionmaker(household: str = "nl") -> async_sessionmaker[AsyncSession]:
    """Provide the (lazily built) sessionmaker for the ephemeral demo database of `household`."""
    global _demo_sessionmaker
    if household != "nl":
        return await _other_household_sessionmaker(household)
    if _demo_sessionmaker is not None:
        return _demo_sessionmaker
    async with _build_lock:
        if _demo_sessionmaker is not None:
            return _demo_sessionmaker
        engine = create_async_engine(
            "sqlite+aiosqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        event.listen(engine.sync_engine, "connect", register_unicode_lower)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        async with maker() as session:
            await session.run_sync(_build_dataset)
            await session.commit()
        _demo_sessionmaker = maker
        return _demo_sessionmaker


_other_sessionmakers: dict[str, async_sessionmaker[AsyncSession]] = {}


async def _other_household_sessionmaker(household: str) -> async_sessionmaker[AsyncSession]:
    """`get_demo_sessionmaker` for a household other than the Dutch one, built once per process."""
    async with _build_lock:
        if household in _other_sessionmakers:
            return _other_sessionmakers[household]
        engine = create_async_engine(
            "sqlite+aiosqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        event.listen(engine.sync_engine, "connect", register_unicode_lower)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        async with maker() as session:
            await session.run_sync(build_household, household)
            await session.commit()
        _other_sessionmakers[household] = maker
        return maker


def _demo_db_url(main_db_url: str, household: str = "nl") -> str:
    """The demo household's database: ``balance_demo.db`` (``balance_demo_us.db`` for the American
    household, #1822) in the main database's directory whatever the main file is called, and never
    the main file itself, since the seed starts by deleting the file it is given (#2100). A main
    database by that name, or one that is no SQLite file, raises ValueError."""
    name = "balance_demo.db" if household == "nl" else f"balance_demo_{household}.db"
    scheme, sep, path = main_db_url.partition(":///")
    folder, slash, current = path.split("?", 1)[0].rpartition("/")
    if not (sep and scheme.startswith("sqlite")) or current in ("", ":memory:"):
        raise ValueError("The demo needs the main database to be a SQLite file, to put its own beside it.")
    if current == name:
        raise ValueError(f"The main database is named {name}, the demo's own file, which the demo would overwrite.")
    return f"{scheme}:///{folder}{slash}{name}"
