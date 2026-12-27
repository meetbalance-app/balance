"""Rule R1 of ``scripts/check_public_tree.py`` over the audit reports and records (#1375).

R1 refused a pointer into ``private/`` and nothing else, while about a hundred tracked files
pointed a public reader at the owner's engineering-audit reports: a path into their gitignored
directory under ``docs/``, or a finding's number. The rule now covers both shapes, and the
gitignored records beside the reports. The tree scan had no test of its own
(``test_history_sweep.py`` covers the sweep), so both halves are pinned here: the new shapes go
red, and the shapes that must stay legal stay green.

The planted strings are assembled, never written out. This file is scanned by the same checker,
and a literal here would be a finding.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_module(name: str, path: Path):
    """Import a repo-level script by path, registered in sys.modules before exec (as in
    test_history_sweep.py: @dataclass resolves its own module there)."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GUARD = _load_module("check_public_tree", REPO_ROOT / "scripts" / "check_public_tree.py")
AUDIT = "audit"
AUDIT_DIR = "docs/" + AUDIT + "/"
RECORDS_DIR = "docs/" + "records/"
N = 12  # a finding number, spelled `#{N}` below so no literal number follows the word here


def _rules(line: str, rel: str = "backend/app/services/example.py") -> list[str]:
    return [f.rule_id for f in GUARD._scan_line(rel, 1, line)]


@pytest.mark.parametrize(
    "line",
    [
        f"# see {AUDIT_DIR}X.md",
        f"Design constraints (see {AUDIT_DIR}HISTORY.md, closed):",
        f"exactly the defect {RECORDS_DIR}design-correspondence/letter.md is about",
    ],
)
def test_a_followable_path_into_the_audit_reports_or_records_is_red(line: str) -> None:
    assert _rules(line) == ["private_path"]


@pytest.mark.parametrize(
    "line",
    [
        f"Fail the row closed instead ({AUDIT} #{N}).",
        f"# {AUDIT.upper()} #{N}: the served installer",
        f"is listed now (issue, {AUDIT}-{N}), with the logos",
        f"# of truth. ({AUDIT.capitalize()} backlog #{N}.)",
        f"Exercises the helper directly ({AUDIT} finding #{N}):",
        f"leaves old code vs new schema after rollback ({AUDIT} H #{N}).",
    ],
)
def test_an_audit_finding_number_is_red(line: str) -> None:
    assert _rules(line) == ["audit_number"]


@pytest.mark.parametrize(
    "line",
    [
        AUDIT_DIR,  # the .gitignore entry: nothing to follow
        f'"ignores": ["**/node_modules/**", "{AUDIT_DIR}**", "{RECORDS_DIR}**"]',
        f"exclude: ^(\\.claude/hooks/|{RECORDS_DIR})",
        f'backend_out="$(uv run --with pip-{AUDIT} pip-{AUDIT} 2>&1)"',
        f"          egress-policy: {AUDIT}",
        f"(cd frontend && npm ci --ignore-scripts --no-{AUDIT} --no-fund)",
        "and one word for the thing (AUDIT A8)",  # the designer's register, kept by decision
        "the pending-to-settled tolerance band (#165)",  # a public issue is the fix, not a finding
        f"see {AUDIT_DIR}X.md ({AUDIT} #{N})  # {GUARD.ALLOW_MARKER}",
    ],
)
def test_the_shapes_that_stay_legal_stay_green(line: str) -> None:
    assert _rules(line) == []


def test_the_kept_migration_line_is_green_and_the_same_words_elsewhere_are_not() -> None:
    """A merged migration is history (the owner's decision of 24 September 2026), so its log text
    keeps its number. The exemption is the exact file and literal, never the directory."""
    rel, literal = GUARD.AUDIT_POINTER_KEPT[0]
    line = f'"Balance-snapshot repair ({literal}): no soft-merged duplicates in the last "'
    assert _rules(line, rel) == []
    later = rel.rsplit("/", 1)[0] + "/a_later_migration.py"
    assert _rules(line, later) == ["audit_number"]


@pytest.mark.parametrize(("rel", "literal"), GUARD.AUDIT_POINTER_KEPT)
def test_every_kept_pair_is_a_migration_that_still_says_it(rel: str, literal: str) -> None:
    """A kept pair that matches nothing reads as a decision nobody can find any more, and a pair
    outside the migrations would be an allowlist by another name."""
    assert Path(rel).parts[:3] == ("backend", "alembic", "versions")
    assert literal in (REPO_ROOT / rel).read_text(encoding="utf-8")


def test_the_commit_message_rules_did_not_widen() -> None:
    """PRIVATE_PATH_RE is imported by the commit-message guard and fed to the history sweep's
    message rules. The audit shapes have constants of their own so that neither starts refusing a
    commit message or reading old history; widening those is a separate decision, not taken here."""
    planted = f"see {AUDIT_DIR}X.md ({AUDIT} #{N})"
    assert GUARD.PRIVATE_PATH_RE.search(planted) is None
    message_patterns = [pattern for _, pattern in GUARD._message_rules([])]
    assert all(
        p is not GUARD.AUDIT_PATH_RE and p is not GUARD.AUDIT_NUMBER_RE for p in message_patterns
    )


def test_the_checker_exits_1_on_a_planted_line_and_0_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True, env=env)
    (repo / "LICENSE").write_text("\n".join(GUARD.LICENSE_MARKERS) + "\n", encoding="utf-8")
    notes = repo / "notes.py"
    notes.write_text(f"# fails closed ({AUDIT} #{N})\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True, env=env)
    monkeypatch.setattr(GUARD, "_repo_root", lambda: repo)
    monkeypatch.setattr(sys, "argv", ["check_public_tree.py"])
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)  # a run in CI without the wordlist is red (#1734)

    assert GUARD.main() == 1
    assert "notes.py:1 [audit_number]" in capsys.readouterr().out

    notes.write_text("# fails closed, and the reason is said in words\n", encoding="utf-8")
    assert GUARD.main() == 0


# ── #1571: the commit range reads who wrote a commit, not only what it says ──────────────────────
# A synthetic name; the real wordlist lives in the gitignored private tree and never in this file.
_SYNTHETIC = "zz-test-only-host-51aa"


def _identity_repo(tmp_path: Path, *, author: str, committer: str, message: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "base"], check=True, env={
        **env, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"})
    (repo / "b.txt").write_text("two\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "b.txt"], check=True, env=env)
    a_name, a_mail = author.split("|")
    c_name, c_mail = committer.split("|")
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", message], check=True, env={
        **env, "GIT_AUTHOR_NAME": a_name, "GIT_AUTHOR_EMAIL": a_mail,
        "GIT_COMMITTER_NAME": c_name, "GIT_COMMITTER_EMAIL": c_mail})
    return repo


@pytest.mark.parametrize(
    ("author", "committer", "message", "where"),
    [
        (f"root|root@{_SYNTHETIC}.example", "t|t@example.invalid", "fix: x", "author"),
        ("t|t@example.invalid", f"root|root@{_SYNTHETIC}.example", "fix: x", "committer"),
        ("t|t@example.invalid", "t|t@example.invalid",
         f"fix: x\n\nCo-authored-by: root <root@{_SYNTHETIC}.example>", "commit message"),
    ],
)
def test_a_name_in_the_author_committer_or_a_co_author_line_is_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    author: str, committer: str, message: str, where: str,
) -> None:
    repo = _identity_repo(tmp_path, author=author, committer=committer, message=message)
    words = tmp_path / "words.txt"
    words.write_text(f"{_SYNTHETIC}\n", encoding="utf-8")
    monkeypatch.setenv(GUARD.WORDLIST_ENV, str(words))
    monkeypatch.setattr(GUARD, "_repo_root", lambda: repo)
    monkeypatch.setattr(sys, "argv", ["check_public_tree.py", "--commit-range", "HEAD~1..HEAD"])
    assert GUARD.main() == 1
    assert where in capsys.readouterr().out


def test_a_clean_identity_and_message_stay_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo = _identity_repo(tmp_path, author="t|t@example.invalid", committer="t|t@example.invalid",
                          message="fix: x")
    words = tmp_path / "words.txt"
    words.write_text(f"{_SYNTHETIC}\n", encoding="utf-8")
    monkeypatch.setenv(GUARD.WORDLIST_ENV, str(words))
    monkeypatch.setattr(GUARD, "_repo_root", lambda: repo)
    monkeypatch.setattr(sys, "argv", ["check_public_tree.py", "--commit-range", "HEAD~1..HEAD"])
    assert GUARD.main() == 0


# ── #1734: without the wordlist, CI is red — except where the secret cannot reach ────────────────
# The checker ended 0 with a warning when the wordlist was missing, so the required job stayed green
# having checked no internal name at all. A fork's pull request and Dependabot get no repository
# secret, so those two may skip; every other run in GitHub Actions must have the list.


def _licensed_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True, env=env)
    (repo / "LICENSE").write_text("\n".join(GUARD.LICENSE_MARKERS) + "\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True, env=env)
    return repo


def _run_in_ci(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, event: str, actor: str = "a-maintainer",
    head_repo: str | None = "owner/repo", actions: bool = True,
) -> int:
    for name in ("GITHUB_ACTIONS", "GITHUB_EVENT_NAME", "GITHUB_ACTOR", "GITHUB_REPOSITORY",
                 "GITHUB_EVENT_PATH"):
        monkeypatch.delenv(name, raising=False)
    if actions:
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
        monkeypatch.setenv("GITHUB_ACTOR", actor)
        monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
        payload = tmp_path / "event.json"
        head = {"repo": {"full_name": head_repo} if head_repo else None}
        body = {"pull_request": {"head": head}} if event == "pull_request" else {}
        payload.write_text(json.dumps(body), encoding="utf-8")
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(payload))
    monkeypatch.setenv(GUARD.WORDLIST_ENV, str(tmp_path / "absent.txt"))
    repo = _licensed_repo(tmp_path)
    monkeypatch.setattr(GUARD, "_repo_root", lambda: repo)
    monkeypatch.setattr(sys, "argv", ["check_public_tree.py"])
    return GUARD.main()


@pytest.mark.parametrize(
    ("event", "head_repo"),
    [("push", None), ("schedule", None), ("pull_request", "owner/repo")],
)
def test_a_missing_wordlist_is_red_in_ci(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    event: str, head_repo: str | None,
) -> None:
    assert _run_in_ci(tmp_path, monkeypatch, event=event, head_repo=head_repo) != 0
    assert "R2 NOT CHECKED" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("event", "actor", "head_repo"),
    [
        ("pull_request", "a-contributor", "someone/fork"),
        ("pull_request", "a-contributor", None),  # the fork was deleted after the PR opened
        ("pull_request", "dependabot[bot]", "owner/repo"),
        ("push", "dependabot[bot]", None),
    ],
)
def test_a_fork_or_dependabot_may_run_without_the_wordlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
    event: str, actor: str, head_repo: str | None,
) -> None:
    assert _run_in_ci(tmp_path, monkeypatch, event=event, actor=actor, head_repo=head_repo) == 0
    assert "R2 NOT CHECKED" in capsys.readouterr().out


def test_a_local_run_without_the_wordlist_still_says_so_and_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    assert _run_in_ci(tmp_path, monkeypatch, event="push", actions=False) == 0
    assert "R2 NOT CHECKED" in capsys.readouterr().out


# ── #1995: R1 sees a private path with a directory in front, and the scan reads every text file ──
PRIV = "priv" + "ate/"  # assembled: this file is scanned by the same checker


@pytest.mark.parametrize(
    "line",
    [
        f"see /opt/balance/{PRIV}plans/x.md",
        f"see ./{PRIV}plans/x.md",
        f"see ../{PRIV}audits/STATUS.md",
        f'SPEC_DIR="$HOME/{PRIV}Financial dashboard"',
        f"see {PRIV}plans/x.md",
    ],
)
def test_a_private_path_with_a_directory_in_front_is_red(line: str) -> None:
    assert _rules(line) == ["private_path"]
    assert GUARD.PRIVATE_PATH_RE.search(line), "the commit-message guard imports this pattern"


@pytest.mark.parametrize("line", [f"/{PRIV}", f'"{PRIV}**"', f"my{PRIV}x", f"not-{PRIV}x"])
def test_a_bare_or_glued_private_word_stays_green(line: str) -> None:
    assert _rules(line) == []


def test_the_kept_hook_line_is_green_only_in_its_file() -> None:
    rel, literal = GUARD.PRIVATE_PATH_KEPT[0]
    line = f'# `cd "$CLAUDE_PROJECT_DIR/{literal}"` holds the directory'
    assert _rules(line, rel) == []
    assert _rules(line) == ["private_path"]


@pytest.mark.parametrize(("rel", "literal"), GUARD.PRIVATE_PATH_KEPT)
def test_every_kept_private_pair_still_matches_its_file(rel: str, literal: str) -> None:
    """A kept pair that matches nothing is a decision nobody can find; the pair leaves when its
    line carries the marker."""
    lines = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()
    assert any(literal in line and GUARD.ALLOW_MARKER not in line for line in lines)


def _planted_repo(tmp_path: Path, files: dict[str, bytes]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
    subprocess.run(["git", "init", "--quiet", str(repo)], check=True, capture_output=True, env=env)
    (repo / "LICENSE").write_text("\n".join(GUARD.LICENSE_MARKERS) + "\n", encoding="utf-8")
    for name, data in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_bytes(data)
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True, env=env)
    return repo


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("docs/figure.svg", f'<svg><text>see {PRIV}plans/x.md</text></svg>\n'.encode()),
        ("tools/check_public_tree.py", f"# see {PRIV}plans/x.md\n".encode()),
        ("backend/tests/fixtures/latin1.csv", f"Café;see {PRIV}plans/x.md\n".encode("latin-1")),
    ],
)
def test_an_svg_a_namesake_and_a_latin1_file_are_read(tmp_path: Path, name: str, data: bytes) -> None:
    repo = _planted_repo(tmp_path, {name: data})

    found = [(f.path, f.rule_id) for f in GUARD.run_scan(repo)]

    assert (name, "private_path") in found


def test_the_checker_itself_is_still_skipped(tmp_path: Path) -> None:
    repo = _planted_repo(tmp_path, {GUARD.SELF_PATH: f"# see {PRIV}plans/x.md\n".encode()})
    assert GUARD.run_scan(repo) == []


def test_a_release_download_does_not_hide_a_wrong_slug_beside_it() -> None:
    """R5 skipped the whole line once it held a release URL (#2111, item 4)."""
    line = "see github.com/tool/x/releases/v1 and github.com/someone/balance"
    found = GUARD._scan_line(".github/workflows/ci.yml", 1, line)
    assert [(f.rule_id, f.message) for f in found] == [
        ("wrong_repo_slug", "'github.com/someone/balance' is not this project's repository "
         f"('{GUARD.OWN_SLUG}')"),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "curl -sSL https://github.com/tool/x/releases/download/v1/x.tar.gz",
        "url: https://github.com/tool/x/archive/v1.tar.gz",
        "- uses: actions/checkout@v4",
    ],
)
def test_a_release_download_or_a_pinned_action_alone_stays_green(line: str) -> None:
    assert _rules(line, ".github/workflows/ci.yml") == []


# ── An encrypted copy of the database is a database too (#2171, item 2) ─────────────────────────
# The rule knew the head of a SQLite file only; since #2081 every copy the server keeps starts with
# the copy's own magic, so a whole ledger's backup committed by mistake passed the gate.


@pytest.mark.parametrize(
    "name", ["backend/data/backups/auto/balance_20261006.db", "notes/old-copy.bin", "copy"]
)
def test_a_tracked_encrypted_copy_of_the_database_is_red(tmp_path: Path, name: str) -> None:
    from app.services import backup_cipher

    plain = tmp_path / "ledger.db"
    plain.write_bytes(backup_cipher.SQLITE_MAGIC + b"\x00" * 4080)
    copy = tmp_path / "copy.db"
    backup_cipher.encrypt_file(plain, copy, secret_key="a test key, not a real one", recovery_public=None)
    repo = _planted_repo(tmp_path, {name: copy.read_bytes()})

    assert [(f.path, f.rule_id) for f in GUARD._check_no_databases(repo)] == [(name, "tracked_database")]


def test_a_release_carrying_an_encrypted_copy_is_red() -> None:
    from app.services import backup_cipher

    found, _read = GUARD._scan_published("bundle!data/left.db", "left.db", backup_cipher.MAGIC + b"{}", None)

    assert [f.rule_id for f in found] == ["release_database"]


def test_the_gate_knows_the_copy_s_magic_as_the_cipher_writes_it() -> None:
    from app.services import backup_cipher

    assert GUARD.COPY_MAGIC == backup_cipher.MAGIC
    assert GUARD.SQLITE_MAGIC == backup_cipher.SQLITE_MAGIC
