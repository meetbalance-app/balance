"""The mutation run cannot publish an all-killed run as a pass (#1369).

`scripts/mutmut_summary.py` turns `mutmut results --all true` into the weekly run's summary. The
step before it counted survivors only, and the run it was written for killed 903 of 903 because the
harness failed every mutant. That step would have published it as "survived: 0". These tests pin
that the total is printed beside the kills and that such a run exits 1. They also pin the negative
case, which matters as much: a run with survivors passes and lists them.

The mirror case exited 0: a run in which every mutant survived. It is red now, and so is a run
that leaves more mutants alive than `scripts/mutmut_survivor_ceiling.json` allows. That ceiling
only comes down, and a file whose history goes up is refused.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "mutmut_summary.py"


def _load() -> ModuleType:
    """Import the script by path; it lives in scripts/, not on the package path."""
    spec = importlib.util.spec_from_file_location("mutmut_summary", SCRIPT)
    assert spec and spec.loader, f"cannot load {SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ceiling_file(tmp_path: Path, ceiling: int | None, history: list[int]) -> Path:
    """A ceiling file holding `ceiling`, with `history` as the values it held, oldest first."""
    path = tmp_path / "mutmut_survivor_ceiling.json"
    steps = [{"on": "2026-09-27", "ceiling": n, "why": "a test"} for n in history]
    path.write_text(json.dumps({"ceiling": ceiling, "history": steps}), encoding="utf-8")
    return path


def _run(tmp_path: Path, listing: str, ceiling: int | None = 10_000) -> tuple[int, str]:
    """The script over `listing`, against a ceiling of `ceiling` (None: none recorded yet)."""
    results = tmp_path / "mutmut-results.txt"
    results.write_text(listing, encoding="utf-8")
    summary = tmp_path / "summary.md"
    ceiling_file = _ceiling_file(tmp_path, ceiling, [] if ceiling is None else [ceiling])
    code = _load().main(["mutmut_summary.py", str(results), str(summary), str(ceiling_file)])
    return code, summary.read_text(encoding="utf-8")


def _line(n: int, status: str) -> str:
    return f"    app.services.fx.x_to_eur__mutmut_{n}: {status}\n"


def test_a_run_that_killed_every_mutant_is_suspect_and_red(tmp_path: Path) -> None:
    code, summary = _run(tmp_path, "".join(_line(n, "killed") for n in range(1, 904)))

    assert code == 1
    assert "Suspect, not a pass: no mutant of 903 survived or went untested" in summary
    assert "broken harness" in summary
    # A broken harness is no reason to lower the ceiling.
    assert "can come down" not in summary
    assert "- mutants: **903**" in summary
    assert "- killed: **903**" in summary


def test_a_run_that_checked_nothing_is_suspect_and_red(tmp_path: Path) -> None:
    code, summary = _run(tmp_path, "")

    assert code == 1
    assert "Suspect, not a pass: no mutant was checked" in summary


def test_a_run_with_survivors_passes_and_lists_every_mutant_not_killed(tmp_path: Path) -> None:
    listing = "".join(
        [
            _line(1, "killed"),
            _line(2, "survived"),
            _line(3, "no tests"),
            _line(4, "timeout"),
            _line(5, "killed"),
        ]
    )

    # Two escaped against a ceiling of two: at the ceiling is not above it.
    code, summary = _run(tmp_path, listing, ceiling=2)

    assert code == 0
    assert "Suspect" not in summary
    assert "Red" not in summary
    assert "can come down" not in summary
    assert "- ceiling on survived + no tests: **2**" in summary
    for count in (
        "- mutants: **5**",
        "- killed: **2**",
        "- survived: **1**",
        "- no tests: **1**",
        "- other statuses: **1**",
    ):
        assert count in summary, count
    assert "app.services.fx.x_to_eur__mutmut_2: survived" in summary
    assert "app.services.fx.x_to_eur__mutmut_3: no tests" in summary
    assert "app.services.fx.x_to_eur__mutmut_4: timeout" in summary
    assert "x_to_eur__mutmut_1: killed" not in summary


def test_a_run_where_only_timeouts_escaped_the_kill_is_still_suspect() -> None:
    """902 killed and one timeout, nothing survived: a hang under a broken net is not a kill."""
    module = _load()
    counts = module.Counter({"killed": 902, "timeout": 1})
    assert module.suspect(counts) == "no mutant of 903 survived or went untested"


def test_a_run_that_is_mostly_timeouts_is_suspect_and_lowers_no_ceiling(tmp_path: Path) -> None:
    """Audit E's case (#2986): 10 killed, 1 survived, 50 timeouts and 9 suspicious under a ceiling
    of 5 exited 0 and proposed a ceiling of 1, because the ceiling counts the alive ones only."""
    listing = "".join(
        [
            *(_line(n, "killed") for n in range(1, 11)),
            _line(11, "survived"),
            *(_line(n, "timeout") for n in range(12, 62)),
            *(_line(n, "suspicious") for n in range(62, 71)),
        ]
    )

    code, summary = _run(tmp_path, listing, ceiling=5)

    assert code == 1
    assert "Suspect, not a pass" in summary
    assert "can come down" not in summary


@pytest.mark.parametrize("other", ["timeout", "segfault", "caught by type check", "skipped"])
def test_a_run_whose_other_statuses_outnumber_its_kills_is_suspect(tmp_path: Path, other: str) -> None:
    listing = "".join(
        [
            *(_line(n, "killed") for n in range(1, 6)),
            _line(6, "survived"),
            *(_line(n, other) for n in range(7, 13)),
        ]
    )

    code, summary = _run(tmp_path, listing, ceiling=5)

    assert code == 1
    assert "Suspect, not a pass: 6 of 12 mutants ended neither killed nor alive" in summary
    assert "can come down" not in summary


def test_a_run_whose_other_statuses_equal_its_kills_is_read() -> None:
    """The line sits at MORE other statuses than kills: as many is still read on its survivors."""
    module = _load()
    assert module.suspect(module.Counter({"killed": 6, "survived": 1, "timeout": 6})) is None


def test_one_suspicious_mutant_makes_the_run_suspect(tmp_path: Path) -> None:
    """`suspicious` is mutmut's name for an exit code it does not know: a harness nobody read."""
    listing = "".join(
        [*(_line(n, "killed") for n in range(1, 100)), _line(100, "survived"), _line(101, "suspicious")]
    )

    code, summary = _run(tmp_path, listing, ceiling=5)

    assert code == 1
    assert "Suspect, not a pass: 1 of 101 mutants ended suspicious" in summary
    assert "can come down" not in summary


def test_the_last_counted_weekly_run_still_reads_as_a_result() -> None:
    """The run the ceiling of 54 came from: 3688 killed, 54 survived, one timeout."""
    module = _load()
    assert module.suspect(module.Counter({"killed": 3688, "survived": 54, "timeout": 1})) is None


@pytest.mark.parametrize("unchecked", ["not checked", "check was interrupted by user"])
def test_a_run_that_left_mutants_unchecked_is_suspect_and_lowers_no_ceiling(
    tmp_path: Path, unchecked: str
) -> None:
    """A run that stopped part way counted only the part it ran: green, and a lower ceiling (#1363)."""
    listing = "".join(
        [
            *(_line(n, "killed") for n in range(1, 1001)),
            *(_line(n, "survived") for n in range(1001, 1051)),
            *(_line(n, unchecked) for n in range(1051, 3451)),
            *(_line(n, "timeout") for n in range(3451, 3651)),
        ]
    )

    code, summary = _run(tmp_path, listing, ceiling=56)

    assert code == 1
    assert "Suspect, not a pass: 2400 of 3650 mutants were not checked" in summary
    # An interrupted run is not a broken harness: it asks for a re-run (#2111).
    assert "broken harness" not in summary
    assert "Re-run it" in summary
    assert "can come down" not in summary
    assert "- other statuses: **2600**" in summary


def test_the_weekly_workflow_reads_every_mutant_through_this_script() -> None:
    """The wiring, not only the script: without `--all true` no run can look all-killed."""
    wf = (REPO_ROOT / ".github" / "workflows" / "mutmut.yml").read_text()
    assert "mutmut results --all true" in wf
    assert "scripts/mutmut_summary.py" in wf
    # The argument itself, not the comment that names the file.
    assert "../scripts/mutmut_survivor_ceiling.json" in wf


@pytest.mark.parametrize("status", ["survived", "no tests"])
def test_a_run_where_no_mutant_was_killed_is_red_whatever_the_ceiling(
    tmp_path: Path, status: str
) -> None:
    """The mirror of the all-killed run. It exited 0, and no ceiling may excuse it (#1369)."""
    listing = "".join(_line(n, status) for n in range(1, 904))

    code, summary = _run(tmp_path, listing, ceiling=10_000)

    assert code == 1
    assert "Suspect, not a pass: no mutant of 903 was killed" in summary
    assert "broken harness" in summary


def test_a_run_above_the_ceiling_is_red(tmp_path: Path) -> None:
    listing = "".join(
        [_line(1, "killed"), _line(2, "survived"), _line(3, "no tests"), _line(4, "survived")]
    )

    code, summary = _run(tmp_path, listing, ceiling=2)

    assert code == 1
    assert "**Red: 3 mutants survived or went untested, above the ceiling of 2;" in summary
    assert "an issue does not raise the ceiling" in summary
    assert "Suspect" not in summary


def test_a_run_while_no_ceiling_is_recorded_is_red(tmp_path: Path) -> None:
    code, summary = _run(tmp_path, _line(1, "killed") + _line(2, "survived"), ceiling=None)

    assert code == 1
    assert "**Red: no survivor ceiling is recorded yet" in summary
    assert "- ceiling on survived + no tests: **not recorded**" in summary


def test_a_run_names_the_ceiling_file_it_was_read_against(tmp_path: Path) -> None:
    """The monthly budget_envelopes run reads a ceiling of its own (#1789): its summary names that
    file, not the money run's, as the one to record a value in or lower."""
    results = tmp_path / "mutmut-results.txt"
    results.write_text(_line(1, "killed") + _line(2, "survived"), encoding="utf-8")
    ceiling = tmp_path / "mutmut_survivor_ceiling_envelopes.json"
    ceiling.write_text(json.dumps({"ceiling": None, "history": []}), encoding="utf-8")
    summary = tmp_path / "summary.md"

    assert _load().main(["mutmut_summary.py", str(results), str(summary), str(ceiling)]) == 1
    text = summary.read_text(encoding="utf-8")
    assert "recorded yet in scripts/mutmut_survivor_ceiling_envelopes.json" in text

    ceiling.write_text(json.dumps({"ceiling": 5, "history": [{"on": "x", "ceiling": 5}]}), encoding="utf-8")
    summary.unlink()
    assert _load().main(["mutmut_summary.py", str(results), str(summary), str(ceiling)]) == 0
    assert "`scripts/mutmut_survivor_ceiling_envelopes.json` and add" in summary.read_text(encoding="utf-8")


def test_a_run_under_the_ceiling_passes_and_names_how_far_it_can_come_down(tmp_path: Path) -> None:
    listing = "".join([_line(1, "killed"), _line(2, "survived"), _line(3, "killed")])

    code, summary = _run(tmp_path, listing, ceiling=5)

    assert code == 0
    assert "The ceiling can come down from 5 to 1" in summary


@pytest.mark.parametrize(
    ("ceiling", "history", "why"),
    [
        (70, [60, 70], "only comes down"),
        (60, [60, 50], "not the last value"),
        (None, [60], "not the last value"),
        (0, [], "not the last value"),
        (-1, [-1], "whole number"),
    ],
)
def test_a_ceiling_that_went_up_or_disagrees_with_its_history_is_refused(
    tmp_path: Path, ceiling: int | None, history: list[int], why: str
) -> None:
    module = _load()
    path = _ceiling_file(tmp_path, ceiling, history)
    results = tmp_path / "mutmut-results.txt"
    results.write_text(_line(1, "killed") + _line(2, "survived"), encoding="utf-8")

    with pytest.raises(ValueError, match=why):
        module.read_ceiling(path)
    assert module.main(["mutmut_summary.py", str(results), str(tmp_path / "s.md"), str(path)]) == 1


def test_the_ceiling_the_weekly_run_reads_never_went_up() -> None:
    """The repo's own file: none recorded until the first counted run, then only down."""
    module = _load()

    assert module.CEILING == REPO_ROOT / "scripts" / "mutmut_survivor_ceiling.json"
    ceiling = module.read_ceiling(module.CEILING)
    assert ceiling is None or ceiling >= 0


# The steps the file held when this test last read it, oldest first (#1745). `read_ceiling` sees the
# file only as it is now, so a history rewritten in place — the last value raised, and the ceiling
# with it — passes each of its rules. The history is appended to and never rewritten: these steps
# stay a prefix of it, and nothing after them is above the last of them.
_RECORDED = [("2026-09-26", 327), ("2026-09-26", 217), ("2026-09-27", 59), ("2026-09-29", 56)]


def test_the_ceiling_history_is_only_ever_appended_to() -> None:
    data = json.loads((REPO_ROOT / "scripts" / "mutmut_survivor_ceiling.json").read_text())
    held = [(step["on"], step["ceiling"]) for step in data["history"]]

    assert held[: len(_RECORDED)] == _RECORDED, "a recorded step was rewritten"
    assert all(n <= _RECORDED[-1][1] for _on, n in held[len(_RECORDED) :])


# The envelopes' run reads a ceiling of its own (#1789), set by its first counted run (#2370), and it
# is held the same way: these steps stay a prefix of its history, and nothing after them is above
# the last of them.
_RECORDED_ENVELOPES = [("2026-10-23", 502)]


def test_the_envelopes_ceiling_history_is_only_ever_appended_to() -> None:
    path = REPO_ROOT / "scripts" / "mutmut_survivor_ceiling_envelopes.json"
    data = json.loads(path.read_text())
    held = [(step["on"], step["ceiling"]) for step in data["history"]]

    assert held[: len(_RECORDED_ENVELOPES)] == _RECORDED_ENVELOPES, "a recorded step was rewritten"
    assert all(n <= _RECORDED_ENVELOPES[-1][1] for _on, n in held[len(_RECORDED_ENVELOPES) :])
    assert _load().read_ceiling(path) == held[-1][1]


def test_a_listing_over_several_modules_gives_each_modules_counts(tmp_path: Path) -> None:
    """The weekly run on net_worth_history and budget_rollover (#1989) is done when its summary
    names both: a listing over more than one module gets the counts of each, one alone does not."""
    history = "    app.services.net_worth_history.x_walk__mutmut_{}: {}\n"
    rollover = "    app.services.budget_rollover.x_close__mutmut_{}: {}\n"
    listing = "".join(
        [history.format(1, "killed"), history.format(2, "survived"), rollover.format(1, "killed")]
    )

    code, summary = _run(tmp_path, listing)

    assert code == 0
    assert "Per module:" in summary
    assert (
        "- `app.services.budget_rollover`: mutants 1, killed 1, survived 0, no tests 0, other statuses 0"
        in summary
    )
    assert (
        "- `app.services.net_worth_history`: mutants 2, killed 1, survived 1, no tests 0, "
        "other statuses 0" in summary
    )

    (tmp_path / "alone").mkdir()
    _code, alone = _run(tmp_path / "alone", _line(1, "killed") + _line(2, "survived"))
    assert "Per module:" not in alone


# Set by the first counted run of net_worth_history and budget_rollover, run 41203056223 (#1989).
_RECORDED_HISTORY_ROLLOVER = [("2026-10-31", 391)]


def test_the_history_and_rollover_ceiling_is_its_own_and_only_comes_down() -> None:
    """Their weekly run reads a ceiling of its own (#1989): none recorded until its first counted
    run, then only down, read the same way as the others."""
    path = REPO_ROOT / "scripts" / "mutmut_survivor_ceiling_history_rollover.json"
    data = json.loads(path.read_text())
    held = [(step["on"], step["ceiling"]) for step in data["history"]]

    assert held[: len(_RECORDED_HISTORY_ROLLOVER)] == _RECORDED_HISTORY_ROLLOVER, (
        "a recorded step was rewritten"
    )
    assert all(
        n <= _RECORDED_HISTORY_ROLLOVER[-1][1] for _on, n in held[len(_RECORDED_HISTORY_ROLLOVER) :]
    )
    assert _load().read_ceiling(path) == held[-1][1]
