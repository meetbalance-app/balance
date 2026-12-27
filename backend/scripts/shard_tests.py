#!/usr/bin/env python3
"""Split the backend test files into N shards by MEASURED duration, and print shard K.

WHY BY DURATION. CI runs the suite as shards on separate runners (ci.yml, `backend-test`), and
the first split — every third file by name — gave shards of 100, 144 and 124 s on one run and
176, 174 and 219 s on the next: the heavy files cluster (one file is 33 s of test time, most are
under a second), so a count of FILES says little about a shard's length. This assigns files to
the lightest shard first, heaviest file first (the greedy longest-processing-time rule), from a
weights file measured in CI (#2259); the split is deterministic, so a shard can be reproduced
locally with the same two lines the workflow runs.

    python3 scripts/shard_tests.py 4 2                 # the files of shard 2 of 4, one per line
    uv run python scripts/shard_tests.py --refresh-junit DIR
                                                       # rewrite tests/shard-weights.json from the
                                                       # JUnit XML of one CI run (below)
    python3 scripts/shard_tests.py --refresh durations.log
                                                       # the same from a `pytest --durations=0` log

WHAT IT CANNOT SEE, stated: the weights are a measurement of one run on one day. A file that
grows, or one added since, is weighed at the median of the rest until the weights are
refreshed — that unbalances a shard, it never drops a file: every file pytest collects on disk is
assigned exactly once, whether the weights file knows it or not.

REFRESH FROM CI, not from a dev box (#2259): the weights balance CI's runners, and the dev box
measured another machine (the shards the weights of 12 October split evenly ran 558 to 1043 s on
the night of 22 October). Every backend shard uploads its JUnit XML (`backend-durations-cover-N`
from the coverage run, `backend-durations-pick-N` from the run without; ci.yml). Take the four
of ONE kind from a run that ran the whole suite — the nightly's coverage run is what the split
is for — and refresh from them:

    gh run download <run-id> --repo meetbalance-app/balance --pattern 'backend-durations-cover-*' --dir "$TMPDIR/durations"
    uv run python scripts/shard_tests.py --refresh-junit "$TMPDIR/durations"

It refuses a set that misses more than a tenth of the suite (a selection, not the whole run) and
a file measured twice (two runs or two kinds downloaded into one directory); a file it does not
time keeps the weight it had.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import statistics
import sys
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
TESTS = BACKEND / "tests"
WEIGHTS = TESTS / "shard-weights.json"
DURATION_LINE = re.compile(r"\s*([0-9.]+)s\s+(?:call|setup|teardown)\s+(tests/[^:\s]+)::")
# pytest's defaults for the two settings pyproject leaves out.
PYTHON_FILES = ("test_*.py", "*_test.py")
NORECURSEDIRS = ("*.egg", ".*", "_darcs", "build", "CVS", "dist", "node_modules", "venv", "{arch}")


def _unreadable(error: OSError) -> None:
    raise error  # a directory the walk cannot read is a list that may miss a file


def suite_files(backend: Path | None = None) -> list[str]:
    """Every file pytest collects from backend/, relative to it (`tests/test_x.py`) — THE SUITE'S
    ONE LIST (#2414): the shards here, and `scripts/backend_test_select.py`'s selection and split.

    pytest's own walk, from its config in pyproject: each of `testpaths`, every directory below it
    but `__pycache__` and the `norecursedirs`, every `.py` file whose name matches `python_files` —
    so a nested `tests/sub/test_x.py` or a `tests/x_test.py` is listed like the rest, never left to
    run in no job. A config this does not read as pytest does (another config file that pytest would
    read first, a native `[tool.pytest]` table, a testpath that is not a directory of backend/, a
    path in a name pattern, addopts that move the config, the root or the paths) or a directory it
    cannot read raises: the CI step fails rather than run less. What a conftest changes (a hook that
    collects other files, `collect_ignore`) is not read here: test_shard_tests.py holds the list to
    pytest's real collection of the real tree, and a conftest change runs the whole suite.
    """
    backend = backend or BACKEND
    # pytest 9 reads these before pyproject.toml (and a tox.ini or setup.cfg only after it).
    if any((backend / name).exists() for name in ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini")):
        raise ValueError("a pytest.toml or pytest.ini in backend/ overrides pyproject; the list reads pyproject")
    tool = tomllib.loads((backend / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]
    if set(tool) != {"ini_options"}:
        raise ValueError(f"[tool.pytest] holds {sorted(set(tool) - {'ini_options'})}; the list reads ini_options")
    ini = tool["ini_options"]

    def setting(key: str, default: tuple[str, ...]) -> list[str]:
        value = ini.get(key, list(default))
        value = value.split() if isinstance(value, str) else value
        if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
            raise ValueError(f"pytest's {key} is not a list of names: {value!r}")
        if any(c in v for v in value for c in ("*?[" if key == "testpaths" else "/\\")):
            raise ValueError(f"pytest's {key} holds a glob or a path the list does not read: {value!r}")
        return value

    # addopts that move the config, the root or the paths pytest collects, which the walk does not
    # follow: `-o`/`--override-ini`, `-c`/`--config-file`, `--rootdir`, `--pyargs`, a path.
    addopts = ini.get("addopts", "")
    tokens = shlex.split(addopts) if isinstance(addopts, str) else addopts
    if not isinstance(tokens, list) or not all(isinstance(t, str) for t in tokens):
        raise ValueError(f"pytest's addopts is not a string or a list of strings: {addopts!r}")
    moving = ("-o", "--override-ini", "-c", "--config-file", "--rootdir", "--pyargs")
    for token in tokens:
        flag = token.split("=", 1)[0]
        if flag in moving or (len(token) > 2 and token[:2] in ("-o", "-c") and not token.startswith("--")):
            raise ValueError(f"pytest's addopts holds {token}, which the list does not follow")
        if not token.startswith("-") and (backend / token.split("::")[0]).exists():
            raise ValueError(f"pytest's addopts names the path {token}, which the list does not follow")
    patterns = setting("python_files", PYTHON_FILES)
    norecurse = setting("norecursedirs", NORECURSEDIRS)
    files: set[str] = set()
    for top in setting("testpaths", (".",)):
        root = backend / top
        if not root.is_dir() or ".." in Path(top).parts or Path(top).is_absolute():
            raise ValueError(f"pytest's testpaths names {top}, which is not a directory of backend/")
        walked: set[str] = set()  # per testpath: two that overlap only list a file once
        for here, dirs, names in os.walk(root, onerror=_unreadable, followlinks=True):
            if os.path.realpath(here) in walked:
                raise ValueError(f"{here} is a directory the walk has seen already (a symlink loop)")
            walked.add(os.path.realpath(here))
            dirs[:] = [d for d in dirs
                       if d != "__pycache__" and not any(fnmatch.fnmatch(d, p) for p in norecurse)]
            files.update((Path(here) / n).relative_to(backend).as_posix() for n in names
                         if n.endswith(".py") and any(fnmatch.fnmatch(n, p) for p in patterns))
    return sorted(files)


def refresh(log: Path) -> int:
    weights: dict[str, float] = {}
    for line in log.read_text(encoding="utf-8").splitlines():
        m = DURATION_LINE.match(line)
        if m:
            weights[m.group(2)] = weights.get(m.group(2), 0.0) + float(m.group(1))
    if not weights:
        print(f"[shard] no `--durations` lines in {log}", file=sys.stderr)
        return 1
    return _write(weights, "a `pytest --durations=0` run")


def refresh_junit(directory: Path) -> int:
    """Weights from the JUnit XML files under `directory`: one CI run's shards of one kind."""
    # A downloaded file, so the hardened parser; imported here because CI runs the split with the
    # runner's bare python3, and only the refresh needs the backend's venv.
    from defusedxml.ElementTree import parse
    weights: dict[str, float] = {}
    origin: dict[str, Path] = {}
    reports = sorted(directory.rglob("*.xml"))
    for report in reports:
        here: dict[str, float] = {}
        for case in parse(report).iter("testcase"):
            name = case.get("file")
            if not name:  # junit_family=xunit2 drops the attribute; ci.yml asks for xunit1
                print(f"[shard] {report}: a testcase without a `file` attribute", file=sys.stderr)
                return 1
            here[name] = here.get(name, 0.0) + float(case.get("time") or 0.0)
        for name, seconds in here.items():
            if name in origin:
                print(f"[shard] {name} is measured in {origin[name]} and in {report}: "
                      "download the shards of one run and one kind", file=sys.stderr)
                return 1
            origin[name] = report
            weights[name] = seconds
    suite = set(suite_files())
    weights = {k: v for k, v in weights.items() if k in suite}
    missing = sorted(suite - set(weights))
    if not weights or len(missing) > len(suite) // 10:
        print(f"[shard] {len(reports)} report(s) under {directory} measure {len(weights)} of the "
              f"suite's {len(suite)} files: not a whole run", file=sys.stderr)
        return 1
    # A file the run did not time (no test reported, or CI tooling a selection left out) keeps the
    # weight it had: a heavy file dropped to the median would unbalance its shard.
    old = json.loads(WEIGHTS.read_text(encoding="utf-8")).get("files", {}) if WEIGHTS.is_file() else {}
    kept = {f: old[f] for f in missing if f in old}
    if missing:
        print(f"[shard] {len(missing)} file(s) not timed, {len(kept)} keep their old weight: "
              + " ".join(missing), file=sys.stderr)
    return _write(weights | kept, f"CI's JUnit XML ({len(reports)} shard report(s))")


def _write(weights: dict[str, float], source: str) -> int:
    payload = {
        "_note": (
            f"Seconds of test time per file, summed over call/setup/teardown, from {source}. "
            "Read by scripts/shard_tests.py to balance the CI shards; a file missing here is "
            "weighed at the median. Refresh with the lines in that script's docstring."
        ),
        "files": {k: round(v, 3) for k, v in sorted(weights.items())},
    }
    WEIGHTS.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
    print(f"[shard] {len(weights)} file(s), {sum(weights.values()):.0f} s of test time -> {WEIGHTS}")
    return 0


def shard(total: int, index: int) -> list[str]:
    known: dict[str, float] = {}
    if WEIGHTS.is_file():
        known = json.loads(WEIGHTS.read_text(encoding="utf-8")).get("files", {})
    files = suite_files()
    median = statistics.median(known.values()) if known else 1.0
    weighted = sorted(files, key=lambda f: (-known.get(f, median), f))
    bins: list[list[str]] = [[] for _ in range(total)]
    loads = [0.0] * total
    for f in weighted:
        i = loads.index(min(loads))
        bins[i].append(f)
        loads[i] += known.get(f, median)
    for i, load in enumerate(loads, 1):
        print(f"[shard] {i}/{total}: {len(bins[i - 1])} file(s), {load:.0f} s of measured test time", file=sys.stderr)
    return sorted(bins[index - 1])


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--refresh":
        return refresh(Path(argv[2]))
    if len(argv) == 3 and argv[1] == "--refresh-junit":
        return refresh_junit(Path(argv[2]))
    if len(argv) != 3 or not (argv[1].isdigit() and argv[2].isdigit()):
        print(__doc__, file=sys.stderr)
        return 2
    total, index = int(argv[1]), int(argv[2])
    if not (1 <= index <= total):
        print(f"[shard] shard index {index} is not in 1..{total}", file=sys.stderr)
        return 2
    print("\n".join(shard(total, index)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
