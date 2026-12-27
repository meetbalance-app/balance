"""The landing has a dead-code gate: the frontend's pinned knip reads it (#1560).

The landing carries no knip of its own, and adding one would be a new dependency; the frontend's
is the same tool at the same pin, pointed at `landing/`. Knip does not run inside this suite, so
this holds what a hand can break around it: the run is a frontend script that the preflight and
the landing's CI job both run, every page's script is an entry, and a dependency the run is told
to overlook carries its reason on the line above.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
LANDING = REPO / "landing"
CONFIG = LANDING / "knip.jsonc"
_PAGE_SCRIPT = re.compile(r'<script type="module" src="/(src/[^"]+)"')


def _config() -> dict[str, Any]:
    """The landing's config. Its comments are whole `//` lines, the one thing JSON lacks."""
    lines = CONFIG.read_text(encoding="utf-8").splitlines()
    return json.loads("\n".join(line for line in lines if not line.lstrip().startswith("//")))


def test_the_run_is_a_frontend_script_a_preflight_stage_and_a_ci_step() -> None:
    scripts = json.loads((REPO / "frontend" / "package.json").read_text(encoding="utf-8"))["scripts"]
    command = scripts["knip:landing"].split()
    assert command[0] == "knip"
    assert command[command.index("--directory") + 1] == "../landing"
    preflight = (REPO / "scripts" / "release_preflight.sh").read_text(encoding="utf-8")
    stage = r"^\s*run_stage \"[^\"]+\" bash -c 'cd frontend && npm run knip:landing'$"
    assert re.search(stage, preflight, re.MULTILINE)
    # The landing's job, which installs both packages: knip loads the landing's vite config.
    ci = (REPO / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    landing_job = ci.split("\n  landing:\n", 1)[1].split("\n  # ", 1)[0]
    assert "npm run knip:landing" in landing_job


def test_every_page_script_is_an_entry() -> None:
    # Knip's vite plugin reads the root index.html itself; every other page is named in the config.
    root = set(_PAGE_SCRIPT.findall((LANDING / "index.html").read_text(encoding="utf-8")))
    pages = {
        match
        for page in LANDING.rglob("index.html")
        if not {"node_modules", "dist"} & set(page.relative_to(LANDING).parts)
        for match in _PAGE_SCRIPT.findall(page.read_text(encoding="utf-8"))
    }
    assert root and pages > root, "no page script found: the pattern above no longer matches the pages"
    assert pages - root == set(_config()["entry"])


def test_a_dependency_left_out_says_why() -> None:
    lines = CONFIG.read_text(encoding="utf-8").splitlines()
    for name in _config().get("ignoreDependencies", []):
        at = next(i for i, line in enumerate(lines) if f'"{name}"' in line)
        assert lines[at - 1].lstrip().startswith("//"), f"{name} is left out without a reason above it"
