"""Ten help passages that described the app differently from how it behaves (#2109).

Each test reads the fact out of the code where it can — a call, a limit, a filter, a string in a
messages file — and holds the help sentence that describes it to that fact, so a change on either
side fails here rather than leaving a reader with a wrong expectation.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "backend" / "app"
HELP = REPO / "docs" / "help"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _page(name: str, lang: str = "en") -> str:
    return _read(HELP / name if lang == "en" else HELP / lang / name)


def _paragraph(page: str, needle: str) -> str:
    """The one paragraph (blank-line separated) that holds `needle`."""
    found = [block for block in re.split(r"\n\s*\n", page) if needle in block]
    assert len(found) == 1, f"expected one paragraph holding {needle!r}, found {len(found)}"
    return found[0]


def test_the_copy_before_a_reset_says_older_copies_are_pruned_but_the_newest_of_each_kind_stays() -> None:
    backup = _read(APP / "services" / "database_backup.py")
    assert "prune_copies(target_dir, source.name, get_settings().AUTO_BACKUP_RETAIN_DAYS)" in backup
    assert "or tag not in tags" in backup
    for lang, name, kept in (
        ("en", "banks-and-consent.md", "newest copy of each kind"),
        ("en", "how-balance-learns.md", "newest copy of each kind"),
        ("de", "banks-and-consent.md", "die neueste jeder Art"),
    ):
        paragraph = _paragraph(_page(name, lang), "backups/manual")
        assert kept in paragraph, f"{lang}/{name}: the copy's paragraph does not say which copy always stays"
        assert "Snapshots" in paragraph or "snapshots" in paragraph, f"{lang}/{name}: no word on the pruning"


def _glossary_entry(anchor: str) -> str:
    page = _page("glossary.md")
    start = page.index(f"{{#{anchor}}}")
    return page[start : page.index("\n### ", start)]


def test_total_spending_names_the_split_that_keeps_its_halves_from_the_expenses_figure() -> None:
    dashboard = _read(APP / "api" / "v1" / "endpoints" / "dashboard.py")
    helpers = _read(APP / "api" / "v1" / "endpoints" / "_dashboard_helpers.py")
    assert "raw_uncat = exact_figures.difference(spent_per_part, grand_total)" in dashboard
    assert "``total_spend``\n    counts per part, as the slices do, and the KPI by the category the row is filed under" in helpers
    entry = _glossary_entry("g-total-spending")
    assert "exactly" not in entry, "the halves do not always equal Expenses: the entry may not say exactly"
    assert "except" in entry and "split" in entry and "left out of the totals" in entry and "per part" in entry


def test_the_security_page_names_the_password_floor_and_ceiling_the_server_holds() -> None:
    schema = _read(APP / "schemas" / "auth.py")
    floor = re.search(r"^MIN_PASSWORD_LENGTH = (\d+)$", schema, re.M)
    assert floor is not None
    ceilings = set(re.findall(r"min_length=MIN_PASSWORD_LENGTH,\s*max_length=(\w+)", schema))
    assert len(ceilings) == 1, ceilings
    ceiling = ceilings.pop()
    if not ceiling.isdigit():
        named = re.search(rf"^{ceiling} = (\d+)$", schema, re.M)
        assert named is not None, ceiling
        ceiling = named.group(1)
    en = _paragraph(_page("security.md"), "The password has a floor")
    de = _paragraph(_page("security.md", "de"), "Das Passwort muss mindestens")
    assert f"**{floor.group(1)} characters**" in en and f"**{floor.group(1)} Zeichen**" in de
    assert f"ceiling of {ceiling}" in en, "the English page does not name the password's ceiling"
    assert f"höchstens {ceiling}" in de, "the German page does not name the password's ceiling"


def _strings(tree: object) -> list[str]:
    if isinstance(tree, dict):
        return [s for value in tree.values() for s in _strings(value)]
    return [tree] if isinstance(tree, str) else []


def test_what_balance_does_lists_the_contract_fields_the_form_has() -> None:
    messages = REPO / "frontend" / "src" / "lib" / "i18n" / "messages"
    en = json.loads(_read(messages / "en.json"))
    assert en["subscriptions"]["profileContractEndDate"] == "Contract end date"
    assert en["subscriptions"]["profileNoticePeriodLabel"] == "Notice period (days)"
    assert not [s for s in _strings(en) if "renewal date" in s.lower()], "the form gained a renewal date"
    for lang, end_date, renewal in (
        ("en", "an end date, a notice period", "renewal date"),
        ("de", "ein Enddatum, eine Kündigungsfrist", "Verlängerungsdatum"),
    ):
        line = next(line for line in _page("what-balance-does.md", lang).splitlines() if "forecast-and-subscriptions.md" in line and ("contract" in line or "Vertrag" in line))
        assert end_date in line, f"{lang}: the contract line does not name an end date"
        assert renewal not in line, f"{lang}: the contract line names a renewal date the form does not have"


def test_couldnt_load_models_names_the_provider_with_no_key_saved() -> None:
    endpoint = _read(APP / "api" / "v1" / "endpoints" / "assistant.py")
    screen = _read(REPO / "frontend" / "src" / "components" / "settings" / "sections" / "assistant.tsx")
    assert 'error="No API key configured."' in endpoint
    assert re.search(r"if \(res\.error\) \{[^}]*settings\.assistant\.modelsLoadFailed", screen)
    line = next(line for line in _page("copilot.md").splitlines() if "Couldn't load models." in line)
    assert "no key is saved for this provider" in line, "the entry leaves out the provider with no key"


def test_training_and_resort_say_rows_filed_from_the_selection_bar_or_kept_by_forget_teach_nothing() -> None:
    services = APP / "services"
    declined = "Transaction.memory_declined.is_(False)"
    assert declined in _read(services / "categorization_ml.py").split("_TRAINING_ROWS = (", 1)[1].split(")\n", 1)[0]
    assert _read(services / "category_memory.py").count(declined) >= 3
    assert ".values(memory_declined=True)" in _read(services / "categorization_reset.py")
    bar = _read(REPO / "frontend" / "src" / "components" / "dashboard" / "transaction-selection-actions.tsx")
    assert "remember: false" in bar
    page = _page("how-balance-learns.md")
    training = _paragraph(page, "**What it trains on: your own choices, and nothing else.**")
    resort = next(line for line in page.splitlines() if line.startswith("1. It drops the learned names"))
    for name, passage in (("what it trains on", training), ("Re-sort step 1", resort)):
        assert "selection bar" in passage, f"{name}: no word on rows filed from the selection bar"
        assert "**Forget**" in passage, f"{name}: no word on rows a Forget left in place"


def _messages(lang: str) -> dict:
    return json.loads(_read(REPO / "frontend" / "src" / "lib" / "i18n" / "messages" / f"{lang}.json"))


def test_the_add_account_form_defaults_to_the_countrys_currency_before_the_base() -> None:
    form = _read(REPO / "frontend" / "src" / "components" / "dashboard" / "accounts" / "manual-account-form.tsx")
    assert "value={form.currency ?? region?.currency ?? getBaseCurrency()}" in form
    sentence = next(line for line in _page("balances.md").splitlines() if line.startswith("**Currency** defaults to"))
    assert sentence.startswith("**Currency** defaults to the currency of the installation's country"), sentence[:80]


def test_the_accounts_heading_is_quoted_as_the_screen_writes_it() -> None:
    for lang, needle in (("en", "**Your accounts, grouped and totaled.**"), ("de", "**Deine Konten, gruppiert und summiert.**")):
        line = _messages(lang)["accountsPanel"]["totalLineConverted"].replace("{count}", "n")
        paragraph = _paragraph(_page("banks-and-consent.md", lang), needle)
        assert f"*{line}*" in paragraph, f"{lang}: the heading is not quoted as {line!r}"
    assert "in Euro" not in _paragraph(_page("banks-and-consent.md", "de"), "**Deine Konten, gruppiert und summiert.**")


def test_a_wallets_sync_is_in_the_opened_row() -> None:
    crypto = _read(REPO / "frontend" / "src" / "components" / "settings" / "sections" / "crypto.tsx")
    closed = crypto.split("if (!isOpen) {", 1)[1].split("\n  }\n", 1)[0]
    assert 't("settings.crypto.sync")' not in closed, "a closed row now shows Sync: the help's 'opened row' is wrong"
    assert 't("settings.crypto.sync")' in crypto
    line = next(line for line in _page("brokers-and-investments.md").splitlines() if "does that one wallet now" in line)
    assert "refresh arrow on a row" not in line
    assert "in an opened row" in line


def test_every_list_of_what_proposals_send_names_the_four_digit_exception() -> None:
    from app.services.model_proposals import _scrub

    assert _scrub("Albert Heijn 1234") == "Albert Heijn 1234"
    assert "12345" not in _scrub("Albert Heijn 12345")
    exceptions = {"en": ("four digits", "a short number on its own"), "de": ("vier Ziffern",)}
    promises = {"en": "never an amount", "de": "nie ein Betrag"}
    found = 0
    for lang, folder in (("en", HELP), ("de", HELP / "de")):
        for path in sorted(folder.glob("*.md")):
            for line in _read(path).splitlines():
                if promises[lang] not in line:
                    continue
                found += 1
                assert any(e in line for e in exceptions[lang]), (
                    f"{lang}/{path.name}: says {promises[lang]!r} without the bare number of up to four digits "
                    "that stays in a counterparty's name"
                )
    assert found >= 3, "the pages that promise no amount were not found"
