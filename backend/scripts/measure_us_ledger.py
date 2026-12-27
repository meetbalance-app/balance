"""Measure the engine on a synthetic American ledger (#1798).

The owner's acceptance: an American sample ledger (synthetic) is categorised with a measured score,
the payment of a credit card read as a transfer and the purchases on the card as expenses.

THE LEDGER. The American demo household (`app/services/demo_household_us.py`: its own fixed seed,
forty months, checking, savings, two cards) with every filing taken off, plus `EXTRA`: the cases
the issue names that the household does not carry, written as American statements write them — a
card paid from checking by an issuer's line the matcher cannot pair and the card's side of it,
interest and fees, Venmo / Zelle / Cash App to a person, to a shop and a cash-out, retirement and
HSA contributions, property tax, utilities, a car payment and a student loan, a tip, rent paid by
Zelle, and the national chains with their store numbers, cities and processor prefixes. A receipt's
sales tax is a split part, not a bank row, so no row carries it. Then `PAIRS_WITHOUT_IBAN` (#2002):
moves between two synced own accounts as SimpleFIN delivers them, no IBAN on either side — checking
paying a card, checking and a second bank's checking (`CREDIT_UNION`, an account the household does
not have), by an online transfer, a Zelle and an Interac e-Transfer to the reader's own name — both
legs dated, a day or a few apart. The household is built back from the day the script runs (forty
months, the running month up to today), so the row count moves with that day.

WHERE IT COMES FROM. Synthetic, and not independent of what it measures: `EXTRA` was written in the
same build as the American lists (#1798), the lists were made to agree with the household's names
(#1872), and the pairs were written for this measurement (#2002). So the lists know its names, and
the score is a floor against going back, not a figure for a real American ledger: that measurement
is #1910's.

THE TRUTH. A household row's category is the designer's; an `EXTRA` row's is stated beside it. Two
truths are not a category: "transfer", a move between the reader's own money, met by an internal
transfer (the matcher's pair) or a filing under a category out of cash flow that holds transfers
(`cat_internal`, `cat_transfers`, `cat_card_payment`); and "ask", a payment to a person with nothing
else in the line, met only by the question — there is nothing to know. A leg of a move between own
accounts also names its other leg (`partner`): the household's from its own link, a pair's from the
pair, none for a leg whose other side is at a bank the ledger does not hold.

THE INSTALLATION is a fresh one in the given country (`--country`, US by default): the shipped tree,
the curated seed as a start runs it (which on this code adds the American categories and list), the
places fixture with `--places` (the places of the country's side, #1871: none of Europe's in the
United States), no rule, no memory, no model. In the sync's order: the transfer
matcher, then the engine over every row (`recategorize_all`), whose cut decides what is filed.

THE SCORE. Accuracy: rows whose outcome is the truth, over all rows — a question counts as wrong
unless the truth is "ask". Beside it: the precision and the coverage of what was filed, the rows
filed under the parent of their truth (counted wrong, reported apart), the card payments read as
transfers, and the purchases on the cards filed as the expense they are. The pass without an IBAN
(#1795, #2002): of the pairs in `PAIRS_WITHOUT_IBAN`, those the matcher linked leg to leg, and over
the whole ledger every link that is wrong — a row linked whose truth is no transfer, or linked to
another row than the leg it names. The person-to-person rails (#1798, #2002): per rail, the rows
whose name the lookup reads as Venmo, Zelle, Cash App or Interac, and how many came out right.

BEFORE AND AFTER. `--write-ledger F` writes the ledger this tree builds; `--ledger F` scores a
written one instead of building it, so the same rows can be scored by another tree's engine
(copy this script into that tree's `backend/scripts/` and run it there). Never a real ledger: the
database is in memory, and the app's own database setting points into a new temporary directory
before anything imports the app, so no model file of an installation is read.

    cd backend && uv run --no-sync python -m scripts.measure_us_ledger [--country US] [--places]
        [--household us|nl] [--write-ledger F | --ledger F] [--json F]

`--household nl --country NL` builds the Dutch household instead, with no extra rows: the ledger a
Dutch installation is compared on, before and after, row for row (the `outcomes` in `--json`).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

TRANSFER = "transfer"
ASK = "ask"
#: Categories out of cash flow that hold a move between the reader's own money.
TRANSFER_CATEGORIES = frozenset({"cat_internal", "cat_transfers", "cat_card_payment"})

CHECKING = "demo-us-checking"
VISA = "demo-us-card-visa"
MASTERCARD = "demo-us-card-mastercard"
_CARDS = frozenset({VISA, MASTERCARD})
#: A second bank's checking, synced and without an IBAN like every account SimpleFIN delivers.
CREDIT_UNION = "us-extra-credit-union"
_CREDIT_UNION_ACCOUNT: dict[str, Any] = {
    "id": CREDIT_UNION, "iban": "7c1f2a3b-9999-4a5b-8c9d-0e1f2a3b4c09", "name": "Harbor Credit Union",
    "balance": 0.0, "currency": "USD", "is_manual": False, "is_own_account": True,
    "manual_account_kind": None, "account_kind_source": None, "settlement_iban": None,
}
PAIR_CASE = "pair without an IBAN"
#: The rails the lookup reads as person-to-person, by the name a report gives each.
_RAILS = {"venmo": "venmo", "zelle": "zelle", "cash app": "cash app", "cashapp": "cash app",
          "square cash": "cash app", "interac": "interac"}

#: `(account, counterparty, description, amount, truth, case)`, booked a few days apart over the
#: last months. The truth of a chain is the category the household files it under where it has it.
EXTRA: tuple[tuple[str, str | None, str | None, float, str, str], ...] = (
    # The card paid from checking by a line the matcher cannot pair, and the card's side of it.
    (CHECKING, "CHASE CREDIT CRD AUTOPAY", "CHASE CREDIT CRD AUTOPAY PPD ID: 4760039224", -1240.18, TRANSFER, "card payment"),
    (CHECKING, "AMEX EPAYMENT", "AMEX EPAYMENT ACH PMT W2468", -562.40, TRANSFER, "card payment"),
    (CHECKING, "CITI AUTOPAY", "CITI AUTOPAY PAYMENT 291753 WEB", -318.77, TRANSFER, "card payment"),
    (CHECKING, "Capital One", "CAPITAL ONE MOBILE PMT", -240.00, TRANSFER, "card payment"),
    (CHECKING, "DISCOVER E-PAYMENT 7710", None, -410.00, TRANSFER, "card payment"),
    (CHECKING, "Payment to Chase card ending in 4521", None, -890.00, TRANSFER, "card payment"),
    (CHECKING, "APPLECARD GSBANK PAYMENT", None, -150.00, TRANSFER, "card payment"),
    (VISA, "AUTOMATIC PAYMENT - THANK YOU", None, 1240.18, TRANSFER, "card payment"),
    (MASTERCARD, "ONLINE PAYMENT, THANK YOU", None, 562.40, TRANSFER, "card payment"),
    (VISA, "MOBILE PAYMENT - THANK YOU", None, 318.77, TRANSFER, "card payment"),
    # Interest and fees on the card.
    (VISA, "INTEREST CHARGE ON PURCHASES", None, -23.41, "cat_card_fees", "card fees"),
    (MASTERCARD, "PURCHASE INTEREST CHARGE", None, -18.02, "cat_card_fees", "card fees"),
    (VISA, "ANNUAL MEMBERSHIP FEE", None, -95.00, "cat_card_fees", "card fees"),
    (MASTERCARD, "LATE FEE", None, -29.00, "cat_card_fees", "card fees"),
    (VISA, "FOREIGN TRANSACTION FEE", None, -2.37, "cat_card_fees", "card fees"),
    # Person to person: a person, a shop, rent, a tip, the reader's own balance.
    (CHECKING, "Zelle payment to Maria Lopez Conf# JPM99B2C3D4", None, -120.00, ASK, "person to person"),
    (CHECKING, "Zelle", "Zelle payment to Maria Lopez JPM99B2C3D5", -120.00, ASK, "person to person"),
    (CHECKING, "ZELLE FROM DAVID KIM ON 09/12 REF # PP0R4XY7Q2", None, 45.00, ASK, "person to person"),
    (CHECKING, "VENMO *JANE DOE", None, -30.00, ASK, "person to person"),
    (CHECKING, "Venmo", "VENMO PAYMENT 1023947562 WEB ID: 3264681992", -60.00, ASK, "person to person"),
    (CHECKING, "VENMO CASHOUT", "PPD ID: 5264681992", 220.00, TRANSFER, "person to person"),
    (CHECKING, "Cash App*Chipotle", None, -14.20, "cat_dining", "person to person"),
    (CHECKING, "Cash App*Joe's Pizza", "Visa Direct", -22.50, "cat_dining", "person to person"),
    (CHECKING, "Venmo", "Dog walker - tip", -20.00, "cat_tips", "person to person"),
    (CHECKING, "Zelle payment to Oak Ridge Apartments Conf# JPM99C3D4E5", None, -1650.00, "cat_housing", "person to person"),
    # Canada's rail (#2002): to a person, from one with the line in the description, and the rent.
    (CHECKING, "INTERAC E-TRANSFER TO PRIYA SHAH", None, -85.00, ASK, "person to person"),
    (CHECKING, "Interac e-Transfer", "Interac e-Transfer From: RAJ PATEL REF CA4G7H2K", 150.00, ASK, "person to person"),
    (CHECKING, "INTERAC E-TRANSFER TO MAPLE LEAF APARTMENTS", None, -1395.00, "cat_housing", "person to person"),
    # Saving, not spending.
    (CHECKING, "VANGUARD BUY INVESTMENT", "VANGUARD BUY INVESTMENT PPD ID: 9876543210", -500.00, "cat_savings", "saving"),
    (CHECKING, "FIDELITY INVESTMENTS", "ROTH IRA CONTRIBUTION", -583.33, "cat_retirement", "saving"),
    (CHECKING, "GUIDELINE 401K", "401K CONTRIBUTION", -250.00, "cat_retirement", "saving"),
    (CHECKING, "HEALTHEQUITY", "HSA CONTRIBUTION", -150.00, "cat_hsa", "saving"),
    (CHECKING, "HSA BANK", "HSA DEPOSIT", -100.00, "cat_hsa", "saving"),
    # Items a Dutch ledger does not have or names otherwise.
    (CHECKING, "MECKLENBURG COUNTY TAX COLLECTOR", "PROPERTY TAX", -1830.00, "cat_property_tax", "american items"),
    (CHECKING, "DUKE ENERGY PAYMENT", "DUKE ENERGY PAYMENT 900123", -142.18, "cat_energy", "american items"),
    (CHECKING, "PG&E WEB ONLINE", None, -96.40, "cat_energy", "american items"),
    (CHECKING, "CITY OF CHARLOTTE UTILITIES", None, -78.20, "cat_energy", "american items"),
    (CHECKING, "WASTE MANAGEMENT WM EZPAY", None, -35.00, "cat_energy", "american items"),
    (CHECKING, "ALLY AUTO PAYMENT", None, -455.00, "cat_car_payment", "american items"),
    (CHECKING, "GM FINANCIAL", "GM FINANCIAL PYMT", -512.00, "cat_car_payment", "american items"),
    (CHECKING, "NAVIENT", "NAVIENT SL PAYMENT", -210.00, "cat_student_loan", "american items"),
    (CHECKING, "DEPT EDUCATION STUDENT LN", "PPD ID: 0000000000", -180.00, "cat_student_loan", "american items"),
    (CHECKING, "IRS USATAXPYMT", "IRS USATAXPYMT 270265311111111", -1200.00, "cat_tax", "american items"),
    (CHECKING, "IRS TREAS 310 TAX REF", None, 812.00, "cat_tax", "american items"),
    (MASTERCARD, "DOORDASH DASHER TIP", None, -6.00, "cat_tips", "american items"),
    # The chains as a card statement writes them.
    (VISA, "WAL-MART #1234 CHARLOTTE NC", None, -88.12, "cat_groceries", "chains"),
    (VISA, "WM SUPERCENTER #2154", None, -64.30, "cat_groceries", "chains"),
    (MASTERCARD, "TARGET T-1234 CHARLOTTE NC", None, -45.67, "cat_shopping", "chains"),
    (MASTERCARD, "TARGET.COM", None, -32.10, "cat_shopping", "chains"),
    (VISA, "KROGER #321", None, -71.45, "cat_groceries", "chains"),
    (VISA, "PUBLIX #1234", None, -58.02, "cat_groceries", "chains"),
    (VISA, "WHOLEFDS MKT #10234", None, -43.90, "cat_groceries", "chains"),
    (VISA, "TRADER JOE S #552 QPS", None, -39.60, "cat_groceries", "chains"),
    (VISA, "COSTCO WHSE #0123", None, -212.40, "cat_groceries", "chains"),
    (VISA, "SHELL OIL 57444212", None, -48.00, "cat_transport", "chains"),
    (VISA, "EXXONMOBIL 4567", None, -51.20, "cat_transport", "chains"),
    (VISA, "CHEVRON 0204718", None, -41.00, "cat_transport", "chains"),
    (VISA, "CIRCLE K # 01234", None, -38.75, "cat_transport", "chains"),
    (VISA, "UBER *TRIP", None, -18.40, "cat_transport", "chains"),
    (VISA, "LYFT *RIDE SUN 4PM", None, -22.10, "cat_transport", "chains"),
    (VISA, "MCDONALD'S F1234", None, -9.80, "cat_dining", "chains"),
    (VISA, "STARBUCKS STORE 12345", None, -6.45, "cat_dining", "chains"),
    (VISA, "CHICK-FIL-A #01234", None, -12.30, "cat_dining", "chains"),
    (VISA, "TST* JOES DINER", None, -24.00, "cat_dining", "chains"),
    (VISA, "SQ *BLUE BOTTLE COFFEE", None, -5.75, "cat_dining", "chains"),
    (VISA, "DOORDASH*CHIPOTLE", None, -21.90, "cat_dining", "chains"),
    (VISA, "UBER *EATS", None, -27.30, "cat_dining", "chains"),
    (VISA, "CVS/PHARMACY #01234", None, -15.20, "cat_health", "chains"),
    (VISA, "WALGREENS #4511", None, -12.99, "cat_health", "chains"),
    (MASTERCARD, "AMZN Mktp US*2K4L71", None, -34.99, "cat_shopping", "chains"),
    (MASTERCARD, "Amazon.com*1A2B3C", None, -19.99, "cat_shopping", "chains"),
    (VISA, "NETFLIX.COM", None, -15.49, "cat_subscriptions", "chains"),
    (VISA, "SPOTIFY USA", None, -11.99, "cat_subscriptions", "chains"),
    (VISA, "APPLE.COM/BILL", None, -2.99, "cat_subscriptions", "chains"),
    (VISA, "HULU 877-8244858", None, -17.99, "cat_subscriptions", "chains"),
    (CHECKING, "VERIZON WRLS P1234", None, -85.00, "cat_telecom", "chains"),
    (CHECKING, "COMCAST CABLE COMM", None, -80.00, "cat_telecom", "chains"),
    (CHECKING, "AT&T*BILL PAYMENT", None, -65.00, "cat_telecom", "chains"),
    (MASTERCARD, "THE HOME DEPOT #6512", None, -86.40, "cat_home", "chains"),
    (MASTERCARD, "LOWE'S #1234", None, -54.10, "cat_home", "chains"),
    (MASTERCARD, "PETSMART # 1234", None, -42.80, "cat_pets", "chains"),
    (CHECKING, "GEICO *AUTO", None, -142.00, "cat_insurance", "chains"),
    (CHECKING, "STATE FARM INSURANCE", None, -96.00, "cat_insurance", "chains"),
    (MASTERCARD, "DELTA AIR 0062345678901", None, -348.20, "cat_travel", "chains"),
    (MASTERCARD, "MARRIOTT HOTEL CHARLOTTE", None, -212.00, "cat_travel", "chains"),
    (MASTERCARD, "AMC THEATRES 1234", None, -28.50, "cat_other_entertainment", "chains"),
    (MASTERCARD, "ULTA BEAUTY #123", None, -36.40, "cat_personal_care", "chains"),
    (MASTERCARD, "GREAT CLIPS #1234", None, -22.00, "cat_personal_care", "chains"),
    (CHECKING, "KINDERCARE #1234", None, -890.00, "cat_childcare", "chains"),
    # Interac is also Canada's debit network: a debit purchase at a chain, the line headed by it.
    (CHECKING, "Interac purchase - 4321 SHOPPERS DRUG M", None, -23.47, "cat_health", "chains"),
    # Local businesses the lists do not know, named for what they are.
    (VISA, "ROSA'S TAQUERIA", None, -18.60, "cat_dining", "local"),
    (CHECKING, "MAIN STREET DENTAL", None, -120.00, "cat_health", "local"),
    (CHECKING, "ACE PLUMBING LLC", None, -240.00, "cat_home", "local"),
    (CHECKING, "SUNSHINE DAYCARE", None, -310.00, "cat_childcare", "local"),
    (VISA, "CITY LIQUOR STORE", None, -27.40, "cat_groceries", "local"),
    (CHECKING, "BRIGHT SMILE ORTHODONTICS", None, -150.00, "cat_health", "local"),
    (MASTERCARD, "HAPPY PAWS VET CLINIC", None, -95.00, "cat_pets", "local"),
    (VISA, "QUICK LUBE OIL CHANGE", None, -49.99, "cat_transport", "local"),
    # Money in.
    (CHECKING, "ACME CORP PAYROLL", "PPD ID: 1234567890", 2450.00, "cat_salary", "income"),
    (CHECKING, "INTEREST PAYMENT", None, 3.12, "cat_income_other", "income"),
)

#: `(days ago, days to the credit, from account, its name and text, to account, its name and text,
#: amount)`: a move between two synced own accounts with no IBAN on either leg (#1795, #2002). The
#: last two are moves the pass leaves alone by its rules: the card's credit six days after the debit,
#: past the card's four, and a debit with two credits of its amount, one of them paid from a bank the
#: ledger does not hold (R1: two candidates is a guess).
PAIRS_WITHOUT_IBAN: tuple[tuple[int, int, str, tuple[str, str | None], str, tuple[str, str | None], float], ...] = (
    (250, 0, CHECKING, ("CHASE CREDIT CRD EPAY", "CHASE CREDIT CRD EPAY 2210 WEB ID: 4760039224"),
     VISA, ("PAYMENT THANK YOU-MOBILE", None), 734.21),
    (262, 1, CHECKING, ("Payment to Chase card ending in 4521", None),
     VISA, ("AUTOMATIC PAYMENT - THANK YOU", None), 1102.56),
    (274, 2, CHECKING, ("CITI CARD ONLINE PAYMENT", "CITI CARD ONLINE PAYMENT 112233 WEB"),
     MASTERCARD, ("ONLINE PAYMENT, THANK YOU", None), 412.09),
    (286, 3, CHECKING, ("CAPITAL ONE MOBILE PMT", None), MASTERCARD, ("CAPITAL ONE AUTOPAY PYMT", None), 288.40),
    (298, 4, CHECKING, ("AMEX EPAYMENT", "AMEX EPAYMENT ACH PMT W5531"),
     VISA, ("INTERNET PAYMENT THANK YOU", None), 965.73),
    (310, 1, CHECKING, ("Online Transfer to CHK ...7712", "transaction#: 18273645"),
     CREDIT_UNION, ("ACH TRANSFER FROM CHASE", None), 1450.37),
    (322, 0, CHECKING, ("Zelle payment to Sam Carter Conf# JPM99E5F6G7", None),
     CREDIT_UNION, ("Zelle payment from Sam Carter", None), 362.15),
    (334, 1, CREDIT_UNION, ("INTERAC E-TRANSFER TO SAM CARTER", None),
     CHECKING, ("INTERAC E-TRANSFER FROM SAM CARTER", None), 640.80),
    (346, 6, CHECKING, ("CHASE CREDIT CRD AUTOPAY", "CHASE CREDIT CRD AUTOPAY PPD ID: 4760039224"),
     VISA, ("AUTOPAY PAYMENT - THANK YOU", None), 518.62),
    (358, 0, CHECKING, ("CHASE CREDIT CRD AUTOPAY", None), VISA, ("AUTOMATIC PAYMENT - THANK YOU", None), 300.00),
)
#: The credit of the last pair's amount on the other card, the same day, paid from elsewhere.
_SECOND_CANDIDATE = (358, MASTERCARD, ("ONLINE PAYMENT, THANK YOU", None), 300.00)


@dataclass
class Row:
    id: str
    account_id: str
    booking_date: str
    amount: float
    counterparty_name: str | None
    counterparty_iban: str | None
    description: str | None
    truth: str
    case: str
    #: The other leg of a move between own accounts, where the ledger holds it.
    partner: str | None = None


@dataclass
class Ledger:
    accounts: list[dict[str, Any]]
    rows: list[Row]


@dataclass
class Score:
    country: str
    rows: int
    correct: int
    filed: int
    filed_correct: int
    asked: int
    parent: int
    card_payments: int
    card_payments_transfer: int
    card_purchases: int
    card_purchases_right: int
    card_purchases_expense: int
    by_case: dict[str, tuple[int, int]] = field(default_factory=dict)
    #: The pass without an IBAN: the pairs of `PAIRS_WITHOUT_IBAN`, those linked leg to leg, and
    #: the wrong links over the whole ledger.
    pairs: int = 0
    pairs_linked: int = 0
    links_wrong: int = 0
    #: Per person-to-person rail, ``(right, rows)``.
    by_rail: dict[str, tuple[int, int]] = field(default_factory=dict)
    misses: list[tuple[str, str | None, str, str]] = field(default_factory=list)
    #: Every row's outcome, ``id -> category`` ("internal" for a matched transfer): what two trees
    #: are compared on, row for row.
    outcomes: dict[str, str] = field(default_factory=dict)

    @property
    def accuracy(self) -> float:
        return self.correct / self.rows if self.rows else 0.0

    @property
    def precision(self) -> float:
        return self.filed_correct / self.filed if self.filed else 0.0

    @property
    def coverage(self) -> float:
        return self.filed / self.rows if self.rows else 0.0


def build_ledger(household: str = "us") -> Ledger:
    """The American household with its filings taken off, and `EXTRA` after it. ``household="nl"``
    builds the Dutch one alone, with no extra rows: the ledger a Dutch installation is compared on."""
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    import app.models  # noqa: F401 — registers every table on the metadata
    from app.core.timezone import today_local
    from app.models.account import Account
    from app.models.auth import AuthUser
    from app.models.base import Base
    from app.models.transaction import Transaction
    from app.services import demo_data, demo_household_us

    held_rows = demo_household_us._HELD if household == "us" else demo_data._HELD
    held = {party: answer for party, _iban, _text, _stage, answer, *_rest in held_rows}
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(AuthUser(username="demo", password_hash="unusable"))  # noqa: S106 — never authenticates
        demo_data.build_household(session, household)
        session.commit()
        accounts = [
            {
                "id": a.id, "iban": a.iban, "name": a.name, "balance": a.balance, "currency": a.currency,
                "is_manual": a.is_manual, "is_own_account": a.is_own_account,
                "manual_account_kind": a.manual_account_kind, "account_kind_source": a.account_kind_source,
                "settlement_iban": a.settlement_iban,
            }
            for a in session.execute(select(Account).order_by(Account.id)).scalars()
        ]
        rows: list[Row] = []
        for t in session.execute(select(Transaction).order_by(Transaction.id)).scalars():
            if t.is_internal_transfer:
                truth = TRANSFER
            elif t.id.startswith(("demo-us-held-", "demo-held-")):
                truth = held.get(t.counterparty_name or "") or ASK
            else:
                truth = t.category_id or ASK
            rows.append(Row(
                id=t.id, account_id=t.account_id or "", booking_date=t.booking_date.isoformat(),
                amount=t.amount, counterparty_name=t.counterparty_name, counterparty_iban=t.counterparty_iban,
                description=t.description, truth=truth, case="household", partner=t.matched_transfer_id,
            ))
    engine.dispose()
    if household != "us":
        return Ledger(accounts=accounts, rows=rows)
    today = today_local()
    for index, (account, name, text, amount, truth, case) in enumerate(EXTRA):
        rows.append(Row(
            id=f"us-extra-{index:03d}", account_id=account,
            booking_date=(today - timedelta(days=3 + 2 * index)).isoformat(), amount=amount,
            counterparty_name=name, counterparty_iban=None, description=text, truth=truth, case=case,
        ))
    for index, (ago, lag, source, (out_name, out_text), target, (in_name, in_text), amount) in enumerate(
        PAIRS_WITHOUT_IBAN
    ):
        debit, credit = f"us-pair-{index:02d}-out", f"us-pair-{index:02d}-in"
        day = today - timedelta(days=ago)
        rows.append(Row(
            id=debit, account_id=source, booking_date=day.isoformat(), amount=-amount,
            counterparty_name=out_name, counterparty_iban=None, description=out_text, truth=TRANSFER,
            case=PAIR_CASE, partner=credit,
        ))
        rows.append(Row(
            id=credit, account_id=target, booking_date=(day + timedelta(days=lag)).isoformat(), amount=amount,
            counterparty_name=in_name, counterparty_iban=None, description=in_text, truth=TRANSFER,
            case=PAIR_CASE, partner=debit,
        ))
    ago, target, (in_name, in_text), amount = _SECOND_CANDIDATE
    rows.append(Row(
        id="us-pair-elsewhere-in", account_id=target, booking_date=(today - timedelta(days=ago)).isoformat(),
        amount=amount, counterparty_name=in_name, counterparty_iban=None, description=in_text, truth=TRANSFER,
        case=PAIR_CASE,
    ))
    return Ledger(accounts=[*accounts, _CREDIT_UNION_ACCOUNT], rows=rows)


def write_ledger(ledger: Ledger, path: Path) -> None:
    path.write_text(json.dumps({"accounts": ledger.accounts, "rows": [asdict(r) for r in ledger.rows]}, indent=1))


def read_ledger(path: Path) -> Ledger:
    raw = json.loads(path.read_text())
    return Ledger(accounts=raw["accounts"], rows=[Row(**r) for r in raw["rows"]])


async def score_ledger(ledger: Ledger, *, country: str = "US", places: bool = False) -> Score:
    """A fresh installation in `country` files `ledger`; the outcome per row against its truth."""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    import app.models  # noqa: F401 — registers every table on the metadata
    from app.core.config import apply_db_overrides
    from app.data.shipped_categories import EXCLUDED_FROM_CASHFLOW, SHIPPED_CATEGORIES
    from app.models.account import Account
    from app.models.base import Base
    from app.models.category import Category
    from app.models.transaction import Transaction
    from app.services import merchant_fixture, merchant_lookup, merchant_seed
    from app.services.categorization import recategorize_all
    from app.services.transfer_matcher import match_internal_transfers

    apply_db_overrides({"INSTALLATION_COUNTRY": country, "CATEGORY_PROPOSALS_ENABLED": "false"})
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            for cid, name, parent, icon, is_system in SHIPPED_CATEGORIES:
                session.add(Category(
                    id=cid, name=name, parent_id=parent, icon=icon, is_system=is_system,
                    is_excluded_from_cashflow=cid in EXCLUDED_FROM_CASHFLOW,
                ))
            await session.commit()
            await merchant_seed.seed_curated_merchants(session)
            await session.commit()
            if places:
                # The loader's marker in a directory of its own: under the tests the database is in
                # memory, and the marker's fallback is the fixture's own directory in the tree.
                with tempfile.TemporaryDirectory(prefix="balance-us-ledger-") as scratch:
                    await merchant_fixture.adopt_places_seed(
                        session, state=Path(scratch) / "places_fixture.state.json")
                await session.commit()
            for account in ledger.accounts:
                session.add(Account(**account, is_active=True))
            for r in ledger.rows:
                session.add(Transaction(
                    id=r.id, account_id=r.account_id, booking_date=date.fromisoformat(r.booking_date),
                    amount=r.amount, currency="USD", counterparty_name=r.counterparty_name,
                    counterparty_iban=r.counterparty_iban, description=r.description,
                ))
            await session.commit()
            await match_internal_transfers(session)
            await session.commit()
            await recategorize_all(session)
            await session.commit()
            excluded = set(
                (await session.execute(select(Category.id).where(Category.is_excluded_from_cashflow.is_(True)))).scalars()
            )
            parent_of = dict((await session.execute(select(Category.id, Category.parent_id))).all())
            outcome = {
                t.id: (t.category_id, t.is_internal_transfer, t.matched_transfer_id)
                for t in (await session.execute(select(Transaction))).scalars()
            }
    finally:
        await engine.dispose()
        apply_db_overrides({})

    score = Score(country=country, rows=0, correct=0, filed=0, filed_correct=0, asked=0, parent=0,
                  card_payments=0, card_payments_transfer=0, card_purchases=0, card_purchases_right=0,
                  card_purchases_expense=0)
    cases: dict[str, Counter[str]] = {}
    rails: dict[str, Counter[str]] = {}
    for r in ledger.rows:
        category, internal, linked = outcome[r.id]
        asked = category in (None, "cat_uncategorized") and not internal
        transfer = internal or category in TRANSFER_CATEGORIES
        if r.truth == TRANSFER:
            right = transfer
        elif r.truth == ASK:
            right = asked
        else:
            right = category == r.truth and not internal
        score.rows += 1
        score.correct += right
        score.asked += asked
        score.filed += not asked
        score.filed_correct += not asked and right
        if not right and category is not None and parent_of.get(r.truth) == category:
            score.parent += 1
        if r.case == "card payment" or (r.truth == TRANSFER and r.account_id in _CARDS):
            score.card_payments += 1
            score.card_payments_transfer += transfer
        if r.account_id in _CARDS and r.amount < 0 and r.truth not in (TRANSFER, ASK):
            score.card_purchases += 1
            score.card_purchases_right += right
            score.card_purchases_expense += not asked and not transfer and category not in excluded
        score.outcomes[r.id] = "internal" if internal else str(category)
        cases.setdefault(r.case, Counter())["rows"] += 1
        cases[r.case]["correct"] += right
        if linked is not None and (r.truth != TRANSFER or (r.partner is not None and linked != r.partner)):
            score.links_wrong += 1
        if r.case == PAIR_CASE and r.partner is not None and r.amount < 0:
            score.pairs += 1
            score.pairs_linked += linked == r.partner and outcome.get(r.partner, (None, False, None))[2] == r.id
        rail = _RAILS.get(merchant_lookup.payment_channel(r.counterparty_name) or "")
        if rail is not None:
            rails.setdefault(rail, Counter())["rows"] += 1
            rails[rail]["correct"] += right
        if not right:
            score.misses.append((r.counterparty_name or "", r.description, r.truth, "internal" if internal else str(category)))
    score.by_case = {case: (c["correct"], c["rows"]) for case, c in sorted(cases.items())}
    score.by_rail = {rail: (c["correct"], c["rows"]) for rail, c in sorted(rails.items())}
    return score


def report(score: Score) -> str:
    lines = [
        f"The ledger, filed by a fresh installation in {score.country}: {score.rows} rows",
        f"  accuracy        {score.correct}/{score.rows} = {score.accuracy:.1%}  (a question is wrong unless the truth is to ask)",
        f"  filed           {score.filed}/{score.rows} = {score.coverage:.1%} coverage, precision {score.precision:.1%}",
        f"  asked           {score.asked}",
        f"  parent of truth {score.parent}  (counted wrong)",
        f"  card payments read as transfers   {score.card_payments_transfer}/{score.card_payments}",
        f"  card purchases filed right        {score.card_purchases_right}/{score.card_purchases}",
        f"  card purchases counted as expense {score.card_purchases_expense}/{score.card_purchases}",
        f"  pairs without an IBAN linked      {score.pairs_linked}/{score.pairs}",
        f"  links to a wrong row              {score.links_wrong}",
        "  by case:",
    ]
    lines += [f"    {case:<20} {ok}/{n} = {ok / n:.1%}" for case, (ok, n) in score.by_case.items()]
    lines.append("  by person-to-person rail:")
    lines += [f"    {rail:<20} {ok}/{n} = {ok / n:.1%}" for rail, (ok, n) in score.by_rail.items()]
    worst = Counter((name, truth, got) for name, _text, truth, got in score.misses).most_common(25)
    lines.append("  most frequent misses (counterparty, truth, outcome, rows):")
    lines += [f"    {name[:40]:<40} {truth:<24} {got:<24} {n}" for (name, truth, got), n in worst]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--country", default="US", help="the installation's country (ISO alpha-2), US by default")
    ap.add_argument("--household", choices=("us", "nl"), default="us",
                    help="the demo household the ledger is built from: the American one (with EXTRA) or the Dutch one")
    ap.add_argument("--places", action="store_true", help="load the places fixture as a start does")
    ap.add_argument("--write-ledger", type=Path, help="write the ledger this tree builds and stop")
    ap.add_argument("--ledger", type=Path, help="score a written ledger instead of building one")
    ap.add_argument("--json", type=Path, help="also write the score as JSON")
    args = ap.parse_args()

    scratch = Path(tempfile.mkdtemp(prefix="balance-us-ledger-"))
    # Before anything imports the app: the database setting, and with it where a model file would
    # be read from, points into a directory that holds none.
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{scratch / 'unused.db'}"
    ledger = read_ledger(args.ledger) if args.ledger else build_ledger(args.household)
    if args.write_ledger:
        write_ledger(ledger, args.write_ledger)
        print(f"{len(ledger.rows)} rows written to {args.write_ledger}")
        return 0
    score = asyncio.run(score_ledger(ledger, country=args.country.upper(), places=args.places))
    print(report(score))
    if args.json:
        payload = asdict(score) | {"accuracy": score.accuracy, "precision": score.precision, "coverage": score.coverage}
        args.json.write_text(json.dumps(payload, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
