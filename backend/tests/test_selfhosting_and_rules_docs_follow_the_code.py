"""The self-hosting guides and the rules notes say what the code does (#2110).

1 · THE CONSISTENCY RULES FOR COMBINED DATA (ASVS V2.1.2). No document named them; the rules doc now
    lists each with the function that enforces it and the test that measures it, and every name in
    that list is read back here, so a renamed function or a moved test turns it red. The kinds of
    combined data #2098 names stay in it, each beside the test that measures it.
2-10 · Each page the issue names says what the code now does: the passkey name behind a proxy,
    the demo's writes, the copilot page, the release state, the trusted-proxy readers, the
    observation floors, a manual restore's sign-in, the CA file refusals and the dated rates.
"""

from __future__ import annotations

import re
from pathlib import Path

from tests.test_security_limits_table import _exists

REPO = Path(__file__).resolve().parents[2]
_RULES_DOC = REPO / "docs/rules/backend-architecture.md"
_CONSISTENCY = "### Consistency rules for combined data (ASVS V2.1.2, #2110)"
_REF = re.compile(r"`([\w./-]+\.py)::([\w.]+)`")
_TEST = re.compile(r"`(backend/tests/[\w/]+\.py)`")


def _consistency_rows(text: str) -> list[str]:
    assert _CONSISTENCY in text, f"no section {_CONSISTENCY!r}"
    section = text.split(_CONSISTENCY, 1)[1].split("\n#", 1)[0]
    table = [line for line in section.splitlines() if line.startswith("|")]
    separator = next(i for i, line in enumerate(table) if set(line) <= set("|-: "))
    return table[separator + 1 :]


def _unbacked(rows: list[str]) -> list[str]:
    """Every row's enforcing names and test files that are not there, and a row naming neither."""
    missing: list[str] = []
    for row in rows:
        refs, tests = _REF.findall(row), _TEST.findall(row)
        if not refs or not tests:
            missing.append(f"a row without an enforcer or a test: {row[:60]}")
        missing += [f"{path}::{symbol}" for path, symbol in refs if not _exists(path, symbol)]
        missing += [path for path in tests if not (REPO / path).is_file()]
    return missing


def test_the_consistency_rules_name_their_enforcer_and_their_test() -> None:
    rows = _consistency_rows(_RULES_DOC.read_text(encoding="utf-8"))
    assert len(rows) >= 6, f"the section lists {len(rows)} rules"
    assert not _unbacked(rows)


def test_a_wrong_name_in_the_consistency_rules_is_caught() -> None:
    """The check above cannot pass on a reader that says yes to everything."""
    good = "| r | `backend/app/services/transfer_matcher.py::_link` | `backend/tests/test_engine.py` |"
    assert not _unbacked([good])
    assert _unbacked([good.replace("::_link", "::_link_pair")])
    assert _unbacked([good.replace("test_engine.py", "test_no_such_engine.py")])
    assert _unbacked([good.replace(" `backend/tests/test_engine.py`", " none")])


# What #2098 names, each by its enforcer and a test file that measures it: a transfer's two legs as
# the matcher links them and as the reader pairs them, a split's parts against its total (its sign
# and non-zero clauses), an envelope's moves against its balance, and a rule the database holds.
_NAMED_KINDS = {
    "_link": "test_a_choice_made_while_the_matcher_runs_stands.py",
    "link_transfer_partner": "test_two_rows_are_linked_as_a_transfer.py",
    "_validate_splits": "test_transaction_splits.py",
    "move_between_envelopes": "test_ready_to_assign.py",
    "trigger_ddl": "test_money_minor_triggers.py",
}


def test_the_kinds_the_issue_names_are_listed_with_their_test() -> None:
    rows = _consistency_rows(_RULES_DOC.read_text(encoding="utf-8"))
    pairs = {
        (symbol, Path(test).name) for row in rows for _, symbol in _REF.findall(row) for test in _TEST.findall(row)
    }
    assert not set(_NAMED_KINDS.items()) - pairs, sorted(set(_NAMED_KINDS.items()) - pairs)


def _paragraph(path: Path, needle: str) -> str:
    """The blank-line-separated block of `path` that holds `needle`."""
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8"))
    found = [block for block in blocks if needle in block]
    assert len(found) == 1, f"{needle!r} in {len(found)} blocks of {path.name}"
    return found[0]


_EXPOSE = REPO / "docs/self-hosting/expose.md"


def test_behind_a_proxy_the_passkey_name_stays_empty() -> None:
    """The owner's decision of 5 October 2026: the name is taken from the visit (`_request_rp_id`)."""
    step = _paragraph(_EXPOSE, "1. Leave `WEBAUTHN_RP_ID`")
    assert "empty" in step and "X-Forwarded-Host" in step
    row = next(line for line in _EXPOSE.read_text(encoding="utf-8").splitlines() if line.startswith("| `WEBAUTHN_RP_ID`"))
    assert "Set **both**" not in row
    assert "Leave both empty" in row


def test_no_other_guide_tells_a_proxy_operator_to_set_the_passkey_name() -> None:
    reference = REPO / "docs/self-hosting/configuration.md"
    row = next(line for line in reference.read_text(encoding="utf-8").splitlines() if line.startswith("| `WEBAUTHN_RP_ID` |"))
    assert "Set these to the public domain" not in row
    assert "stay empty" in row
    assert "you must set `WEBAUTHN_RP_ID`" not in (REPO / "docs/self-hosting/first-run.md").read_text(encoding="utf-8")


def test_the_demo_notes_name_no_rematch_among_its_writes() -> None:
    """The demo blocks the sync router (`sync._block_in_demo`) and skips `accounts._trigger_rematch`."""
    item = _RULES_DOC.read_text(encoding="utf-8").split("- Because demo is a separate process on its own DB", 1)[1]
    writes, rest = item.split("the primary instance is unaffected", 1)
    assert "rematch" not in writes
    assert "A rematch does not run there" in rest.split("\n- ", 1)[0]


def _no_connect_ai_workaround(text: str) -> list[str]:
    """Lines that send a reader to the legacy key for the Connect AI symptom, or name it a known issue."""
    return [
        line
        for line in text.splitlines()
        if "Connect AI" in line and ("ASSISTANT_API_KEY`" in line or "known issue" in line.lower())
    ]


def test_the_copilot_page_documents_no_fixed_connect_ai_workaround() -> None:
    """`assistant.status` reads each provider's own key (`llm_providers.provider_key`), the legacy
    single key only as a fallback, so the old symptom and its workaround are gone."""
    assert not _no_connect_ai_workaround((REPO / "docs/self-hosting/copilot.md").read_text(encoding="utf-8"))
    old = '## Known issue: "Connect AI" shown although the provider works\n| "Connect AI" won\'t go away | set the legacy `ASSISTANT_API_KEY` |'
    assert len(_no_connect_ai_workaround(old)) == 2


_BEFORE_THE_FIRST_TAG = re.compile(
    r"no (?:tagged releases|version tags) yet|none of this has run yet|once tagged releases exist"
    r"|for the first time by the\s+first tag|when tagged releases start",
    re.IGNORECASE,
)


def test_the_release_pages_know_v0_3_0_shipped() -> None:
    """v0.3.0 was tagged and published by the release workflow; updates still follow `main`."""
    for page in ("releases-and-versioning.md", "updating.md"):
        text = (REPO / "docs/self-hosting" / page).read_text(encoding="utf-8")
        assert not _BEFORE_THE_FIRST_TAG.findall(text), page
        assert "v0.3.0" in text, page


def test_the_landing_is_named_as_a_third_reader_of_the_trusted_proxies() -> None:
    """`landing_static._forward_headers` reads the list through its own process's cached settings."""
    assert "forwarded_headers_trusted(request)" in (REPO / "backend/app/landing_static.py").read_text(encoding="utf-8")
    reference = REPO / "docs/self-hosting/configuration.md"
    row = next(line for line in reference.read_text(encoding="utf-8").splitlines() if line.startswith("| `TRUSTED_PROXY_IPS` |"))
    assert "two readers" not in row and "both readers pick a save up" not in row
    assert "three readers" in row and "next backend restart" in row
    expose = _paragraph(_EXPOSE, "That one line has")
    assert "three readers" in expose and "landing" in expose
    security = (REPO / "docs/rules/security.md").read_text(encoding="utf-8")
    assert "one list, two readers" not in security
    assert "keeps its own cached\n  settings and follows at the next backend restart" in _paragraph(REPO / "docs/rules/security.md", "Both readers follow a save")


def test_the_observation_floors_say_they_follow_the_base_currency() -> None:
    """`insights` runs every floor through `assistant.base_threshold`: ¥500 where the table says $5."""
    page = (REPO / "docs/help/notifications.md").read_text(encoding="utf-8")
    after_table = page.split("| A shop you spent far more at than usual |", 1)[1].split("\n\n", 2)[1]
    assert "base currency" in after_table
    assert "¥500" in after_table


def test_the_manual_restore_says_it_brings_back_the_backups_sign_in() -> None:
    """`POST /system/restore` carries the live sign-in over; a file copied in by hand cannot."""
    page = (REPO / "docs/self-hosting/backup-and-recovery.md").read_text(encoding="utf-8")
    manual = page.split("### Manually (host recovery)", 1)[1].split("\n### ", 1)[0]
    assert "backup's own sign-in" in manual
    assert "sign out everywhere" in manual.lower()


def test_the_manual_restore_puts_the_env_back_before_decrypt_opens_the_copy() -> None:
    """`backup_copy decrypt` reads the key from `.env` and moves the copy's secrets onto it (#2171): a `.env`
    put back after it leaves them under a key the server no longer holds."""
    page = (REPO / "docs/self-hosting/backup-and-recovery.md").read_text(encoding="utf-8")
    block = page.split("### Manually (host recovery)", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
    before, after = block.split("scripts.backup_copy decrypt", 1)
    assert "backend/.env" in before
    assert ".env" not in after


def _ca_file_refusals() -> list[str]:
    """Each `TLS_CA_FILE` refusal of the frontend's listener, up to the first `;` or the count."""
    source = (REPO / "frontend/lib/tls-listener.mjs").read_text(encoding="utf-8")
    return [re.split(r"[;,]", stem, maxsplit=1)[0] for stem in re.findall(r"`TLS_CA_FILE \$\{file\} ([^`]+)`", source)]


def test_troubleshooting_names_every_ca_file_refusal() -> None:
    stems = _ca_file_refusals()
    assert len(stems) >= 2, stems
    page = " ".join((REPO / "docs/self-hosting/troubleshooting.md").read_text(encoding="utf-8").split())
    assert [stem for stem in stems if stem not in page] == []


def test_the_dated_rate_record_names_every_reader() -> None:
    """`fx.quotes_on` and `net_worth_history.quotes_as_of` are read by three places, not two; the
    pool of a past month left them for the board's one conversion (#2826, APP-16)."""
    paragraph = _paragraph(REPO / "docs/rules/deferred-issues.md", "Since then the dated table exists after all")
    assert "two readers" not in paragraph
    for reader in ("#1642", "#1688", "`report_planner`", "APP-16"):
        assert reader in paragraph, reader
    assert "quotes_as_of" in (REPO / "backend/app/services/report_planner.py").read_text(encoding="utf-8")
    assert "quotes_as_of" not in (REPO / "backend/app/services/budget_rollover.py").read_text(encoding="utf-8")
