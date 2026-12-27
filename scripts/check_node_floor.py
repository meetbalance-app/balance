#!/usr/bin/env python3
"""CI runs the Node the installer demands — one floor, declared once, read by everything else.

WHY THIS EXISTS. Before 5 September 2026 the Node version lived in six places that could not see
each other: `install.sh` (the NodeSource channel and a `-lt` comparison) and five
`node-version:` pins across three workflow files. Nothing tied them together, so CI could go on
testing a major the box no longer runs, or the box could be raised while CI stayed behind, and
both states are green. The survey that preceded the 20 -> 24 bump found exactly that gap.

WHY A FLOOR AND NOT A PIN. `install.sh` states a MINIMUM: a self-hoster who already runs something
newer is not downgraded. The workflows state an EXACT major, because a gate that drifts with
whatever the runner happens to preinstall measures a moving target. So the rule is not "equal
strings" but "the workflows run the major the installer would install".

WHY MAJOR **AND** MINOR. The old comparison read the major alone and therefore accepted Node 20.0
while the toolchain needed 20.19 — 56 locked packages declare `^20.19.0 || >=22.12.0`, and under
Node 24 the binding constraint is jsdom's `^24.15.0`. A box could pass the installer's own check
and then fail the landing build. The floor is a major and a minor, and this check reads both so
that neither can be raised without the other being looked at.

Run: python3 scripts/check_node_floor.py   (wired as a preflight stage; also runs in CI)
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "install.sh"
WORKFLOWS = ROOT / ".github" / "workflows"

# The installer declares the floor once, as two shell variables, and derives its NodeSource channel
# (the apt source it writes, `node_<major>.x`) from the major. Both are read here rather than
# inferred from each other.
FLOOR_MAJOR = re.compile(r"^NODE_FLOOR_MAJOR=(\d+)\s*$", re.M)
FLOOR_MINOR = re.compile(r"^NODE_FLOOR_MINOR=(\d+)\s*$", re.M)
# The channel may state the major literally, or DERIVE it from the floor variable. The derived form
# is the better one and this check says so by accepting it: a channel written as
# `node_${NODE_FLOOR_MAJOR}.x` cannot drift from the floor at all, so there is nothing left to
# assert. Anything else — a literal that disagrees, or some third spelling — is a finding.
CHANNEL = re.compile(r"deb\.nodesource\.com/node_(\d+|\$\{NODE_FLOOR_MAJOR\})\.x")
#: NodeSource's setup script, which the installer piped into bash until #1756. It now writes the
#: apt source itself and checks the signing key's fingerprint; a fetch of the script is a finding.
SETUP_SCRIPT = re.compile(r"deb\.nodesource\.com/setup_")
#: THE WHOLE VALUE, not a bare major. This used to be `\"?(\\d+)\"?$`, so every legitimate other
#: spelling — `24.x`, `"20.19.0"`, `lts/*`, a `node-version-file:` — simply did not match and
#: dropped OUT of the count, silently. The gate then printed a tally of the pins it could read and
#: exited 0, which is a gate reporting on the subset it happens to understand.
PIN = re.compile(r"^\s*node-version:\s*[\"']?([^\"'\s#]+)[\"']?\s*$", re.M)
#: Every step that ASKS for a node, so a step carrying neither spelling is a finding rather than a
#: silence. `node-version-file:` is a legitimate second spelling and is counted, not read.
SETUP_NODE = re.compile(r"uses:\s*actions/setup-node@", re.M)
VERSION_FILE = re.compile(r"^\s*node-version-file:\s*\S+", re.M)
#: A value this cannot reduce to a major is a finding, never a skip.
MAJOR = re.compile(r"^(\d+)(?:[.\-].*)?$")


def main() -> int:
    problems: list[str] = []

    if not INSTALLER.exists():
        print(f"[node-floor] FAIL: {INSTALLER} is missing — the floor has no source.")
        return 1
    installer = INSTALLER.read_text()

    major = FLOOR_MAJOR.search(installer)
    minor = FLOOR_MINOR.search(installer)
    if not major or not minor:
        # SAYS SO RATHER THAN PASSING. A check that cannot find its subject measures nothing, and
        # the shape of install.sh is exactly the thing a bump edits.
        missing = "NODE_FLOOR_MAJOR" if not major else "NODE_FLOOR_MINOR"
        print(
            f"[node-floor] FAIL: install.sh declares no {missing}. The floor is meant to be stated "
            f"once, as a shell variable, so that this check and the installer read the same number."
        )
        return 1
    floor_major, floor_minor = major.group(1), minor.group(1)

    channels = set(CHANNEL.findall(installer))
    derived = "${NODE_FLOOR_MAJOR}"
    if not channels:
        problems.append(
            "install.sh writes no recognisable NodeSource apt source. Either the step was "
            f"removed or it is spelled in a way this check cannot read; it expects "
            f"`node_{floor_major}.x` or `node_{derived}.x`."
        )
    elif channels - {floor_major, derived}:
        wrong = sorted(channels - {floor_major, derived})
        problems.append(
            f"install.sh installs NodeSource channel(s) {wrong} while its floor is "
            f"{floor_major}.{floor_minor}. The channel its apt source names decides which major a "
            f"fresh box gets, so it has to be the floor's major — or `{derived}`, which cannot "
            f"disagree with it."
        )
    if SETUP_SCRIPT.search(installer):
        problems.append(
            "install.sh fetches NodeSource's setup script. Nothing the installer downloads is run "
            "(#1756): it writes the apt source itself and checks the signing key's fingerprint."
        )

    pins: list[tuple[str, int, str]] = []
    steps = 0
    spellings = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        text = path.read_text()
        steps += len(SETUP_NODE.findall(text))
        spellings += len(PIN.findall(text)) + len(VERSION_FILE.findall(text))
        for match in PIN.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            pins.append((path.name, line, match.group(1)))

    # A step that asks for a node and says nothing about WHICH one takes the runner's default,
    # which is exactly the drift this file exists to prevent — and it used to be invisible here,
    # because a step with no `node-version:` matched no pattern and was therefore not counted.
    if steps > spellings:
        problems.append(
            f"{steps} `actions/setup-node` step(s) but only {spellings} version spelling(s): at "
            f"least one step carries neither `node-version:` nor `node-version-file:`, so it takes "
            f"whatever major the runner defaults to."
        )

    if not pins:
        print(
            "[node-floor] FAIL: no `node-version:` pin found in any workflow. Either setup-node was "
            "removed everywhere or this check's parser no longer matches the file."
        )
        return 1

    for name, line, version in pins:
        major = MAJOR.match(version)
        if major is None:
            # `lts/*`, `latest`, a channel alias — a value whose major cannot be read is a finding,
            # not a skip. Skipping is what let four legitimate spellings drop out of the tally.
            problems.append(
                f"{name}:{line} pins Node `{version}`, whose major this check cannot read. Pin a "
                f"version whose major is explicit ({floor_major}, {floor_major}.x, or "
                f"{floor_major}.{floor_minor}.z) so it can be held against the installer's floor."
            )
            continue
        if major.group(1) != floor_major:
            problems.append(
                f"{name}:{line} pins Node {version} while install.sh's floor is "
                f"{floor_major}.{floor_minor}. CI would test a major the installer does not install."
            )

    if problems:
        print(f"[node-floor] {len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    how = "derived from the floor" if derived in channels else f"node_{floor_major}.x"
    print(
        f"[node-floor] OK — floor {floor_major}.{floor_minor}, NodeSource channel {how}, and "
        f"{len(pins)} workflow pin(s) all on {floor_major}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
