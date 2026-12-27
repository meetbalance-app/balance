"""
Central constants for business IDs.

Item 2.2 — prevents drift between the `categorization.py`, `transactions.py`
endpoint and any future consumers. Change in a single place.
"""

from __future__ import annotations

# Shared money tolerance (euros): the "within float-noise / half a cent" band used to treat
# two amounts as equal. Single source for balance reconciliation, split reconciliation and
# internal-transfer amount matching, so they never drift apart. At 2-decimal precision the only
# amounts within this band are exactly equal; it only bites on sub-cent (e.g. FX-derived) values.
MONEY_EPSILON: float = 0.005

# Internal category for cross-account transfers between own accounts.
# Seeded in alembic 001_initial_schema.
CAT_INTERNAL: str = "cat_internal"

# Default category for transactions without a rule match.
CAT_UNCATEGORIZED: str = "cat_uncategorized"

# Income category for (recurring) salary — anchor for the optional salary cycle
# (see app.services.salary_cycle).
CAT_SALARY: str = "cat_salary"

# WHAT A FIXED COST IS — the owner's definition of 24 September 2026 (#1359): housing (rent or
# mortgage) and energy under Wonen, insurance, loans, subscriptions, tax, telecom, charity and
# childcare, plus the Vaste Lasten head itself and its "other" leaf, which were on the list before
# and are named for exactly this. Read by the only_fixed_costs transaction filter, and sent to the
# frontend as `CategoryRead.is_fixed_cost` so no screen keeps a copy. Every id is a shipped one
# (`tests/test_shipped_categories_named_and_marked.py`), or one of an American installation's own
# (`data/shipped_categories.REGIONAL_CATEGORIES`): the car payment, the student loan and the property
# tax are fixed costs there, and card interest and fees are not, because they swing (the owner,
# 1 October 2026, #1879).
FIXED_COST_CATEGORY_IDS: list[str] = [
    "cat_fixed_costs",
    "cat_other_fixed_costs",
    "cat_housing",
    "cat_energy",
    "cat_insurance",
    "cat_loans",
    "cat_subscriptions",
    "cat_tax",
    "cat_telecom",
    "cat_charity",
    "cat_childcare",
    "cat_car_payment",
    "cat_student_loan",
    "cat_property_tax",
]

# The SHAPE of a currency code, and deliberately not the list of them.
#
# Her ruling of 13 August, and it is the line between two failures that look alike. What a person
# CHOOSES has to work — so the one currency dropdown in the app now offers exactly the codes with
# a loaded rate. What a MACHINE delivers has to be tolerated: a bank sending AED gets a dash on
# the total and a line saying which currency, because AED is a real currency that simply has no
# ECB rate, and refusing the row would lose the transaction over a rate we can add later.
#
# So this checks the shape only. `max_length=3` alone let through "eur", "EU", "E1", "€" and three
# spaces — none of which is a currency in any table, and all of which would have reached `to_eur`
# as a code with no rate.
CURRENCY_CODE_PATTERN: str = r"^[A-Z]{3}$"

# How long a snapshot series is kept at FULL DAILY RESOLUTION. Past this the weekly prunes
# (`_scheduled_prune_net_worth_snapshots`, `_scheduled_prune_account_balance_snapshots`) keep only
# the latest row per calendar month, so beyond this horizon a missing day means TIDIED, not LOST.
#
# IT LIVES HERE BECAUSE TWO MODULES HAVE TO AGREE ON IT. The prune enforces the policy; the gap
# reporter (`history_health.snapshot_gaps`) has to stop exactly where the prune starts, or it
# reports our own housekeeping as data loss. They were two separate literals — 730 in the prune and
# 60 in the reporter — and the reporter's comment justified its number by the prune's, which did
# not reach it by a factor of twelve. Every day lost between those two numbers went unreported.
SNAPSHOT_FULL_RESOLUTION_DAYS: int = 2 * 365

# A PAYMENT SERVICE (#1395, ADR-0036): the kind a reader gives an account such as PayPal, which holds
# no money of its own and pays every purchase from the bank. A value of `Account.manual_account_kind`,
# a free-text column, so the kind needed no migration. HERE because three places have to agree on
# the word: the transfer matcher, which pairs the service's payment with the bank row that funded
# it; the accounts endpoint, which rematches when the kind turns on or off; and the low-balance
# alert, which skips an account whose balance is zero by design.
PAYMENT_SERVICE_KIND: str = "payment_service"
