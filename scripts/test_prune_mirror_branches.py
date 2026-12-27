#!/usr/bin/env python3
"""The mirror prune deletes only what GitHub merged, and reports the rest.

A gate that deletes remote branches has to be able to say no. These cases are the three ways it
could delete the wrong thing — a branch that is still open, the branch being pushed, `main` — and
the one case it must never delete but must not hide either: a branch that reached the mirror and
not GitHub, with no pull request behind it.

Run:  python3 scripts/test_prune_mirror_branches.py
"""

from __future__ import annotations

import io
import sys
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prune_mirror_branches as prune  # noqa: E402
from prune_mirror_branches import choose  # noqa: E402


def check(name: str, got: object, want: object) -> bool:
    ok = got == want
    print(f"  {'ok ' if ok else 'BAD'} {name}: {got!r}" + ("" if ok else f"  (wanted {want!r})"))
    return ok


def main() -> int:
    mirror = {"main", "fix/old-merged", "feat/still-open", "fix/only-here", "fix/being-pushed"}
    github = {"main", "feat/still-open"}
    merged = {"fix/old-merged", "fix/being-pushed", "feat/long-ago"}

    delete, report = choose(mirror, github, merged, pushing="fix/being-pushed")
    results = [
        check("deletes the merged branch GitHub no longer has", delete, ["fix/old-merged"]),
        check("reports, never deletes, a mirror-only branch with no merged PR", report, ["fix/only-here"]),
        check("never touches a branch GitHub still has", "feat/still-open" in delete, False),
        check("never touches the branch being pushed, even if a PR of that name was merged",
              "fix/being-pushed" in delete or "fix/being-pushed" in report, False),
        check("never touches main", "main" in delete or "main" in report, False),
    ]

    # Without --pushing the merged-name branch is fair game — the protection is for THIS push.
    delete2, _ = choose(mirror, github, merged, pushing=None)
    results.append(check("without a push in flight, a merged name is pruned", "fix/being-pushed" in delete2, True))

    # A mirror that matches GitHub yields nothing on both sides.
    results.append(check("a matching mirror yields nothing", choose(github, github, merged, None), ([], [])))

    # THE MAIN LAG IS REPORTED, and it says the number rather than the word "behind". Both
    # remotes are stubbed, so this measures the sentence and not the network.
    with (
        mock.patch.object(prune, "head_sha", side_effect=["a" * 40, "b" * 40]),
        mock.patch.object(prune.subprocess, "run") as run,
    ):
        run.return_value = mock.Mock(returncode=0, stdout="228\n")
        out = io.StringIO()
        with redirect_stdout(out):
            prune.report_main_lag("https://mirror.example/repo.git")
        said = out.getvalue()
    results.append(check("a stale mirror main names its number", "228 commit(s) behind" in said, True))
    results.append(check("and the one command that closes it", "git switch main" in said, True))

    # A mirror in step says NOTHING. A line every push prints is a line nobody reads.
    with mock.patch.object(prune, "head_sha", side_effect=["same", "same"]):
        out = io.StringIO()
        with redirect_stdout(out):
            prune.report_main_lag("https://mirror.example/repo.git")
    results.append(check("a mirror in step says nothing", out.getvalue(), ""))

    if all(results):
        print("[mirror-prune-test] all cases hold")
        return 0
    print("[mirror-prune-test] FAILED")
    return 1


if __name__ == "__main__":
    sys.exit(main())
