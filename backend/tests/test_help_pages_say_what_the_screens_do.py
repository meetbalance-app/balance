"""The help pages from balances to getting started say what the screens do (#2075).

Each test reads one fact out of the code — a condition, a call, a string in a messages file —
and holds the help sentence that describes it to that fact. A page that went on promising
behaviour the app had dropped was found by reading, seventy-three times; here a change on either
side fails.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend" / "src"
HELP = REPO / "docs" / "help"
MESSAGES = {
    lang: json.loads((FRONTEND / f"lib/i18n/messages/{lang}.json").read_text(encoding="utf-8"))
    for lang in ("en", "de")
}
NUMBER_WORDS = {8: "eight", 15: "fifteen"}
ORDINAL_WORDS = {15: "fifteenth"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _page(lang: str, name: str) -> str:
    return _read(HELP / name if lang == "en" else HELP / lang / name)


def _level(line: str) -> int:
    return len(line) - len(line.lstrip("#")) if line.startswith("#") else 0


def _heading_id(line: str) -> str:
    """The id `gen-help.mjs` gives a heading: its explicit `{#id}`, else the slug of its text."""
    explicit = re.search(r"\{#([^}]+)\}\s*$", line)
    if explicit:
        return explicit.group(1)
    text = unicodedata.normalize("NFKD", line.lstrip("#").strip().lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")


def _section(page: str, heading_id: str) -> str:
    """The text under one heading, up to the next heading of the same or a higher level."""
    lines = page.splitlines()
    headings = [i for i, line in enumerate(lines) if _level(line)]
    start = next(i for i in headings if _heading_id(lines[i]) == heading_id)
    level = _level(lines[start])
    end = next((j for j in headings if j > start and _level(lines[j]) <= level), len(lines))
    return "\n".join(lines[start:end])


def _summary(page: str) -> str:
    head = page.split("-->", 1)[0]
    return next(line for line in head.splitlines() if line.startswith("summary:"))


def test_the_balance_check_is_in_the_accounts_own_currency_and_says_when_it_cannot_run() -> None:
    card = _read(FRONTEND / "components/dashboard/accounts/account-card.tsx")
    assert 'formatEur(reconcileData.stored_balance, "exact", account.currency)' in card
    assert "reconcileError.status === 409" in card
    assert 't("accountsPanel.reconcileNoRate")' in card
    page = _page("en", "balances.md")
    section = _section(page, "where-the-sum-starts")
    assert "base currency's sign" not in section
    assert f"> {MESSAGES['en']['accountsPanel']['reconcileNoRate']}" in section


def test_the_add_account_form_is_described_at_its_own_floor_and_fields() -> None:
    form = _read(FRONTEND / "components/dashboard/accounts/manual-account-form.tsx")
    floor = re.search(r"const valid = form\.iban\.trim\(\)\.length >= (\d+)", form)
    checked_from = re.search(r"typedIban\.length < (\d+)", form)
    assert floor and checked_from, "the form's two lengths are no longer where this reads them"
    assert 'selectedKind !== "card"' in form and 't("accountsPanel.balanceAsOf")' in form
    section = _section(_page("en", "balances.md"), "the-form")
    assert f"until the field holds {NUMBER_WORDS[int(floor.group(1))]} characters" in section
    assert f"From the {ORDINAL_WORDS[int(checked_from.group(1))]} character" in section
    assert f"**{MESSAGES['en']['accountsPanel']['balanceAsOf']}**" in section
    assert "opens six fields" not in section


def test_an_account_an_import_makes_starts_without_a_balance() -> None:
    dialog = _read(FRONTEND / "components/dashboard/import-transactions-dialog.tsx")
    create = dialog.split("async function handleCreateManualAccount", 1)[1].split("\n  }\n", 1)[0]
    payload = create.split("const payload: ManualAccountCreate = {", 1)[1].split("};", 1)[0]
    assert "balance" not in payload and "accountCreatedWithoutBalance" in create
    section = _section(_page("en", "balances.md"), "the-form")
    assert "starts the account at zero" not in section
    assert "no balance" in section


@pytest.mark.parametrize(
    ("lang", "longest", "old_summary"),
    [("en", "longest", "lasts 90 days"), ("de", "längste", "hält 90 Tage")],
)
def test_a_link_lasts_what_the_bank_grants(lang: str, longest: str, old_summary: str) -> None:
    client = _read(REPO / "backend/app/services/enable_banking.py")
    assert 'bank.get("maximum_consent_validity")' in client
    page = _page(lang, "banks-and-consent.md")
    section = _section(page, "a-link-lasts-90-days-and-no-longer")
    assert "PSD2" not in section, "the help still calls 90 days the PSD2 ceiling"
    assert longest in section
    assert old_summary not in _summary(page)


@pytest.mark.parametrize(
    ("lang", "old", "new"),
    [
        ("en", "left out of the total", "subtotal into a dash"),
        ("de", "aus der Summe draußen", "nur einen Strich"),
    ],
)
def test_a_currency_with_no_rate_withholds_the_accounts_total(
    lang: str, old: str, new: str
) -> None:
    endpoint = _read(REPO / "backend/app/api/v1/endpoints/accounts.py")
    assert "if any(figure is None for figure in figures):\n            return None" in endpoint
    section = _section(_page(lang, "banks-and-consent.md"), "accounts-panel")
    assert old not in section
    assert new in section


@pytest.mark.parametrize("lang", ["en", "de"])
def test_no_sync_on_record_is_said_only_with_a_bank_linked(lang: str) -> None:
    settings = _read(FRONTEND / "components/settings/sections/sync-settings.tsx")
    assert "config && scheduled" in settings
    assert 't("settings.sync.nextRunUnknown")' in settings
    section = _section(_page(lang, "banks-and-consent.md"), "setting-sync")
    assert MESSAGES[lang]["settings"]["sync"]["nextRunUnknown"].rstrip(".") in section


def test_a_crypto_label_is_saved_by_the_open_rows_save() -> None:
    crypto = _read(FRONTEND / "components/settings/sections/crypto.tsx")
    assert "onBlur" not in crypto
    assert "onClick={saveRow}" in crypto and "closeWithoutSaving" in crypto
    section = _section(_page("en", "brokers-and-investments.md"), "setting-crypto")
    assert "click away to save" not in section and "on hover" not in section
    assert f"**{MESSAGES['en']['common']['save']}**" in section
    assert f"**{MESSAGES['en']['settings']['crypto']['switchOn']}**" in section


def test_a_portfolio_at_cost_reads_level_not_loss() -> None:
    widget = _read(FRONTEND / "components/dashboard/investments-widget.tsx")
    assert 't("investments_widget.answerLevel")' in widget
    section = _section(_page("en", "brokers-and-investments.md"), "card-investments")
    assert "takes the loss wording" not in section
    assert f"*{MESSAGES['en']['investments_widget']['answerLevel']}*" in section


@pytest.mark.parametrize(
    ("lang", "old", "new"),
    [
        ("en", "the pool drops by the\nsame amount", "the pool stays put"),
        ("de", "der Topf sinkt um denselben Betrag", "der Topf bleibt, wie er ist"),
    ],
)
def test_covering_a_red_envelope_leaves_ready_to_assign_where_it_was(
    lang: str, old: str, new: str
) -> None:
    service = _read(REPO / "backend/app/services/budget_envelopes.py")
    signature = service.split("async def compute_ready_to_assign(", 1)[1].split(") ->", 1)[0]
    assert "overspent_total: Money" in signature
    assert "amount: e.shortfall" in _read(FRONTEND / "components/budgets/budgets-red-row.tsx")
    section = _section(_page(lang, "budgets-and-envelopes.md"), "taking-it-from-somewhere-else")
    assert old not in section
    assert new in section


def test_the_detail_names_the_step_in_the_badges_words() -> None:
    drawer = _read(FRONTEND / "components/dashboard/transaction-detail-drawer.tsx")
    assert "<CatSourceBadge source={transaction.categorization_source} />" in drawer
    en = MESSAGES["en"]
    section = _section(_page("en", "categories-and-rules.md"), "4-smart-guessing-as-a-proposal")
    keys = ("bank", "rule", "dictionary", "manual", "model")
    words = [en["transactions"]["catSource"][key] for key in keys]
    assert ", ".join(words[:-1]) + f" or {words[-1]}" in section
    assert en["txnDetail"]["categorizationSource"] in section
    for tooltip in ("sourceRule", "sourceML", "sourceAuto"):
        assert f"*{en['transactions'][tooltip]}*" in section


def test_the_german_passkey_rows_name_no_transports() -> None:
    for screen in ("settings/sections/app-lock.tsx", "mobile/screens/mobile-settings.tsx"):
        assert ".transports" not in _read(FRONTEND / "components" / screen), screen
    assert "auf welchen Wegen" not in _page("de", "security.md")


def test_a_merge_keeps_the_earliest_row() -> None:
    dialog = _read(FRONTEND / "components/dashboard/duplicate-suspects-dialog.tsx")
    assert "const keep = chosen[0];" in dialog
    endpoint = _read(REPO / "backend/app/api/v1/endpoints/transactions.py")
    assert "txns.sort(key=lambda t: t.booking_date)" in endpoint
    section = _section(_page("en", "duplicates.md"), "merging-hides-it-does-not-delete")
    assert "You pick which row to keep" not in section
    assert "earliest" in section


@pytest.mark.parametrize("lang", ["en", "de"])
def test_deleting_a_category_is_undone_rather_than_confirmed(lang: str) -> None:
    settings = _read(FRONTEND / "components/settings/categories-section.tsx")
    remove = settings.split("async function removeCategory", 1)[1].split("\n  }\n", 1)[0]
    assert "if (held !== null) {" in remove
    assert "await confirm(" in remove and "showUndo(" in remove
    section = _section(_page(lang, "errors.md"), "what-never-happens-on-an-error")
    assert f"**{MESSAGES[lang]['common']['undo']}**" in section


@pytest.mark.parametrize(("lang", "old"), [("en", "The third row"), ("de", "Die dritte Zeile")])
def test_the_first_screen_asks_no_base_currency_and_writes_no_numeric_date(
    lang: str, old: str
) -> None:
    setup = _read(FRONTEND / "components/auth/setup-form.tsx")
    assert 'type Step = "credentials" | "enroll" | "recovery" | "recoveryKey";' in setup
    assert "base_currency" not in setup
    assert 'month: style === "heading" ? "long" : "short"' in _read(FRONTEND / "lib/utils.ts")
    section = _section(_page(lang, "getting-started.md"), "setting-region")
    assert old not in section
    assert not re.search(r"\b\d{1,2}[/.-]\d{1,2}[/.-]2026\b", section), "a date in figures"
