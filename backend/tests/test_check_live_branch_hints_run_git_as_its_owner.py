"""The live-branch brake's hints name a git that runs on the tree it refuses (#2238, item 4).

`scripts.check_live_branch` runs in `balance.service`, as the service user, on the tree that user
owns, and its refusal ends up in the journal, which root reads. It told that reader to type
`git -C /opt/balance switch main` (or `status`, or `log`), and root's own git refuses the service
user's repository as of dubious ownership since #2190 dropped the system-wide safe.directory. The
installer's own refusal says `sudo runuser -u balance -- git` (#2223); the brake now says the same
where the tree is that user's, and the plain line where it is anyone else's.
"""

from __future__ import annotations

import os
import pwd
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import check_live_branch

RUN_AS = "sudo setsid -w runuser -u balance -- git"


def _git(repo: Path, *args: str) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
           "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def _commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", name)
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


def _detached(repo: Path) -> None:
    _git(repo, "switch", "-q", "--detach", _commit(repo, "a"))


def _on_a_branch(repo: Path) -> None:
    _commit(repo, "a")
    _git(repo, "switch", "-q", "-c", "feature")


def _changed(repo: Path) -> None:
    _commit(repo, "a")
    (repo / "a").write_text("edited and longer\n", encoding="utf-8")


def _diverged(repo: Path) -> None:
    _git(repo, "update-ref", "refs/remotes/origin/main", _commit(repo, "a"))
    _commit(repo, "local-only")


# Each refusal, and the git command its hint names.
REFUSALS = {
    "detached-head": (_detached, "switch main"),
    "another-branch": (_on_a_branch, "switch main"),
    "uncommitted-changes": (_changed, "status"),
    "commits-origin-does-not-hold": (_diverged, "log origin/main..main"),
}


def _refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], case: str, owner: str | None,
) -> tuple[Path, str]:
    """The brake's stderr over a tree in state `case`, owned (as the brake reads it) by `owner`, or
    by a uid with no name when None."""
    repo = tmp_path / "live"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    REFUSALS[case][0](repo)

    def getpwuid(uid: int) -> SimpleNamespace:
        if owner is None:
            raise KeyError(f"getpwuid(): uid not found: {uid}")
        return SimpleNamespace(pw_name=owner)

    monkeypatch.setattr(pwd, "getpwuid", getpwuid)
    capsys.readouterr()
    code = check_live_branch.main(repo)
    err = capsys.readouterr().err
    assert code == 1, err
    return repo, " ".join(err.split())


@pytest.mark.parametrize("case", list(REFUSALS))
def test_on_the_service_users_tree_the_hint_runs_git_as_that_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], case: str,
) -> None:
    repo, err = _refusal(tmp_path, monkeypatch, capsys, case, "balance")

    assert f"{RUN_AS} -C {repo} {REFUSALS[case][1]}" in err, err
    bare = [m.start() for m in re.finditer(r"\bgit -C ", err) if not err[: m.start()].endswith(RUN_AS[: -len("git")])]
    assert bare == [], f"root's own git fails on the service user's tree: {err}"


@pytest.mark.parametrize("owner", ["mark", None])
@pytest.mark.parametrize("case", list(REFUSALS))
def test_on_anyone_elses_tree_the_hint_is_the_plain_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], case: str,
    owner: str | None,
) -> None:
    """A tree of another user's, or of a uid without a name: the git of whoever reads it."""
    repo, err = _refusal(tmp_path, monkeypatch, capsys, case, owner)

    assert f"git -C {repo} {REFUSALS[case][1]}" in err, err
    assert "runuser" not in err
