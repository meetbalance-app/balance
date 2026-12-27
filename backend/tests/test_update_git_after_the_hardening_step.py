"""After the hardening step of a legacy root run, the update's git still reaches the tree (#2220, item 6).

Item 6 took the system-wide `safe.directory` entry out of apply_update.sh. That entry was there for
one run: a legacy install's update, which runs as root and whose hardening step gives the tree,
`.git` included, to the service user. Root's git then refuses that repository ("dubious
ownership"), so a smoke check that failed afterwards left the new code in place (`rev-parse` and
`reset --hard` of `recover_to_previous` both refused), and the deploy tag of #1320 was not written.
Root's git after that step now runs as the tree's owner.

These run the REAL end of apply_update.sh (its `set` line, status writer, ERR trap, on_error,
`recover_to_previous` and the smoke step) through the harness of
test_update_recovers_inside_a_function.py, as root, in a sandbox tree the stand-in hardening step
gives to `nobody`. `id` says the service user is 65534 and `runuser` runs as `nobody`, so no
account or process of this host's is touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_update_recovers_inside_a_function import SMOKE_STEP, _line, _tree
from tests.test_update_stops_on_a_branch import APPLY_UPDATE, REPO_ROOT, _block

NOBODY = 65534
OWNER_BLOCK = "# AFTER THAT STEP ROOT'S GIT RUNS AS THE TREE'S OWNER (#2220)."
pytestmark = [
    pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed"),
    pytest.mark.skipif(os.geteuid() != 0, reason="only root runs the legacy update and can give a tree away"),
    pytest.mark.skipif(shutil.which("runuser") is None, reason="needs runuser"),
]


@pytest.fixture
def world() -> Iterator[Path]:
    """A folder `nobody` can walk."""
    root = Path(tempfile.mkdtemp(prefix="balance-hardened-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "-c", "safe.directory=*", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def _hardened_run(world: Path, *, smoke: str) -> tuple[subprocess.CompletedProcess[str], Path, str, str]:
    """A legacy root update past its hardening step, then the smoke step; returns (run, tree, before, after)."""
    tree, before, after = _tree(world, "the-new-version")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "smoke_check.sh").write_text(smoke, encoding="utf-8")
    shutil.copy(REPO_ROOT / "scripts" / "tag_deployed_main.py", tree / "scripts" / "tag_deployed_main.py")
    (tree / "backend" / ".venv" / "bin").mkdir(parents=True)
    # The system's python, not the first on PATH: under the gate that is this checkout's venv, whose
    # interpreter lies under /root, where `nobody` may not go.
    system_python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else shutil.which("python3")
    (tree / "backend" / ".venv" / "bin" / "python").symlink_to(system_python or "/usr/bin/python3")
    stubs = world / "stubs"
    _stub(stubs / "id", f'[ "$*" = "-u balance" ] && {{ echo {NOBODY}; exit 0; }}\nexec /usr/bin/id "$@"\n')
    _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\n'
                             f'exec "{shutil.which("runuser")}" -u nobody -- "$@"\n')
    _stub(stubs / "uv", "exit 0\n")
    text = APPLY_UPDATE.read_text(encoding="utf-8")
    script = (
        _line("set -")
        + _line("SERVICE_USER=")
        + f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\nSTAMP="20261010T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="harden"\n'
        + "FRONTEND_BUILT_FORWARD=0\n"
        + 'PREBUILT_ROLLBACK_DIR="$REPO_ROOT/frontend/.next/standalone.before-update"\n'
        + 'LANDING_ROLLBACK_DIR="$REPO_ROOT/landing/dist.before-update"\n'
        + 'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + _block("recover_to_previous() {", "}")
        + _block("on_error() {", "}")
        + _line("trap 'on_error")
        # The hardening step's do_chown: the whole tree, .git included, is the service user's.
        + f'chown -R {NOBODY}:{NOBODY} "$REPO_ROOT"\n'
        + (_block(OWNER_BLOCK, "fi") if OWNER_BLOCK in text else "")
        + _block(SMOKE_STEP, "fi")
        + 'echo "REACHED-THE-END"\n'
    )
    env = {"PATH": f"{stubs}:/usr/local/bin:/usr/bin:/bin", "HOME": str(world), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True, timeout=120)
    return proc, tree, before, after


def test_a_failed_smoke_check_after_the_hardening_step_rolls_the_code_back(world: Path) -> None:
    """The reviewer's proof: the tree changes owner before recover_to_previous, which still resets
    to PREV_COMMIT, as the tree's owner."""
    proc, tree, before, _after = _hardened_run(world, smoke="exit 1\n")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert _git("rev-parse", "HEAD", cwd=tree) == before, proc.stdout + proc.stderr
    assert not (tree / "the-new-version").exists(), "the new code stayed after a failed update"
    status = json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))
    assert status["detail"] == "smoke check failed", status["detail"]
    assert (tree / ".git" / "index").stat().st_uid == NOBODY, "root's git wrote the service user's index"


def test_a_healthy_update_after_the_hardening_step_tags_the_commit_it_deployed(world: Path) -> None:
    """The deploy tag of #1320 is the other git root ran after that step."""
    proc, tree, _before, after = _hardened_run(world, smoke="exit 0\n")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "REACHED-THE-END" in proc.stdout
    assert "could not tag" not in proc.stderr, proc.stderr
    tags = _git("tag", "--points-at", after, cwd=tree).split()
    assert len(tags) == 1 and tags[0].startswith("deploy-"), tags
