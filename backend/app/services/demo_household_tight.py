"""The household on a tight budget: the static demo's third (`scripts/static_demo`).

The other two have thousands free every month, which is not where most people start. This one is a
Dutch family with two modest incomes, rent, child care and little to spare: some hundreds of euros
free at any time of the month and never a thousand, savings that are a small buffer a car repair
empties again, and the child care still to come when the month is nearly over. It is recorded for the demo on the website and served by no live demo, so
`demo_data.DEMO_HOUSEHOLDS` does not name it.

THE MONTH IS WRITTEN OUT, NOT DRAWN: what is free is the story here, so the purchases stand in a
list and only its day and sum shift a little from month to month. A month that ends above the
floor sweeps the rest to savings, and one that ends below it takes the difference back.
"""
# allow-dutch: the household is Dutch; its payees, its bank's words and its names are what it reads.
from __future__ import annotations

import random
from datetime import date, datetime

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.constants import CAT_INTERNAL, CAT_SALARY, CAT_UNCATEGORIZED
from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_milestone import NetWorthMilestone
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.base_currency import BASE_CURRENCY_KEY
from app.services.categorization_governance import STAGE_FALLBACK, STAGE_ML
from app.services.category_memory import normalize_name
from app.services.demo_data import (
    _MONTHS,
    _PUT_ASIDE,
    _clamp_day,
    _month_anchor,
    _seed_assistant,
    _seed_balance_adjustments,
    _seed_budget_envelopes,
    _seed_categories,
    _seed_exchange_rates,
    _seed_import_runs,
    _seed_learning,
    _seed_merchants,
    _seed_notification_channels,
    _seed_report_products,
    _seed_rules,
    _seed_subscription_profiles,
    _take_back_ahead,
)

_SEED = 20261228

CHECKING_ID = "demo-tight-checking"
_CHECKING_IBAN = "NL11DEMO0000000901"
_CHECKING_NAME = "Betaalrekening"  # allow-dutch: the household's own name for its account
SAVINGS_ID = "demo-tight-savings"
_SAVINGS_IBAN = "NL84DEMO0000000902"
_SAVINGS_NAME = "Buffer"

#: What each account opens with, forty months back.
CHECKING_OPENING = 320.0
SAVINGS_OPENING = 350.0
#: What the checking account holds when a month closes.
_CHECKING_FLOOR = 320.0

#: `(payer, iban, amount, category, description, day)`
_INCOME: tuple[tuple[str, str, float, str, str, int], ...] = (
    ("Zorggroep Het Anker", "NL00WERK0009000001", 1640.0, CAT_SALARY, "Salaris", 1),  # allow-dutch: the bank's words
    ("Bakkerij Van Dam", "NL00WERK0009000002", 795.0, CAT_SALARY, "Salaris", 1),  # allow-dutch: as above
    ("Belastingdienst Toeslagen", "NL00RIJK0009000003", 214.0, "cat_income_other", "Toeslagen", 20),  # allow-dutch: as above
)

#: `(payee, iban, amount, category, description, day)`, the same every month.
_FIXED: tuple[tuple[str, str, float, str, str, int], ...] = (
    ("Woonstichting De Linde", "NL00HUUR0009000001", 806.0, "cat_housing", "Huur", 1),  # allow-dutch: as above
    ("Vattenfall Energie", "NL00ENRG0009000002", 186.0, "cat_energy", "Termijnbedrag", 2),  # allow-dutch: as above
    ("Health Insurance CZ", "NL00ZORG0009000003", 291.0, "cat_insurance", "Premie", 3),
    ("Interpolis Home Insurance", "NL00ZORG0009000004", 26.5, "cat_insurance", "Inboedel en WA", 4),  # allow-dutch: as above
    ("Vitens Water", "NL00WTRL0009000005", 21.0, "cat_energy", "Water", 5),
    ("Ziggo Internet", "NL00TELE0009000006", 44.5, "cat_telecom", "Internet", 6),
    ("Netflix", "NL00ENTM0009000007", 9.99, "cat_subscriptions", "Abonnement", 8),  # allow-dutch: as above
    ("Voetbalvereniging De Meeuwen", "NL00SPRT0009000008", 24.0, "cat_sport", "Contributie", 15),  # allow-dutch: as above
    ("Gemeentebelastingen", "NL00GEMT0009000009", 43.0, "cat_tax", "Termijn", 25),  # allow-dutch: as above
    ("Kinderopvang De Vlinder", "NL00KIND0009000010", 268.0, "cat_childcare", "Opvang", 29),  # allow-dutch: as above
    ("Simyo", "NL00TELE0009000011", 17.0, "cat_telecom", "Mobiel", 30),  # allow-dutch: as above
)

#: `(day, payee, amount, category)`: the month's groceries and the rest of its card payments,
#: at one of the shops named.
_SHOPPING: tuple[tuple[int, str, float, str], ...] = (
    (3, "Lidl|Aldi|Jumbo", 82.0, "cat_groceries"),
    (6, "Aldi|Lidl", 64.0, "cat_groceries"),
    (7, "Shell|Tango|Esso", 52.0, "cat_transport"),
    (9, "Lidl|Aldi|Jumbo", 79.0, "cat_groceries"),
    (11, "Kruidvat|Etos|Trekpleister", 18.5, "cat_personal_care"),
    (12, "Albert Heijn|Jumbo|Plus", 43.0, "cat_groceries"),
    (14, "Action|Hema|Wibra", 16.0, "cat_shopping"),
    (16, "Lidl|Aldi|Jumbo", 84.0, "cat_groceries"),
    (17, "Cafetaria De Hoek|New York Pizza|Bakker Bart", 22.5, "cat_dining"),
    (19, "Aldi|Lidl", 61.0, "cat_groceries"),
    (21, "Tango|Shell|Esso", 50.0, "cat_transport"),
    (23, "Lidl|Aldi|Jumbo", 81.0, "cat_groceries"),
    (26, "Aldi|Lidl", 54.0, "cat_groceries"),
    (29, "Lidl|Aldi|Jumbo", 58.0, "cat_groceries"),
)
#: One thing more a month, in turn: `(day, payee, amount, category)`.
_IN_TURN: tuple[tuple[int, str, float, str], ...] = (
    (10, "Zeeman", 46.0, "cat_clothing"),
    (13, "Kapsalon Mooi", 41.0, "cat_personal_care"),
    (18, "Bristol", 58.0, "cat_clothing"),
    (12, "Intertoys", 34.5, "cat_gifts"),
    (22, "Pathe", 39.0, "cat_other_entertainment"),
    (16, "Hema", 44.0, "cat_shopping"),
)
#: What empties the buffer: `months ago -> (day, payee, amount, category, description)`.
_SETBACKS: dict[int, tuple[int, str, float, str, str]] = {
    2: (13, "Garage Smit", 486.0, "cat_transport", "Reparatie auto"),  # allow-dutch: as above
    9: (6, "Basisschool De Regenboog", 145.0, "cat_education", "Schoolreis"),  # allow-dutch: as above
    14: (17, "Witgoed Outlet", 429.0, "cat_home", "Wasmachine"),  # allow-dutch: as above
    21: (9, "Tandartspraktijk Centrum", 236.0, "cat_health", "Behandeling"),  # allow-dutch: as above
    27: (20, "Garage Smit", 612.0, "cat_transport", "Reparatie auto"),  # allow-dutch: as above
    34: (11, "Fietsenwinkel Van Rijn", 189.0, "cat_shopping", "Kinderfiets"),  # allow-dutch: as above
}

#: The rows the engine held back, so the question screen has some to ask: `demo_data._HELD`'s columns.
_HELD: tuple[tuple[str, str | None, str, str, str | None, float, int, int, float, float], ...] = (
    ("Lindeboom", None, "Card payment", STAGE_ML, "cat_shopping", 0.71, 8, 1, 4.0, 14.0),
    ("Brinkhuis", None, "Card payment", STAGE_ML, "cat_home", 0.66, 10, 1, 6.0, 22.0),
    ("Noordpunt", None, "Card payment", STAGE_ML, "cat_transport", 0.69, 12, 1, 3.0, 9.0),
    ("Kwikstaart", None, "Card payment", STAGE_ML, "cat_pets", 0.67, 8, 1, 5.0, 16.0),
    ("S. de Boer", "NL00PRSN0009000001", "Babysitting", STAGE_FALLBACK, None, 0.0, 12, 1, 20.0, 20.0),
)

_BUDGETS: dict[str, tuple[float, bool, bool]] = {  # id -> (monthly budget, excluded, rollover)
    "cat_housing": (806.0, False, False),
    "cat_energy": (207.0, False, False),
    "cat_insurance": (320.0, False, False),
    "cat_telecom": (62.0, False, False),
    "cat_subscriptions": (10.0, False, False),
    "cat_tax": (43.0, False, False),
    "cat_childcare": (270.0, False, False),
    "cat_groceries": (600.0, False, True),
    "cat_transport": (110.0, False, False),
    "cat_dining": (25.0, False, False),
    "cat_personal_care": (30.0, False, False),
    "cat_shopping": (40.0, False, False),
    "cat_clothing": (0.0, False, False),
    "cat_sport": (24.0, False, False),
    "cat_other_entertainment": (15.0, False, False),
}

_RULES: list[tuple[str, str, str, int]] = [
    (r"(?i)albert.heijn|jumbo|lidl|aldi", "counterparty_name", "cat_groceries", 100),
    (r"(?i)woonstichting", "counterparty_name", "cat_housing", 110),
    (r"(?i)vattenfall|eneco|vitens", "counterparty_name", "cat_energy", 100),
    (r"(?i)ziggo|kpn|simyo", "counterparty_name", "cat_telecom", 100),
    (r"(?i)cz|vgz|menzis|interpolis", "counterparty_name", "cat_insurance", 100),
    (r"(?i)kinderopvang", "counterparty_name", "cat_childcare", 105),
    (r"(?i)netflix", "counterparty_name", "cat_subscriptions", 105),
    (r"(?i)shell|esso|tango", "counterparty_name", "cat_transport", 100),
    (r"(?i)salaris", "description", "cat_salary", 110),  # allow-dutch: what the bank writes
]

_ASSISTANT: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "demo-conv-month",
        "Komen we deze maand uit?",  # allow-dutch: the household asks in its own language
        [
            ("user", "Komen we deze maand uit?"),  # allow-dutch: as above
            (
                "assistant",
                "Kijk naar Vrij te besteden: daar zijn de rekeningen die nog komen al af, de "  # allow-dutch: as above
                "kinderopvang op de 29e ook. Zolang dat bedrag boven nul blijft, komen jullie uit. "  # allow-dutch: as above
                "De boodschappen zijn de grootste post waar je zelf nog aan kunt draaien.",  # allow-dutch: as above
            ),
        ],
    ),
]


def build_tight_dataset(session: Session) -> None:
    """Seed the household on a tight budget into `session`, as `demo_data._build_dataset` does its own."""
    rng = random.Random(_SEED)  # noqa: S311 — non-crypto: seeded demo data
    today = today_local()

    session.add(AppSetting(key=BASE_CURRENCY_KEY, value="EUR"))
    _seed_categories(session, budgets=_BUDGETS, targets={
        "cat_housing": ("monthly", 806.0, None, None),
        "cat_groceries": ("refill", 600.0, None, None),
        "cat_transport": ("monthly", 110.0, None, None),
        "cat_childcare": ("monthly", 270.0, None, None),
    })
    _seed_rules(session, _RULES)
    _seed_subscription_profiles(session, [
        ("iban", "NL00ENTM0009000007", date(2024, 2, 8), None, 30, "monthly"),
    ])
    _seed_exchange_rates(session)
    _seed_budget_envelopes(session, today, [
        ("cat_groceries", 600.0),
        ("cat_transport", 110.0),
        ("cat_dining", 25.0),
        ("cat_shopping", 40.0),
    ], seed=_SEED + 777)
    # The wedding and the house move the shared seeders lay out are the other households'.
    for row in list(session.new):
        if any(name in str(getattr(row, "id", "")) for name in _PUT_ASIDE):
            session.expunge(row)

    session.add(NetWorthMilestone(date=_month_anchor(today, 30), label="Eerste 1.000 euro buffer", icon="trophy"))  # allow-dutch: the household's own milestone

    session.add(Account(
        id=CHECKING_ID, iban=_CHECKING_IBAN, name=_CHECKING_NAME, balance=0.0, currency="EUR",
        last_synced=now_utc(), is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind=None, savings_goal=None,
    ))
    session.add(Account(
        id=SAVINGS_ID, iban=_SAVINGS_IBAN, name=_SAVINGS_NAME, balance=0.0, currency="EUR",
        last_synced=None, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind="savings", savings_goal=2500.0, savings_target_date=_month_anchor(today, -18),
    ))
    car = ManualAsset(
        id="demo-tight-asset-car", name="Auto", kind="vehicle", current_value=2900.0, currency="EUR",
        is_active=True, last_valued=now_utc().replace(tzinfo=None),
    )
    session.add(car)
    car_values = [(_month_anchor(today, _MONTHS - 1), 4600.0), (_month_anchor(today, 18), 3600.0),
                  (_month_anchor(today, 6), 2900.0)]
    for index, (as_of, value) in enumerate(car_values):
        session.add(ManualAssetValuation(
            id=f"demo-tight-car-value-{index}", asset_id=car.id, as_of=as_of, value=value,
            source="manual", created_at=now_utc().replace(tzinfo=None),
        ))

    counter = 0
    balance = {CHECKING_ID: CHECKING_OPENING, SAVINGS_ID: SAVINGS_OPENING}

    def book(account: str, day: date, amount: float, party: str, iban: str | None, text: str,
             category: str, **extra: object) -> Transaction:
        nonlocal counter
        counter += 1
        row = Transaction(
            id=f"demo-tight-txn-{counter:05d}", account_id=account, booking_date=day, amount=amount,
            currency="EUR", counterparty_name=party, counterparty_iban=iban, description=text,
            category_id=category, **extra,
        )
        session.add(row)
        balance[account] += amount
        return row

    def move(source: str, target: str, day: date, amount: float, text: str) -> None:
        """Both legs of a move between the two accounts, linked both ways as the matcher links them."""
        named = {CHECKING_ID: (_CHECKING_NAME, _CHECKING_IBAN), SAVINGS_ID: (_SAVINGS_NAME, _SAVINGS_IBAN)}
        out_leg = book(source, day, -amount, *named[target], text, CAT_INTERNAL, is_internal_transfer=True)
        in_leg = book(target, day, amount, *named[source], text, CAT_INTERNAL, is_internal_transfer=True)
        out_leg.matched_transfer_id, in_leg.matched_transfer_id = in_leg.id, out_leg.id

    moments = [(_month_anchor(today, _MONTHS - 1), sum(balance.values()))]
    for m in range(_MONTHS - 1, -1, -1):
        anchor = _month_anchor(today, m)
        for payer, iban, amount, category, text, day in _INCOME:
            book(CHECKING_ID, _clamp_day(anchor, day), amount, payer, iban, text, category)
        for payee, iban, amount, category, text, day in _FIXED:
            book(CHECKING_ID, _clamp_day(anchor, day), -amount, payee, iban, text, category,
                 is_subscription=category == "cat_subscriptions")
        for day, payee, amount, category in (*_SHOPPING, _IN_TURN[(anchor.year * 12 + anchor.month) % len(_IN_TURN)]):
            # Never the same day and sum twice, or the groceries read as a monthly bill.
            price = round(amount * rng.uniform(0.8, 1.2), 2)
            book(CHECKING_ID, _clamp_day(anchor, day + rng.randint(-2, 2)), -price,
                 rng.choice(payee.split("|")), None, "Betaalpas", category)  # allow-dutch: the bank's word
        if m in _SETBACKS:
            day, payee, amount, category, text = _SETBACKS[m]
            move(SAVINGS_ID, CHECKING_ID, _clamp_day(anchor, day), amount, "Uit de buffer")  # allow-dutch: as above
            book(CHECKING_ID, _clamp_day(anchor, day), -amount, payee, None, text, category)

        # THE ROWS THE ENGINE HELD BACK, over the past year and never in the running month.
        for index, (party, their_iban, text, stage, answer, confidence, months, _times, low, high) in enumerate(_HELD):
            if 1 <= m <= months:
                price = round(rng.uniform(low, high), 2)
                row = book(CHECKING_ID, _clamp_day(anchor, 4 + index * 5 + rng.randint(-3, 3)), -price, party, their_iban, text,
                           CAT_UNCATEGORIZED, default_category_id=CAT_UNCATEGORIZED,
                           categorization_source=None if answer else stage, categorization_confidence=confidence)
                row.id = f"demo-tight-held-{anchor:%Y%m}-{index}"

        move(CHECKING_ID, SAVINGS_ID, _clamp_day(anchor, 2), 50.0, "Sparen")  # allow-dutch: as above
        # A closed month ends on the floor, from either side.
        left = round(balance[CHECKING_ID] - _CHECKING_FLOOR, 2)
        if m >= 1 and left > 0:
            move(CHECKING_ID, SAVINGS_ID, _clamp_day(anchor, 31), left, "Over van de maand")  # allow-dutch: as above
        elif m >= 1 and left < 0:
            move(SAVINGS_ID, CHECKING_ID, _clamp_day(anchor, 27), -left, "Uit de buffer")  # allow-dutch: as above
        # The running month stops at today (#1927), as in the other households.
        if m == 0:
            for account, moved in _take_back_ahead(session, today).items():
                if account is not None:
                    balance[account] -= moved
        moments.append((min(_clamp_day(anchor, 31), today), sum(balance.values())))

    for moment, cash in moments:
        worth = next(value for as_of, value in reversed(car_values) if as_of <= moment)
        session.add(NetWorthSnapshot(snapshot_date=moment, total_balance=round(cash + worth, 2)))

    session.flush()
    since = datetime.combine(_month_anchor(today, _MONTHS - 1), datetime.min.time())
    for model in (Account, ManualAsset):
        session.execute(update(model).values(created_at=since))
    for account_id, final in balance.items():
        held = session.get(Account, account_id)
        if held is not None:
            held.balance = round(final, 2)
            held.balance_source = "provider"
            held.balance_as_of = today

    _seed_merchants(session, [
        ("Lidl", "cat_groceries", None),
        ("Aldi", "cat_groceries", None),
        ("Albert Heijn", "cat_groceries", None),
        ("Shell", "cat_transport", None),
        ("Netflix", "cat_subscriptions", None),
        ("Kruidvat", "cat_personal_care", None),
    ])
    _seed_assistant(session, today, _ASSISTANT, ["De kinderopvang gaat op de 29e van de rekening."])  # allow-dutch: as above
    _seed_report_products(session, today)
    _seed_learning(session, today, [
        ("name", key, category, hits)
        for name, category, hits in (("Lidl", "cat_groceries", 148), ("Aldi", "cat_groceries", 120),
                                     ("Shell", "cat_transport", 26), ("Kruidvat", "cat_personal_care", 13))
        if (key := normalize_name(name)) is not None
    ], held=_HELD)
    _seed_balance_adjustments(session, today, (
        (SAVINGS_ID, 5, 1010.0, 1012.4, "Rente bijgeschreven."),  # allow-dutch: as above
    ))
    _seed_import_runs(session, today, SAVINGS_ID)
    _seed_notification_channels(session)
