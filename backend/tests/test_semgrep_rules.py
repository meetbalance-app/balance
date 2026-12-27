"""The Semgrep gate runs one pinned version, fails on a finding, and every rule quotes a source that says so (#1755).

Semgrep does not run inside this suite (CI's `semgrep` job runs it, and it would fetch a package); this holds
what could drift around it without a red anywhere: the version a contributor is told to run beside the one CI
installs by hash, the job's own flags, and each rule's message naming a doc that still carries the words it
quotes.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RULES = REPO / ".semgrep" / "balance.yml"
PINNED = REPO / ".github" / "requirements" / "semgrep.txt"
CI = REPO / ".github" / "workflows" / "ci.yml"
DOCS = REPO / "docs" / "rules" / "config-and-conventions.md"


def _flat(text: str) -> str:
    """Markdown and folded YAML as one line of words, emphasis dropped."""
    return " ".join(text.replace("**", "").split())


def _rules() -> dict[str, str]:
    """Each rule's id and its block of the file."""
    blocks = re.split(r"^  - id: ", RULES.read_text(encoding="utf-8"), flags=re.MULTILINE)[1:]
    return {block.split("\n", 1)[0].strip(): block for block in blocks}


def test_every_command_names_the_version_ci_installs() -> None:
    pinned = re.findall(r"^semgrep==(\S+) \\$", PINNED.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(pinned) == 1, pinned
    for path in (RULES, DOCS):
        named = set(re.findall(r"uvx semgrep==([^\s`]+)", path.read_text(encoding="utf-8")))
        assert named == {pinned[0]}, f"{path.name} names {sorted(named)}; the hash file pins {pinned[0]}"


def test_ci_installs_by_hash_and_fails_on_a_finding() -> None:
    ci = CI.read_text(encoding="utf-8")
    assert re.search(r"^\s*run: pip install --require-hashes -r \.github/requirements/semgrep\.txt$", ci, re.MULTILINE)
    runs = re.findall(r"^\s*run: semgrep scan (.*)$", ci, re.MULTILINE)
    assert len(runs) == 1, runs
    flags = runs[0].split()
    assert flags[flags.index("--config") + 1] == ".semgrep/"
    assert flags[flags.index("--metrics") + 1] == "off"
    assert "--error" in flags


def test_every_rule_quotes_a_source_that_still_says_so() -> None:
    rules = _rules()
    assert rules
    for rule_id, block in rules.items():
        assert rule_id.startswith("balance-"), rule_id
        message = _flat(block.split("message: >-", 1)[1].split("paths:", 1)[0])
        assert "Source: " in message, f"{rule_id} names no source"
        source = message.split("Source: ", 1)[1]
        docs = re.findall(r"\b((?:docs/[\w/.-]+|CLAUDE)\.md)\b", source)
        assert docs and all((REPO / doc).is_file() for doc in docs), (rule_id, docs)
        said = " ".join(_flat((REPO / doc).read_text(encoding="utf-8")) for doc in docs)
        quotes = re.findall(r'"([^"]+)"', source)
        assert quotes, f"{rule_id} quotes nothing from its source"
        for quote in quotes:
            assert quote in said, f"{rule_id}: {quote!r} is no longer in {', '.join(docs)}"


# ── #1995: each rule is held to the cases its test file marks ───────────────────────────────────
CASES = [REPO / ".semgrep" / "balance.py", REPO / ".semgrep" / "balance.ts"]


def test_ci_runs_the_rules_against_their_cases() -> None:
    """The scan alone cannot fail for a rule that finds nothing: the SQL rule missed
    `q = f"…"; text(q)` with every scan green. The test mode runs where it can see the cases."""
    ci = CI.read_text(encoding="utf-8")
    step = re.search(
        r"^\s*working-directory: \.semgrep\n\s*run: semgrep --test (.*) \.$", ci, re.MULTILINE
    )
    assert step, "no step runs `semgrep --test .` inside .semgrep/"
    assert "--metrics off" in step.group(1)


def test_every_rule_has_a_case_it_must_find() -> None:
    marked = " ".join(path.read_text(encoding="utf-8") for path in CASES if path.is_file())
    for rule_id in _rules():
        assert f"ruleid: {rule_id}" in marked, f"{rule_id} has no case it must find"


def test_the_sql_rule_must_find_sql_built_into_a_name_first() -> None:
    cases = (REPO / ".semgrep" / "balance.py").read_text(encoding="utf-8")
    assert re.search(
        r'query = f"[^"]*\{account_id\}"\n\s*# ruleid: balance-sql-text-interpolates-a-value\n\s*return session\.execute\(text\(query\)\)',
        cases,
    )
