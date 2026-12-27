#!/usr/bin/env python3
"""PostToolUse notice — a protected file changed, whatever route the change took.

WHY THIS EXISTS, and it is the third time today the same lesson arrived. `guard_protected_paths`
refuses an Edit or a Write to a money/auth/crypto path. `guard_protected_paths_bash` refuses a
shell command that names one. Both work by ENUMERATING the ways in, and an enumeration is only
ever as good as the last person's imagination. Measured against a table of twenty-four candidate
commands, four ways round it were found and closed in an afternoon — `git mv`, `git rm`,
`git add`, and a path literal inside a heredoc body — and seven remained that no command reader
can catch:

    a path the script COMPOSES        "dashboard/" + name
    a glob                            sed -i … dashboard/*.tsx
    a directory handed to a codemod   npx jscodeshift -t t.js src/components/dashboard
    a formatter over a directory      npx prettier --write src/components/dashboard/
    a symlink, made or already there  ln -s <protected> /tmp/x  &&  echo … > /tmp/x
    a script in a file                bash /tmp/rewrite.sh
    an npm script                     npm run codemod

So this one does not read the command at all. It asks git what CHANGED, which is the one question
that has no way round it: every route above ends in a modified file, and a modified file is what
this reports.

WHAT IT CAN AND CANNOT DO, stated because a guard that does not name its reach is how the other
two went blind. It runs AFTER the tool, so it cannot undo the write — it is a notice, not a
refusal. The refusal it feeds is `guard_commit_message.py`, which denies a commit whose index
holds a protected path: together, a protected file cannot reach history without the maintainer
being asked. It also cannot tell an intended change from an accidental one; both are reported,
because "I meant to" is exactly what the maintainer is there to judge.

It runs after every Bash command AND every file tool (#1382). CLAUDE.md (#973) records that the
file-tool guard's denial was measured not arriving, which leaves this notice as the one mechanism
that sees an Edit land on a STOP path. And it counts a NEW file as a change: a fresh migration is
as protected as an edited one.

It says nothing when the tree is clean, which is the normal case, so it is silent until it matters.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / ".claude" / "hooks"))

try:  # the guard's own rule list, imported — a second copy would drift from it
    from guard_protected_paths import _RULES as RULES
except Exception:  # pragma: no cover — fail silent if the guard moved
    sys.exit(0)


def main() -> None:
    try:
        json.load(sys.stdin)
    except Exception:
        sys.exit(0)

    try:
        out = subprocess.run(  # noqa: S603 — list form, no shell
            # `all`, not `no` (#1382): with `no`, a new file at a STOP path was not in the answer.
            ["git", "-C", str(REPO_ROOT), "status", "--porcelain", "--untracked-files=all"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
    except Exception:
        sys.exit(0)

    hits: list[tuple[str, str]] = []
    for line in out.splitlines():
        # "XY path" and, for a rename, "XY old -> new" — both ends are judged.
        path_part = line[3:]
        for path in re.split(r" -> ", path_part):
            path = path.strip().strip('"')
            for why, rx in RULES:
                if rx.search(path):
                    hits.append((path, why))
                    break

    if not hits:
        sys.exit(0)

    lines = "\n".join(f"  - {p}\n      {why}" for p, why in dict.fromkeys(hits))
    notice = (
        "NOTICE — a protected file is modified in the working tree:\n"
        f"{lines}\n\n"
        "This hook does not care how it got there; it asks git what changed, which is the one "
        "question no command can route around. If the change was intended, it still reaches the "
        "maintainer as a reviewed patch — the commit guard will refuse an index holding these "
        "paths. If it was NOT intended, restore them now."
    )

    # REACHES THE MODEL, not just the transcript (#432). Until 2026-08-21 this notice went to
    # stderr and exited 0, and a PostToolUse hook that exits 0 has its stderr dropped — so the
    # one mechanism that watches for a write the path guards missed was invisible to the only
    # actor that could undo it. The measurement that prompted this: the Bash guard's matcher has
    # six write forms that reach a STOP path unseen, and `guard_commit_message.py:170` misses
    # `git -c x=y commit` outright. Closing six token holes moves the blind spot; this makes what
    # gets through VISIBLE instead, which is the property that does not depend on enumerating the
    # ways in.
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": notice,
        }
    }))
    print(notice, file=sys.stderr)  # kept for a human reading the transcript
    sys.exit(0)  # a notice, never a block: the tool has already run


if __name__ == "__main__":
    main()
