"""Which backend tests a pull request runs (#2305): the rules of `scripts/backend_test_select.py`.

A pull request runs only the backend test files its change can reach, without coverage; the whole
suite under coverage runs on main and nightly. The danger is one-sided: a selection that runs too
much costs minutes, one that runs too little lets a break reach main. So the fail-closed rules come
first here — every way the answer must be the whole suite — and then what the reach finds, each
on a small repository built for the case, so a rule is measured on its own and not on whatever
today's tree happens to hold. A few cases at the end read the real tree.
"""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
import time
from collections.abc import Iterable
from pathlib import Path

import pytest

# Static reading of scripts and the tree, no line of `app` runs in a test body: under coverage the
# tracer only slowed it (4 to 5 times its time without; #2259). pytest-cov's marker pauses it there.
pytestmark = pytest.mark.no_cover

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))

import backend_test_select as sel  # noqa: E402 — the scripts directory is put on the path first

PYPROJECT = """\
[tool.mutmut]
only_mutate = [
    "app/services/money_agg.py",
    "app/services/fx.py",
]
pytest_add_cli_args_test_selection = [
    "tests/test_money_focus.py",
]

[tool.pytest.ini_options]
testpaths = ["tests"]
"""

CONFTEST = '''\
import pytest
import app.models
from app.main import app

_GUARDED = {"deploy.sh"}


@pytest.fixture
def db():
    return {}


@pytest.fixture
def client():
    return app


@pytest.fixture
def auth_client(client):
    return client
'''

# The small repository every case starts from: an app behind app.main, a model package conftest
# imports, two services, a script, and one test per shape. Each case adds or overrides files.
BASE: dict[str, str] = {
    "backend/pyproject.toml": PYPROJECT,
    "backend/app/__init__.py": "",
    "backend/app/main.py": "from app.api import routes\napp = object()\n",
    "backend/app/api/__init__.py": "",
    "backend/app/api/routes.py": "from app.services import reports\n",
    "backend/app/models/__init__.py": "from app.models import base\n",
    "backend/app/models/base.py": "X = 1\n",
    "backend/app/services/__init__.py": "",
    "backend/app/services/reports.py": "def run():\n    return 1\n",
    "backend/app/services/lonely.py": "def run():\n    return 2\n",
    "backend/app/services/money_agg.py": "def total():\n    return 0\n",
    "backend/app/services/fx.py": "def rate():\n    return 1\n",
    "backend/tests/__init__.py": "",
    "backend/tests/conftest.py": CONFTEST,
    "backend/tests/test_plain.py": "def test_x():\n    assert True\n",
    "frontend/src/page.tsx": "export default 1\n",
    "docs/guide.md": "# guide\n",
}


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, extra: dict[str, str] | None = None,
          *, drop: tuple[str, ...] = ()) -> list[str]:
    files = {**BASE, **(extra or {})}
    for path, text in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    monkeypatch.setattr(sel, "ROOT", tmp_path)
    monkeypatch.setattr(sel, "WEIGHTS", tmp_path / "backend/tests/shard-weights.json")
    monkeypatch.setattr(sel, "PYPROJECT", tmp_path / "backend/pyproject.toml")
    monkeypatch.setattr(sel, "FAMILIES", tmp_path / "scripts/backend_test_families.json")
    tracked = sorted(set(files) - set(drop))
    for path in drop:
        (tmp_path / path).unlink()
    return tracked


def _pick(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: list[str] | None,
          extra: dict[str, str] | None = None, *, drop: tuple[str, ...] = (),
          base: dict[str, str | None] | None = None) -> sel.Answer:
    """`base` is what a path held before the change; by default what it holds now (a change
    inside a function, as far as rule 4b can see)."""
    tracked = _repo(tmp_path, monkeypatch, extra, drop=drop)
    files = {**BASE, **(extra or {}), **(base or {})}
    return sel.select(changed, tracked, files.get)


# -- fail-closed: every way the answer must be the whole suite ------------------------------------


@pytest.mark.parametrize("changed", [None, [], [""]], ids=["unreadable", "empty", "blank"])
def test_a_diff_that_says_nothing_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed: list[str] | None
) -> None:
    got = _pick(tmp_path, monkeypatch, changed)
    assert got.full
    assert got.files == ("tests/test_plain.py",)


@pytest.mark.parametrize(
    "path",
    [
        "backend/app/core/config.py",
        "backend/app/core/money.py",
        "backend/alembic/versions/0001_x.py",
        "backend/alembic.ini",
        "backend/tests/conftest.py",
        "backend/tests/api_fuzz/conftest.py",
        "backend/tests/fixtures/rows.csv",
        "backend/pyproject.toml",
        "backend/uv.lock",
        "scripts/backend_test_select.py",
        "scripts/ci_scope.py",
        "backend/scripts/shard_tests.py",
        "backend/tests/shard-weights.json",
    ],
)
def test_a_path_on_the_always_full_list_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    got = _pick(tmp_path, monkeypatch, ["frontend/src/page.tsx", path])
    assert got.full, got.reason
    assert path in got.reason


# -- `.github/` (rule 2b and rule e) ---------------------------------------------------------------

CI_YML = """\
name: CI
on: [pull_request]
jobs:
  scope:
    runs-on: ubuntu-latest
    steps:
      - run: python3 -I scripts/ci_scope.py ci
  backend-static:
    steps:
      - run: pip install --require-hashes -r .github/requirements/uv.txt
  backend-test:
    steps:
      - run: uv run pytest
  backend-pick:
    steps:
      - run: uv run pytest -q
  backend:
    steps:
      - run: echo judged
  frontend:
    steps:
      - run: npm test
"""
READS_WORKFLOWS = {
    "backend/tests/test_reads_workflow.py": (
        "from pathlib import Path\n"
        "def test_x():\n    assert Path('../.github/workflows/ci.yml').read_text()\n"
    ),
    "scripts/check_ci.py": "import pathlib\nprint(pathlib.Path('.github', 'workflows'))\n",
    "backend/tests/test_runs_check_ci.py": (
        "import subprocess\n"
        "def test_x():\n    subprocess.run(['python3', 'scripts/check_ci.py'])\n"
    ),
}


@pytest.mark.parametrize(
    ("path", "why"),
    [
        (".github/requirements/uv.txt", "run on"),
        (".github/actions/setup/action.yml", "run on"),
        (".github/unplaced.yml", "does not place"),
        (".github/workflows/called.yml", "named by the suite's jobs"),
    ],
)
def test_a_github_path_the_suite_runs_on_or_no_map_places_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, why: str
) -> None:
    ci = CI_YML.replace("      - run: echo judged\n",
                        "      - uses: ./.github/workflows/called.yml\n")
    got = _pick(tmp_path, monkeypatch, [path], {".github/workflows/ci.yml": ci, **READS_WORKFLOWS})
    assert got.full, got.reason
    assert path in got.reason and why in got.reason


@pytest.mark.parametrize(
    "base",
    [
        CI_YML.replace("uv run pytest -q", "uv run pytest -q -x"),  # a suite job
        CI_YML.replace("on: [pull_request]", "on: [push]"),  # before `jobs:`
        CI_YML.replace("  frontend:\n", "  scope2: &a\n    x: 1\n  frontend:\n"),  # an anchor
        CI_YML.replace("  backend:\n    steps:\n      - run: echo judged\n", ""),  # a job gone
        None,  # no ci.yml before
    ],
    ids=["suite-job", "header", "anchor", "job-gone", "new-file"],
)
def test_a_ci_yml_change_to_what_runs_the_suite_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base: str | None
) -> None:
    path = ".github/workflows/ci.yml"
    got = _pick(tmp_path, monkeypatch, [path], {path: CI_YML, **READS_WORKFLOWS}, base={path: base})
    assert got.full, got.reason
    assert path in got.reason


@pytest.mark.parametrize(
    ("path", "base"),
    [
        (".github/workflows/ci.yml", CI_YML.replace("npm test", "npm test --silent")),
        (".github/workflows/api-fuzz.yml", None),
        (".github/ISSUE_TEMPLATE/bug_report.yml", None),
    ],
)
def test_any_other_github_path_selects_the_tests_that_read_github(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, base: str | None
) -> None:
    extra = {".github/workflows/ci.yml": CI_YML, **READS_WORKFLOWS}
    extra.setdefault(path, "x: 1\n")
    got = _pick(tmp_path, monkeypatch, [path], extra, base={path: base} if base else None)
    assert not got.full, got.reason
    # The test that reads a workflow, and the one that runs a script that does; not test_plain.
    assert got.files == ("tests/test_reads_workflow.py", "tests/test_runs_check_ci.py")


@pytest.mark.parametrize(
    "path",
    [
        "backend/.env.example",
        "backend/app/data/common_passwords.txt.gz",
        "backend/data/places_model.pkl",
        "backend/openapi.snapshot.json",
        "backend/README.md",
        "backend/scripts/run.sh",
        "backend/tests/fuzz/corpus/seed.bin",
    ],
)
def test_a_backend_path_no_rule_maps_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    got = _pick(tmp_path, monkeypatch, [path])
    assert got.full
    assert "no rule maps it" in got.reason


def test_a_module_conftest_imports_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # app.models runs under every test, and so does what it imports.
    got = _pick(tmp_path, monkeypatch, ["backend/app/models/base.py"])
    assert got.full
    assert "runs under every test" in got.reason


def test_a_file_conftest_names_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["deploy.sh"], {"deploy.sh": "echo deploy\n"})
    assert got.full


def test_an_autouse_fixture_on_the_app_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    conftest = CONFTEST + "\n\n@pytest.fixture(autouse=True)\ndef everywhere(client):\n    yield\n"
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"],
                {"backend/tests/conftest.py": conftest})
    assert got.full
    assert "autouse" in got.reason


def test_a_python_file_that_does_not_parse_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"],
                {"backend/app/services/broken.py": "def (:\n"})
    assert got.full
    assert "does not parse" in got.reason


def test_a_selection_that_fails_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tracked = _repo(tmp_path, monkeypatch)

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("lost")

    monkeypatch.setattr(sel.Repo, "__init__", boom)
    got = sel.select(["backend/app/services/lonely.py"], tracked)
    assert got.full
    assert "RuntimeError" in got.reason


def test_a_full_answer_takes_every_shard() -> None:
    assert sel.shard_count(sel.Answer(True, "x", ())) == sel.MAX_SHARDS


# -- what the reach finds ---------------------------------------------------------------------------


def test_a_test_that_imports_a_module_is_selected_and_one_that_does_not_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"], {
        "backend/tests/test_lonely.py": "from app.services.lonely import run\n",
    })
    assert not got.full
    assert got.files == ("tests/test_lonely.py",)


def test_an_import_through_a_helper_and_a_package_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"], {
        "backend/tests/helper.py": "from app.services import lonely\n",
        "backend/tests/test_via_helper.py": "from tests import helper\n",
        "backend/tests/test_relative.py": "from .helper import lonely\n",
    })
    assert got.files == ("tests/test_relative.py", "tests/test_via_helper.py")


def test_an_import_inside_a_function_and_a_patch_string_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"], {
        "backend/tests/test_late.py": "def test_x():\n    import app.services.lonely\n",
        "backend/tests/test_patch.py": (
            "def test_x(monkeypatch):\n"
            "    monkeypatch.setattr('app.services.lonely.run', lambda: 0)\n"
        ),
    })
    assert got.files == ("tests/test_late.py", "tests/test_patch.py")


def test_a_test_on_the_http_client_reaches_the_whole_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # reports.py is reached only through app.main's routes: the client fixture brings it in, and a
    # fixture built on that fixture does too.
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/reports.py"], {
        "backend/tests/test_api.py": "async def test_x(client):\n    pass\n",
        "backend/tests/test_api_auth.py": "async def test_x(auth_client):\n    pass\n",
        "backend/tests/test_db_only.py": "async def test_x(db):\n    pass\n",
    })
    assert got.files == ("tests/test_api.py", "tests/test_api_auth.py")


def test_a_script_a_test_runs_and_what_that_script_runs_are_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {
        "scripts/outer.sh": "#!/bin/sh\npython3 scripts/inner.py\n",
        "scripts/inner.py": "print('inner')\n",
        "backend/tests/test_runs_outer.py": (
            "import subprocess\n"
            "def test_x():\n    subprocess.run(['bash', 'scripts/outer.sh'])\n"
        ),
    }
    assert _pick(tmp_path, monkeypatch, ["scripts/inner.py"], extra).files == (
        "tests/test_runs_outer.py",)


def test_a_name_in_a_comment_or_a_docstring_reaches_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["scripts/inner.py"], {
        "scripts/inner.py": "print('inner')\n",
        "backend/tests/test_talks.py": (
            '"""Like scripts/inner.py, but not it."""\n'
            "# scripts/inner.py is not run here\n"
            "def test_x():\n    assert True\n"
        ),
    })
    assert not got.full
    assert got.files == ()


def test_a_file_named_by_its_stem_alone_is_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md"], {
        "backend/tests/test_docs.py": (
            "from pathlib import Path\n"
            "def test_x():\n"
            "    for name in ('guide', 'other'):\n"
            "        Path('docs', f'{name}.md').read_text()\n"
        ),
    })
    assert got.files == ("tests/test_docs.py",)


def test_a_test_that_walks_the_tree_runs_on_every_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {
        "backend/tests/test_walks.py": (
            "from pathlib import Path\n"
            "def test_x():\n    assert list(Path('..').rglob('x'))\n"
        ),
        "backend/tests/test_lists_git.py": (
            "import subprocess\n"
            "def test_x():\n    subprocess.run(['git', 'ls-files'])\n"
        ),
    }
    for changed in (["frontend/src/page.tsx"], ["backend/app/services/lonely.py"]):
        assert _pick(tmp_path, monkeypatch, changed, extra).files == (
            "tests/test_lists_git.py", "tests/test_walks.py")


def test_a_flat_listing_runs_for_the_directory_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {
        "backend/tests/test_lists_src.py": (
            "import os\n"
            "def test_x():\n    assert os.listdir('../frontend/src')\n"
        ),
    }
    assert _pick(tmp_path, monkeypatch, ["frontend/src/page.tsx"], extra).files == (
        "tests/test_lists_src.py",)
    assert _pick(tmp_path, monkeypatch, ["docs/guide.md"], extra).files == ()


def test_a_listing_inside_a_script_the_test_runs_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md"], {
        "scripts/sweep.sh": "#!/bin/sh\nfind . -name '*.md'\n",
        "backend/tests/test_sweep.py": (
            "import subprocess\n"
            "def test_x():\n    subprocess.run(['bash', 'scripts/sweep.sh'])\n"
        ),
    })
    assert got.files == ("tests/test_sweep.py",)


# A `**` walks only where a glob writes it (#2410). Each shape below is the one file a test runs, on
# a docs change no word of it names: a walk selects the test, anything else leaves it out.
_RUNS_SCRIPT = "import subprocess\ndef test_x():\n    subprocess.run(['{runner}', 'scripts/{name}'])\n"
WALKS = {
    "py-glob-under-a-dir": "from pathlib import Path\ndef test_x():\n    assert Path('.').glob('src/**/*.ts')\n",
    "glob-from-the-root": "from pathlib import Path\ndef test_x():\n    assert Path('.').glob('**/.env')\n",
    "glob-of-a-dir": "PATTERNS = ['build/**']\ndef test_x():\n    assert PATTERNS\n",
    "py-glob-not-a-literal": (
        "from pathlib import Path\ndef test_x(pattern='x'):\n    assert Path('.').glob(pattern)\n"),
    "py-glob-by-keyword": "import glob\ndef test_x(p='x'):\n    assert glob.glob(pathname=p) is not None\n",
    "git-grep": "import subprocess\ndef test_x():\n    subprocess.run(['git', 'grep', '-l', 'x'])\n",
    "git-archive": "import subprocess\ndef test_x():\n    subprocess.run(['git', 'archive', 'HEAD'])\n",
    "copytree": "import shutil\ndef test_x(tmp_path):\n    shutil.copytree('..', tmp_path / 'c')\n",
    "a-lister-that-calls-itself": (
        "from pathlib import Path\n"
        "def every(d):\n    for c in d.iterdir():\n        yield c\n        yield from every(c)\n"
        "def test_x():\n    assert list(every(Path('..')))\n"),
    "a-glob-that-calls-itself": (
        "from pathlib import Path\n"
        "def every(d):\n    for c in d.glob('*'):\n        yield c\n        yield from every(c)\n"
        "def test_x():\n    assert list(every(Path('..')))\n"),
    "a-worklist-walk": (
        "from pathlib import Path\n"
        "def test_x():\n    todo, seen = [Path('..')], []\n    while todo:\n"
        "        for c in todo.pop().iterdir():\n"
        "            if c.is_dir():\n                todo.append(c)\n            seen.append(c)\n"),
    "os-fwalk": "import os\ndef test_x():\n    assert list(os.fwalk('..'))\n",
    "glob-of-a-bare-double-star": "from pathlib import Path\ndef test_x():\n    assert Path('src').glob('**')\n",
    "git-words-apart": (
        "import subprocess\n"
        "def test_x(tmp_path):\n    subprocess.run(['git', '-C', str(tmp_path), '--no-pager', 'grep', 'x'])\n"),
    "an-os-worklist": (
        "import os\n"
        "def test_x():\n    todo = ['..']\n    while todo:\n        d = todo.pop()\n"
        "        todo.extend(os.path.join(d, n) for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)))\n"),
    "a-queue-of-entries": (
        "import os\nfrom collections import deque\n"
        "def test_x():\n    todo = deque(['..'])\n    while todo:\n"
        "        for e in os.scandir(todo.popleft()):\n"
        "            if e.is_dir():\n                todo.appendleft(e.path)\n"),
    "a-queue-object": (
        "import os\nimport queue\n"
        "def test_x():\n    todo = queue.SimpleQueue()\n    todo.put('..')\n    while not todo.empty():\n"
        "        for e in os.scandir(todo.get()):\n"
        "            if e.is_dir():\n                todo.put(e.path)\n"),
    "rg-every-file": "import subprocess\ndef test_x():\n    subprocess.run(['rg', '--files', '-g', '**'])\n",
    "prettier-joined-path": (
        "import os\nimport subprocess\n"
        "def test_x(root='.'):\n    subprocess.run(['npx', 'prettier', '--check', os.path.join(root, '**', '*.md')])\n"),
    "eslint-under-a-variable": (
        "import subprocess\ndef test_x(src='src'):\n    subprocess.run(['npx', 'eslint', f'{src}/**'])\n"),
    # A `**` handed on through a helper or asyncio walks as well: no process call in sight.
    "a-double-star-to-a-helper": (
        "from tools import run_node\ndef test_x(src='src'):\n    run_node(['node', 'lint.mjs', f'{src}/**'])\n"),
    "a-joined-double-star-to-a-helper": (
        "import os\nfrom tools import run_node\n"
        "def test_x(root='.'):\n    run_node(['node', 'fmt.mjs', os.path.join(root, '**')])\n"),
    "a-double-star-to-asyncio": (
        "import asyncio\nasync def go(src):\n    await asyncio.create_subprocess_exec('node', 'x.mjs', f'{src}/**/*.ts')\n"
        "def test_x():\n    asyncio.run(go('src'))\n"),
    "a-double-star-path-part": (
        "from pathlib import Path\nfrom tools import run_node\n"
        "def test_x(root=Path('.')):\n    run_node(['node', 'x.mjs', str(root / '**')])\n"),
    "a-double-star-added": (
        "from tools import run_node\ndef test_x(src='src'):\n    run_node(['node', 'x.mjs', src + '/**'])\n"),
    "grep-with-its-flag-later": "import subprocess\ndef test_x():\n    subprocess.run(['grep', '-n', 'x', '-r', '.'])\n",
    "ls-with-its-flag-later": "import subprocess\ndef test_x():\n    subprocess.run(['ls', '-l', '-R', '.'])\n",
    "cp-of-a-tree": "import subprocess\ndef test_x(tmp_path):\n    subprocess.run(['cp', '-a', 'src', str(tmp_path)])\n",
    "tar-of-a-tree": "import subprocess\ndef test_x():\n    subprocess.run(['tar', 'czf', 'x.tgz', 'src'])\n",
    "git-through-a-wrapper": (
        "import subprocess\ndef git(*args):\n    return subprocess.run(['git', *args], check=True)\n"
        "def test_x():\n    git('grep', '-n', 'TODO')\n"),
    "git-after-its-options": "import subprocess\ndef test_x(root='.'):\n    subprocess.run(['git', '-C', root, 'ls-tree', 'HEAD'])\n",
    "a-launcher-with-options": "import subprocess\ndef test_x():\n    subprocess.run(['npx', '--yes', 'eslint', 'src'])\n",
    "xargs-then-grep-r": "import subprocess\ndef test_x():\n    subprocess.run(['xargs', '-0', 'grep', '-r', 'x'])\n",
    "a-tool-as-separate-arguments": (
        "import asyncio\nasync def go():\n    await asyncio.create_subprocess_exec('rg', 'x', '.')\n"
        "def test_x():\n    asyncio.run(go())\n"),
    "a-tool-by-a-joined-path": (
        "import subprocess\nfrom pathlib import Path\n"
        "def test_x():\n    subprocess.run([str(Path('frontend') / 'node_modules/.bin/eslint'), 'src'])\n"),
    "tar-with-a-flag-group": "import subprocess\ndef test_x():\n    subprocess.run('tar -czf o.tgz src', shell=True)\n",
    "npm-with-a-prefix": "import subprocess\ndef test_x():\n    subprocess.run('npm --prefix frontend run build', shell=True)\n",
    "a-worklist-of-a-set": (
        "from pathlib import Path\n"
        "def test_x():\n    todo = {Path('..')}\n    while todo:\n"
        "        for c in todo.pop().iterdir():\n            if c.is_dir():\n                todo.add(c)\n"),
    "a-worklist-on-self": (
        "import os\nclass Scan:\n    def __init__(self):\n        self.todo = ['..']\n"
        "    def run(self):\n        while self.todo:\n            for e in os.scandir(self.todo.pop()):\n"
        "                self.todo.append(e.path)\n"
        "def test_x():\n    Scan().run()\n"),
    "a-worklist-by-heap": (
        "import heapq, os\n"
        "def test_x():\n    todo = ['..']\n    while todo:\n        for e in os.scandir(heapq.heappop(todo)):\n"
        "            heapq.heappush(todo, e.path)\n"),
    "a-worklist-by-concatenation": (
        "import os\n"
        "def test_x():\n    todo = ['..']\n    while todo:\n        d, todo = todo[0], todo[1:]\n"
        "        todo = todo + [e.path for e in os.scandir(d) if e.is_dir()]\n"),
    "rg-by-path": "import subprocess\ndef test_x():\n    subprocess.run(['/usr/bin/rg', '-l', 'x'])\n",
    "a-tool-by-a-variable": "import subprocess\ndef test_x(npx='npx'):\n    subprocess.run([npx, 'eslint', 'src'])\n",
    "a-tool-by-its-path": (
        "import subprocess\nfrom pathlib import Path\n"
        "def test_x():\n    subprocess.run([str(Path('frontend') / 'node_modules' / '.bin' / 'vitest'), 'related'])\n"),
    "npm-run-in-a-command-line": "import subprocess\ndef test_x():\n    subprocess.run('npm run build', shell=True)\n",
    "a-for-loop-that-grows-its-queue": (
        "from pathlib import Path\n"
        "def test_x():\n    todo = [Path('..')]\n    for d in todo:\n"
        "        for c in d.iterdir():\n            if c.is_dir():\n                todo.append(c)\n"),
    "a-worklist-grown-by-a-plus": (
        "from pathlib import Path\n"
        "def test_x():\n    todo = [Path('..')]\n    while todo:\n"
        "        todo += [c for c in todo.pop().iterdir() if c.is_dir()]\n"),
    "a-worklist-of-files": (
        "import os\n"
        "def test_x():\n    todo, out = ['..'], []\n    while todo:\n        for e in os.scandir(todo.pop()):\n"
        "            (out if e.is_file() else todo).append(e.path)\n"),
    "recursion-through-a-lister": (
        "from pathlib import Path\n"
        "def kids(d):\n    return sorted(d.iterdir())\n"
        "def every(d):\n    for c in kids(d):\n        yield c\n        yield from every(c)\n"
        "def test_x():\n    assert list(every(Path('..')))\n"),
}
JS_WALKS = {
    "npm-run-from-node": 'import { execSync } from "node:child_process";\nexecSync("npm run build", { cwd: "frontend" });\n',
    "npm-run-as-arguments": 'import { execFileSync } from "node:child_process";\nexecFileSync("npm", ["run", "lint"]);\n',
    "knip-from-node": 'import { execSync } from "node:child_process";\nexecSync("npx knip");\n',
    "readdir-that-descends": (
        'import { readdirSync, statSync } from "node:fs";\n'
        "const all = (d) => readdirSync(d).flatMap((n) =>\n"
        '  statSync(`${d}/${n}`).isDirectory() ? all(`${d}/${n}`) : [n]);\nall(".");\n'),
    "eslint-over-src": (
        'import { execFileSync } from "node:child_process";\n'
        'execFileSync("npx", ["eslint", "src", "--format", "json"]);\n'),
    "eslint-in-one-string": (
        'import { execSync } from "node:child_process";\nexecSync("npx eslint src");\n'),
    "glob-of-everything": 'import { globSync } from "node:fs";\nglobSync("**", { cwd: "src" });\n',
    "glob-under-a-dir": 'import { globSync } from "node:fs";\nglobSync("src/**/*.ts");\n',
    "glob-of-a-template": 'import { globSync } from "node:fs";\nconst dir = "src";\nglobSync(`${dir}/**`);\n',
    "glob-not-a-literal": (
        'import { globSync } from "node:fs";\nconst pattern = process.argv[2];\nglobSync(pattern);\n'),
    "copy-a-tree": 'import { cpSync } from "node:fs";\ncpSync("src", "out", { recursive: true });\n',
    "readdir-of-typed-entries": (
        'import { readdirSync } from "node:fs";\n'
        "const all = (d) => readdirSync(d, { withFileTypes: true }).flatMap((e) =>\n"
        '  e.name.includes(".") ? [e.name] : all(`${d}/${e.name}`));\nall(".");\n'),
    "readdir-by-mode": (
        'import { readdirSync, statSync } from "node:fs";\n'
        "const all = (d) => readdirSync(d).flatMap((n) =>\n"
        '  statSync(`${d}/${n}`).mode & 0o40000 ? all(`${d}/${n}`) : [n]);\nall(".");\n'),
    "opendir-that-descends": (
        'import { opendirSync } from "node:fs";\n'
        "const all = (p) => { const d = opendirSync(p); const out = [];\n"
        "  for (let e; (e = d.readSync()); ) out.push(...(e.isDirectory() ? all(`${p}/${e.name}`) : [e.name]));\n"
        '  d.closeSync(); return out; };\nall(".");\n'),
    "globby-of-a-variable": 'import { globby } from "globby";\nawait globby(process.argv[2]);\n',
    "fast-glob-sync-of-a-variable": 'import fg from "fast-glob";\nfg.sync(process.argv[2]);\n',
    "glob-package-of-a-variable": 'import { glob } from "glob";\nawait glob(process.argv[2]);\n',
    **{f"starts-{tool.replace(' ', '-')}": (
        f'import {{ execSync }} from "node:child_process";\nexecSync("npx {tool} --help");\n')
       for tool in ("tsc", "vite", "vitest", "prettier", "playwright", "next build")},
    "starts-next-in-an-array": (
        'import { spawnSync } from "node:child_process";\nspawnSync("npx", ["next", "lint"]);\n'),
}
SH_WALKS = {
    "bash-shopt-double-star": '#!/bin/bash\nshopt -s globstar\nfor f in **; do echo "$f"; done\n',
    "bash-double-star-dir": '#!/bin/bash\nfor f in **/*.ts; do echo "$f"; done\n',
    "grep-r": "#!/bin/sh\ngrep -rl x src\n",
    "ls-capital-r": "#!/bin/sh\nls -R src\n",
    "git-grep-in-a-dir": '#!/bin/sh\ngit -C "$R" grep x\n',
    "git-lists-src": "#!/bin/sh\ngit ls-files src\n",
    "git-packs-head": "#!/bin/sh\ngit archive HEAD | tar -t\n",
    "python-copytree": "#!/bin/sh\npython3 -c \"import shutil; shutil.copytree('src', 'out')\"\n",
    "python-os-walk": "#!/bin/sh\npython3 -c \"import os; print(list(os.walk('src')))\"\n",
    "python-rglob": "#!/bin/sh\npython3 -c \"import pathlib; print(list(pathlib.Path('.').rglob('x')))\"\n",
    "grep-flag-later": "#!/bin/sh\ngrep -n x -r src\n",
    "ls-flag-later": "#!/bin/sh\nls -l -R src\n",
    "npm-run-build": "#!/bin/sh\ncd frontend && NODE_ENV=production npm run build\n",
    "eslint-from-node-modules": "#!/bin/sh\nnode_modules/.bin/eslint src\n",
    "copy-a-tree-with-cp": "#!/bin/sh\ncp -r src out\n",
    "cp-with-a-flag-group": "#!/bin/sh\ncp -RP src out\n",
    "cp-with-the-flag-later": "#!/bin/sh\ncp -f -a src out\n",
    "tar-flag-group-in-shell": "#!/bin/sh\ntar -czf out.tgz backend\n",
    "zip-with-a-flag-group": "#!/bin/sh\nzip -rq out.zip src\n",
    "npm-prefix-in-shell": "#!/bin/sh\nnpm --prefix frontend run build\n",
    "npm-in-an-if": "#!/bin/sh\nif npm run build; then echo ok; fi\n",
    "npm-in-a-group": "#!/bin/sh\n{ npm run lint; } || exit 1\n",
    "npx-with-options": "#!/bin/sh\nnpx --yes eslint src\n",
}
STILL = {
    "kwargs-and-an-exponent": (
        "HINT = 'run(**kwargs) returns 2 ** 8'\n"
        "def run(**kwargs):\n    return 2 ** 8\ndef test_x():\n    assert run(a=1) and HINT\n"),
    "markdown-bold": "TEXT = 'Press **Remember this** in its menu'\ndef test_x():\n    assert TEXT\n",
    "a-masked-iban": "MASK = 'NL** **** **** 4e5f'\ndef test_x():\n    assert MASK\n",
    "ast-walk": "import ast\ndef test_x():\n    assert list(ast.walk(ast.parse('x = 1')))\n",
    "bold-beside-a-process": (
        "import subprocess\nNOTE = 'press **\\n** to keep it'\n"
        "def test_x():\n    subprocess.run(['true'])\n    assert '**Done**' in '**Done**' and NOTE\n"),
    "bold-of-a-variable": (
        "import subprocess\nLABEL = 'Save'\n"
        "def test_x():\n    subprocess.run(['true'])\n    assert f'**{LABEL}**' and f'- {LABEL}: **{1}**'\n"),
    "a-jsdoc-writer": "LINES = ['/**', ' * Generated.', ' */']\ndef test_x():\n    assert '\\n'.join(LINES)\n",
    "a-counter-beside-a-listing": (
        "from pathlib import Path\n"
        "def test_x():\n    names, i = sorted(Path('.').glob('*.md')), 0\n    while i < len(names):\n"
        "        names[i].name\n        i += 1\n"),
    "a-flattener-beside-a-listing": (
        "from pathlib import Path\n"
        "def flat(node, out):\n    for v in node.values():\n"
        "        flat(v, out) if isinstance(v, dict) else out.append(v)\n    return out\n"
        "def test_x():\n    assert flat({'a': {'b': 1}}, []) and list(Path('.').glob('*.json')) is not None\n"),
    "a-graph-walk-beside-a-listing": (
        "from pathlib import Path\n"
        "def test_x():\n    needs, seen, todo = {'a': ['b']}, set(), ['a']\n    while todo:\n"
        "        job = todo.pop()\n        seen.add(job)\n        todo.extend(needs.get(job, []))\n"
        "    assert list(Path('.').glob('*.yml')) is not None\n"),
    "tool-names-as-data": (
        "import shutil\nPAIRS = (('a.test.ts', 'vitest'), ('b.py', 'uv'))\n"
        "def test_x():\n    assert all(shutil.which(t) or True for t in ('git', 'tar', 'cp', 'chmod', 'grep'))\n"),
    "git-through-a-wrapper-for-a-tag": (
        "import subprocess\ndef git(*args):\n    return subprocess.run(['git', *args], check=True)\n"
        "def test_x():\n    git('tag', '-l')\n"),
    "a-tool-in-a-sentence": (
        "import subprocess\nNOTE = 'Bumps [eslint](https://x) from 9 to 10, a vitest run'\n"
        "def test_x():\n    subprocess.run(['true'])\n    assert NOTE\n"),
}
JS_STILL = {
    "jsdoc": (
        '/**\n * Reads one file, **once**.\n */\nimport { readFileSync } from "node:fs";\n'
        'readFileSync("a.json", "utf8");\n'),
    "readdir-of-one-directory": 'import { readdirSync } from "node:fs";\nreaddirSync("locales");\n',
    "glob-of-one-literal": 'import { globSync } from "node:fs";\nglobSync("locales/*.json");\n',
    "starts-next-not-a-tool": (
        'import { spawn } from "node:child_process";\nconst { default: next } = await import("next");\n'
        "spawn(process.execPath, [import.meta.url]);\n"),
}
SH_STILL = {
    "a-tool-tested-for": '#!/bin/sh\nif [ -d "$D/node_modules/playwright" ]; then echo ok; fi\n',
    "a-tool-named-in-a-message": '#!/bin/sh\necho "run npm run build first" >&2\ngrep -c x a.txt\n',
}


def test_every_case_has_one_name() -> None:
    # The cases are dispatched by name; a name in two lists would run one case twice, the other never.
    names = [*WALKS, *JS_WALKS, *SH_WALKS, *STILL, *JS_STILL, *SH_STILL]
    assert len(names) == len(set(names))


def test_a_walk_is_a_recursive_listing_and_a_double_star_alone_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every case is one test file in one tree, each running its own script (or being the case), and
    # one selection over a docs change no word of them names: the walks are selected, the rest not.
    # (One tree and one selection for all of them; one per case was 115 items and 115 selections.)
    extra, file_of = {}, {}
    for i, name in enumerate([*WALKS, *JS_WALKS, *SH_WALKS, *STILL, *JS_STILL, *SH_STILL]):
        # The runner names the script, so a name the rule reads as a walk would pass on its own.
        assert not sel.TREE_TEXT.search(f"scripts/{name}.mjs scripts/{name}.sh"), name
        assert not sel.CMD_TREE.search(f"bash scripts/{name}.sh"), name
        test = f"tests/test_runs_{i}.py"
        file_of[name] = test
        if name in JS_WALKS or name in JS_STILL:
            extra[f"scripts/{name}.mjs"] = {**JS_WALKS, **JS_STILL}[name]
            extra[f"backend/{test}"] = _RUNS_SCRIPT.format(runner="node", name=f"{name}.mjs")
        elif name in SH_WALKS or name in SH_STILL:
            extra[f"scripts/{name}.sh"] = {**SH_WALKS, **SH_STILL}[name]
            extra[f"backend/{test}"] = _RUNS_SCRIPT.format(runner="bash", name=f"{name}.sh")
        else:
            extra[f"backend/{test}"] = {**WALKS, **STILL}[name]
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md"], extra)
    assert not got.full, got.reason
    picked = {name for name, test in file_of.items() if test in got.files}
    walks = {*WALKS, *JS_WALKS, *SH_WALKS}
    assert not walks - picked, ("missed walks", sorted(walks - picked))
    assert not picked - walks, ("not walks, selected", sorted(picked - walks))
    assert set(got.files) <= set(file_of.values()), got.files


@pytest.mark.parametrize("text", [
    "-" + "--\t-" * 12_500,        # options before a tool: `--` once read two ways per word
    "npm\t-" + "-!\t-" * 12_500,   # npm's options before its command, the same
])
def test_the_command_rule_reads_a_long_run_of_dashes_in_linear_time(text: str) -> None:
    # A dash read as either an option's first or second dash doubled the ways to try per word, so
    # a few dozen words took minutes (CodeQL's inefficient-regular-expression alert on #2418).
    for rule in (sel.CMD_TREE, sel.CMD_TREE_ARGS):
        start = time.perf_counter()
        assert not rule.search(text)
        assert time.perf_counter() - start < 1.0


def test_a_deleted_file_selects_the_tests_that_still_name_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["scripts/gone.py"], {
        "scripts/gone.py": "print(1)\n",
        "backend/tests/test_gone.py": (
            "import subprocess\n"
            "def test_x():\n    subprocess.run(['python3', 'scripts/gone.py'])\n"
        ),
    }, drop=("scripts/gone.py",))
    assert got.files == ("tests/test_gone.py",)


def test_a_deleted_app_module_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"], {
        "backend/tests/test_lonely.py": "from app.services.lonely import run\n",
    }, drop=("backend/app/services/lonely.py",))
    assert got.full


# -- rule 4b: what app.main's modules run at import runs under every test ---------------------------


@pytest.mark.parametrize(
    "before",
    [
        pytest.param("import logging\ndef run():\n    return 1\n", id="an-import"),
        pytest.param("def run():\n    return 1\nLIMIT = 3\n", id="a-constant"),
        pytest.param("def listen(f):\n    return f\n@listen\ndef run():\n    return 1\n",
                     id="a-decorator"),
        pytest.param("class A:\n    x = 1\ndef run():\n    return 1\n", id="a-class-body"),
        pytest.param(None, id="a-new-module"),
    ],
)
def test_a_change_to_what_a_module_of_app_main_runs_at_import_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str | None
) -> None:
    # reports.py now holds `def run(): return 1`; each base differs outside a function body.
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/reports.py"],
                base={"backend/app/services/reports.py": before})
    assert got.full
    assert "at import" in got.reason


@pytest.mark.parametrize(
    "before",
    [
        pytest.param("def run():\n    return 2\n", id="a-function-body"),
        pytest.param('def run():\n    """Says what it does."""\n    return 1\n', id="a-docstring"),
        pytest.param("# a comment\ndef run():\n\n    return 1\n", id="a-comment"),
    ],
)
def test_a_change_inside_a_function_keeps_the_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: str
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/reports.py"], {
        "backend/tests/test_api.py": "async def test_x(client):\n    pass\n",
    }, base={"backend/app/services/reports.py": before})
    assert not got.full, got.reason
    assert got.files == ("tests/test_api.py",)


def test_a_module_outside_app_main_keeps_its_selection_at_import_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # lonely.py is reached by its importers only: its import-time code runs only under them.
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"], {
        "backend/tests/test_lonely.py": "from app.services.lonely import run\n",
    }, base={"backend/app/services/lonely.py": "X = 1\n"})
    assert got.files == ("tests/test_lonely.py",)


def test_a_bare_import_of_a_backend_script_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    got = _pick(tmp_path, monkeypatch, ["backend/scripts/check_docs.py"], {
        "backend/scripts/check_docs.py": "def check():\n    return 1\n",
        "backend/tests/test_check_docs.py": "from check_docs import check\n",
    })
    assert got.files == ("tests/test_check_docs.py",)


def test_money_code_runs_every_test_that_reaches_any_money_module(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A change to fx runs the tests of money_agg too, and the mutation run's focused selection.
    extra = {
        "backend/tests/test_money_agg.py": "from app.services.money_agg import total\n",
        "backend/tests/test_money_focus.py": "def test_x():\n    assert True\n",
        "backend/tests/test_lonely.py": "from app.services.lonely import run\n",
    }
    got = _pick(tmp_path, monkeypatch, ["backend/app/services/fx.py"], extra)
    assert got.files == ("tests/test_money_agg.py", "tests/test_money_focus.py")
    # Code that is not money keeps its narrow selection.
    assert _pick(tmp_path, monkeypatch, ["backend/app/services/lonely.py"], extra).files == (
        "tests/test_lonely.py",)


# -- the shards ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("n", "shards"), [(0, 0), (1, 1), (320, 1), (321, 2), (5000, 4)])
def test_the_shard_count_follows_the_selection(n: int, shards: int) -> None:
    files = tuple(f"tests/test_{i}.py" for i in range(n))
    assert sel.shard_count(sel.Answer(False, "x", files)) == shards


def test_the_split_covers_the_selection_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {f"backend/tests/test_{i}.py": "" for i in range(9)}
    _repo(tmp_path, monkeypatch, extra)
    chosen = [f"tests/test_{i}.py" for i in range(7)]
    parts = [sel.split(3, k, json.dumps(chosen)) for k in (1, 2, 3)]
    assert sorted(f for part in parts for f in part) == sorted(chosen)
    # An empty list is the whole suite.
    whole = [f for k in (1, 2) for f in sel.split(2, k, "")]
    assert sorted(whole) == sel.suite_files()


@pytest.mark.parametrize(
    "files_json",
    ['["tests/test_nowhere.py"]', '["../../etc/passwd"]', "[]", '{"a": 1}'],
    ids=["unknown-file", "outside", "empty-list", "not-a-list"],
)
def test_the_split_refuses_a_list_that_is_not_the_suites(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files_json: str
) -> None:
    _repo(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        sel.split(1, 1, files_json)


def test_the_split_leaves_out_the_ci_tooling_files_the_scope_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tooling = ["tests/test_ci_scope.py", "tests/test_shard_tests.py"]
    extra = {f"backend/tests/test_{i}.py": "" for i in range(4)}
    _repo(tmp_path, monkeypatch, {**extra, **{f"backend/{t}": "" for t in tooling}})
    skip = json.dumps(tooling)
    whole = [f for k in (1, 2) for f in sel.split(2, k, "", skip)]
    assert sorted(whole) == sorted(set(sel.suite_files()) - set(tooling))
    assert sel.split(1, 1, json.dumps(["tests/test_0.py", tooling[0]]), skip) == ["tests/test_0.py"]
    # A skip that names a file outside the CI-tooling list, or outside the suite, or that leaves
    # nothing to run, fails the shard rather than runs less.
    for bad in ('["tests/test_0.py"]', '["tests/test_nowhere.py"]', '{"a": 1}'):
        with pytest.raises(ValueError):
            sel.split(1, 1, "", bad)
    with pytest.raises(ValueError):
        sel.split(1, 1, json.dumps(tooling), skip)


def test_the_split_refuses_a_shard_outside_the_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _repo(tmp_path, monkeypatch)
    for total, index in ((2, 3), (2, 0), (5, 1)):
        with pytest.raises(ValueError):
            sel.split(total, index, "")


# -- the working-tree mode (the Stop hook and scripts/run_changed_tests.py) ------------------------


def _git_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
              commits: tuple[dict[str, str], ...] = ({},)) -> None:
    """BASE committed (plus each dict as one more commit) in a real repository."""
    _repo(tmp_path, monkeypatch)
    for env in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(env, raising=False)

    def git(*args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=tmp_path,
                       check=True, capture_output=True)

    git("init", "-q")
    for files in commits:
        for path, text in files.items():
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(text, encoding="utf-8")
        git("add", "-A")
        git("commit", "-qm", "c", "--allow-empty")


def test_the_working_tree_mode_reads_staged_unstaged_and_untracked_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git_repo(tmp_path, monkeypatch)
    (tmp_path / "backend/app/services/reports.py").write_text("def run():\n    return 3\n")
    (tmp_path / "backend/app/services/lonely.py").write_text("def run():\n    return 4\n")
    subprocess.run(["git", "add", "backend/app/services/lonely.py"], cwd=tmp_path, check=True)
    # Untracked, and new: it counts as a test of the tree before anyone adds it.
    (tmp_path / "backend/tests/test_new.py").write_text("from app.services.lonely import run\n")
    assert sel.worktree_changes() == [
        "backend/app/services/lonely.py",
        "backend/app/services/reports.py",
        "backend/tests/test_new.py",
    ]
    got = sel.select_worktree()
    assert not got.full, got.reason
    assert got.files == ("tests/test_new.py",)


def test_the_working_tree_mode_compares_import_time_with_head_not_its_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # HEAD changed reports.py at import against HEAD^1; the working tree changes only a body.
    _git_repo(tmp_path, monkeypatch, ({}, {"backend/app/services/reports.py":
                                           "X = 2\ndef run():\n    return 1\n"}))
    (tmp_path / "backend/app/services/reports.py").write_text("X = 2\ndef run():\n    return 5\n")
    assert not sel.select_worktree().full
    (tmp_path / "backend/app/services/reports.py").write_text("X = 3\ndef run():\n    return 5\n")
    got = sel.select_worktree()
    assert got.full
    assert "at import" in got.reason


def test_the_working_tree_mode_sees_a_deleted_file_as_deleted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Gone from the tree, still in the diff: the base held it and the tree does not, as in a PR.
    _git_repo(tmp_path, monkeypatch, ({}, {"backend/tests/test_lonely.py":
                                           "from app.services.lonely import run\n"}))
    (tmp_path / "backend/app/services/lonely.py").unlink()
    assert sel.worktree_changes() == ["backend/app/services/lonely.py"]
    assert "backend/app/services/lonely.py" not in sel.worktree_files()
    assert sel.select_worktree().full


def test_the_working_tree_mode_measures_from_where_the_branch_left_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A change committed earlier in the turn is still a change: the base is the merge base with
    # origin/main, and HEAD only where there is no origin/main to ask.
    _git_repo(tmp_path, monkeypatch, ({}, {"backend/app/services/reports.py":
                                           "X = 2\ndef run():\n    return 1\n"}))
    assert sel.worktree_base() == "HEAD"
    subprocess.run(["git", "update-ref", "refs/remotes/origin/main", "HEAD~1"], cwd=tmp_path,
                   check=True)
    base = sel.worktree_base()
    first = subprocess.run(["git", "rev-parse", "HEAD~1"], cwd=tmp_path, check=True,
                           capture_output=True, text=True).stdout.strip()
    assert base == first
    assert sel.worktree_changes(base) == ["backend/app/services/reports.py"]
    assert sel.worktree_changes() == []
    got = sel.select_worktree(base)
    assert got.full
    assert "at import" in got.reason


@pytest.mark.parametrize("new", ["backend/tests/new_suite/test_a.py", "backend/tests/a_test.py"])
def test_a_nested_or_suffix_test_file_is_in_the_suites_list_and_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new: str
) -> None:
    # #2414: pytest collects it (`testpaths` is walked whole; `*_test.py` is its pattern too), so
    # the suite's list names it: the selection runs it, and the whole suite's split holds it.
    _git_repo(tmp_path, monkeypatch)
    (tmp_path / new).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / new).write_text("def test_a():\n    assert 1 == 2\n")
    rel = new.removeprefix("backend/")
    assert rel in sel.suite_files()
    got = sel.select_worktree()
    assert "outside the suite's list" not in got.reason
    assert rel in got.files, got.reason
    whole = [f for k in (1, 2) for f in sel.split(2, k, "")]
    assert sorted(whole) == sel.suite_files()
    assert sel.split(1, 1, json.dumps([rel])) == [rel]


def test_a_nested_or_suffix_test_file_already_on_main_is_in_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Merged earlier, untouched now: the change below selects the whole suite, and the whole
    # suite holds the file.
    _git_repo(tmp_path, monkeypatch, commits=({"backend/tests/a_test.py": "def test_a():\n    pass\n",
                                              "backend/tests/sub/test_b.py": "def test_b():\n    pass\n"},))
    (tmp_path / "backend/tests/conftest.py").write_text(CONFTEST + "\n# touched\n")
    got = sel.select_worktree()
    assert got.full, got.reason
    assert {"tests/a_test.py", "tests/sub/test_b.py"} <= set(got.files)


@pytest.mark.parametrize("new", ["backend/tests/new_suite/test_a.py", "backend/tests/a_test.py"])
def test_a_test_file_the_list_misses_still_runs_the_whole_suite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, new: str
) -> None:
    # The backstop: should the list ever drift from pytest's collection, a test file it does not
    # name makes every run the whole suite, so a red test in it cannot end a turn green.
    _git_repo(tmp_path, monkeypatch)
    (tmp_path / new).parent.mkdir(parents=True, exist_ok=True)
    (tmp_path / new).write_text("def test_a():\n    assert 1 == 2\n")
    rel = new.removeprefix("backend/")
    real = sel.suite_files
    monkeypatch.setattr(sel, "suite_files", lambda: [f for f in real() if f != rel])
    got = sel.select_worktree()
    assert got.full, got.reason
    assert new in got.reason
    assert "outside the suite's list" in got.reason


def test_a_helper_beside_the_tests_is_not_a_test_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _git_repo(tmp_path, monkeypatch)
    (tmp_path / "backend/tests/new_suite").mkdir(parents=True)
    (tmp_path / "backend/tests/new_suite/helpers.py").write_text("X = 1\n")
    assert "outside the suite's list" not in sel.select_worktree().reason


@pytest.mark.parametrize("case", ["no-repository", "clean-tree", "unparsable-untracked"])
def test_the_working_tree_mode_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    if case == "no-repository":
        _repo(tmp_path, monkeypatch)
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    else:
        _git_repo(tmp_path, monkeypatch)
    if case == "unparsable-untracked":
        (tmp_path / "scripts").mkdir()
        (tmp_path / "scripts/scratch.py").write_text("def broken(:\n")
    got = sel.select_worktree()
    assert got.full
    assert got.files == ("tests/test_plain.py",)
    assert {"no-repository": "could not be listed", "clean-tree": "the diff is empty",
            "unparsable-untracked": "does not parse"}[case] in got.reason


# -- families: the listing rule narrowed, fail-closed ---------------------------------------------

_WALKER = "from pathlib import Path\ndef test_x():\n    assert list(Path('..').rglob('x'))\n"


def _families(unreached: list[str], scanners: list[str]) -> str:
    return json.dumps({"families": {"walkers": {
        "tests": ["tests/test_walks.py"], "unreached": unreached,
        "scanners": {"tests/test_walks.py": scanners}}}})


def test_a_family_member_skips_the_listing_rule_only_for_its_unreached_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {"backend/tests/test_walks.py": _WALKER, "backend/tests/test_other_walker.py": _WALKER,
             "scripts/backend_test_families.json": _families(
                 ["docs/*"], ["backend/tests/test_walks.py"])}
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md"], extra)
    assert got.files == ("tests/test_other_walker.py",), got.reason
    assert "walkers skips the listing rule" in got.reason and "1 of 1 not selected" in got.reason
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md", "frontend/src/page.tsx"], extra)
    assert got.files == ("tests/test_other_walker.py", "tests/test_walks.py")
    assert "walkers runs (frontend/src/page.tsx is not on its unreached list)" in got.reason


def test_a_family_member_still_runs_by_the_other_rules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {"backend/tests/test_walks.py": _WALKER + "GUIDE = 'guide'\n",
             "scripts/backend_test_families.json": _families(
                 ["docs/*"], ["backend/tests/test_walks.py"])}
    assert _pick(tmp_path, monkeypatch, ["docs/guide.md"], extra).files == ("tests/test_walks.py",)


def test_a_member_that_lists_through_a_node_its_family_does_not_name_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    extra = {"backend/tests/test_walks.py": _WALKER,
             "scripts/backend_test_families.json": _families(["docs/*"], ["scripts/other.sh"])}
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md"], extra)
    assert got.files == ("tests/test_walks.py",)
    assert "a node their own entry does not name and run: tests/test_walks.py " \
           "(backend/tests/test_walks.py)" in got.reason


@pytest.mark.parametrize("text", [
    None, "{", '{"families": {"w": {"tests": [], "unreached": ["docs/*"], "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"w": {"tests": ["tests/test_walks.py"], "unreached": "docs/*", "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"w": {"tests": ["test_walks.py"], "unreached": ["docs/*"], "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"a": {"tests": ["tests/test_walks.py"], "unreached": ["docs/*"], "scanners": {"tests/test_walks.py": ["x"]}},'
    ' "b": {"tests": ["tests/test_walks.py"], "unreached": ["docs/*"], "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"w": {"tests": ["tests/test_walks.py"], "unreached": ["*"], "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"w": {"tests": ["tests/test_walks.py"], "unreached": ["scripts/*"], "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"w": {"tests": ["tests/test_walks.py"], "unreached": ["*.toml"],'
    ' "scanners": {"tests/test_walks.py": ["x"]}}}}',
    '{"families": {"w": {"tests": ["tests/test_walks.py"], "unreached": ["docs/*"],'
    ' "scanners": {"tests/test_other.py": ["x"]}}}}',
], ids=["missing", "unparsed", "no-tests", "not-a-list", "not-a-test", "twice", "everything", "scripts",
        "a-full-file", "not-per-member"])
def test_a_families_file_that_does_not_load_narrows_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str | None
) -> None:
    extra = {"backend/tests/test_walks.py": _WALKER}
    if text is not None:
        extra["scripts/backend_test_families.json"] = text
    got = _pick(tmp_path, monkeypatch, ["docs/guide.md"], extra)
    assert got.files == ("tests/test_walks.py",)
    assert "families not used" in got.reason


def test_the_families_file_is_on_the_always_full_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _pick(tmp_path, monkeypatch, ["scripts/backend_test_families.json"]).full


def _family_tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A member of the walkers family and a walker that is no member, committed."""
    (tmp_path / "scripts").mkdir()
    _git_repo(tmp_path, monkeypatch, ({}, {
        "backend/tests/test_walks.py": _WALKER, "backend/tests/test_other_walker.py": _WALKER,
        "scripts/backend_test_families.json": _families(["docs/*"], ["backend/tests/test_walks.py"]),
    }))


def test_the_working_tree_mode_leaves_a_family_out_of_a_change_on_its_unreached_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _family_tree(tmp_path, monkeypatch)
    (tmp_path / "docs/guide.md").write_text("# guide, again\n")
    got = sel.select_worktree()
    assert got.files == ("tests/test_other_walker.py",), got.reason
    assert "walkers skips the listing rule" in got.reason


def test_the_working_tree_mode_selects_a_family_for_a_change_that_reaches_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _family_tree(tmp_path, monkeypatch)
    (tmp_path / "docs/guide.md").write_text("# guide, again\n")
    (tmp_path / "frontend/src/page.tsx").write_text("export default 2\n")
    got = sel.select_worktree()
    assert got.files == ("tests/test_other_walker.py", "tests/test_walks.py"), got.reason
    assert "walkers runs (frontend/src/page.tsx is not on its unreached list)" in got.reason


def test_the_working_tree_mode_runs_everything_for_a_change_to_the_families(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _family_tree(tmp_path, monkeypatch)
    (tmp_path / "scripts/backend_test_families.json").write_text(
        _families(["docs/*", "frontend/*"], ["backend/tests/test_walks.py"]))
    got = sel.select_worktree()
    assert got.full, got.reason
    assert "scripts/backend_test_families.json" in got.reason


# -- the real tree ---------------------------------------------------------------------------------


# ONE READ OF THE REAL TREE. The selector's view of the tree (`sel.Repo`) reads and parses every
# tracked file, ~8 s of CPU, and each real-tree check below used to build its own (six, ~160 s of
# CPU in all). They now run in one test, test_on_the_real_tree, that hands every one of them the same
# view: a module fixture would be built again on each pytest-xdist worker. Each check still runs and
# reports on its own, so one failing hides no other.


def _tracked() -> list[str]:
    return [t for t in sel._git("ls-files", "-z").split("\0") if t]


def _check_a_frontend_change_selects_part_of_the_suite() -> None:
    frontend_only = sel.select(["frontend/src/components/dashboard/net-worth-card.tsx"])
    assert not frontend_only.full, frontend_only.reason
    assert 0 < len(frontend_only.files) < len(sel.suite_files())
    # This file walks the tree with `git ls-files`: it runs on every change.
    assert "tests/test_public_tree_rules.py" in frontend_only.files


def _check_a_workflow_change_selects_every_test_that_reads_github() -> None:
    workflow_only = sel.select([".github/workflows/api-fuzz.yml"])
    # The map cannot rot: a test file that spells `.github` is a reader, and every reader runs
    # for every placed `.github/` path. A test added later that reads one is selected by this
    # same rule, and fails here if the rule ever stops selecting it.
    assert not workflow_only.full, workflow_only.reason
    # A reader spells it in a string; a docstring or a comment that names a workflow reads nothing.
    readers = {
        f"tests/{p.name}" for p in (REPO / "backend" / "tests").glob("test_*.py")
        if sel.GITHUB_TEXT in sel._strings(ast.parse(p.read_text(encoding="utf-8")))
    }
    assert readers, "no test reads .github/: the scan below proves nothing"
    assert readers <= set(workflow_only.files), sorted(readers - set(workflow_only.files))
    assert len(workflow_only.files) < len(sel.suite_files())


def test_on_the_real_tree_every_github_entry_is_placed_or_full() -> None:
    # A new top-level entry under .github/ is FULL until GITHUB_PLACED or the full list names it.
    tracked = sel._git("ls-files", "-z", ".github").split("\0")
    unplaced = [p for p in tracked if p and not p.startswith(sel.GITHUB_PLACED + sel.GITHUB_FULL_PREFIXES)]
    assert unplaced == []


def test_on_the_real_tree_the_money_selection_is_read_from_pyproject() -> None:
    modules, tests = sel.money_paths()
    assert modules >= sel.MONEY_MODULES_FLOOR
    assert "tests/test_money_agg.py" in tests


def _check_every_family_names_its_tests_and_their_listing_nodes() -> None:
    """A test that runs alembic, the installer or the CI selection tools is a member of its family
    or excluded with a reason; a member that reaches a listing node its family does not name
    would run on every change, so the family names it (the reason names any that does not)."""
    data = json.loads(sel.FAMILIES.read_text(encoding="utf-8"))["families"]
    suite = set(sel.suite_files())
    every = sel.member_listers([t for fam in data.values() for t in fam["tests"] if t in suite])
    for name, fam in data.items():
        detector = re.compile(fam["detector"])
        listed = set(fam["tests"]) | set(fam["excluded"])
        assert listed <= suite, (name, "gone from the suite", sorted(listed - suite))
        found = {t for t in suite
                 if detector.search((sel.ROOT / "backend" / t).read_text(encoding="utf-8"))}
        assert found <= listed, (name, "add to tests or excluded", sorted(found - listed))
        assert set(fam["tests"]) <= found, (name, "not the family's", sorted(set(fam["tests"]) - found))
        for t in fam["tests"]:
            # Exactly, per member: a node it is allowed but does not reach would let a new reach
            # pass unseen.
            assert every[t], (name, t, "lists nothing")
            assert every[t] == set(fam["scanners"][t]), (
                name, t, "add", sorted(every[t] - set(fam["scanners"][t])),
                "drop", sorted(set(fam["scanners"][t]) - every[t]))
    got = sel.select(["docs/README.md"])
    assert not got.full, got.reason
    assert "does not name" not in got.reason and "families not used" not in got.reason, got.reason
    assert all(f"{name} skips the listing rule" in got.reason for name in data), got.reason


def _check_the_working_tree_mode_narrows_each_family_only_where_it_may() -> None:
    """The fast test mode (`select_worktree`) with the real `backend_test_families.json`: a change on
    every family's unreached paths leaves members out, a change off those paths (one a listing
    reaches) selects them again, and a change to the families file itself runs everything (#2413's
    review, N2)."""
    data = json.loads(sel.FAMILIES.read_text(encoding="utf-8"))["families"]
    reaching = "frontend/lib/demo-env.mjs"  # read by listings, on no family's unreached list
    docs = sel.select_worktree("HEAD", ["docs/README.md"])
    reached = sel.select_worktree("HEAD", [reaching])
    assert not docs.full and not reached.full, (docs.reason, reached.reason)
    for name, fam in data.items():
        assert f"{name} skips the listing rule" in docs.reason, (name, docs.reason)
        assert f"{name} runs ({reaching} is not on its unreached list)" in reached.reason, (name, reached.reason)
        left_in = set(fam["tests"]) & set(docs.files)
        back = set(fam["tests"]) & set(reached.files)
        # Strictly more: the docs change left a member out that the reaching change runs.
        assert left_in < back, (name, "left in on docs", sorted(left_in), "run on a reach", sorted(back))
    whole = sel.select_worktree("HEAD", ["scripts/backend_test_families.json"])
    assert whole.full and "scripts/backend_test_families.json" in whole.reason, whole.reason


# THE SCANNER LIST KEPT HONEST (#2410). Every shape of walk today's tree holds, one file each, and two
# sweeps with crude patterns of their own (not the selector's, and not exhaustive): a walk the rule
# stops seeing fails here, by name, and so does a new file the crude sweep flags that the rule does
# not call a walk, until it is a walk or NOT_WALKERS says why it is none.
KNOWN_WALKERS = (
    "install.sh",  # find, git ls-tree
    "scripts/apply_update.sh",  # git ls-tree
    "scripts/check_public_tree.py",  # git ls-files
    "scripts/check_no_ai_attribution.py",  # git grep, as a list
    "backend/tests/test_install_hashes_the_bytes_as_they_lie.py",  # git archive
    "backend/tests/test_systemd_hardening.py",  # copytree
    "backend/scripts/check_api_docs.py",  # rglob
    "backend/tests/conftest.py",  # os.walk
    "frontend/next.config.js",  # a `${dir}/**` glob
    "frontend/scripts/check-amount-sign.mjs",  # readdir that descends
    "frontend/scripts/check-eslint-deferrals.mjs",  # ESLint over src
    "landing/scripts/prerender.mjs",  # a Vite server
    "scripts/pack_release_artefact.sh",  # npm run build
    "scripts/e2e_local.sh",  # Playwright
    "scripts/run_changed_tests.py",  # vitest by its path
)


def _swept(path: str, text: str) -> set[str]:
    """How the file walks, read without the selector's own patterns."""
    found: set[str] = set()
    if path.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            return found
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                f = n.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                owner = getattr(getattr(f, "value", None), "id", "")
                if name in ("rglob", "copytree") or (name in ("walk", "fwalk") and owner == "os"):
                    found.add(name)
                if name in ("glob", "iglob") and n.args and (
                        not isinstance(n.args[0], ast.Constant) or "**" in str(n.args[0].value)):
                    found.add("glob ** or a pattern that is not a literal")
            if isinstance(n, (ast.List, ast.Tuple)):
                words = {e.value for e in n.elts if isinstance(e, ast.Constant)}
                if "git" in words and words & {"ls-files", "ls-tree", "grep", "archive"}:
                    found.add("git")
    elif path.endswith((".mjs", ".js", ".cjs")):
        if "readdir" in text and re.search(r"isDirectory|withFileTypes", text):
            found.add("readdir")
        if "ls-files" in text:
            found.add("ls-files")
        if re.search(r"\b(?:glob|globSync|globby|fg)(?:\.sync)?\(\s*(?:[^\"'\s]|[\"'][^\"'\n]*\*\*)", text):
            found.add("glob")
        if re.search(r"recursive:\s*true", text):
            found.add("recursive")
    elif re.search(r"^[^#\n]*(?:\bfind\s+[\"'$./]|\bgit\b.*\bls-(?:files|tree)\b|shopt\s+-s\s+globstar"
                   r"|\bgrep\b[^\n|;&]*\s-\w*r|\bls\b[^\n|;&]*\s-\w*R)", text, re.M):
        found.add("find, git, globstar, grep -r or ls -R")
    return found


def _check_every_walk_is_a_recursive_listing() -> None:
    every = _tracked()
    repo = sel.Repo(every)  # a node's walk is its own text's: the whole tree's view judges it alike
    tracked = [t for t in every if t.endswith(sel.CODE_SUFFIXES) and not t.startswith("backend/app/")]
    swept = {p: how for p in tracked if p in repo.nodes
             and (how := _swept(p, (sel.ROOT / p).read_text(encoding="utf-8", errors="replace")))}
    assert len(swept) > 100, "the sweep went blind"
    missed = {p: sorted(how) for p, how in swept.items() if not repo.nodes[p].scans_tree}
    assert not (gone := [p for p in KNOWN_WALKERS if p not in repo.nodes]), f"renamed or deleted: {gone}"
    missed.update({p: ["known"] for p in KNOWN_WALKERS if not repo.nodes[p].scans_tree})
    assert not missed, missed


# What the crude sweep below flags and the rule rightly calls no walk, each with its reason. An entry
# whose file is gone or no longer flagged fails too, so the list never outlives its cause.
NOT_WALKERS = {
    ".claude/hooks/fast_test_gate.py": "names vitest as a failure label; the walk is run_changed_tests.py's",
    "backend/scripts/build_country_table.py": "writes a JSDoc `/**` into the file it generates",
    "backend/tests/test_help_passages_match_the_code.py": "a flat `*.md` glob over two named folders",
    "backend/tests/test_install_asks_the_named_bundle_first.py": "lists the PATH's folders for commands to link; reads no tree",
    "backend/tests/test_install_keeps_the_update_channel.py": "asserts the log of a stub `npm` that only records its calls",
    "backend/tests/test_install_records_the_prebuilt_route.py": "asserts the log of a stub `npm` that only records its calls",
    "backend/tests/test_landing_only_where_it_is_served.py": "a stub function that echoes `playwright`",
    "backend/tests/test_mutmut_shard.py": (
        "asserts the text of the workflow's `tar` steps; the only process-like call is `exec_module`,"
        " which loads scripts/mutmut_shard.py"),
    "backend/tests/test_pr_closes_exempt_authors.py": "a Dependabot body that names ESLint",
    "backend/tests/test_update_recorded_bundle_without_gh.py": "asserts the log of a stub `npm` that only records its calls",
    "backend/tests/test_update_follows_the_prebuilt_route.py": "a stub function that echoes `playwright`",
    "scripts/check_delivery.py": "a flat `*.svg` glob per named folder",
    "scripts/install_pdf_renderer_deps.sh": (
        "tests for a `node_modules/playwright` directory and starts its `cli.js install chromium`, which"
        " downloads a browser and reads no source tree"),
}
_CRUDE_COMMENT = re.compile(r"^\s*(?:#|//).*$", re.M)
_CRUDE_JSDOC = re.compile(r"^\s*(?:\*(?!\*)|/\*\*).*$", re.M)  # not Python's: `*ROOT.glob(...)` is code
# A `**` with a reason not to be a glob: bold, `**kwargs`, a power, a JSDoc opener, a rule of stars.
_CRUDE_NO_GLOB = re.compile(
    r"\*{3,}|(?<!/)\*\*(?=[\w{(\[])|(?<=[\w.!?:;,)\]`}])\*\*(?!/)|\s\*\*\s|(?<![\w.])/\*\*(?=\s)|\*\*=")
_CRUDE_LISTER = re.compile(r"(?:listdir|scandir|iterdir|readdir\w*|opendir\w*|\.glob|glob\.i?glob|globSync)\(")
_CRUDE_TOOL = re.compile(
    r"(?:^\s*|[\"'`(\[;|&{!]\s*|\$\(\s*|\b(?:npx|exec|if|while|until|then|do|xargs|env|sudo)\s+(?:-\S+\s+)*)"
    r"(?:\S*/)?(?:(?:rg|du|rsync|eslint|tsc|vite|vitest|playwright|prettier|knip|next\s+(?:build|lint|dev))(?![\w.-])"
    r"|tar\s+-?\w*c|cp(?:[ \t]+-\S+)*[ \t]+-\w*[rRa]|zip(?:[ \t]+-\S+)*[ \t]+-\w*r"
    r"|npm(?:[ \t]+\S+)*?[ \t]+(?:run|test)\b)"
    r"|\[\s*[\"'](?:grep|ls|cp|tar|zip)[\"'][^\]]*[\"']-\w*[rRac]", re.M)
_CRUDE_SPAWN = re.compile(r"subprocess|spawn|exec\w*\(|create_subprocess|os\.system")


def _crude(path: str, text: str) -> set[str]:
    """A `**` with no reason to be prose, a loop that lists, a tool that reads a tree started from a
    shell or a process: line by line, docstrings and comments left out."""
    if path.endswith(".py"):
        lines = text.split("\n")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = ast.Module(body=[], type_ignores=[])
        for n in ast.walk(tree):
            body = getattr(n, "body", None)
            if (isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body
                    and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                for i in range(body[0].lineno - 1, body[0].end_lineno or body[0].lineno):
                    lines[i] = ""
        text = "\n".join(lines)
    text = _CRUDE_COMMENT.sub("", text)
    lines = (text if path.endswith(".py") else _CRUDE_JSDOC.sub("", text)).split("\n")
    found: set[str] = set()
    if any("**" in _CRUDE_NO_GLOB.sub("", line) for line in lines):
        found.add("**")
    for i, line in enumerate(lines):
        if (m := re.match(r"(\s*)(?:while|for)\b", line)) is None:
            continue
        for inner in lines[i + 1:i + 26]:
            if inner.strip() and len(inner) - len(inner.lstrip()) <= len(m.group(1)):
                break
            if _CRUDE_LISTER.search(inner):
                found.add("a loop that lists")
    body = "\n".join(lines)
    if (path.endswith((".sh", ".bash")) or _CRUDE_SPAWN.search(body)) and _CRUDE_TOOL.search(body):
        found.add("a tool that reads a tree")
    return found


def _check_a_crude_walk_is_a_walk_or_says_why_not() -> None:
    every = _tracked()
    repo = sel.Repo(every)
    tracked = [t for t in every if t.endswith(sel.CODE_SUFFIXES) and not t.startswith("backend/app/")]
    flagged = {p: sorted(how) for p in tracked if p in repo.nodes
               and (how := _crude(p, (sel.ROOT / p).read_text(encoding="utf-8", errors="replace")))}
    kinds = {k: sum(k in how for how in flagged.values()) for k in ("**", "a loop that lists", "a tool that reads a tree")}
    # Per kind, so one going blind shows (today about 26, 6 and 44).
    assert kinds["**"] > 15 and kinds["a loop that lists"] > 2 and kinds["a tool that reads a tree"] > 25, kinds
    unexplained = {p: how for p, how in flagged.items() if not repo.nodes[p].scans_tree and p not in NOT_WALKERS}
    assert not unexplained, unexplained
    stale = sorted(p for p in NOT_WALKERS if p not in flagged or repo.nodes[p].scans_tree)
    assert not stale, f"no longer flagged, or now a walk: drop from NOT_WALKERS: {stale}"


REAL_TREE_CHECKS = (
    _check_a_frontend_change_selects_part_of_the_suite,
    _check_a_workflow_change_selects_every_test_that_reads_github,
    _check_every_family_names_its_tests_and_their_listing_nodes,
    _check_the_working_tree_mode_narrows_each_family_only_where_it_may,
    _check_every_walk_is_a_recursive_listing,
    _check_a_crude_walk_is_a_walk_or_says_why_not,
)


def test_on_the_real_tree(monkeypatch: pytest.MonkeyPatch) -> None:
    built: dict[tuple[str, ...], sel.Repo] = {}
    real = sel.Repo

    def shared(files: Iterable[str]) -> sel.Repo:
        # The same set of paths is the same view: the CI selection and the working-tree mode list
        # the tree apart (`ls-files`, and on disk), and on a clean checkout they agree.
        key = tuple(sorted(set(files)))
        if key not in built:
            built[key] = real(key)
        return built[key]

    monkeypatch.setattr(sel, "Repo", shared)
    failures = []
    for check in REAL_TREE_CHECKS:
        try:
            check()
        except AssertionError as exc:
            failures.append(f"{check.__name__}: {exc}")
    assert not failures, "\n\n".join(failures)
    # One view, or two when the working tree holds an untracked or a deleted file.
    assert 1 <= len(built) <= 2, len(built)
