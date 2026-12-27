"""The one-time history gate must actually catch what it promises.

``scripts/check_public_tree.py --history-sweep`` is the check that decides whether a rewritten
history may be pushed. After the push that history is immutable, so a false green is unrecoverable
— which makes this test the only thing standing between a silent miss and a permanent leak.

Each case builds a tiny synthetic repository and plants ONE thing: an internal name in a file, an
internal name in a commit message, a private-IP literal in a commit message. All three must be
caught, and a clean repository must pass.

Note on the fixtures: the R2 wordlist lives in the gitignored private tree since #1571, so this
file cannot borrow a real name from the guard any more — and should not: a real internal name here
would be one more tracked copy of it. The planted name is synthetic, handed to every run through a
throwaway wordlist (``PUBLIC_TREE_WORDLIST``), the way CI hands over its secret.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_public_tree.py"


def _load_module(name: str, path: Path):
    """Import a repo-level script by path.

    Registered in sys.modules before exec: @dataclass resolves its own module there, and fails with
    an opaque AttributeError if the module is missing while the class body runs.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GUARD = _load_module("check_public_tree", CHECK_SCRIPT)
PLANTED_TOKEN = "zz-test-only-mirror-3b8d"
_WORDLIST = Path(tempfile.mkdtemp(prefix="sweep-wordlist-")) / "words.txt"
_WORDLIST.write_text(f"{PLANTED_TOKEN}\n", encoding="utf-8")
_ENV = {**os.environ, GUARD.WORDLIST_ENV: str(_WORDLIST)}
# Assembled, never written as a literal: this file is itself swept, and a literal here would need a
# permanent baseline entry for a fixture that exists only to test the sweep.
PLANTED_IP = "10." + "1.2.3"


def _git(repo: Path, *args: str, **kwargs: object) -> None:
    env = {
        "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
        "PATH": "/usr/bin:/bin:/usr/local/bin",
    }
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


def _make_repo(
    tmp_path: Path, name: str, *, file_body: str, message: str, filename: str = "notes.txt",
) -> Path:
    """A one-commit repository with the given file content and commit message."""
    repo = tmp_path / name
    repo.mkdir()
    _git(repo.parent, "init", "--quiet", "-b", "main", str(repo))
    target = repo / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(file_body, encoding="utf-8")
    _git(repo, "add", filename)
    _git(repo, "commit", "--quiet", "--no-gpg-sign", "-m", message)
    return repo


def _sweep(repo: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--history-sweep", str(repo), *extra_args],
        capture_output=True, text=True, check=False, env=_ENV,
    )


def _guard_with_baseline(tmp_path: Path, entries: tuple[tuple[str, str], ...]) -> Path:
    """A copy of the guard whose HISTORY_BASELINE holds ``entries``.

    The shipped baseline is empty by design — this repository starts from a clean tree, so there is
    nothing benign-but-flagged to suppress. The suppression mechanism still has to work, and it is
    exercised here by injecting a synthetic entry rather than by depending on the shipped list
    being non-empty. ``_sweep`` runs the guard as a SUBPROCESS, so monkeypatching the imported
    module would have no effect; the injection has to reach the file the subprocess executes.
    """
    literal = re.sub(
        r"^HISTORY_BASELINE: tuple\[tuple\[str, str\], \.\.\.\] = \(.*?^\)$",
        "HISTORY_BASELINE: tuple[tuple[str, str], ...] = (\n"
        + "".join(f"    ({path!r}, {lit!r}),\n" for path, lit in entries)
        + ")",
        CHECK_SCRIPT.read_text(encoding="utf-8"),
        count=1,
        flags=re.DOTALL | re.MULTILINE,
    )
    target = tmp_path / "guard_with_baseline.py"
    target.write_text(literal, encoding="utf-8")
    return target


def _sweep_with(script: Path, repo: Path) -> subprocess.CompletedProcess[str]:
    # The copy lives outside scripts/, so it cannot resolve its sibling import by adjacency —
    # put the real scripts/ directory on the subprocess path.
    env = {**_ENV, "PYTHONPATH": str(CHECK_SCRIPT.parent)}
    return subprocess.run(
        [sys.executable, str(script), "--history-sweep", str(repo)],
        capture_output=True, text=True, check=False, env=env,
    )


def test_clean_history_passes(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "clean", file_body="nothing to see here\n", message="docs: tidy up")
    result = _sweep(repo)
    assert result.returncode == 0, result.stdout + result.stderr


def test_internal_name_in_a_file_is_caught(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path, "token-in-tree",
        file_body=f"deploy target: {PLANTED_TOKEN}\n", message="chore: add notes",
    )
    result = _sweep(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "internal_token" in result.stdout
    assert "notes.txt" in result.stdout


def test_internal_name_in_a_commit_message_is_caught(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path, "token-in-message",
        file_body="harmless\n", message=f"chore: sync from {PLANTED_TOKEN}",
    )
    result = _sweep(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "internal_token" in result.stdout
    assert "message" in result.stdout


def test_private_ip_in_a_commit_message_is_caught(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path, "ip-in-message",
        file_body="harmless\n", message=f"fix: point the probe at {PLANTED_IP}",
    )
    result = _sweep(repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "private_ip" in result.stdout


def test_allow_marker_does_not_suppress_a_history_finding(tmp_path: Path) -> None:
    """History cannot be annotated after the fact, so the marker must not create a false green."""
    repo = _make_repo(
        tmp_path, "marked",
        file_body=f"deploy target: {PLANTED_TOKEN}  # {GUARD.ALLOW_MARKER}\n",
        message="chore: add notes",
    )
    result = _sweep(repo)
    assert result.returncode == 1, result.stdout + result.stderr


def test_extra_patterns_file_is_used_when_present(tmp_path: Path) -> None:
    repo = _make_repo(
        tmp_path, "fragment",
        file_body="a distinctive draft fragment\n", message="docs: draft",
    )
    patterns = tmp_path / "patterns.txt"
    patterns.write_text("# comment line\n\ndistinctive draft fragment\n", encoding="utf-8")
    result = _sweep(repo, "--extra-patterns", str(patterns))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "extra_pattern" in result.stdout


def test_missing_extra_patterns_file_is_tolerated(tmp_path: Path) -> None:
    """A public CI checkout has no private/ tree; its absence must not fail the run."""
    repo = _make_repo(tmp_path, "no-patterns", file_body="clean\n", message="docs: clean")
    result = _sweep(repo, "--extra-patterns", str(tmp_path / "does-not-exist.txt"))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "not found" in result.stdout


def test_bare_repository_is_supported(tmp_path: Path) -> None:
    """The real run targets a bare clone (the filter-repo output), not a working checkout."""
    source = _make_repo(
        tmp_path, "source", file_body=f"target: {PLANTED_TOKEN}\n", message="chore: notes",
    )
    bare = tmp_path / "bare.git"
    subprocess.run(
        ["git", "clone", "--quiet", "--bare", str(source), str(bare)],
        check=True, capture_output=True,
    )
    result = _sweep(bare)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "internal_token" in result.stdout


# A synthetic (file, literal) pair for the suppression tests. Assembled, never a literal in a
# tracked file, and deliberately NOT a real address from anywhere.
BASELINE_FIXTURE = ("backend/tests/fixture_for_sweep.py", "10." + "0.0.99")


def test_baselined_finding_is_suppressed(tmp_path: Path) -> None:
    """A known-benign (file, literal) pair passes — otherwise the gate could never go green."""
    entry_path, entry_literal = BASELINE_FIXTURE
    guard = _guard_with_baseline(tmp_path, (BASELINE_FIXTURE,))
    repo = _make_repo(
        tmp_path, "baselined",
        file_body=f'ip = "{entry_literal}"\n', message="test: fixture", filename=entry_path,
    )
    result = _sweep_with(guard, repo)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "HISTORY_BASELINE" in result.stdout  # the suppression is reported, never silent


def test_non_baselined_private_ip_still_fails(tmp_path: Path) -> None:
    """A different address in a baselined file is still a finding — the pair must match, not the file."""
    entry_path, _ = BASELINE_FIXTURE
    other_ip = "10." + "9.9.9"  # assembled: never a literal in a tracked file
    guard = _guard_with_baseline(tmp_path, (BASELINE_FIXTURE,))
    repo = _make_repo(
        tmp_path, "not-baselined",
        file_body=f'ip = "{other_ip}"\n', message="test: fixture", filename=entry_path,
    )
    result = _sweep_with(guard, repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "private_ip" in result.stdout


def test_baselined_address_in_a_different_file_still_fails(tmp_path: Path) -> None:
    """The same address somewhere else is still a finding — the file half must match too."""
    _, entry_literal = BASELINE_FIXTURE
    guard = _guard_with_baseline(tmp_path, (BASELINE_FIXTURE,))
    repo = _make_repo(
        tmp_path, "wrong-file",
        file_body=f'host = "{entry_literal}"\n', message="chore: config",
        filename="deploy/hosts.txt",
    )
    result = _sweep_with(guard, repo)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "private_ip" in result.stdout


def test_shipped_baseline_is_empty() -> None:
    """The shipped baseline must stay empty — a suppression here silences a real finding.

    This repository starts from a clean tree, so there is nothing benign-but-flagged left to
    baseline. An infrastructure address in particular may never be added: this sweep is precisely
    what proves such an address absent, so suppressing one would defeat the whole gate.
    """
    assert GUARD.HISTORY_BASELINE == ()


def test_missing_repository_reports_an_internal_error(tmp_path: Path) -> None:
    result = _sweep(tmp_path / "nope")
    assert result.returncode == 2, result.stdout + result.stderr


def test_ip_rule_is_the_shared_object_from_the_sibling_guard() -> None:
    """The two guards must never drift apart on what a private address looks like."""
    sibling = _load_module(
        "check_no_hardcoded_hosts_probe", REPO_ROOT / "scripts" / "check_no_hardcoded_hosts.py",
    )
    assert GUARD.PRIVATE_IP_RE.pattern == sibling.PRIVATE_IP_RE.pattern


def test_sweep_rules_reuse_the_patterns_they_are_given() -> None:
    """Rule objects are the guard's own compiled patterns, not re-spelled copies: the IP rule is
    the sibling's object, and R2 is exactly the pattern `load_internal_tokens` built."""
    token_re, _ = GUARD.load_internal_tokens(_WORDLIST)
    rules = dict(GUARD._sweep_rules([], token_re))
    assert rules["internal_token"] is token_re
    assert rules["private_ip"] is GUARD.PRIVATE_IP_RE


def test_the_checker_names_no_internal_name_itself() -> None:
    """#1571: the list of what must not be published was published with the checker. None of the
    wordlist's names may be in its source again — measured against the real list when this box
    has one, which is where it lives; a checkout without it has nothing to compare."""
    real = GUARD.wordlist_path()
    if os.environ.get(GUARD.WORDLIST_ENV) or not real.is_file():
        pytest.skip("no private wordlist on this machine")
    token_re, _ = GUARD.load_internal_tokens(real)
    assert token_re is not None
    assert token_re.search(CHECK_SCRIPT.read_text(encoding="utf-8")) is None


def test_a_missing_wordlist_is_said_on_every_run(tmp_path: Path) -> None:
    repo = _make_repo(tmp_path, "no-list", file_body="clean\n", message="docs: clean")
    result = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT), "--history-sweep", str(repo)],
        capture_output=True, text=True, check=False,
        # Outside GitHub Actions: there a missing wordlist is red (#1734).
        env={**{k: v for k, v in os.environ.items() if k != "GITHUB_ACTIONS"},
             GUARD.WORDLIST_ENV: str(tmp_path / "absent.txt")},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "R2 NOT CHECKED" in result.stdout
