"""#2237 item 6 — a release's bundle the box cannot check never turns an update into a rollback.

install_prebuilt_bundle.sh installs a release's bundle only once `gh attestation verify` checks who
built it, which needs a logged-in GitHub CLI, and the updater runs as the service user, whose gh is
seldom logged in. A box that recorded a release version as BALANCE_PREBUILT_FRONTEND (the small-box
route) therefore had every update whose release attaches no bundle of its own refused at the
frontend step, after the code moved, and rolled back; one named in the environment of a run the same.
Now the helper answers the question first (`--verifiable`): a recorded one is built from source,
saying why, and one named for the run stops the update before anything moves.

These run the REAL blocks of apply_update.sh and the REAL helper, with the harness of
test_update_follows_the_newest_release.py (a `curl` serving GitHub's release address from a
directory and a `gh` whose login the test chooses).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_update_follows_the_newest_release import (
    ARCH,
    GH_LOGGED_OUT,
    GH_VERIFIES,
    HELPER,
    _fenced,
    _fn,
    _from_github,
    _head,
    _install,
    _update,
    _upstream,
)
from tests.test_update_stops_on_a_branch import APPLY_UPDATE

NAMED_CHECK = "# A BUNDLE NAMED FOR THIS RUN THAT THE HELPER WOULD REFUSE"

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum", "curl")) or ARCH is None,
    reason="needs git, tar, sha256sum and curl on x86_64 or aarch64",
)


def _status(tree: Path) -> dict[str, str]:
    return json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))


def test_a_recorded_release_version_without_a_logged_in_gh_is_built_and_the_update_goes_on(tmp_path: Path) -> None:
    """v0.2.0's release attaches no bundle, so the recorded line was taken, refused for want of gh,
    and the update rolled back to v0.1.0: on every update, for good."""
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"], "BALANCE_PREBUILT_FRONTEND=0.1.0\n")

    proc, calls = _update(tmp_path, tree, **_from_github(tmp_path, GH_LOGGED_OUT))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _head(tree) == commits["v0.2.0"], "no rollback"
    assert _status(tree)["stage"] != "rolled-back"
    assert "npm frontend run build" in calls, calls
    assert "Deploying the ready-made frontend bundle" not in proc.stdout
    assert "gh auth login" in proc.stdout and "BALANCE_PREBUILT_FRONTEND" in proc.stdout, proc.stdout
    assert not any(call.endswith(".tar.gz") for call in calls), "nothing was downloaded"


def _named_check(tmp: Path, tree: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """The block that reads a bundle named for this run, then a stand-in for the pull that moves the code."""
    block = _fenced(NAMED_CHECK, "fi")
    script = (
        "set -Eeuo pipefail\n"
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="$(git rev-parse HEAD)"\nSTAMP="20261011T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="starting"\n'
        + _fn("json_escape") + _fn("write_status") + block
        + 'echo "THE CODE MOVES"\n'
    )
    return subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True)


def _named_env(tmp: Path, gh: str, value: str) -> dict[str, str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith("BALANCE_")}
    github = _from_github(tmp, gh)
    base.update({"PATH": f"{tmp / 'stubs'}:{os.environ['PATH']}", "CALLS_LOG": str(tmp / "calls.log"),
                 "GIT_CONFIG_GLOBAL": "/dev/null", "BALANCE_PREBUILT_FRONTEND": value, **github})
    (tmp / "calls.log").touch()
    return base


def test_a_release_bundle_named_for_this_run_without_a_logged_in_gh_stops_before_the_code_moves(tmp_path: Path) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])

    proc = _named_check(tmp_path, tree, _named_env(tmp_path, GH_LOGGED_OUT, "0.2.0"))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "THE CODE MOVES" not in proc.stdout
    assert "gh auth login" in proc.stderr, proc.stderr
    status = _status(tree)
    assert status["status"] == "failed" and "nothing was pulled" in status["detail"], status
    text = APPLY_UPDATE.read_text(encoding="utf-8")
    assert text.index(NAMED_CHECK) < text.index('update_step "Pulling latest code"'), "before the code moves"


@pytest.mark.parametrize(("gh", "value"), [(GH_VERIFIES, "0.2.0"), (GH_LOGGED_OUT, "/srv/balance-frontend-0.2.0.tar.gz"),
                                            (GH_LOGGED_OUT, "https://mirror.example/balance-frontend-0.2.0.tar.gz")],
                         ids=["gh-logged-in", "a-local-file", "a-url-elsewhere"])
def test_a_bundle_named_for_this_run_that_can_go_in_does_not_stop_it(tmp_path: Path, gh: str, value: str) -> None:
    bare, commits = _upstream(tmp_path)
    tree = _install(tmp_path, bare, commits["v0.1.0"])

    proc = _named_check(tmp_path, tree, _named_env(tmp_path, gh, value))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "THE CODE MOVES" in proc.stdout


@pytest.mark.parametrize(("gh", "args", "answer"), [
    (GH_LOGGED_OUT, ("--source", "0.2.0"), 3),
    (GH_LOGGED_OUT, ("--url", "https://github.com/meetbalance-app/balance/releases/download/v0.2.0/b.tar.gz"), 3),
    (GH_VERIFIES, ("--source", "0.2.0"), 0),
    (GH_LOGGED_OUT, ("--file", "/srv/b.tar.gz"), 0),
    (GH_LOGGED_OUT, ("--url", "https://mirror.example/b.tar.gz"), 0),
], ids=["version-no-gh", "release-url-no-gh", "version-gh", "file", "url-elsewhere"])
def test_the_helper_answers_whether_it_could_check_who_built_it_and_downloads_nothing(
    tmp_path: Path, gh: str, args: tuple[str, ...], answer: int
) -> None:
    env = _named_env(tmp_path, gh, "")
    env.pop("BALANCE_RELEASE_DOWNLOADS")  # the helper's own default: GitHub's release address
    proc = subprocess.run(["bash", str(HELPER), "--verifiable", *args], env=env, capture_output=True, text=True)
    assert proc.returncode == answer, proc.stdout + proc.stderr
    assert (tmp_path / "calls.log").read_text(encoding="utf-8") == "", "it asked nothing over the network"
