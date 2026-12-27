"""The mutation run's counts, for its run summary, where an all-killed run is not a pass (#1369).

`mutmut results --all true` prints one line per mutant, `    <name>: <status>`. This reads that
listing and appends to the run summary how many mutants there were and how many were killed,
survived, had no test, or ended any other way (timeout, suspicious, segfault, caught by the type
check, skipped, not checked), with
every mutant that was not killed listed below. It prints the same counts on one line for the log.

WHY THE TOTAL. The step this replaced counted `: survived` and `: no tests` and nothing else. The
run it was written for had a broken harness: the tree-write net in `backend/tests/conftest.py`
named mutmut's own verdict files and failed every mutant at teardown, and mutmut counts a failed
pytest as a kill. Read back from that run's verdict files (24 September 2026): 903 of 903 killed,
every exit code 1. Counting survivors alone would have published "survived: 0" every Monday, a
perfect score from a harness that tested nothing.

So a run in which nothing escaped (no mutant survived or went untested), or that checked none,
exits 1 and says why: a timeout under a broken net is not a kill either. Over ~900
mutants of Float money code a clean sweep is what a broken harness looks like, not a result to
accept unread: run one mutant by hand (`uv run mutmut run <name>`) and read why it died before
believing either.

A RUN THAT IS MOSTLY NOT A VERDICT (#2986). A listing of 70 mutants, 10 killed, 1 survived, 50
timeouts and 9 suspicious passed under a ceiling of 5 and proposed lowering it to 1: the ceiling
counts the alive ones only. So a run is suspect when its other statuses (timeout, segfault,
suspicious, caught by the type check, skipped) outnumber its kills, and when any mutant ended
`suspicious`, which is mutmut's name for an exit code it does not know.

A RUN THAT DID NOT FINISH (#1363). The listing names every mutant mutmut made, and one it never ran
as `not checked` (`check was interrupted by user` after a stop). A run that stopped part way was
read on the part it ran: green, and a lower ceiling proposed from a fraction of the mutants. A run
that left any mutant unchecked is suspect.

THE CEILING. The mirror case passed: a run in which every mutant survived exited 0, and so did
any run with survivors, however many. `scripts/mutmut_survivor_ceiling.json` holds the most
mutants a run may leave alive (survived plus no tests) and every value it has held. A run above it
exits 1, and so does a run while none is recorded yet; a run that killed no mutant is suspect
whatever the ceiling says. Under it, the summary names the figure the ceiling can come down to. It
only comes down: a history that goes up is refused here, before a count is read, and by
`backend/tests/test_mutmut_summary.py` before it can merge.

PER MODULE (#1989). A listing over more than one module (the money run's, and the weekly run on
`net_worth_history` and `budget_rollover`) also gets the counts of each module it names, so the
summary says which modules the run covered and where the survivors are; the verdict and the
ceiling stay on the whole run. A listing of one module reads as before.

Stdlib only. Run: python3 scripts/mutmut_summary.py backend/mutmut-results.txt <summary file>
[<ceiling file>], the ceiling file being scripts/mutmut_survivor_ceiling.json unless named.
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

# `    app.services.fx.x_to_eur__mutmut_12: survived`. The name holds no space; the status may.
_LINE = re.compile(r"^\s+(?P<name>\S+): (?P<status>\S.*?)\s*$")
# The summary lists this many mutants that were not killed; the counts cover all of them.
_LISTED = 200
# The most mutants a run may leave alive, and every value it has held; it only comes down (#1369).
CEILING = Path(__file__).resolve().parent / "mutmut_survivor_ceiling.json"


def tally(listing: str) -> tuple[Counter[str], list[str]]:
    """Mutants per status, and the line of every mutant that was not killed."""
    counts: Counter[str] = Counter()
    not_killed: list[str] = []
    for line in listing.splitlines():
        match = _LINE.match(line)
        if match is None:
            continue
        counts[match["status"]] += 1
        if match["status"] != "killed":
            not_killed.append(line.strip())
    return counts, not_killed


def by_module(listing: str) -> dict[str, Counter[str]]:
    """Mutants per status of each module the listing names (`app.services.fx`), in name order."""
    found: dict[str, Counter[str]] = {}
    for line in listing.splitlines():
        match = _LINE.match(line)
        if match is not None:
            found.setdefault(match["name"].rpartition(".")[0], Counter())[match["status"]] += 1
    return dict(sorted(found.items()))


def escaped(counts: Counter[str]) -> int:
    """The mutants no selected test killed: survived, or reached by none (`no tests`)."""
    return counts["survived"] + counts["no tests"]


def suspect(counts: Counter[str]) -> str | None:
    """Why this run is not evidence, or None when it is."""
    total = sum(counts.values())
    if total == 0:
        return "no mutant was checked"
    unchecked = counts["not checked"] + counts["check was interrupted by user"]
    if unchecked:
        return f"{unchecked} of {total} mutants were not checked, so the run stopped part way"
    # An exit code mutmut does not know: the harness broke in a way nobody read (#2986).
    if counts["suspicious"]:
        n = counts["suspicious"]
        return f"{n} of {total} mutants ended suspicious, an exit code mutmut does not know"
    # Neither killed nor alive: a run that is mostly timeouts or segfaults is a harness that hung or
    # crashed, not a test suite that killed, and its few survivors under the ceiling prove nothing
    # (#2986).
    other = total - counts["killed"] - escaped(counts)
    if other > counts["killed"]:
        return (
            f"{other} of {total} mutants ended neither killed nor alive, "
            f"more than the {counts['killed']} killed"
        )
    if escaped(counts) == 0:
        return f"no mutant of {total} survived or went untested"
    # The mirror case: every mutant survived or went untested, and that exited 0 (#1369).
    if counts["killed"] == 0:
        return f"no mutant of {total} was killed"
    return None


def read_ceiling(path: Path) -> int | None:
    """The survivor ceiling, None until the first counted run; refused when it ever went up."""
    data = json.loads(path.read_text(encoding="utf-8"))
    steps = [step["ceiling"] for step in data["history"]]
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in steps):
        raise ValueError(f"{path.name}: every ceiling in its history is a whole number of mutants")
    if steps != sorted(steps, reverse=True):
        raise ValueError(f"{path.name}: the ceiling went up in its history, and it only comes down")
    ceiling = steps[-1] if steps else None
    if data["ceiling"] != ceiling:
        raise ValueError(f"{path.name}: the ceiling is not the last value in its history")
    return ceiling


def over_ceiling(counts: Counter[str], ceiling: int | None, name: str = CEILING.name) -> str | None:
    """Why this run left too many mutants alive, or None when it did not; `name` is the ceiling's file."""
    if ceiling is None:
        return (
            f"no survivor ceiling is recorded yet in scripts/{name}; "
            f"this run left {escaped(counts)} alive"
        )
    if escaped(counts) > ceiling:
        return (
            f"{escaped(counts)} mutants survived or went untested, above the ceiling of {ceiling}; "
            "kill-test the new ones or skip one with a reason: an issue does not raise the ceiling"
        )
    return None


def _numbers(counts: Counter[str]) -> dict[str, int]:
    total = sum(counts.values())
    known = counts["killed"] + counts["survived"] + counts["no tests"]
    return {
        "mutants": total,
        "killed": counts["killed"],
        "survived": counts["survived"],
        "no tests": counts["no tests"],
        "other statuses": total - known,
    }


def render(
    counts: Counter[str],
    not_killed: list[str],
    ceiling: int | None,
    name: str = CEILING.name,
    modules: dict[str, Counter[str]] | None = None,
) -> str:
    out = ["## Mutation run", ""]
    why = suspect(counts)
    if why is not None and counts["not checked"] + counts["check was interrupted by user"]:
        # A run that stopped part way is interrupted, not broken: it needs a re-run (#2111).
        out += [f"**Suspect, not a pass: {why}.** Re-run it to the end before reading it.", ""]
    elif why is not None:
        out += [
            f"**Suspect, not a pass: {why}.** That is what a broken harness looks like (#1369). "
            "Run one mutant by hand and read why it died or survived before believing this run.",
            "",
        ]
    over = over_ceiling(counts, ceiling, name)
    if over is not None:
        out += [f"**Red: {over}.**", ""]
    elif why is None and ceiling is not None and escaped(counts) < ceiling:
        out += [
            f"The ceiling can come down from {ceiling} to {escaped(counts)}: lower it in "
            f"`scripts/{name}` and add that value to its history (#1369).",
            "",
        ]
    out += [f"- {label}: **{n}**" for label, n in _numbers(counts).items()]
    recorded = "not recorded" if ceiling is None else ceiling
    out += [f"- ceiling on survived + no tests: **{recorded}**"]
    if modules is not None and len(modules) > 1:
        out += ["", "Per module:", ""]
        out += [
            f"- `{module}`: " + ", ".join(f"{label} {n}" for label, n in _numbers(c).items())
            for module, c in modules.items()
        ]
    out += ["", "```", *not_killed[:_LISTED], "```"]
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) not in (3, 4):
        print(
            "usage: mutmut_summary.py <mutmut results --all true output> <summary file> "
            "[<ceiling file>]",
            file=sys.stderr,
        )
        return 2
    ceiling_file = Path(argv[3]) if len(argv) == 4 else CEILING
    try:
        ceiling = read_ceiling(ceiling_file)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"::error::the survivor ceiling cannot be read: {exc} (#1369)")
        return 1
    listing = Path(argv[1]).read_text(encoding="utf-8")
    counts, not_killed = tally(listing)
    with Path(argv[2]).open("a", encoding="utf-8") as summary:
        summary.write(render(counts, not_killed, ceiling, ceiling_file.name, by_module(listing)))
    print(" ".join(f"{label.split(' (')[0].replace(' ', '_')}={n}" for label, n in _numbers(counts).items()))
    red = 0
    why = suspect(counts)
    if why is not None:
        print(f"::error::the mutation run is suspect, not a pass: {why} (#1369)")
        red = 1
    over = over_ceiling(counts, ceiling, ceiling_file.name)
    if over is not None:
        print(f"::error::the mutation run is red: {over} (#1369)")
        red = 1
    elif why is None and ceiling is not None and escaped(counts) < ceiling:
        down = f"from {ceiling} to {escaped(counts)}"
        print(f"::notice::the survivor ceiling can come down {down} (#1369)")
    return red


if __name__ == "__main__":
    sys.exit(main(sys.argv))
