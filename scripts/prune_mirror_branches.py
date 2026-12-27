#!/usr/bin/env python3
"""Delete from a mirror the branches GitHub has already merged and forgotten.

WHY. `origin` may push to two URLs — GitHub and a mirror — but a merge happens on GitHub alone.
`gh pr merge --delete-branch` removes the branch THERE, and nothing ever tells the mirror. Measured
3 September 2026: GitHub held 13 branches, the mirror held **211**, and 179 of the difference were
branches whose pull request had been merged weeks earlier. The mirror had never pruned once.

WHAT IS SAFE TO DELETE, and it is deliberately narrow. A branch goes only when ALL of these hold:

  1. it is on the mirror and NOT on GitHub;
  2. a pull request whose head was that branch has been MERGED — GitHub's own record, not a git
     ancestry test, because this repository squash-merges and a squashed branch never becomes an
     ancestor of `main` (that instrument said "180 unmerged" on the day it was checked);
  3. it is not `main`, and not the branch being pushed right now.

A branch that is on the mirror, not on GitHub, and NOT merged is the interesting case: it may be a
push that reached one host and not the other. That is REPORTED and never deleted — the exact
situation this mirror exists to survive.

NEVER BLOCKS. This runs from the pre-push hook on the mirror's invocation. A prune that fails
prints why and exits 0; a lagging mirror is fixed by pushing, so failing here would stop the cure.

    python3 scripts/prune_mirror_branches.py <mirror-url> [--pushing <branch>] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

GITHUB_FETCH_URL = "https://github.com/meetbalance-app/balance.git"
KEEP = {"main"}


def heads(url: str) -> set[str] | None:
    """Branch names on a remote, or None when the host could not be asked."""
    r = subprocess.run(
        ["git", "ls-remote", "--heads", url], capture_output=True, text=True, timeout=30
    )
    if r.returncode != 0:
        return None
    return {
        line.split()[1].removeprefix("refs/heads/")
        for line in r.stdout.splitlines()
        if len(line.split()) == 2
    }


def head_sha(url: str, branch: str) -> str | None:
    """The sha a remote has for one branch, or None when it could not be asked."""
    r = subprocess.run(
        ["git", "ls-remote", url, f"refs/heads/{branch}"],
        capture_output=True, text=True, timeout=30,
    )
    if r.returncode != 0:
        return None
    first = r.stdout.split()
    return first[0] if first else None


def report_main_lag(mirror_url: str) -> None:
    """Say how far the mirror's `main` is behind GitHub's, and how to close it.

    THE SAME BLIND SPOT AS THE PRUNE, ONE REF OVER. `origin` pushes to both hosts, but `main` does
    not grow by a push — it grows by a MERGE, which happens on GitHub alone and tells the mirror
    nothing. Measured 18 September 2026: the mirror's `main` stood 228 commits behind, at a commit
    from June, and nothing had ever said so. A mirror exists to be the copy you reach for when the
    first host is gone, and a copy three months stale is not that.

    IT REPORTS AND NEVER PUSHES, and the reason is mechanical rather than cautious: this runs from
    inside the pre-push hook, and a `git push` from there re-enters the hook it is running in. The
    catch-up is one command, it belongs to a person, and the gate has to see it — which it does,
    because pushing `main` requires `main` to be checked out (#1175).
    """
    ours = head_sha(GITHUB_FETCH_URL, "main")
    theirs = head_sha(mirror_url, "main")
    if ours is None or theirs is None or ours == theirs:
        return
    behind = subprocess.run(
        ["git", "rev-list", "--count", f"{theirs}..{ours}"],
        capture_output=True, text=True, timeout=30,
    )
    count = behind.stdout.strip() if behind.returncode == 0 else "?"
    print(f"[mirror-main] the mirror's main is {count} commit(s) behind GitHub's.")
    print("[mirror-main] a merge happens on GitHub and never reaches here. To close it:")
    print("[mirror-main]   git switch main && git pull && "
          f"git push {mirror_url} main:refs/heads/main")


def merged_heads() -> set[str] | None:
    """Head refs of every merged pull request — GitHub's record of what landed."""
    r = subprocess.run(
        ["gh", "pr", "list", "--state", "merged", "--limit", "900", "--json", "headRefName"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if r.returncode != 0:
        return None
    try:
        return {p["headRefName"] for p in json.loads(r.stdout)}
    except (ValueError, KeyError, TypeError):
        return None


def choose(
    mirror: set[str], github: set[str], merged: set[str], pushing: str | None
) -> tuple[list[str], list[str]]:
    """(to delete, to report). Pure, so the rule can be tested without a network."""
    protect = KEEP | ({pushing} if pushing else set())
    only_mirror = mirror - github - protect
    delete = sorted(b for b in only_mirror if b in merged)
    report = sorted(b for b in only_mirror if b not in merged)
    return delete, report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("mirror_url")
    ap.add_argument("--pushing", default=None, help="the branch this push carries; never pruned")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    mirror = heads(args.mirror_url)
    if mirror is None:
        print("[mirror-prune] mirror unreachable — nothing pruned")
        return 0
    # Said on every mirror push, before the prune decides anything: a mirror whose main is stale
    # is a worse problem than a mirror carrying a branch too many.
    report_main_lag(args.mirror_url)
    github = heads(GITHUB_FETCH_URL)
    if github is None:
        print("[mirror-prune] GitHub unreachable — nothing pruned")
        return 0

    # The common case costs two ls-remotes and no gh call: nothing on the mirror that GitHub lacks.
    if not (mirror - github - KEEP):
        print(f"[mirror-prune] nothing on the mirror that GitHub lacks (mirror holds {len(mirror)})")
        return 0

    merged = merged_heads()
    if merged is None:
        print("[mirror-prune] could not read the merged pull requests — nothing pruned")
        return 0

    delete, report = choose(mirror, github, merged, args.pushing)

    for b in report:
        print(f"[mirror-prune] ! {b}: on the mirror, not on GitHub, and no merged PR — left alone")
    if not delete:
        print("[mirror-prune] nothing merged to prune")
        return 0

    if args.dry_run:
        print(f"[mirror-prune] would delete {len(delete)} merged branch(es) from the mirror:")
        for b in delete:
            print(f"    {b}")
        return 0

    # --no-verify, and it is not a shortcut: a branch DELETION carries no commit, so there is
    # nothing for the push gate to measure — and without the flag every delete re-entered the
    # pre-push hook and ran the ten-second quick gate once per branch, on a push that changes no
    # tree. Measured 3 September 2026 on the first standalone run: the gate's own chatter came
    # back as the "error", cut to 200 characters, and said nothing about what had failed.
    r = subprocess.run(
        ["git", "push", "--no-verify", args.mirror_url, *[f":{b}" for b in delete]],
        capture_output=True,
        text=True,
        timeout=120,
    )
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-6:])
        print(f"[mirror-prune] delete failed, nothing changed. git said:\n{tail}")
        return 0
    print(f"[mirror-prune] deleted {len(delete)} merged branch(es) from the mirror")
    for b in delete:
        print(f"    - {b}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
