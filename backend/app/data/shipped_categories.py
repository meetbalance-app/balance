"""The category tree a fresh install ships with — the one the migrations build (#1293).

WHY A LIST IN CODE. The tree lives in the migrations (`d7fc455d329a` reshaped it to eight spend
groups and five system rows; `8a2f4c6e9b1d` added Huisdieren and Kinderopvang), and nothing else in
the app could name it: a seeder with a tree of its own writes ids no install has, and the places
fixture, loaded per category, skips the names of every category it does not find. This list is the
tree in one place; `tests/test_shipped_tree_matches_the_migrations.py` runs the migrations on an
empty database and refuses a drift in either direction.

Rows are ``(id, name, parent_id, icon, is_system)``; budgets and colours are not part of the shipped
tree (colour is derived by `category_palette.color_for`). Two of the rows #1301 added start excluded
from cashflow — see ``EXCLUDED_FROM_CASHFLOW`` below.
"""
from __future__ import annotations

SHIPPED_CATEGORIES: tuple[tuple[str, str, str | None, str, bool], ...] = (
    ("cat_cash", "Geldopname", None, "banknote", False),
    ("cat_children", "Kinderen", None, "baby", False),
    ("cat_dining", "Eten & Drinken", None, "utensils", False),
    ("cat_entertainment", "Vrije tijd", None, "tv", False),
    ("cat_fixed_costs", "Vaste Lasten", None, "home", False),
    ("cat_groceries", "Boodschappen", None, "shopping-cart", False),
    ("cat_health", "Gezondheid & Verzorging", None, "heart-pulse", False),
    ("cat_income", "Inkomsten", None, "wallet", False),
    ("cat_internal", "Interne Overboeking", None, "arrow-left-right", True),
    ("cat_pets", "Huisdieren", None, "paw-print", False),
    ("cat_savings", "Sparen & Beleggen", None, "piggy-bank", False),
    ("cat_shopping", "Shoppen", None, "shopping-bag", False),
    ("cat_transport", "Vervoer", None, "car", False),
    ("cat_uncategorized", "Ongecategoriseerd", None, "help-circle", True),
    ("cat_wonen", "Wonen", None, "home", False),
    ("cat_education", "Onderwijs & Cursussen", "cat_entertainment", "graduation-cap", False),
    ("cat_other_entertainment", "Overige Ontspanning", "cat_entertainment", "sparkles", False),
    ("cat_sport", "Sport & Fitness", "cat_entertainment", "dumbbell", False),
    ("cat_travel", "Reizen & Vakantie", "cat_entertainment", "plane", False),
    ("cat_childcare", "Kinderopvang", "cat_children", "baby", False),
    ("cat_charity", "Giften & Goede doelen", "cat_fixed_costs", "heart-handshake", False),
    ("cat_insurance", "Verzekeringen", "cat_fixed_costs", "shield", False),
    ("cat_loans", "Leningen & Aflossingen", "cat_fixed_costs", "credit-card", False),
    ("cat_other_fixed_costs", "Overige Vaste Lasten", "cat_fixed_costs", "home", False),
    ("cat_subscriptions", "Abonnementen", "cat_fixed_costs", "tv", False),
    ("cat_tax", "Belasting & Toeslagen", "cat_fixed_costs", "landmark", False),
    ("cat_telecom", "Telefoon & Internet", "cat_fixed_costs", "wifi", False),
    ("cat_personal_care", "Persoonlijke Verzorging", "cat_health", "scissors", False),
    ("cat_income_oneoff", "Eenmalige inkomsten", "cat_income", "gift", False),
    ("cat_income_other", "Overige Inkomsten", "cat_income", "trending-up", True),
    ("cat_salary", "Salaris", "cat_income", "briefcase", False),
    ("cat_clothing", "Kleding", "cat_shopping", "shirt", False),
    ("cat_gifts", "Cadeaus", "cat_shopping", "gift", False),
    ("cat_construction_deposit", "Bouwdepot", "cat_wonen", "landmark", False),
    ("cat_energy", "Gas/Water/Licht", "cat_wonen", "zap", False),
    ("cat_home", "Huis & Tuin", "cat_wonen", "hammer", False),
    ("cat_housing", "Huur & Hypotheek", "cat_wonen", "key-round", True),
    ("cat_renovation", "Verbouwing", "cat_wonen", "hammer", False),
)

#: Shipped categories that stay OUT of income, expenses and cashflow by default (#1301): a
#: construction deposit is the mortgage paying itself out, and an inheritance or a house sale is
#: not a month's income. Every other category starts counted; the reader can change either.
EXCLUDED_FROM_CASHFLOW: frozenset[str] = frozenset({"cat_construction_deposit", "cat_income_oneoff"})

SHIPPED_IDS: frozenset[str] = frozenset(row[0] for row in SHIPPED_CATEGORIES)

#: The English each row above is shown under (`categoryNames.<id>` in en.json; a test holds the
#: two together). The server's own texts are English, so a row still under its shipped name is
#: written there in this one; a name the reader gave stays theirs (#2003).
SHIPPED_ENGLISH_NAMES: dict[str, str] = {
    "cat_cash": "Cash Withdrawal",
    "cat_children": "Children",
    "cat_dining": "Food & Drinks",
    "cat_entertainment": "Leisure",
    "cat_fixed_costs": "Fixed Costs",
    "cat_groceries": "Groceries",
    "cat_health": "Health & Care",
    "cat_income": "Income",
    "cat_internal": "Internal Transfer",
    "cat_pets": "Pets",
    "cat_savings": "Savings & Investments",
    "cat_shopping": "Shopping",
    "cat_transport": "Transport",
    "cat_uncategorized": "Uncategorized",
    "cat_wonen": "Housing",
    "cat_education": "Education & Courses",
    "cat_other_entertainment": "Other Entertainment",
    "cat_sport": "Sports & Fitness",
    "cat_travel": "Travel & Vacations",
    "cat_childcare": "Childcare",
    "cat_charity": "Donations & charities",
    "cat_insurance": "Insurance",
    "cat_loans": "Loans & Repayments",
    "cat_other_fixed_costs": "Other Fixed Costs",
    "cat_subscriptions": "Subscriptions",
    "cat_tax": "Tax & Benefits",
    "cat_telecom": "Phone & Internet",
    "cat_personal_care": "Personal Care",
    "cat_income_oneoff": "One-off income",
    "cat_income_other": "Other Income",
    "cat_salary": "Salary",
    "cat_clothing": "Clothing",
    "cat_gifts": "Gifts",
    "cat_construction_deposit": "Construction deposit",
    "cat_energy": "Gas, Water & Electricity",
    "cat_home": "Home & Garden",
    "cat_housing": "Rent & Mortgage",
    "cat_renovation": "Renovation",
}
_SHIPPED_NAMES: dict[str, str] = {row[0]: row[1] for row in SHIPPED_CATEGORIES}


def english_name(category_id: str, name: str) -> str:
    """`name` as the server's English texts write it: a shipped row's English while it keeps its shipped name."""
    return SHIPPED_ENGLISH_NAMES[category_id] if _SHIPPED_NAMES.get(category_id) == name else name


# THE AMERICAN SET (#1798), beside the tree above and never part of it: no migration builds it, so
# a Dutch installation's tree is the one above, row for row. An installation in the United States
# or Canada (`core.region.categorisation_region`) gets these rows added at its start and when its
# country is chosen (`services/regional_categories.py`); nothing ever removes them. Same columns;
# a parent before its children. Named in English, the language such an installation reads, and
# translated by id (`categoryNames.<id>`) like the rows above.
#
# Credit cards central (the owner's issue): the payment from checking to the card is a transfer
# to it, not an expense — the purchases count on the card — so `cat_card_payment` sits under
# `cat_transfers`, which holds the moves between the reader's own money that the transfer matcher
# cannot pair (a Venmo balance cashed out), and both start out of cash flow. Interest and the
# annual fee are their own item; the car payment and the student loan stand beside the loans; the
# property tax under housing, the sales tax a receipt splits off beside the taxes, tips under food;
# a 401(k) or an IRA and a health savings account are saving.
REGIONAL_CATEGORIES: dict[str, tuple[tuple[str, str, str | None, str, bool], ...]] = {
    "us": (
        ("cat_transfers", "Transfers", None, "arrow-left-right", False),
        ("cat_card_payment", "Credit card payment", "cat_transfers", "credit-card", False),
        ("cat_card_fees", "Card interest & fees", "cat_fixed_costs", "receipt", False),
        ("cat_car_payment", "Car payment", "cat_fixed_costs", "car", False),
        ("cat_student_loan", "Student loan", "cat_fixed_costs", "graduation-cap", False),
        ("cat_sales_tax", "Sales tax", "cat_fixed_costs", "landmark", False),
        ("cat_property_tax", "Property tax", "cat_wonen", "landmark", False),
        ("cat_tips", "Tips", "cat_dining", "coins", False),
        ("cat_retirement", "Retirement (401(k), IRA)", "cat_savings", "piggy-bank", False),
        ("cat_hsa", "Health savings (HSA)", "cat_savings", "heart-pulse", False),
    ),
}

#: The regional rows that start OUT of income, expenses and cash flow, as `EXCLUDED_FROM_CASHFLOW`.
REGIONAL_EXCLUDED_FROM_CASHFLOW: frozenset[str] = frozenset({"cat_transfers", "cat_card_payment"})

REGIONAL_IDS: dict[str, frozenset[str]] = {
    region: frozenset(row[0] for row in rows) for region, rows in REGIONAL_CATEGORIES.items()
}
