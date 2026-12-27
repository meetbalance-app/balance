"""scripts/mutmut_shard.py: the envelopes' mutation run in four shards, counted as one (#2370)."""

from __future__ import annotations

import importlib.util
import json
from collections import Counter
from pathlib import Path
from types import ModuleType

import pytest

# Static reading of scripts and the tree, no line of `app` runs in a test body: under coverage the
# tracer only slowed it (4 to 5 times its time without; #2259). pytest-cov's marker pauses it there.
pytestmark = pytest.mark.no_cover

REPO_ROOT = Path(__file__).resolve().parents[2]
ENVELOPES = "app/services/budget_envelopes.py"
MODULE = "app.services.budget_envelopes"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "mutmut_shard", REPO_ROOT / "scripts" / "mutmut_shard.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shard = _load()
COUNTS = Counter({"x_a": 50, "x_b": 30, "x_c": 30, "x_d": 20, "x_e": 10, "x_f": 5, "x_g": 5})
NAMES = [f"{name}__mutmut_{i}" for name, n in COUNTS.items() for i in range(1, n + 1)]


def _per_function(parts: list[list[str]]) -> dict[str, list[int]]:
    """How many mutants of each function each shard holds."""
    return {
        name: [sum(m.partition("__mutmut_")[0] == name for m in part) for part in parts]
        for name in sorted({m.partition("__mutmut_")[0] for part in parts for m in part})
    }


def test_the_deal_covers_every_mutant_once_and_evens_the_load() -> None:
    parts = shard.deal(dict.fromkeys(NAMES, 1.0), 4)
    assert sorted(name for part in parts for name in part) == sorted(NAMES)
    assert [len(part) for part in parts] == [38, 38, 37, 37]


def test_the_deal_is_deterministic() -> None:
    weight = dict.fromkeys(NAMES, 1.0)
    assert shard.deal(weight, 4) == shard.deal(dict(reversed(list(weight.items()))), 4)


def test_each_functions_mutants_go_round_the_shards() -> None:
    """A function is not dealt whole: its mutants are spread over every shard (#2370)."""
    for name, held in _per_function(shard.deal(dict.fromkeys(NAMES, 1.0), 4)).items():
        assert max(held) - min(held) <= 1, (name, held)
        assert COUNTS[name] < 4 or min(held) >= 1, (name, held)


def test_full_names_are_the_ones_mutmut_run_takes() -> None:
    assert shard.full_names(ENVELOPES, ["x_a__mutmut_1"]) == [f"{MODULE}.x_a__mutmut_1"]


def test_keep_takes_only_the_shards_own_mutants() -> None:
    listing = f"    {MODULE}.x_a__mutmut_1: killed\n    {MODULE}.x_b__mutmut_1: not checked\n    {MODULE}.x_a__mutmut_2: survived\n    {MODULE}.x_a__mutmut_10: survived\n"
    assert shard.keep(listing, ENVELOPES, ["x_a__mutmut_1", "x_a__mutmut_2"]) == [
        f"    {MODULE}.x_a__mutmut_1: killed",
        f"    {MODULE}.x_a__mutmut_2: survived",
    ]


def test_merge_refuses_a_missing_shard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shard, "mutant_names", lambda module: NAMES)
    (tmp_path / "mutmut-results-1.txt").write_text(f"    {MODULE}.x_a__mutmut_1: killed\n")
    out = tmp_path / "merged.txt"
    assert shard.main(["x", "merge", ENVELOPES, "2", str(tmp_path), str(out)]) == 1
    assert not out.exists()


def test_merge_refuses_a_total_that_is_not_the_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shard, "mutant_names", lambda module: NAMES)
    for n in (1, 2):
        (tmp_path / f"mutmut-results-{n}.txt").write_text(f"    {MODULE}.x_a__mutmut_{n}: killed\n")
    assert shard.main(["x", "merge", ENVELOPES, "2", str(tmp_path), str(tmp_path / "m.txt")]) == 1


def test_merge_joins_the_shards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shard, "mutant_names", lambda module: ["x_a__mutmut_1", "x_a__mutmut_2"])
    for n in (1, 2):
        (tmp_path / f"mutmut-results-{n}.txt").write_text(f"    {MODULE}.x_a__mutmut_{n}: killed\n")
    out = tmp_path / "m.txt"
    assert shard.main(["x", "merge", ENVELOPES, "2", str(tmp_path), str(out)]) == 0
    assert len(out.read_text().splitlines()) == 2


def test_the_real_module_is_dealt_in_four_even_shards() -> None:
    pytest.importorskip("mutmut")
    made = shard.mutant_names(str(REPO_ROOT / "backend" / ENVELOPES))
    parts = shard.deal(dict.fromkeys(made, 1.0), 4)
    assert sorted(name for part in parts for name in part) == sorted(made)
    assert max(map(len, parts)) - min(map(len, parts)) <= 1
    held = _per_function(parts)
    # The two `while` loops whose mutants run into the time limit (#2370): in every shard.
    for slow in ("x_board_subtrees", "x_shift_month_key"):
        assert min(held[slow]) >= 1 and max(held[slow]) - min(held[slow]) <= 1, (slow, held[slow])


def test_the_workflow_is_four_shards_and_one_summary() -> None:
    import yaml

    wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "mutmut-envelopes.yml").read_text(encoding="utf-8")
    )
    run = wf["jobs"]["mutmut"]
    assert run["needs"] == "stats"
    assert run["strategy"]["matrix"]["shard"] == [1, 2, 3, 4]
    assert run["strategy"]["fail-fast"] is False
    # A ceiling on a runaway shard: 240 minutes, the measured need (19 October: one shard took
    # 127 minutes, another ran past 210 on the shared slots).
    assert run["timeout-minutes"] <= 240
    assert wf["jobs"]["summary"]["needs"] == "mutmut"


def test_the_shards_load_the_stats_jobs_mutants() -> None:
    """One stats run for the four shards: the shards unpack its `mutants/` before `mutmut run`."""
    import yaml

    wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "mutmut-envelopes.yml").read_text(encoding="utf-8")
    )
    made = [s.get("run", "") for s in wf["jobs"]["stats"]["steps"]]
    assert any(
        "mutmut_shard.py stats" in r and "tar -czf ../mutmut-mutants.tgz mutants" in r for r in made
    )
    steps = wf["jobs"]["mutmut"]["steps"]
    names = [s.get("name", "") for s in steps]
    unpack = next(
        i
        for i, s in enumerate(steps)
        if "tar -xzmf mutmut-mutants.tgz -C backend" in s.get("run", "")
    )
    assert steps[unpack - 1]["with"]["name"] == "mutmut-mutants"
    assert unpack < names.index("mutmut run (this shard's mutants)")


def test_merge_refuses_a_mutant_listed_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The right total is not enough: one mutant twice and another missing is refused."""
    monkeypatch.setattr(shard, "mutant_names", lambda module: ["x_a__mutmut_1", "x_a__mutmut_2"])
    for n in (1, 2):
        (tmp_path / f"mutmut-results-{n}.txt").write_text(f"    {MODULE}.x_a__mutmut_1: killed\n")
    assert shard.main(["x", "merge", ENVELOPES, "2", str(tmp_path), str(tmp_path / "m.txt")]) == 1


STATS = {
    "tests_by_mangled_function_name": {
        f"{MODULE}.x_a": ["t_fast"],
        f"{MODULE}.x_b": ["t_fast", "t_slow"],
        f"{MODULE}.x_c": ["t_slow"],
    },
    "duration_by_test": {"t_fast": 0.5, "t_slow": 9.0},
}


def test_a_mutant_weighs_its_functions_tests_time() -> None:
    weight = shard.weights(
        ["x_a__mutmut_1", "x_a__mutmut_2", "x_b__mutmut_1", "x_c__mutmut_1", "x_d__mutmut_1"],
        ENVELOPES,
        STATS,
    )
    # x_d is reached by no test: its mutant still costs mutmut's second.
    assert weight == {
        "x_a__mutmut_1": 1.5,
        "x_a__mutmut_2": 1.5,
        "x_b__mutmut_1": 10.5,
        "x_c__mutmut_1": 10.0,
        "x_d__mutmut_1": 1.0,
    }


def test_the_deal_by_time_spreads_a_slow_function_over_the_shards() -> None:
    """Dealt whole, the slow function was one shard's alone (19 October: 140 minutes against 97);
    dealt by mutant, each shard holds a share of it and the loads stay even."""
    weight = {f"x_slow__mutmut_{i}": 30.0 for i in range(1, 9)}
    weight |= {f"x_fast__mutmut_{i}": 1.0 for i in range(1, 241)}
    parts = shard.deal(weight, 4)
    assert _per_function(parts)["x_slow"] == [2, 2, 2, 2]
    loads = [sum(weight[m] for m in part) for part in parts]
    assert max(loads) - min(loads) <= 1.0


def test_the_deal_by_measured_time_still_spreads_every_function() -> None:
    parts = shard.deal(shard.weights(NAMES, ENVELOPES, STATS), 4)
    for name, held in _per_function(parts).items():
        assert COUNTS[name] < 4 or min(held) >= 1, (name, held)
    weight = shard.weights(NAMES, ENVELOPES, STATS)
    loads = [sum(weight[m] for m in part) for part in parts]
    assert max(loads) - min(loads) <= max(weight.values())


def _deal_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shards: int) -> Path:
    monkeypatch.setattr(shard, "mutant_names", lambda module: NAMES)
    stats = tmp_path / "mutmut-stats.json"
    stats.write_text(json.dumps(STATS))
    out = tmp_path / "deal.json"
    assert shard.main(["x", "deal", ENVELOPES, str(shards), str(stats), str(out)]) == 0
    return out


def test_the_shards_names_are_every_mutant_exactly_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The four shards' names, together, are every mutant of the module, each exactly once."""
    deal = _deal_file(tmp_path, monkeypatch, 4)
    capsys.readouterr()
    named: Counter[str] = Counter()
    for n in range(1, 5):
        assert shard.main(["x", "names", ENVELOPES, str(n), "4", str(deal)]) == 0
        named.update(capsys.readouterr().out.split())
    assert sorted(named) == sorted(f"{MODULE}.{m}" for m in NAMES)
    assert set(named.values()) == {1}


def test_keep_reads_the_deal_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    deal = _deal_file(tmp_path, monkeypatch, 4)
    listing = tmp_path / "all.txt"
    listing.write_text("".join(f"    {MODULE}.{m}: killed\n" for m in NAMES))
    kept = 0
    for n in range(1, 5):
        out = tmp_path / f"mutmut-results-{n}.txt"
        assert (
            shard.main(["x", "keep", ENVELOPES, str(n), "4", str(listing), str(out), str(deal)])
            == 0
        )
        kept += len(out.read_text().splitlines())
    assert kept == len(NAMES)
    assert shard.main(["x", "merge", ENVELOPES, "4", str(tmp_path), str(tmp_path / "m.txt")]) == 0


def test_a_deal_file_that_misses_a_mutant_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    deal = _deal_file(tmp_path, monkeypatch, 2)
    parts = json.loads(deal.read_text())
    parts[0] = parts[0][1:]
    deal.write_text(json.dumps(parts))
    assert shard.main(["x", "names", ENVELOPES, "1", "2", str(deal)]) == 1
    assert (
        shard.main(["x", "names", ENVELOPES, "1", "4", str(_deal_file(tmp_path, monkeypatch, 2))])
        == 1
    )


def test_a_test_without_a_duration_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shard, "mutant_names", lambda module: NAMES)
    stats = tmp_path / "mutmut-stats.json"
    stats.write_text(json.dumps({**STATS, "duration_by_test": {"t_fast": 0.5}}))
    out = tmp_path / "deal.json"
    assert shard.main(["x", "deal", ENVELOPES, "4", str(stats), str(out)]) == 1
    assert not out.exists()


def test_the_shards_use_the_stats_jobs_deal() -> None:
    import yaml

    wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "mutmut-envelopes.yml").read_text(encoding="utf-8")
    )
    made = " ".join(s.get("run", "") for s in wf["jobs"]["stats"]["steps"])
    assert "mutmut_shard.py deal" in made and "mutants/mutmut-deal.json" in made
    used = " ".join(s.get("run", "") for s in wf["jobs"]["mutmut"]["steps"])
    assert used.count("mutants/mutmut-deal.json") == 2


# -- two modules in one run (#1989) ----------------------------------------------------------------
# net_worth_history and budget_rollover share a weekly run: the module argument is both, comma-
# separated, and a mutant is named with its module, since the two could hold a function of one name.
HISTORY = "app/services/net_worth_history.py"
ROLLOVER = "app/services/budget_rollover.py"
BOTH = f"{HISTORY},{ROLLOVER}"
TWO = [f"app.services.net_worth_history.x_a__mutmut_{i}" for i in range(1, 7)] + [
    f"app.services.budget_rollover.x_a__mutmut_{i}" for i in range(1, 5)
]


def test_the_names_of_several_modules_are_mutmut_s_own() -> None:
    assert shard.full_names(BOTH, TWO[:1]) == TWO[:1]
    assert shard.full_names(ENVELOPES, ["x_a__mutmut_1"]) == [f"{MODULE}.x_a__mutmut_1"]


def test_a_function_of_one_name_in_two_modules_weighs_its_own_tests() -> None:
    stats = {
        "tests_by_mangled_function_name": {
            "app.services.net_worth_history.x_a": ["t_slow"],
            "app.services.budget_rollover.x_a": ["t_fast"],
        },
        "duration_by_test": {"t_fast": 0.5, "t_slow": 9.0},
    }
    weight = shard.weights(TWO, BOTH, stats)
    assert weight[TWO[0]] == 10.0
    assert weight[TWO[-1]] == 1.5


def test_the_shards_of_two_modules_name_and_keep_every_mutant_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(shard, "mutant_names", lambda module: TWO)
    stats = tmp_path / "mutmut-stats.json"
    stats.write_text(
        json.dumps({"tests_by_mangled_function_name": {}, "duration_by_test": {}}), encoding="utf-8"
    )
    deal = tmp_path / "deal.json"
    assert shard.main(["x", "deal", BOTH, "3", str(stats), str(deal)]) == 0
    capsys.readouterr()
    named: Counter[str] = Counter()
    for n in range(1, 4):
        assert shard.main(["x", "names", BOTH, str(n), "3", str(deal)]) == 0
        named.update(capsys.readouterr().out.split())
    assert sorted(named) == sorted(TWO) and set(named.values()) == {1}

    listing = tmp_path / "all.txt"
    listing.write_text("".join(f"    {m}: survived\n" for m in TWO), encoding="utf-8")
    results = tmp_path / "results"
    results.mkdir()
    for n in range(1, 4):
        out = results / f"mutmut-results-{n}.txt"
        assert shard.main(["x", "keep", BOTH, str(n), "3", str(listing), str(out), str(deal)]) == 0
    merged = tmp_path / "merged.txt"
    assert shard.main(["x", "merge", BOTH, "3", str(results), str(merged)]) == 0
    assert sorted(line.strip().split(":")[0] for line in merged.read_text().splitlines()) == sorted(TWO)


def test_the_two_real_modules_are_dealt_in_three_even_shards(monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("mutmut")
    monkeypatch.chdir(REPO_ROOT / "backend")
    made = shard.mutant_names(BOTH)
    alone = [shard.mutant_names(HISTORY), shard.mutant_names(ROLLOVER)]
    assert sorted(made) == sorted(shard.full_names(HISTORY, alone[0]) + shard.full_names(ROLLOVER, alone[1]))
    assert len(set(made)) == len(made)
    parts = shard.deal(dict.fromkeys(made, 1.0), 3)
    assert sorted(name for part in parts for name in part) == sorted(made)
    assert max(map(len, parts)) - min(map(len, parts)) <= 1


def test_the_weekly_workflow_is_three_shards_on_one_deal_and_one_summary() -> None:
    import yaml

    wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "mutmut-history-rollover.yml").read_text(encoding="utf-8")
    )
    run = wf["jobs"]["mutmut"]
    assert run["needs"] == "stats"
    shards = run["strategy"]["matrix"]["shard"]
    assert shards == [1, 2, 3]
    assert run["strategy"]["fail-fast"] is False
    assert run["timeout-minutes"] <= 240
    assert wf["jobs"]["summary"]["needs"] == "mutmut"
    made = " ".join(s.get("run", "") for s in wf["jobs"]["stats"]["steps"])
    assert f'mutmut_shard.py deal "$MODULES" {len(shards)}' in made
    assert "tar -czf ../mutmut-mutants.tgz mutants" in made
    used = " ".join(s.get("run", "") for s in run["steps"])
    assert used.count("mutants/mutmut-deal.json") == 2
    assert f'"$SHARD" {len(shards)}' in used
    merged = " ".join(s.get("run", "") for s in wf["jobs"]["summary"]["steps"])
    assert f'mutmut_shard.py merge "$MODULES" {len(shards)}' in merged
