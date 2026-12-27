"""`scripts/check_no_ai_attribution.py` reads who wrote a commit, and fails when a scan cannot run
(#1995).

It read a commit's message only: a commit authored as a tool, or from a tool vendor's address,
passed every layer, and a squash merge then writes GitHub's own co-author line for that author onto
main. And two of its scans went quiet instead of failing: `git grep -P` on a git without PCRE found
nothing and printed OK, and a pull request whose commits `gh` could not read had them skipped
without a word.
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
GIT_ENV = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"}
VENDOR = "anthropic" + ".com"  # assembled: the tree scan reads this file too


def _gate():
    spec = importlib.util.spec_from_file_location("check_no_ai_attribution", REPO_ROOT / "scripts" / "check_no_ai_attribution.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _repo(tmp_path: Path, author: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
    for n, who in enumerate(["Mark <mark@example.org>", author]):
        (repo / f"f{n}.txt").write_text(f"{n}\n", encoding="utf-8")
        name, mail = who[:-1].split(" <")
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "A plain message"], check=True, env={
            **env, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": mail,
            "GIT_COMMITTER_NAME": "Mark", "GIT_COMMITTER_EMAIL": "mark@example.org"})
    return repo


@pytest.mark.parametrize("author", [f"Claude <tool@{VENDOR}>", "Copilot <9+Copilot@users.noreply.github.com>"])
def test_a_commit_authored_as_a_tool_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, author: str) -> None:
    gate = _gate()
    monkeypatch.setattr(gate, "ROOT", _repo(tmp_path, author))

    hits = gate.scan_commits("HEAD~1..HEAD")

    assert [hit.label for hit in hits] == ["a commit authored or committed as a tool"]


BOT = "[" + "bot]"  # assembled, as VENDOR is


@pytest.mark.parametrize(
    "identity",
    [
        f"claude{BOT} <209825114+claude{BOT}@users.noreply.github.com>",
        f"devin-ai-integration{BOT} <158243242+devin-ai-integration{BOT}@users.noreply.github.com>",
        f"copilot-swe-agent{BOT} <198982749+Copilot@users.noreply.github.com>",
        f"Copilot-SWE-Agent{BOT} <1+copilot-swe-agent{BOT}@users.noreply.github.com>",
        f"chatgpt-codex-connector{BOT} <1+chatgpt-codex-connector{BOT}@users.noreply.github.com>",
        f"google-labs-jules{BOT} <1+google-labs-jules{BOT}@users.noreply.github.com>",
    ],
)
def test_a_tools_github_app_bot_is_refused(identity: str) -> None:
    """GitHub App bots of the tools passed: the rule read only a bare name and two addresses (#2111)."""
    assert [hit.label for hit in _gate().scan_identity(identity, "author")] == ["a commit authored or committed as a tool"]


@pytest.mark.parametrize(
    "identity",
    [
        f"dependabot{BOT} <49699333+dependabot{BOT}@users.noreply.github.com>",
        f"github-actions{BOT} <41898282+github-actions{BOT}@users.noreply.github.com>",
        "Claude Dupont <claude@example.org>",
    ],
)
def test_another_bot_or_a_person_is_left_alone(identity: str) -> None:
    assert _gate().scan_identity(identity, "author") == []


def test_a_person_with_a_tools_first_name_is_left_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = _gate()
    monkeypatch.setattr(gate, "ROOT", _repo(tmp_path, "Claude Dupont <claude@example.org>"))

    assert gate.scan_commits("HEAD~1..HEAD") == []


def test_a_tree_git_grep_cannot_read_is_not_a_clean_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A git without PCRE answers `git grep -P` with 128 and no output; so does a directory that is
    no repository, which is how this test makes git grep fail."""
    # tmp_path is in no repository even where the temp directory sits inside one (#2661)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    gate = _gate()
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["check_no_ai_attribution.py", "--tree"])

    assert gate.main() == 1
    assert "NOT SCANNED" in capsys.readouterr().out


def test_a_pull_request_whose_commits_gh_cannot_read_is_not_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gate = _gate()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gh"
    fake.write_text("#!/bin/sh\necho 'HTTP 502' >&2\nexit 1\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PR_BODY", "Fixes the sum.")
    monkeypatch.setenv("PR_TITLE", "A clean title")
    monkeypatch.setattr(sys, "argv", ["check_no_ai_attribution.py", "--pr", "1"])

    assert gate.main() == 1
    assert "NOT SCANNED" in capsys.readouterr().out


def test_a_pull_request_commit_authored_as_a_tool_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    gate = _gate()
    commits = {"commits": [{"oid": "abcdef12", "messageHeadline": "Fix", "messageBody": "",
                            "authors": [{"name": "Claude", "email": f"tool@{VENDOR}"}]}]}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "commits.json").write_text(json.dumps(commits), encoding="utf-8")
    fake = bin_dir / "gh"
    fake.write_text(f"#!/bin/sh\ncat '{tmp_path / 'commits.json'}'\n", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PR_BODY", "Fixes the sum.")
    monkeypatch.setenv("PR_TITLE", "A clean title")
    monkeypatch.setattr(sys, "argv", ["check_no_ai_attribution.py", "--pr", "1"])

    assert gate.main() == 1
    assert "PR #1 commit abcdef12 author" in capsys.readouterr().out
