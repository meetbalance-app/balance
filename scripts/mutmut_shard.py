"""Split the envelopes' mutation run into shards, and put their results back together (#2370).

`budget_envelopes` has 3,744 mutants and, at about 5.5 s each on a hosted runner, needs some six
hours: past the 350 minutes a counted run had (`.github/workflows/mutmut-envelopes.yml`). mutmut
3.8 has no shard option and the run is one module, so there is no path split either; what it does
have is a list of mutant names (`uv run mutmut run <module>.x_<function>__mutmut_<n> ...`), and
that is the split used here: the MUTANTS are dealt to the shards, heaviest first, each to the shard
holding the least weight so far (ties by function and then by mutant number, to the lower shard
index, so the deal is the same on every runner). A mutant weighs what the stats run measured for
the tests that reach its function, plus one second; without a stats file each mutant weighs one.
Mutants of one function weigh the same and come one after the other, so they go round the shards
in turn: every function, and so every slow `while` loop whose mutants run into the time limit
(`x_board_subtrees`, `x_shift_month_key`), is spread over all the shards instead of landing whole
on one. Dealing whole functions did not: on 19 October (39237165322) two shards ran 140 minutes
and two 97, with the same estimate on each. The mutants are counted with mutmut's own generator
on the module's source, which is what `mutmut run` itself counts: the two figures agree (3,744 on
12 October).

SEVERAL MODULES (#1989). `net_worth_history` and `budget_rollover` share a run of their own
(`.github/workflows/mutmut-history-rollover.yml`), dealt over both at once. Every `<module.py>`
below may be a comma-separated list,
`app/services/net_worth_history.py,app/services/budget_rollover.py`; then a mutant is named with
its module (`app.services.budget_rollover.x_a__mutmut_1`), since two modules can hold a function
of the same name, and the deal, the shards and the merge cover the mutants of all of them. One
module is read exactly as before, its mutants named without it.

Five commands, run from `backend/` with the dev dependencies (mutmut is imported):

    mutmut_shard.py stats <max_children>
        the mutants and mutmut's stats run, once for all the shards (#2370): the first half of
        `mutmut run`, in mutmut 3.8's own order, and nothing after it. It leaves `mutants/` with
        `mutants/mutmut-stats.json`; a `mutmut run` that finds that file loads it instead of
        running the stats again (it lists the tests and runs the stats only for a test it does
        not know). The clean test run is not shared: mutmut runs it on every `mutmut run`, a few
        minutes per shard, and it is the check that the shard's own copy runs green.
    mutmut_shard.py deal <module.py> <shards> <mutmut-stats.json> <out.json>
        the mutants dealt BY EXPECTED TIME, written to <out.json> for `names` and `keep`: a
        mutant weighs the time of the tests that reach its function, as the stats run measured
        them, plus one second, since it runs those tests and mutmut's time limit grows with them.
        Heaviest first, each to the lightest shard.
    mutmut_shard.py names <module.py> <shard> <shards> [<deal.json>]
        the mutant names to hand to `mutmut run`, one per line; shard counts from 1. Without a
        deal file each mutant weighs the same, and the deal goes round the shards.
    mutmut_shard.py keep <module.py> <shard> <shards> <results> <out> [<deal.json>]
        the shard's own lines of `mutmut results --all true`, written to <out>. The listing names
        every mutant mutmut made, the other shards' as `not checked`; this drops them, and refuses
        a shard that holds a different number of mutants than it was dealt.
    mutmut_shard.py merge <module.py> <shards> <dir> <out>
        every `<dir>/**/mutmut-results-<n>.txt` written into <out> as one listing, refusing a
        missing shard, a repeated one, or a listing that does not name every mutant of the module
        exactly once. That
        listing is what scripts/mutmut_summary.py reads, so there is one survivor count and the
        ceiling stays the one in scripts/mutmut_survivor_ceiling_envelopes.json.
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path

_LINE = re.compile(r"^\s+(?P<name>\S+): (?P<status>\S.*?)\s*$")
_SEP = "__mutmut_"


def dotted(module: str) -> str:
    """`app/services/budget_envelopes.py` as mutmut names it: `app.services.budget_envelopes`."""
    return module.removesuffix(".py").replace("/", ".")


def _prefix(module: str) -> str:
    """What turns a name of `mutant_names` into mutmut's own: the module for one, nothing for
    several, whose names carry their module already (#1989)."""
    return "" if "," in module else f"{dotted(module)}."


def mutant_names(module: str) -> list[str]:
    """Every mutant mutmut makes of the module (`x_close_month__mutmut_1`), from the source; of
    several, comma-separated, every mutant of each, named with its module (#1989)."""
    from mutmut.mutation.file_mutation import mutate_file_contents

    paths = module.split(",")
    names = []
    for path in paths:
        source = Path(path).read_text(encoding="utf-8")
        made = mutate_file_contents(path, source).mutant_names
        names += [f"{dotted(path)}.{name}" if len(paths) > 1 else name for name in made]
    return names


def _order(name: str) -> tuple[str, int]:
    """`x_a__mutmut_10` after `x_a__mutmut_9`: by function, then by mutant number."""
    function, _, number = name.partition(_SEP)
    return function, int(number) if number.isdigit() else -1


def weights(names: list[str], module: str, stats: Mapping[str, object]) -> dict[str, float]:
    """Each mutant's expected time: its function's tests, as measured, plus one second."""
    tests = stats["tests_by_mangled_function_name"]
    duration = stats["duration_by_test"]
    if not isinstance(tests, dict) or not isinstance(duration, dict):
        raise ValueError("the stats file holds no tests per function and no test durations")
    per_function: dict[str, float] = {}
    for function in sorted({name.partition(_SEP)[0] for name in names}):
        reach = tests.get(f"{_prefix(module)}{function}", [])
        missing = [test for test in reach if test not in duration]
        if missing:
            raise ValueError(f"the stats file holds no duration for {missing[0]}")
        per_function[function] = sum(float(duration[test]) for test in reach) + 1.0
    return {name: per_function[name.partition(_SEP)[0]] for name in names}


def stats(max_children: int) -> None:
    """`mutmut run` up to its clean tests: mutants generated, stats collected, nothing else."""
    from mutmut import __main__ as mm

    if mm.config().type_check_command:
        raise ValueError("a type-check filter is not part of the shared stats run")
    mm.set_mutant_under_test("mutant_generation")
    os.makedirs("mutants", exist_ok=True)
    mm.copy_src_dir()
    mm.copy_also_copy_files()
    mm.setup_source_paths()
    mm.store_lines_covered_by_tests()
    mm.create_mutants(max_children)
    mm.collect_or_load_stats(
        mm.get_mutant_runner(max_children),
        mutants_caught_by_type_checker={},
        apply_config_invalidation=True,
    )
    if not Path("mutants/mutmut-stats.json").is_file():
        raise ValueError("mutmut wrote no mutants/mutmut-stats.json")


def deal(weight: Mapping[str, float], shards: int) -> list[list[str]]:
    """The mutants of each shard: heaviest first, each to the shard with the least weight."""
    if shards < 1:
        raise ValueError("there is at least one shard")
    load = [0.0] * shards
    out: list[list[str]] = [[] for _ in range(shards)]
    for name, w in sorted(weight.items(), key=lambda item: (-item[1], _order(item[0]))):
        i = load.index(min(load))
        out[i].append(name)
        load[i] += w
    return [sorted(names, key=_order) for names in out]


def read_deal(path: str, made: list[str], shards: int) -> list[list[str]]:
    """A deal file, refused unless it holds `shards` shards and every mutant exactly once."""
    parts = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(parts, list) or len(parts) != shards:
        raise ValueError(f"{path} does not hold {shards} shards")
    if sorted(name for part in parts for name in part) != sorted(made):
        raise ValueError(f"{path} does not deal every mutant of the module exactly once")
    return parts


def _shard(module: str, shard: int, shards: int, deal_path: str | None = None) -> list[str]:
    if not 1 <= shard <= shards:
        raise ValueError(f"shard {shard} is not one of 1..{shards}")
    made = mutant_names(module)
    parts = (
        read_deal(deal_path, made, shards) if deal_path else deal(dict.fromkeys(made, 1.0), shards)
    )
    return parts[shard - 1]


def full_names(module: str, names: list[str]) -> list[str]:
    """The names `mutmut run` takes: `app.services.budget_envelopes.x_a__mutmut_1`."""
    return [f"{_prefix(module)}{name}" for name in names]


def keep(listing: str, module: str, names: list[str]) -> list[str]:
    """The lines of `listing` that are the mutants `names`."""
    own = set(full_names(module, names))
    return [line for line in listing.splitlines() if (m := _LINE.match(line)) and m["name"] in own]


def main(argv: list[str]) -> int:
    cmd, args = (argv[1], argv[2:]) if len(argv) > 1 else ("", [])
    try:
        if cmd == "stats" and len(args) == 1:
            stats(int(args[0]))
            return 0
        if cmd == "deal" and len(args) == 4:
            made = mutant_names(args[0])
            stats_data = json.loads(Path(args[2]).read_text(encoding="utf-8"))
            weight = weights(made, args[0], stats_data)
            parts = deal(weight, int(args[1]))
            Path(args[3]).write_text(json.dumps(parts, indent=1) + "\n", encoding="utf-8")
            for n, part in enumerate(parts, 1):
                load = sum(weight[name] for name in part)
                print(f"shard {n}: {len(part)} mutants, {load:.0f} s")
            return 0
        if cmd == "names" and len(args) in (3, 4):
            names = _shard(args[0], int(args[1]), int(args[2]), *args[3:])
            print("\n".join(full_names(args[0], names)))
            return 0
        if cmd == "keep" and len(args) in (5, 6):
            names = _shard(args[0], int(args[1]), int(args[2]), *args[5:])
            lines = keep(Path(args[3]).read_text(encoding="utf-8"), args[0], names)
            if len(lines) != len(names):
                print(
                    f"::error::shard {args[1]} lists {len(lines)} mutants, and was dealt {len(names)} (#2370)"
                )
                return 1
            Path(args[4]).write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"shard {args[1]} of {args[2]}: {len(names)} mutants")
            return 0
        if cmd == "merge" and len(args) == 4:
            shards, made = int(args[1]), mutant_names(args[0])
            total = len(made)
            found = sorted(Path(args[2]).rglob("mutmut-results-*.txt"))
            wanted = sorted(f"mutmut-results-{n}.txt" for n in range(1, shards + 1))
            if sorted(p.name for p in found) != wanted:
                print(
                    f"::error::expected {wanted} under {args[2]}, found {[p.name for p in found]} (#2370)"
                )
                return 1
            lines = [
                line
                for p in found
                for line in p.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            if len(lines) != total:
                print(
                    f"::error::the shards list {len(lines)} mutants, the module has {total} (#2370)"
                )
                return 1
            listed = sorted(m["name"] for line in lines if (m := _LINE.match(line)))
            if listed != sorted(full_names(args[0], made)):
                print("::error::the shards do not list every mutant of the module once (#2370)")
                return 1
            Path(args[3]).write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"{shards} shards, {total} mutants")
            return 0
    except (OSError, ValueError) as exc:
        print(f"::error::{exc} (#2370)")
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
