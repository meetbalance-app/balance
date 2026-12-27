"""Every alert kind and every copilot tool is classified for what it can send a cloud provider.

WHY REGISTRIES RATHER THAN A FIELD SCAN. The obvious gate is "flag any code that touches a
counterparty field". It was measured over 353 commits before being written, and it does not work:
the field that would have to be watched is `label`, which is 90 of the 118 code references in the
three egress modules and means a category label, an account label, an alert label or a merchant
label depending on where you stand. Roughly a fifth of its uses are counterparties. A gate on it
would fire constantly and be right rarely — the same shape as the code-to-help-page map this
project measured and rejected at 44% noise with zero recall.

What works instead is what `test_every_insight_kind_is_classified` already does: read a registry
the code itself maintains and require a decision per entry. There are three such registries, and
between them they cover the three ways a counterparty can reach a provider. The one tool that
answers many kinds of question is split once more, per intent (#1567):

    insight kinds   7   -> tests/test_assistant_privacy.py
    alert kinds    16   -> here
    copilot tools  12   -> here
    query intents  42   -> here

Under the three sits a list of the doors themselves: every module that calls the provider. It
classifies no content and so guards nothing on its own. What it does is make a new door, a page
that calls the provider without passing through the agent, a decision instead of a line nobody
saw.

An entry nobody classified fails the build. Not because the new entry is necessarily wrong, but
because somebody has to say on what GROUND it may name a counterparty, and the default for an
undecided entry is to withhold.

THE GROUND IS THREE-VALUED, and that matters more than it looks. "Asked for" was the first cut and
it folded two different justifications into one word:

    named by the reader   the shop is already in their question — no disclosure decision exists
    required by function  they asked for the function, not the data; names come because the answer
                          needs them. A NECESSITY argument, not a consent one, and weaker for it
    proactive             nobody asked in either sense — withheld unless the switch is on

One label for the first two makes them interchangeable, which hides the weaker behind the stronger.
Each necessity claim therefore carries a written note saying what it rests on and where it stops
holding, because the thing that makes that ground weak is precisely that it is easy to assert and
hard to check.

═══════════════════════════════════════════════════════════════════════════════════════════════
WHAT THESE TESTS DO NOT COVER — read this before treating a green run as reassurance.

**The egress itself is not guarded.** These check three enumerable registries. They do not check
what actually leaves the machine. Concretely: someone who adds a line to `_recent_brief` — the
snapshot injected ahead of every question — touches NO registry here, and every test in this file
still passes. That is exactly how #469 happened: the leak was in the grounding brief, which is
assembled by hand and belongs to no list.

Two of #469's three paths would still be invisible to these tests today. They are a tripwire on
three specific doors, not a fence around the building.

**A green run means: nobody added an unclassified alert kind or tool.** It does not mean the
privacy boundary is held. Reading it as the second is the error that started this work — seven
green gates over four pages that were false.
═══════════════════════════════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

from app.schemas.assistant import INTENTS
from app.services import alerts as alerts_module
from app.services import assistant_agent

# ── alert kinds ───────────────────────────────────────────────────────────────

#: Alert kinds whose `label` is a category, an account or a fixed phrase. Safe to name to a
#: provider: the screen promises category and account names outright, and a fixed phrase carries
#: nothing of the reader's.
#:
#: The counterparty-labelled ones are NOT listed here — they live in
#: `assistant_agent._COUNTERPARTY_ALERT_KINDS`, next to the code that withholds them, so the
#: withholding and the classification cannot drift apart.
SAFELY_LABELLED_ALERT_KINDS = frozenset({
    "budget_overrun",           # row.category_name
    "budget_pace",              # row.category_name
    "card_settlement_unknown",  # the card account's name
    "card_sign_unestablished", # the card account's name
    "transfer_leg_loose",       # the account's name (#603)
    "low_balance",              # acc.name
    "goal_risk",                # acc.name
    "low_disk",                 # "Disk space low"
    "backup_stale",             # "Backup out of date"
    "backup_unverified",        # four fixed phrases
    "backup_offsite_missing",   # two fixed phrases
    "backup_recovery_key_missing",  # "No recovery key for the backups"
    "sync_error",               # i18n keys, no user data
    "history_gap",              # "Net-worth history has gaps"
    "month_unclosed",           # a count of months, e.g. "3 past month(s) never closed"
    "months_closed",            # a count of months, e.g. "3 past month(s) closed" (#2186)
    "double_import",            # "A statement looks imported twice"
})


def test_every_alert_kind_is_classified() -> None:
    """A new alert kind must be named as counterparty-labelled or as safe. Silence is not an answer.

    Four of the sixteen label themselves with a merchant, and those four are withheld from the
    copilot's grounding brief while the transactions switch is off. A seventeenth kind that
    labelled itself with a merchant and went unclassified would be sent — which is the defect this
    test exists to make impossible to add by accident.
    """
    emitted = set(re.findall(r'kind="([a-z_]+)"', inspect.getsource(alerts_module)))
    assert emitted, "no alert kinds found — this test is looking in the wrong place"

    unclassified = emitted - SAFELY_LABELLED_ALERT_KINDS - assistant_agent._COUNTERPARTY_ALERT_KINDS
    assert not unclassified, (
        f"alert kind(s) {sorted(unclassified)} are classified nowhere. Decide what their `label=` "
        "carries: a merchant goes in assistant_agent._COUNTERPARTY_ALERT_KINDS, a category, an "
        "account or a fixed phrase goes in SAFELY_LABELLED_ALERT_KINDS here. If you are unsure, "
        "the safe answer is the first."
    )


def test_no_alert_kind_is_classified_twice() -> None:
    """The two sets are a partition. An overlap means one of them is a guess."""
    both = SAFELY_LABELLED_ALERT_KINDS & assistant_agent._COUNTERPARTY_ALERT_KINDS
    assert not both, f"alert kind(s) {sorted(both)} are in both classifications"


# ── copilot tools ─────────────────────────────────────────────────────────────

#: THE GROUNDS A TOOL HAS FOR NAMING A COUNTERPARTY. Three values, not two.
#:
#: "Asked for" was the first cut and it folded two different grounds into one word, which made
#: them look interchangeable. They are not: one is the reader supplying the datum, the other is
#: the tool needing it. A register that cannot tell them apart hides the weaker one behind the
#: stronger.

#: The name is ALREADY IN THE PROMPT, so there is no disclosure decision to make — the datum came
#: from the reader. This is the strongest of the three grounds and needs no further defence.
#:
#: Empty since #1567. `query` stood here on the claim that `top_merchants` answers a question the
#: reader wrote with the shop in it. It does not: "who did I pay the most?" names no shop, and nine
#: intents hand back shops nobody mentioned. It moved to TOOLS_PSEUDONYMISED_WHEN_OFF, and its
#: intents are classified one by one below.
TOOLS_NAMING_ON_USER_MENTION: frozenset[str] = frozenset()

#: The reader asked for the FUNCTION, not for the data. Names come along because the answer cannot
#: be given without them. That is a necessity argument, not a consent argument, and it is weaker —
#: so every entry here carries a note in `CLASSIFICATION_NOTES` saying what the necessity rests on
#: and where it stops holding. `test_necessity_claims_state_their_basis` enforces that.
TOOLS_NAMING_BY_NECESSITY: frozenset[str] = frozenset()

#: The answer names counterparties with sharing ON and carries numbers or categories instead with it
#: OFF (#1350). `recurring` was a necessity claim, and its note below named this exact change as the
#: one to make if that claim stopped holding; it stopped holding when the setting's own sentence said
#: nothing names a shop. `breakdown` is a split per merchant and was listed as naming none. `query`
#: followed in #1567: a row that names a shop the question did not goes as "shop 1", "shop 2".
TOOLS_PSEUDONYMISED_WHEN_OFF = frozenset({
    "recurring",
    "breakdown",
    "query",
})

#: Nobody asked, in either sense. These hand back a counterparty on the tool's own initiative, and
#: are withheld while the transactions switch is off — asserted against the code, not just declared.
TOOLS_NAMING_PROACTIVELY = frozenset({
    "transactions",  # the rows themselves
    "insights",      # six of seven kinds carry merchant + cent-exact amount + date
    "explain",       # the largest one-off expenses: counterparty_name or description, amount, date
})

#: What a necessity claim rests on, and where it breaks. Written out because the thing that makes
#: this ground weak is precisely that it is easy to state and hard to check.
CLASSIFICATION_NOTES: dict[str, str] = {
    "recurring": (
        "WHO APPLIES THE NECESSITY TEST: not the reader, and not deterministic code. The model's "
        "own tool selection does. That is the whole of the basis, and it is why this sat in a "
        "weaker class than a name the reader typed.\n\n"
        "WHERE IT HOLDS: 'what can I cancel?' cannot be answered without naming the subscriptions. "
        "The names are the answer.\n\n"
        "WHERE IT BREAKS: 'how is my month going?' is answerable without a single subscription "
        "name — but the model may reach for `recurring` anyway because it finds the context "
        "useful. The tool returns the same merchant labels, and the ground for sending them has "
        "quietly gone. Nothing in the code notices.\n\n"
        "THE ALTERNATIVE, WEIGHED AND NOT TAKEN: hand the model pseudonyms — 'Subscription A, "
        "13.99/month, entertainment' — and resolve A back to the real name in the UI, locally. "
        "The function survives; what thins is the advice, because the model can no longer see "
        "that two of the pseudonyms are both streaming services and overlap. That is a real "
        "capability loss rather than a fatal one, and an earlier note in this repository said "
        "gating `recurring` would 'break the feature', which was too strong. If the necessity "
        "basis above is ever judged insufficient, THIS is the change to make — not switching the "
        "tool off."
    ),
}

#: Tools whose answer is a figure, a category or a security the reader named.
TOOLS_WITHOUT_COUNTERPARTIES = frozenset({
    "affordability",
    "compare",
    "holdings",
    "category_variation",
    "chart",
})

_ALL_CLASSIFIED = (
    TOOLS_NAMING_ON_USER_MENTION
    | TOOLS_NAMING_BY_NECESSITY
    | TOOLS_NAMING_PROACTIVELY
    | TOOLS_PSEUDONYMISED_WHEN_OFF
    | TOOLS_WITHOUT_COUNTERPARTIES
)


def _dispatched_tools() -> set[str]:
    return set(
        re.findall(
            r'data\.get\("tool"\)\s*==\s*"([a-z_]+)"',
            inspect.getsource(assistant_agent),
        )
    )


def test_every_tool_is_classified() -> None:
    """A tool added to the dispatch without a decision fails here.

    The set has been twelve since the repository's first commit, so this is expected to sit quiet
    for a long time. That is the point: it costs nothing while nothing changes, and the one time
    it fires there is data leaving the machine that should not.
    """
    dispatched = _dispatched_tools()
    assert dispatched, "no tools found in the dispatch — this test is looking in the wrong place"

    unclassified = dispatched - _ALL_CLASSIFIED
    assert not unclassified, (
        f"copilot tool(s) {sorted(unclassified)} are classified nowhere. Decide on what GROUND the "
        "tool may name a counterparty: the reader put the name in the prompt themselves "
        "(TOOLS_NAMING_ON_USER_MENTION), the answer cannot be given without it "
        "(TOOLS_NAMING_BY_NECESSITY, and write the note), nobody asked at all "
        "(TOOLS_NAMING_PROACTIVELY, and gate it on share_transactions), or there is no "
        "counterparty to ground (TOOLS_WITHOUT_COUNTERPARTIES). If you are unsure, the safe "
        "answer is TOOLS_NAMING_PROACTIVELY."
    )


def test_no_tool_is_classified_twice() -> None:
    """The three sets are a partition. An overlap means one of them is a guess."""
    sizes = (
        len(TOOLS_NAMING_ON_USER_MENTION)
        + len(TOOLS_NAMING_BY_NECESSITY)
        + len(TOOLS_NAMING_PROACTIVELY)
        + len(TOOLS_PSEUDONYMISED_WHEN_OFF)
        + len(TOOLS_WITHOUT_COUNTERPARTIES)
    )
    assert sizes == len(_ALL_CLASSIFIED), "a tool is in more than one classification"


def test_classification_names_no_tool_the_dispatch_lost() -> None:
    """A tool removed from the dispatch and left in a set here is a stale claim about the app."""
    stale = _ALL_CLASSIFIED - _dispatched_tools()
    assert not stale, f"classified but no longer dispatched: {sorted(stale)}"


def test_withheld_tools_are_actually_gated() -> None:
    """Classifying a tool as withheld does not withhold it. This checks the code does.

    Naming a tool in TOOLS_NAMING_PROACTIVELY is a claim about behaviour, and a claim
    nobody checks is how `docs/help/` ended up with four false pages. So the claim is checked: the
    tool's own dispatch branch has to reach `share_transactions`.
    """
    source = inspect.getsource(assistant_agent)
    for tool in sorted(TOOLS_NAMING_PROACTIVELY | TOOLS_PSEUDONYMISED_WHEN_OFF):
        start = source.index(f'data.get("tool") == "{tool}"')
        # Up to the next dispatch branch, or a generous window for the last one.
        following = [
            source.index(f'data.get("tool") == "{other}"')
            for other in _dispatched_tools()
            if source.index(f'data.get("tool") == "{other}"') > start
        ]
        branch = source[start : min(following)] if following else source[start : start + 2500]
        assert "share_transactions" in branch, (
            f"`{tool}` is classified as naming a counterparty proactively, so it must be gated "
            "while the transactions switch is off — and its "
            "dispatch branch never mentions share_transactions. Either gate it, or move it to the "
            "classification that matches what it really does."
        )


def test_necessity_claims_state_their_basis() -> None:
    """A necessity claim without a written basis is the kind that disappears into a register.

    `TOOLS_NAMING_ON_USER_MENTION` needs no note: the reader put the name in the prompt, so there
    is nothing to justify. `TOOLS_NAMING_BY_NECESSITY` is different — somebody decided that an
    answer cannot be given without a counterparty, and that decision rests on something. This
    requires it to be written down, and to say where it fails, not only where it holds.
    """
    for tool in sorted(TOOLS_NAMING_BY_NECESSITY):
        note = CLASSIFICATION_NOTES.get(tool, "")
        assert note, (
            f"`{tool}` claims a counterparty is necessary to answer, and says nothing about why. "
            "Add a note to CLASSIFICATION_NOTES: who applies the necessity test, where it holds, "
            "and where it breaks."
        )
        assert "WHERE IT BREAKS" in note, (
            f"`{tool}`'s note says where the necessity holds and not where it fails. A ground that "
            "is only ever described working is a ground nobody has tested."
        )


def test_notes_describe_tools_that_exist() -> None:
    """A note about a tool nobody dispatches any more is a stale claim about the app."""
    stale = set(CLASSIFICATION_NOTES) - _dispatched_tools()
    assert not stale, f"notes for tools no longer dispatched: {sorted(stale)}"


# ── query intents ─────────────────────────────────────────────────────────────

#: `query` intents whose rows are figures, categories, accounts or fixed phrases. Safe to send as
#: they are: the screen promises category and account names outright.
#:
#: The intents whose rows can name a counterparty are NOT listed here. They live in
#: `assistant_agent._COUNTERPARTY_QUERY_INTENTS`, next to the code that numbers them, so the
#: numbering and the classification cannot drift apart.
QUERY_INTENTS_WITHOUT_COUNTERPARTY_ROWS = frozenset({
    "spend_by_category",     # no rows
    "spend_at_merchant",     # no rows; the shop is the question's own entity
    "top_categories",        # category names
    "income_total",          # no rows
    "expense_total",         # no rows
    "cashflow",              # no rows
    "net_worth",             # no rows
    "account_balance",       # no rows
    "transaction_count",     # no rows
    "financial_health",      # the score and its four parts, fixed phrases
    "savings_rate",          # no rows
    "average_spend",         # no rows
    "budget_status",         # category names
    "forecast_month",        # two fixed phrases
    "compare_spending",      # two fixed phrases
    "last_payment",          # no rows; the payee is in the answer's entity, which is not sent
    "safe_to_spend",         # two fixed phrases
    "month_summary",         # three fixed phrases and a category name
    "biggest_change",        # category names
    "goal_progress",         # the goal accounts' names
    "net_worth_trend",       # two fixed phrases
    "average_transaction",   # no rows
    "remaining_budget",      # category names
    "payment_frequency",     # no rows
    "category_share",        # no rows
    "biggest_subscription",  # no rows; the name is in the answer's entity, as for last_payment
    "account_list",          # account names
    "spending_per_day",      # no rows
    "merchant_count",        # no rows; a count
    "first_payment",         # no rows; as for last_payment
    "recurring_count",       # no rows; a count
    "recurring_expense_count",  # no rows; a count
    "time_to_goal",          # two fixed phrases
    "explain_period",        # the explanation's category movers
})


def test_every_query_intent_is_classified() -> None:
    """A new `query` intent must say whether its rows can name a counterparty (#1567).

    `query` was classified as one tool, under "the reader named it", and nine of its intents return
    shops the reader never mentioned: `top_merchants` answers "who did I pay the most?". An intent
    classified nowhere fails here. The safe answer for one nobody is sure of is the code's set,
    whose rows go numbered while sharing is off.
    """
    counterparty = assistant_agent._COUNTERPARTY_QUERY_INTENTS
    unclassified = set(INTENTS) - QUERY_INTENTS_WITHOUT_COUNTERPARTY_ROWS - counterparty
    assert not unclassified, (
        f"query intent(s) {sorted(unclassified)} are classified nowhere. Decide what the labels of "
        "their rows carry: a merchant, a payer or a recurring charge goes in "
        "assistant_agent._COUNTERPARTY_QUERY_INTENTS, a category, an account or a fixed phrase goes "
        "in QUERY_INTENTS_WITHOUT_COUNTERPARTY_ROWS here. If you are unsure, the safe answer is the "
        "first."
    )
    both = QUERY_INTENTS_WITHOUT_COUNTERPARTY_ROWS & counterparty
    assert not both, f"query intent(s) {sorted(both)} are in both classifications"
    stale = (QUERY_INTENTS_WITHOUT_COUNTERPARTY_ROWS | counterparty) - set(INTENTS)
    assert not stale, f"classified but no longer an intent: {sorted(stale)}"


# ── provider call sites ───────────────────────────────────────────────────────

APP_DIR = Path(assistant_agent.__file__).resolve().parents[1]

#: Every module that sends the assistant's provider a request, and what it sends. The registries
#: above classify what travels through the agent and its brief; this names the doors, so a module
#: that calls the provider without passing through the agent (the Insights page's "Why?" is one)
#: is a decision rather than a line nobody saw. Category proposals (`model_proposals.py`) reach
#: Anthropic through a client of their own, under a switch of their own, and are no door of this
#: provider.
PROVIDER_CALL_SITES: dict[str, str] = {
    "services/llm_providers.py": "the question text and a fixed intent schema (`/ask` parsing)",
    "services/assistant_agent.py": "the conversation, the brief and the tools' results, gated per tool above",
    "services/copilot_digest.py": "aggregates and category names; an alert naming a merchant goes by its kind",
    "services/insight_why.py": "one finding's category-level figures; merchants and a payment only with sharing on",
}

#: Call sites that send no ledger data at all, and so have no switch to read.
CALL_SITES_WITHOUT_LEDGER_DATA = frozenset({"services/llm_providers.py"})

_PROVIDER_CALL = re.compile(r"(?<!def )\b(?:chat_completion|stream_completion)\(")


def _provider_call_sites() -> set[str]:
    return {
        path.relative_to(APP_DIR).as_posix()
        for path in APP_DIR.rglob("*.py")
        if _PROVIDER_CALL.search(path.read_text(encoding="utf-8"))
    }


def test_every_provider_call_site_is_registered() -> None:
    """A module that calls the provider and stands on no list sends what nobody decided on."""
    found = _provider_call_sites()
    assert found, "no call to the provider found — this test is looking in the wrong place"
    unregistered = found - set(PROVIDER_CALL_SITES)
    assert not unregistered, (
        f"{sorted(unregistered)} call the provider and are registered nowhere. Add each to "
        "PROVIDER_CALL_SITES with what it sends, and gate every counterparty in it on "
        "share_transactions."
    )


def test_registered_call_sites_still_call_the_provider() -> None:
    """A door that no longer exists is a stale claim about the app."""
    stale = set(PROVIDER_CALL_SITES) - _provider_call_sites()
    assert not stale, f"registered but no longer calling the provider: {sorted(stale)}"


def test_every_call_site_that_sends_ledger_data_reads_the_switch() -> None:
    """Registering a door does not gate it; a door that sends ledger data must at least read the switch."""
    for site in sorted(set(PROVIDER_CALL_SITES) - CALL_SITES_WITHOUT_LEDGER_DATA):
        source = (APP_DIR / site).read_text(encoding="utf-8").lower()
        assert "share_transactions" in source, (
            f"{site} sends ledger data to the provider and never reads share_transactions"
        )
