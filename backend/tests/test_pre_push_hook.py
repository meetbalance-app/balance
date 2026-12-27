"""The pre-push hook gates the refs being pushed, not whatever is checked out (#1168).

Measured 15 September 2026: `git push -u origin tests/1107-…` from a tree standing on
`docs/1119-…`. The hook read `git rev-parse HEAD`, ran the quick gate on 1119's tree, stamped
1119's sha and let 1107 through; 1119's own push then found its stamp and skipped the gate. Green
while measuring something other than its name — the fourth gate of that class found that day.

These run the REAL hook (`scripts/hooks/pre-push`) against a sandbox repository whose
`scripts/release_preflight.sh` is a stub that behaves like the real gate in the one way that
matters here: it measures the tree that is checked out (red when a file named `BROKEN` is in it)
and records which commit it measured. The hook is fed what git feeds it — the ref lines on stdin,
`origin <url>` as arguments — so a test that only grepped the hook for `read -r` would pass a hook
that never acted on what it read.

The first test is the red-first: a broken branch pushed from a clean checkout. Against the hook as
it stood, the gate ran on the clean tree, passed, stamped it, and the push went through.
"""

from __future__ import annotations

import os
import pwd
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
HOOK = REPO_ROOT / "scripts" / "hooks" / "pre-push"
ZEROS = "0" * 40

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

# A gate that measures the checkout, like the real one, and says which commit it measured.
STUB_GATE = """#!/usr/bin/env bash
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
git rev-parse HEAD > "$root/.git/gate-ran-on"
if [[ -e "$root/BROKEN" ]]; then echo "[preflight] FAILED"; exit 1; fi
echo "[preflight] Passed everything it ran (mode: quick) — stub"
"""


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd, env=env, check=True, capture_output=True, text=True,
    ).stdout.strip()


@pytest.fixture
def sandbox(tmp_path: Path) -> dict[str, object]:
    """origin (bare) + a clone with `good` (clean) and `bad` (carries BROKEN), both unpushed."""
    origin = tmp_path / "origin.git"
    _git("init", "-q", "--bare", "-b", "main", str(origin), cwd=tmp_path)
    work = tmp_path / "work"
    _git("init", "-q", "-b", "main", str(work), cwd=tmp_path)
    (work / "scripts").mkdir()
    (work / "scripts" / "release_preflight.sh").write_text(STUB_GATE, encoding="utf-8")
    (work / "scripts" / "release_preflight.sh").chmod(0o755)
    (work / "a.txt").write_text("one\n", encoding="utf-8")
    _git("add", "-A", cwd=work)
    _git("commit", "-q", "-m", "base", cwd=work)
    _git("remote", "add", "origin", str(origin), cwd=work)
    _git("push", "-q", "origin", "main", cwd=work)
    _git("switch", "-q", "-c", "good", cwd=work)
    (work / "a.txt").write_text("two\n", encoding="utf-8")
    _git("commit", "-q", "-am", "good work", cwd=work)
    _git("switch", "-q", "-c", "bad", "main", cwd=work)
    (work / "BROKEN").write_text("", encoding="utf-8")
    _git("add", "BROKEN", cwd=work)
    _git("commit", "-q", "-m", "breaks the gate", cwd=work)
    _git("switch", "-q", "good", cwd=work)
    return {
        "work": work,
        "origin": origin,
        "good": _git("rev-parse", "good", cwd=work),
        "bad": _git("rev-parse", "bad", cwd=work),
        "main": _git("rev-parse", "main", cwd=work),
    }


def _run_hook(
    sb: dict[str, object], *lines: str, extra_env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Invoke the hook as git does: `pre-push <remote> <url>`, one ref line per push on stdin."""
    work = sb["work"]
    assert isinstance(work, Path)
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", **(extra_env or {})}
    return subprocess.run(
        ["bash", str(HOOK), "origin", str(sb["origin"])],
        cwd=work, env=env, input="".join(f"{line}\n" for line in lines), capture_output=True, text=True,
    )


def _gate_ran_on(sb: dict[str, object]) -> str | None:
    work = sb["work"]
    assert isinstance(work, Path)
    marker = work / ".git" / "gate-ran-on"
    return marker.read_text(encoding="utf-8").strip() if marker.exists() else None


def _stamps(sb: dict[str, object]) -> list[str]:
    work = sb["work"]
    assert isinstance(work, Path)
    d = work / ".git" / "preflight-stamps"
    return sorted(p.name for p in d.iterdir()) if d.exists() else []


def test_red_first_a_broken_branch_pushed_from_a_clean_checkout_is_refused(sandbox: dict[str, object]) -> None:
    """`good` is checked out and clean; `bad` is what travels. The old hook gated `good`, stamped
    `good`, and let `bad` through. Now: refused, both named, the gate never runs, nothing stamped."""
    proc = _run_hook(sandbox, f"refs/heads/bad {sandbox['bad']} refs/heads/bad {ZEROS}")

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "REFUSED" in proc.stderr
    assert "refs/heads/bad" in proc.stderr and "good" in proc.stderr
    assert _gate_ran_on(sandbox) is None, "the gate must not run on a tree that is not what travels"
    assert _stamps(sandbox) == []


def test_pushing_the_checked_out_branch_gates_that_commit_and_stamps_it(sandbox: dict[str, object]) -> None:
    proc = _run_hook(sandbox, f"refs/heads/good {sandbox['good']} refs/heads/good {ZEROS}")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _gate_ran_on(sandbox) == sandbox["good"]
    assert _stamps(sandbox) == [f"pre-push-{sandbox['good']}"]


def test_a_red_gate_refuses_the_push_it_measured(sandbox: dict[str, object]) -> None:
    work = sandbox["work"]
    assert isinstance(work, Path)
    _git("switch", "-q", "bad", cwd=work)

    proc = _run_hook(sandbox, f"refs/heads/bad {sandbox['bad']} refs/heads/bad {ZEROS}")

    assert proc.returncode != 0
    assert _gate_ran_on(sandbox) == sandbox["bad"], "the gate measured exactly what travels"
    assert _stamps(sandbox) == [], "a red gate stamps nothing"


def test_a_delete_carries_no_code_and_skips_the_gate(sandbox: dict[str, object]) -> None:
    proc = _run_hook(sandbox, f"(delete) {ZEROS} refs/heads/bad {ZEROS}")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "no code travels, no gate" in proc.stdout
    assert _gate_ran_on(sandbox) is None
    assert _stamps(sandbox) == []


def test_a_commit_that_is_not_head_is_refused_whatever_it_is_called(sandbox: dict[str, object]) -> None:
    """`git push origin HEAD~1:refs/heads/x` hands the hook `HEAD~1` and that commit's sha."""
    proc = _run_hook(sandbox, f"HEAD~1 {sandbox['main']} refs/heads/x {ZEROS}")

    assert proc.returncode != 0
    assert "REFUSED" in proc.stderr and "HEAD~1" in proc.stderr
    assert _gate_ran_on(sandbox) is None


def test_a_tag_is_resolved_to_its_commit(sandbox: dict[str, object]) -> None:
    """git hands over the tag OBJECT; the hook must compare what it points at."""
    work = sandbox["work"]
    assert isinstance(work, Path)
    _git("tag", "-a", "v-head", "-m", "on head", cwd=work)
    _git("tag", "-a", "v-old", "-m", "on main", "main", cwd=work)
    head_tag = _git("rev-parse", "v-head", cwd=work)
    old_tag = _git("rev-parse", "v-old", cwd=work)
    assert head_tag != sandbox["good"] and old_tag != sandbox["main"], "annotated tags are their own objects"

    gated = _run_hook(sandbox, f"refs/tags/v-head {head_tag} refs/tags/v-head {ZEROS}")
    assert gated.returncode == 0, gated.stdout + gated.stderr
    assert _gate_ran_on(sandbox) == sandbox["good"]

    (work / ".git" / "gate-ran-on").unlink()
    refused = _run_hook(sandbox, f"refs/tags/v-old {old_tag} refs/tags/v-old {ZEROS}")
    assert refused.returncode != 0
    assert "REFUSED" in refused.stderr and "refs/tags/v-old" in refused.stderr
    assert _gate_ran_on(sandbox) is None


def test_several_refs_are_refused_as_soon_as_one_is_not_head(sandbox: dict[str, object]) -> None:
    proc = _run_hook(
        sandbox,
        f"refs/heads/good {sandbox['good']} refs/heads/good {ZEROS}",
        f"refs/heads/bad {sandbox['bad']} refs/heads/bad {ZEROS}",
    )

    assert proc.returncode != 0
    assert "refs/heads/bad" in proc.stderr
    assert _gate_ran_on(sandbox) is None, "refused before the gate, not after a green run on the wrong tree"


def test_a_stamp_short_circuits_only_the_same_commit(sandbox: dict[str, object]) -> None:
    """Two push URLs mean two invocations per push; the stamp spares the second — for THIS commit."""
    work = sandbox["work"]
    assert isinstance(work, Path)
    first = _run_hook(sandbox, f"refs/heads/good {sandbox['good']} refs/heads/good {ZEROS}")
    assert first.returncode == 0
    (work / ".git" / "gate-ran-on").unlink()

    again = _run_hook(sandbox, f"refs/heads/good {sandbox['good']} refs/heads/good {ZEROS}")
    assert again.returncode == 0
    assert "already passed" in again.stdout
    assert _gate_ran_on(sandbox) is None, "the stamped commit is not measured twice"

    (work / "a.txt").write_text("three\n", encoding="utf-8")
    _git("commit", "-q", "-am", "newer", cwd=work)
    newer = _git("rev-parse", "HEAD", cwd=work)
    third = _run_hook(sandbox, f"refs/heads/good {newer} refs/heads/good {ZEROS}")
    assert third.returncode == 0
    assert _gate_ran_on(sandbox) == newer, "a new commit needs its own gate"


def test_a_red_gate_leaves_its_full_output_in_git_and_names_the_file(sandbox: dict[str, object]) -> None:
    """#1853: the stages log to a temporary directory the gate removes when it ends, so a red push
    kept its reasons only in the terminal of whoever pushed. The whole run now stays in `.git/`."""
    work = sandbox["work"]
    assert isinstance(work, Path)
    _git("switch", "-q", "bad", cwd=work)

    proc = _run_hook(sandbox, f"refs/heads/bad {sandbox['bad']} refs/heads/bad {ZEROS}")

    log = work / ".git" / "pre-push.log"
    assert proc.returncode != 0
    assert log.is_file(), "a red push left no record of what was red"
    assert "[preflight] FAILED" in log.read_text(encoding="utf-8")
    assert str(log) in proc.stderr, "the red run names the file that holds its output"


def test_a_green_run_writes_the_same_file(sandbox: dict[str, object]) -> None:
    proc = _run_hook(sandbox, f"refs/heads/good {sandbox['good']} refs/heads/good {ZEROS}")

    work = sandbox["work"]
    assert isinstance(work, Path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Passed everything" in (work / ".git" / "pre-push.log").read_text(encoding="utf-8")


@pytest.mark.skipif(os.geteuid() != 0, reason="simulates root pushing from another user's checkout; needs root")
def test_as_root_the_log_belongs_to_the_owner_of_the_checkout(sandbox: dict[str, object]) -> None:
    """On the live checkout root pushes and `balance` owns the tree; the log is the owner's file."""
    try:
        nobody = pwd.getpwnam("nobody")
    except KeyError:
        pytest.skip("needs a `nobody` user to own the throwaway checkout")
    work = sandbox["work"]
    assert isinstance(work, Path)
    _git("switch", "-q", "bad", cwd=work)
    for dirpath, _dirnames, filenames in os.walk(work):
        os.chown(dirpath, nobody.pw_uid, nobody.pw_gid)
        for name in filenames:
            os.chown(os.path.join(dirpath, name), nobody.pw_uid, nobody.pw_gid)
    # The live box lists the checkout in the system gitconfig; this says the same for one run.
    trust = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}

    proc = _run_hook(sandbox, f"refs/heads/bad {sandbox['bad']} refs/heads/bad {ZEROS}", extra_env=trust)

    log = work / ".git" / "pre-push.log"
    assert proc.returncode != 0
    assert log.is_file(), proc.stdout + proc.stderr
    assert log.stat().st_uid == nobody.pw_uid, "root left a file of its own in another user's .git"
