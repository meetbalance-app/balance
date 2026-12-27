"""The isolated E2E stack keeps its logs when asked, and only its logs (#2138).

`scripts/e2e_local.sh` deletes its temp tree on exit, and the backend's and the frontend's logs went
with it, so a failed attempt's trace could not be read beside what the stack was doing. The cleanup
function is cut out of the real script and run on a tree of its own: with the switch set it copies
the logs, readable by this user only, and not the throwaway database; without it it copies nothing;
and either way the run keeps its own exit code.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "e2e_local.sh"


def _cleanup_function() -> str:
    match = re.search(r"^cleanup\(\) \{\n.*?^\}\n", SCRIPT.read_text(encoding="utf-8"), re.S | re.M)
    assert match, "scripts/e2e_local.sh has no cleanup() function"
    return match.group(0)


def _run(tmp_path: Path, exit_code: int, keep: str | None) -> tuple[int, Path]:
    tree = tmp_path / "e2e-tmp"
    tree.mkdir()
    (tree / "backend.log").write_text("backend line\n")
    (tree / "frontend.log").write_text("frontend line\n")
    (tree / "e2e.db").write_text("not a log\n")
    runner = tmp_path / "run.sh"
    runner.write_text(
        "set -euo pipefail\n"
        + _cleanup_function()
        + f'E2E_TMP="{tree}"; FE_PID=""; BE_PID=""; PROOF_PID=""; MOCK_PID=""\n'
        + "trap cleanup EXIT\n"
        + f"exit {exit_code}\n"
    )
    env = {"PATH": "/usr/bin:/bin"} | ({"E2E_KEEP_LOGS": keep} if keep else {})
    done = subprocess.run(["bash", str(runner)], env=env, capture_output=True, check=False)
    return done.returncode, tree


def test_the_logs_are_kept_in_the_directory_named_and_the_database_is_not(tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    rc, tree = _run(tmp_path, 3, str(kept))
    assert rc == 3, "the run's own exit code"
    assert sorted(p.name for p in kept.iterdir()) == ["backend.log", "frontend.log"]
    assert (kept / "backend.log").read_text() == "backend line\n"
    # The backend reads a copy of the live `.env`: what it logged stays this user's, as in the tree.
    assert {p.stat().st_mode & 0o777 for p in kept.iterdir()} == {0o600}
    assert not tree.exists(), "the temp tree still goes"


def test_without_the_switch_nothing_is_kept(tmp_path: Path) -> None:
    rc, tree = _run(tmp_path, 0, None)
    assert rc == 0
    assert not tree.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["run.sh"]


def test_a_directory_that_cannot_be_made_keeps_the_runs_exit_code(tmp_path: Path) -> None:
    rc, tree = _run(tmp_path, 5, "/proc/no-such-directory")
    assert rc == 5
    assert not tree.exists()
