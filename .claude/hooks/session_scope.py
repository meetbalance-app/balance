#!/usr/bin/env python3
"""SessionStart hook — which of the two repositories is this session about?

WHY. On 10 October 2026 the hosting side of Balance Cloud moved out of this repository into
`meetbalance-app/balance-cloud`, which is private and stays private. Two repositories now share one
product, one owner and one box, and a session that guesses wrong writes cluster detail into the tree
that becomes public, or app code into a repository no user will ever see. The same day, a session
working on the app put cloud items in its handover, which is the mistake in its mildest form.

A hook cannot ask a question, so this one states the facts at the start of every new session and
tells the assistant to ask the owner — in one line, before doing anything — when the first request
does not make clear which side it is about.

Quiet on a resumed or compacted session: the scope is already settled there, and a hook that
repeats itself gets skipped by the reader. Fails OPEN on anything.
"""
import json
import sys
from pathlib import Path

CLOUD_CHECKOUT = Path("/opt/balance-cloud")

CONTEXT = """Two repositories share this product, and this checkout is the APP one:

- **This repository** (`meetbalance-app/balance`): the app, the landing, the installer, the
  self-hosted box. It becomes public at release.
- **The hosting side** (`meetbalance-app/balance-cloud`{cloud_path}): the Swarm stacks, the tenant
  image, the operator scripts and the control dashboard. Private, and it stays private. Its issues
  live there too, in its own epic.

Before doing any work: if the owner's request does not make clear which of the two it is about, ask
him in one line which one, naming both, and wait for the answer. Cloud work does not land here, and
app work does not land there; `scripts/check_no_cloud_files.py` refuses the first mistake, and
nothing refuses the second."""


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        sys.exit(0)

    # A resumed or compacted session already knows what it is doing.
    if payload.get("source") in {"resume", "compact"}:
        sys.exit(0)

    cloud_path = f", checked out at `{CLOUD_CHECKOUT}`" if CLOUD_CHECKOUT.is_dir() else ""
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": CONTEXT.format(cloud_path=cloud_path),
                }
            }
        )
    )
    sys.exit(0)


if __name__ == "__main__":
    main()
