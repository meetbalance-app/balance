"""Nine texts that had stopped saying what the code does (#2159).

A help page, a German translation, a script's comment, two model docs, a module docstring, a row of
the security rules and three frontend comments each described behaviour from before a change that
did not reach them. Each test reads the fact out of the code — a call, a label in a messages file, a
constant, a function's answer — and holds the text that describes it to that fact, so a change on
either side fails.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import unicodedata
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend" / "src"
HELP = REPO / "docs" / "help"
MESSAGES = {
    lang: json.loads((FRONTEND / f"lib/i18n/messages/{lang}.json").read_text(encoding="utf-8"))
    for lang in ("en", "de")
}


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


# ── 1. The investments page names the Sync that does every wallet ─────────────


def test_the_crypto_section_names_the_sync_that_does_every_wallet() -> None:
    """The pill on the card that adds the wallets up syncs each of them, not one (`crypto.tsx`)."""
    crypto = _read(FRONTEND / "components/settings/sections/crypto.tsx")
    assert "list.map((w) => syncAll.mutateAsync(w.id))" in crypto
    # The pill syncs the wallets that are on; a switched-off one is skipped (the page says so).
    call = "onClick={() => void syncEverything(list.filter((w) => w.is_active))}"
    assert crypto.count(call) == 2
    pill = crypto.index(call)
    assert 't("settings.workingTitle")' in crypto[pill - 400 : pill]
    assert 't("settings.crypto.sync")' in crypto[pill : pill + 400]
    assert "**Sync** skips it" in _page("en", "brokers-and-investments.md")

    labels = MESSAGES["en"]["settings"]
    section = _section(_page("en", "brokers-and-investments.md"), "setting-crypto")
    pill_named = rf"\*\*{labels['crypto']['sync']}\*\* beside \*{labels['workingTitle']}\*"
    assert re.search(pill_named + r"[^.]*\bevery wallet\b", section), section


# ── 2. The German security page names the offer its English page names ───────


def test_the_german_sessions_section_names_the_offer_its_english_section_names() -> None:
    """After a new authenticator or a passkey added or deleted, the screen offers to sign out the
    other devices (#2123); a translated page says what its English page says (#496)."""
    names = {lang: MESSAGES[lang]["settingsSessions"]["signOutOthers"] for lang in ("en", "de")}
    english = _section(_page("en", "security.md"), "setting-sessions")
    german = _section(_page("de", "security.md"), "setting-sessions")
    assert f"**{names['en']}**" in english
    assert f"**{names['de']}**" in german


# ── 3. No file says the passkey origin falls back to the browser's own Origin ─


#: What `_request_origin` did before #2020, in the words three files used for it.
_OLD_ORIGIN = "falls back to the browser's own `Origin`"


def _prose(text: str) -> str:
    """A text with each line's comment leader dropped and its lines joined, so a sentence a
    comment wraps reads as one."""
    return " ".join(re.sub(r"^\s*(?:#|//|/?\*+/?)?\s*", "", line) for line in text.splitlines())


def test_no_tracked_file_says_the_passkey_origin_falls_back_to_the_browsers_origin() -> None:
    """Since #2020 the expected origin's host is the RP ID's and only the port comes from the
    request; `system.py` and `ci.yml` were rewritten in #2114, `scripts/e2e_local.sh` was not."""
    tracked = subprocess.run(  # list-form, no shell
        ["git", "ls-files", "-z"],  # git from PATH
        cwd=REPO, capture_output=True, check=True,
    ).stdout.split(b"\x00")
    stale = []
    for item in tracked:
        path = REPO / item.decode("utf-8")
        if not item or path == Path(__file__).resolve() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if _OLD_ORIGIN in _prose(text):
            stale.append(path.relative_to(REPO).as_posix())
    assert stale == []
    assert "the RP ID's host" in _prose(_read(REPO / "scripts/e2e_local.sh"))


# ── 5. A currency with no rate is withheld, and a target is in the base currency ─


#: How the backend described `fx.to_eur` before it returned NaN: a fallback to a rate of one.
_ONE_TO_ONE = re.compile(r"valued\s+\*\*1:1|1:1 as if it were EUR")


def test_no_backend_docstring_says_a_currency_with_no_rate_is_valued_one_to_one() -> None:
    from app.services import fx, fx_health

    # What the code does: no rate, no figure.
    assert math.isnan(fx.to_eur(100.0, "XTS", {}))
    stale = [
        path.relative_to(REPO).as_posix()
        for path in sorted((REPO / "backend/app").rglob("*.py"))
        if _ONE_TO_ONE.search(_read(path))
    ]
    assert stale == []
    assert "withheld" in (fx_health.__doc__ or "").lower()


def test_a_targets_amount_is_documented_in_the_base_currency() -> None:
    from app.models.category import Category

    doc = Category.__table__.c.target_amount.doc or ""
    assert "amount in EUR" not in doc
    assert "base currency" in doc
    # Its exact twin says the same.
    assert "base currency" in (Category.__table__.c.target_amount_minor.doc or "")


# ── 6. The data levels say a client's address is logged in clear ──────────────


def test_the_personal_data_level_says_a_client_address_is_logged_in_clear() -> None:
    """The redaction filter masks no network address, and the access line and a security event
    name the client's (#2113, #2096); the level-2 row of the data levels said every log line masks
    the login audit's addresses."""
    from app.core.redaction import redact_sensitive_text

    for address in ("192.0.2.7", "2001:db8::7"):
        for line in (
            f"request GET /api/v1/accounts -> 401 in 3ms (failed, client='{address}', subject=-)",
            f"security event kind=login_brake client='{address}'",
        ):
            assert redact_sensitive_text(line) == line
    rules = _read(REPO / "docs/rules/security.md")
    row = next(line for line in rules.splitlines() if line.lstrip().startswith("| 2. Personal"))
    assert re.search(r"masked in every log line[^|;]*, except a client's network address", row)
    assert re.search(r"except a client's network address[^|;]*\bin clear\b", row), row


# ── 7. The German savings pace averages whole calendar months ─────────────────


def test_the_german_savings_pace_averages_whole_calendar_months_six_at_most() -> None:
    """Since #1741 the pace averages the whole months an account was seen, six at most; it was
    the growth over 183 days divided by six. The English page follows the code; the German did
    not."""
    trends = _read(REPO / "backend/app/api/v1/endpoints/dashboard_trends.py")
    assert "_GOAL_PACE_MAX_MONTHS = 6\n" in trends
    english = _section(_page("en", "budgets-and-envelopes.md"), "what-on-track-tests")
    german = _section(_page("de", "budgets-and-envelopes.md"), "what-on-track-tests")
    assert "whole calendar months" in english and "six at most" in english
    assert "183" not in english and "183" not in german
    assert "ganzen Kalendermonate" in german and "höchstens sechs" in german


# ── 8. The target date's doc counts the kinds that carry no date ──────────────


def test_the_target_date_doc_counts_the_kinds_that_carry_no_date() -> None:
    from app.models.category import TARGET_TYPES, Category

    dated = ("byDate", "yearly")
    assert set(dated) <= set(TARGET_TYPES)
    words = {4: "four", 5: "five", 6: "six", 7: "seven"}
    doc = Category.__table__.c.target_date.doc or ""
    assert all(f"`{kind}`" in doc for kind in dated)
    assert f"the other {words[len(TARGET_TYPES) - len(dated)]}." in doc


# ── 9. The report's comments say a currency with no rate is withheld ──────────


#: Where the report carries the held currencies that no rate converts, and the line below the
#: comment that says what they mean.
_NO_RATE_FIELDS = (
    ("components/reports/builder/layout-grid-canvas.tsx", "fxEstimateCurrencies?: string[];"),
    ("components/reports/builder/report-print-document.tsx", "fxEstimateCurrencies?: string[];"),
    ("lib/report-pdf-finish.ts", "  fxEstimate: string;\n  widgets:"),
)
_ESTIMATED_ONE_TO_ONE = re.compile(r"\b1:1 estimate|valued 1:1", re.IGNORECASE)


def _comment_above(source: str, anchor: str) -> str:
    end = source.index(anchor)
    comment = source[source.rindex("/**", 0, end) : end]
    assert comment.rstrip().endswith("*/"), "the anchor has no comment directly above it"
    return comment


def test_the_report_comments_say_a_currency_with_no_rate_is_withheld() -> None:
    """Since ADR-0045 a figure in a currency no rate converts is withheld; the API's types say so,
    and three comments in the report builder and the PDF finish still called it a 1:1 estimate."""
    assert "withheld (`null`), never estimated 1:1" in _read(FRONTEND / "lib/types.ts")
    for name, anchor in _NO_RATE_FIELDS:
        source = _read(FRONTEND / name)
        assert "withheld" in _comment_above(source, anchor), name
        assert not _ESTIMATED_ONE_TO_ONE.search(source), name
