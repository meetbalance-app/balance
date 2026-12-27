"""Every `uv sync` in the Makefile installs the backend's dev tools (#1810).

CONTRIBUTING's "Start here" runs `make setup-backend` and then ruff, mypy and pytest. Those live in
the `dev` extra of `backend/pyproject.toml`, and a `uv sync` without `--extra dev` removes them from
the venv (docs/rules/config-and-conventions.md, "After any deploy, put the backend dev tools
back"), so the very next command a new contributor ran failed with "Failed to spawn: ruff".
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MAKEFILE = ROOT / "Makefile"


def _syncs_without_dev(text: str) -> list[str]:
    """The `uv sync` commands in `text` that do not install the `dev` extra, whitespace collapsed."""
    joined = text.replace("\\\n", " ")
    syncs = re.findall(r"uv sync\b[^;&|\n]*", joined)
    bare = [sync for sync in syncs if not re.search(r"--extra[ =]dev\b|--all-extras\b", sync)]
    return [" ".join(sync.split()) for sync in bare]


def test_every_uv_sync_in_the_makefile_installs_the_dev_tools() -> None:
    text = MAKEFILE.read_text(encoding="utf-8")
    assert "uv sync" in text
    assert _syncs_without_dev(text) == []


def test_the_dev_extra_holds_the_tools_the_guide_runs_next() -> None:
    # The rule above matters only because these three are in the extra and not in the main list.
    pyproject = (ROOT / "backend" / "pyproject.toml").read_text(encoding="utf-8")
    project = tomllib.loads(pyproject)["project"]

    def names(requirements: list[str]) -> set[str]:
        return {re.split(r"[<>=!~\[ ;]", req, maxsplit=1)[0].lower() for req in requirements}

    assert {"ruff", "mypy", "pytest"} <= names(project["optional-dependencies"]["dev"])
    assert not {"ruff", "mypy", "pytest"} & names(project["dependencies"])


def test_the_reader_sees_a_sync_without_the_dev_extra() -> None:
    # The first check can only pass because the reader finds a bare sync when there is one: the
    # second recipe line continues onto a third and still names no extra.
    text = (
        "a:\n\tcd backend && uv sync --frozen --extra dev\n"
        "b:\n\tcd backend && uv sync \\\n\t\t--frozen && uv run alembic upgrade head\n"
    )
    assert _syncs_without_dev(text) == ["uv sync --frozen"]
