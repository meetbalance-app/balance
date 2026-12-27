"""`knip --production` is a gate, and what it lets through is a list with reasons (#1560).

`npm run knip` counts a test as a user, so an export or a file that only a test reaches passes it;
`npm run knip:production` leaves the tests out. Knip does not run inside this suite, so this holds
what a hand can break around it: the run is a preflight stage, it measures `src/`, a file-wide
exemption is only for a path where marking the seam at its export needs the owner's approval, and
every seam marked at its export says why.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
CONFIG = FRONTEND / "knip.production.jsonc"

sys.path.insert(0, str(REPO / ".claude" / "hooks"))

from guard_protected_paths import _RULES  # noqa: E402 — the hooks directory goes on the path first


def _config() -> dict[str, Any]:
    """The production config. Its comments are whole `//` lines, the one thing JSON lacks."""
    lines = CONFIG.read_text(encoding="utf-8").splitlines()
    return json.loads("\n".join(line for line in lines if not line.lstrip().startswith("//")))


def test_the_production_run_is_a_script_and_a_preflight_stage() -> None:
    scripts = json.loads((FRONTEND / "package.json").read_text(encoding="utf-8"))["scripts"]
    command = scripts["knip:production"].split()
    assert command[0] == "knip"
    assert "--production" in command
    assert command[command.index("--config") + 1] == CONFIG.name
    preflight = (REPO / "scripts" / "release_preflight.sh").read_text(encoding="utf-8")
    stage = r"^\s*run_stage \"[^\"]+\" bash -c 'cd frontend && npm run knip:production'$"
    assert re.search(stage, preflight, re.MULTILINE)


def test_it_measures_src_and_leaves_out_only_what_exists() -> None:
    measured, *left_out = _config()["project"]
    assert measured.startswith("src/**/*.") and measured.endswith("!")
    for pattern in left_out:
        # `!…!` negates in production mode only, so the default run never sees it.
        assert pattern.startswith("!") and pattern.endswith("!"), pattern
        assert (FRONTEND / pattern.strip("!").removesuffix("/**")).exists(), pattern


def test_a_file_wide_exemption_is_only_for_a_guarded_path() -> None:
    for path, kinds in _config().get("ignoreIssues", {}).items():
        assert (FRONTEND / path).is_file(), path
        assert kinds == ["exports"], path
        assert any(rule.search(f"frontend/{path}") for _, rule in _RULES), (
            f"{path} is not a guarded path: mark its seam with `@internal` at the export instead"
        )


def test_every_seam_marked_at_its_export_says_why() -> None:
    bare = [
        f"{source.relative_to(REPO)}:{number}"
        for source in sorted((FRONTEND / "src").rglob("*"))
        if source.suffix in {".ts", ".tsx"}
        for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1)
        if (tag := re.search(r"@internal\b(.*)", line))
        and len(re.findall(r"[A-Za-z]{2,}", tag.group(1))) < 3
    ]
    assert not bare, "an `@internal` seam carries its reason on the same line: " + ", ".join(bare)
