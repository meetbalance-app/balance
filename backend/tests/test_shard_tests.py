"""The CI shard split: every test file lands in exactly one shard, whatever the weights say.

The split is what decides which runner measures which file, so its one invariant is that the
union of the shards is the whole suite and the shards are disjoint — a file weighed by nobody
(added since the weights were refreshed) must still be assigned, and a file in the weights that
no longer exists must not be. The balance itself is a measurement, not an assertion: it is
printed to stderr by the script and read off the CI run.

THE LIST IS PYTEST'S (#2414): the files split are every file pytest collects — nested under
`tests/`, or named `*_test.py`, as well as `tests/test_*.py` — held here to a real pytest
collection, of small trees and of the real one, so a test file can never run in no job.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND / "scripts"))

import shard_tests  # noqa: E402


@pytest.mark.parametrize("total", [1, 3, 4])
def test_every_test_file_lands_in_exactly_one_shard(total: int) -> None:
    on_disk = shard_tests.suite_files()
    assert set(on_disk) >= {f"tests/{p.name}" for p in (BACKEND / "tests").glob("test_*.py")}
    seen: list[str] = []
    for index in range(1, total + 1):
        seen.extend(shard_tests.shard(total, index))
    assert sorted(seen) == on_disk
    assert len(seen) == len(set(seen))


def test_the_weights_file_is_the_shape_the_script_reads() -> None:
    payload = json.loads(shard_tests.WEIGHTS.read_text(encoding="utf-8"))
    files = payload["files"]
    assert files, "an empty weights file would weigh every file the same"
    assert all(isinstance(v, (int, float)) and v >= 0 for v in files.values())
    assert all(k.startswith("tests/") and k.endswith(".py") for k in files)


def test_an_index_outside_the_range_is_refused() -> None:
    assert shard_tests.main(["shard_tests.py", "4", "5"]) == 2
    assert shard_tests.main(["shard_tests.py", "4", "0"]) == 2


# -- the weights come from CI's JUnit XML (#2259) --------------------------------------------------

def _junit(path: Path, cases: list[tuple[str, float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "".join(f'<testcase classname="c" name="t{i}" file="{f}" time="{t}"/>' for i, (f, t) in enumerate(cases))
    path.write_text(f'<?xml version="1.0"?><testsuites><testsuite name="pytest">{body}</testsuite></testsuites>')


def _suite(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, n: int = 20) -> list[str]:
    files = [f"tests/test_{i:02}.py" for i in range(n)]
    monkeypatch.setattr(shard_tests, "suite_files", lambda: files)
    monkeypatch.setattr(shard_tests, "WEIGHTS", tmp_path / "weights.json")
    return files


def test_a_whole_run_of_shards_is_summed_per_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _suite(monkeypatch, tmp_path)
    _junit(tmp_path / "d" / "backend-durations-cover-1" / "durations.xml",
           [(f, 1.5) for f in files[:10]] + [(files[0], 2.25), ("tests/test_gone.py", 9.0)])
    _junit(tmp_path / "d" / "backend-durations-cover-2" / "durations.xml", [(f, 0.5) for f in files[10:]])
    assert shard_tests.main(["shard_tests.py", "--refresh-junit", str(tmp_path / "d")]) == 0
    weights = json.loads((tmp_path / "weights.json").read_text())["files"]
    assert weights[files[0]] == 3.75 and weights[files[19]] == 0.5
    assert "tests/test_gone.py" not in weights  # deleted since: not part of the suite any more
    assert set(weights) == set(files)


def test_a_selection_is_not_a_whole_run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _suite(monkeypatch, tmp_path)
    _junit(tmp_path / "d" / "a.xml", [(f, 1.0) for f in files[:17]])  # three of twenty missing
    assert shard_tests.refresh_junit(tmp_path / "d") == 1
    assert not (tmp_path / "weights.json").exists()


def test_a_file_the_run_did_not_time_keeps_its_weight(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _suite(monkeypatch, tmp_path)
    (tmp_path / "weights.json").write_text(json.dumps({"files": {files[0]: 80.0, files[1]: 0.1}}))
    _junit(tmp_path / "d" / "a.xml", [(f, 1.0) for f in files[1:]])  # a selection without files[0]
    assert shard_tests.refresh_junit(tmp_path / "d") == 0
    weights = json.loads((tmp_path / "weights.json").read_text())["files"]
    assert weights[files[0]] == 80.0 and weights[files[1]] == 1.0


def test_a_file_measured_twice_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    files = _suite(monkeypatch, tmp_path)
    _junit(tmp_path / "d" / "cover.xml", [(f, 1.0) for f in files])
    _junit(tmp_path / "d" / "pick.xml", [(files[3], 1.0)])
    assert shard_tests.refresh_junit(tmp_path / "d") == 1
    assert not (tmp_path / "weights.json").exists()


def test_a_report_without_file_names_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _suite(monkeypatch, tmp_path)
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "x2.xml").write_text('<testsuites><testsuite><testcase classname="tests.test_00" '
                                           'name="t" time="1"/></testsuite></testsuites>')
    assert shard_tests.refresh_junit(tmp_path / "d") == 1


def test_ci_uploads_the_junit_every_refresh_reads() -> None:
    ci = (BACKEND.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert ci.count("-o junit_family=xunit1 --junitxml=") == 2
    assert "name: backend-durations-cover-${{ matrix.shard }}" in ci
    assert "name: backend-durations-pick-${{ matrix.shard }}" in ci


# -- the list is pytest's collection (#2414) ------------------------------------------------------

# A pytest plugin that stands in one placeholder test for each file pytest would import as a test
# module, and imports none: the walk, the `python_files` match and the narrowing to `testpaths`
# are pytest's own (it builds modules for a testpath's siblings too, and drops them after), the
# test bodies are skipped (the real tree's full `--collect-only` takes over a minute; this, seconds).
PROBE = """\
import os
import pytest
class _Placeholder(pytest.Item):
    def runtest(self):
        pass
class _Seen(pytest.File):
    def collect(self):
        yield _Placeholder.from_parent(self, name="probe")
@pytest.hookimpl(tryfirst=True)
def pytest_pycollect_makemodule(module_path, parent):
    return _Seen.from_parent(parent, path=module_path)
def pytest_collection_finish(session):
    with open(os.environ["PROBE_OUT"], "w", encoding="utf-8") as f:
        f.write("\\n".join(sorted({str(item.path) for item in session.items})))
"""


def _pytest_collects(backend: Path, scratch: Path) -> list[str]:
    """The files pytest collects in `backend`, relative to it, by a child pytest of its own."""
    (scratch / "collect_probe.py").write_text(PROBE, encoding="utf-8")
    out = scratch / "collected.txt"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update(PYTHONPATH=str(scratch), PROBE_OUT=str(out))
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "collect_probe", "--collect-only", "-q",
         "-p", "no:cacheprovider", "-n", "0"],
        cwd=backend, env=env, capture_output=True, text=True, timeout=300, check=False,
    )
    assert run.returncode == 0, run.stdout[-2000:] + run.stderr[-2000:]
    # The base resolved (pytest roots at the real cwd), the files not: pytest and the list both keep
    # a symlink's own path.
    return sorted(Path(os.path.abspath(p)).relative_to(os.path.realpath(backend)).as_posix()
                  for p in out.read_text(encoding="utf-8").split("\n") if p)


TREE = {
    "tests/__init__.py": "",
    "tests/conftest.py": "",
    "tests/test_top.py": "def test_ok():\n    pass\n",
    "tests/x_test.py": "def test_ok():\n    pass\n",
    "tests/sub/test_nested.py": "def test_ok():\n    pass\n",
    "tests/sub/deeper/y_test.py": "def test_ok():\n    pass\n",
    "tests/sub/helpers.py": "X = 1\n",
    "tests/fixtures/data.json": "{}\n",
    "tests/.hidden/test_hidden.py": "def test_ok():\n    pass\n",
    "tests/build/test_built.py": "def test_ok():\n    pass\n",
    "tests/__pycache__/test_cached.py": "",
    "scripts/test_outside.py": "def test_ok():\n    pass\n",
}
LISTED = ["tests/sub/deeper/y_test.py", "tests/sub/test_nested.py", "tests/test_top.py", "tests/x_test.py"]


def _backend(root: Path, pytest_config: str = '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n') -> Path:
    backend = root / "backend"
    for rel, text in TREE.items():
        (backend / rel).parent.mkdir(parents=True, exist_ok=True)
        (backend / rel).write_text(text, encoding="utf-8")
    (backend / "pyproject.toml").write_text(pytest_config, encoding="utf-8")
    return backend


def test_a_nested_and_a_suffix_test_file_are_listed_as_pytest_collects_them(tmp_path: Path) -> None:
    backend = _backend(tmp_path)
    assert shard_tests.suite_files(backend) == LISTED
    scratch = tmp_path / "probe"
    scratch.mkdir()
    assert _pytest_collects(backend, scratch) == LISTED


def test_pytests_settings_in_pyproject_are_read(tmp_path: Path) -> None:
    backend = _backend(tmp_path, '[tool.pytest.ini_options]\ntestpaths = ["tests/sub"]\n'
                                 'python_files = "test_*.py"\nnorecursedirs = ["deeper"]\n')
    assert shard_tests.suite_files(backend) == ["tests/sub/test_nested.py"]
    scratch = tmp_path / "probe"
    scratch.mkdir()
    assert _pytest_collects(backend, scratch) == ["tests/sub/test_nested.py"]


@pytest.mark.parametrize("total", [1, 2, 3])
def test_the_shards_hold_a_nested_and_a_suffix_test_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, total: int
) -> None:
    backend = _backend(tmp_path)
    weights = backend / "tests/shard-weights.json"
    weights.write_text(json.dumps({"files": {"tests/test_top.py": 5.0, "tests/gone.py": 9.0}}))
    monkeypatch.setattr(shard_tests, "BACKEND", backend)
    monkeypatch.setattr(shard_tests, "WEIGHTS", weights)
    seen = [f for index in range(1, total + 1) for f in shard_tests.shard(total, index)]
    assert sorted(seen) == LISTED
    assert len(seen) == len(set(seen))


@pytest.mark.parametrize(
    ("config", "extra"),
    [
        ('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', "pytest.ini"),
        ('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', ".pytest.ini"),
        ('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', "pytest.toml"),
        ('[tool.pytest.ini_options]\ntestpaths = ["tests"]\n', ".pytest.toml"),
        ('[tool.pytest.ini_options]\naddopts = "-n auto -o python_files=check_*.py"\n', None),
        ('[tool.pytest.ini_options]\naddopts = "-opython_files=check_*.py"\n', None),
        ('[tool.pytest.ini_options]\naddopts = ["--override-ini=testpaths=scripts"]\n', None),
        ('[tool.pytest.ini_options]\naddopts = "-c other.toml"\n', None),
        ('[tool.pytest.ini_options]\naddopts = "--rootdir=tests"\n', None),
        ('[tool.pytest.ini_options]\naddopts = "-q scripts"\n', None),
        ('[tool.pytest.ini_options]\naddopts = "tests/test_top.py::test_ok"\n', None),
        ('[tool.pytest]\ntestpaths = ["tests"]\n', None),
        ('[tool.pytest.ini_options]\ntestpaths = ["test*"]\n', None),
        ('[tool.pytest.ini_options]\ntestpaths = ["missing"]\n', None),
        ('[tool.pytest.ini_options]\ntestpaths = ["../tests"]\n', None),
        ('[tool.pytest.ini_options]\ntestpaths = ["tests/test_top.py"]\n', None),
        ('[tool.pytest.ini_options]\ntestpaths = []\n', None),
        ('[tool.pytest.ini_options]\npython_files = ["sub/test_*.py"]\n', None),
    ],
    ids=["pytest-ini", "dot-pytest-ini", "pytest-toml", "dot-pytest-toml", "addopts-o", "addopts-o-joined",
         "addopts-override-ini", "addopts-c", "addopts-rootdir", "addopts-path", "addopts-node", "native-table", "glob-testpath", "missing-dir", "outside", "file-testpath",
         "empty", "path-pattern"],
)
def test_a_config_the_list_does_not_read_as_pytest_does_is_refused(
    tmp_path: Path, config: str, extra: str | None
) -> None:
    # Refused loudly: the CI step fails rather than shard a list that may miss a file.
    backend = _backend(tmp_path, config)
    if extra:
        (backend / extra).write_text("[pytest]\n", encoding="utf-8")
    with pytest.raises(ValueError):
        shard_tests.suite_files(backend)


def test_a_symlink_loop_is_refused(tmp_path: Path) -> None:
    # A symlink loop would list each file under ever longer paths until the links run out; the list
    # raises instead. (An unreadable directory raises too, by the walk's `onerror`.)
    backend = _backend(tmp_path)
    (backend / "tests/sub/loop").symlink_to(backend / "tests/sub")
    with pytest.raises(ValueError, match="symlink loop"):
        shard_tests.suite_files(backend)


def test_on_the_real_tree_the_list_is_pytests_collection(tmp_path: Path) -> None:
    # The guard: whatever pytest would collect in backend/ — whatever its config or a new
    # layout — is exactly the list the shards and the selection split, no file more or less.
    assert _pytest_collects(BACKEND, tmp_path) == shard_tests.suite_files()
