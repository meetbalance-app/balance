"""Docs and the build that said something other than the code does (#2121).

4 · THE ENVELOPE BOARD'S UNGROUPED ROWS. The rules doc said an envelope with no group draws no
    group row, filed as a question; the question was answered with a rest bin, *Without a group*,
    which `budgets-list.tsx` draws last.
5 · THE RESTORE DRILL'S SWITCH. The scripts index and the settings reference said the drill runs
    every `BACKUP_DRILL_INTERVAL_DAYS`; `main.py` stands it down with the daily local copy when
    AUTO_BACKUP_ENABLED is off.
6 · NEXT.JS TELEMETRY IN THE BUILDS (#1961 did the box and the release). `next build` reports
    usage to Vercel unless NEXT_TELEMETRY_DISABLED is set, and the CI workflows, `make rebuild`,
    `make frontend-gate` and the preflight's own build ran it without.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _paragraph(path: Path, needle: str) -> str:
    """The blank-line-separated block of `path` that holds `needle`."""
    blocks = re.split(r"\n\s*\n", path.read_text(encoding="utf-8"))
    found = [block for block in blocks if needle in block]
    assert len(found) == 1, f"{needle!r} in {len(found)} blocks of {path.name}"
    return found[0]


def test_the_rules_doc_names_the_rest_bin_for_an_envelope_with_no_group() -> None:
    rest_bin = json.loads((REPO / "frontend/src/lib/i18n/messages/en.json").read_text(encoding="utf-8"))[
        "budgets"
    ]["list"]["noGroup"]
    paragraph = _paragraph(REPO / "docs/rules/dashboard-and-features.md", "Groups are the category's `parent_id`")
    assert "draws no group row" not in paragraph
    assert f"*{rest_bin}*" in paragraph
    assert "rest bin" in paragraph


def _row(path: Path, first_cell: str) -> str:
    rows = [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith(f"| `{first_cell}` |")]
    assert len(rows) == 1, f"{first_cell} in {len(rows)} rows of {path.name}"
    return rows[0]


def test_the_scripts_index_says_the_drill_stands_down_without_the_daily_backup() -> None:
    assert "AUTO_BACKUP_ENABLED" in _row(REPO / "docs/scripts.md", "restore_drill.py")


def test_the_settings_reference_ties_the_drill_to_the_daily_backup() -> None:
    reference = REPO / "docs/self-hosting/configuration.md"
    assert "AUTO_BACKUP_ENABLED" in _row(reference, "BACKUP_DRILL_INTERVAL_DAYS")
    assert "restore drill" in _row(reference, "AUTO_BACKUP_ENABLED")


_BUILDS = re.compile(r"\bnext build\b|\bnpm run build\b")


_OFF = 'NEXT_TELEMETRY_DISABLED: "1"'


def _top_level_env(lines: list[str]) -> str:
    """The workflow's own `env:` block, which every job and step inherits."""
    if "env:" not in lines:
        return ""
    start = lines.index("env:") + 1
    end = next((n for n in range(start, len(lines)) if lines[n] and not lines[n][0].isspace()), len(lines))
    return "\n".join(lines[start:end])


def test_every_workflow_build_runs_with_telemetry_off() -> None:
    building, telemetry_on = set(), []
    for path in sorted((REPO / ".github/workflows").glob("*.y*ml")):
        lines = path.read_text(encoding="utf-8").splitlines()
        inherited = _OFF in _top_level_env(lines)
        for n, line in enumerate(lines):
            if not _BUILDS.search(line) or line.lstrip().startswith("#"):
                continue
            building.add(path.name)
            # Otherwise the step's own env: the lines since the step began.
            step = next(m for m in range(n, -1, -1) if lines[m].lstrip().startswith("- "))
            if not inherited and not any(_OFF in above for above in lines[step:n]):
                telemetry_on.append(f"{path.name}:{n + 1}: {line.strip()}")
    assert telemetry_on == []
    # The workflows that build today, so a scan that silently finds nothing fails.
    assert {"ci.yml", "zap-baseline.yml", "build-ceiling.yml", "release.yml"} <= building


def test_make_and_the_preflight_build_with_telemetry_off() -> None:
    makefile = (REPO / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^export NEXT_TELEMETRY_DISABLED := 1$", makefile, re.M)
    assert re.search(r"^rebuild:.*\n\t.*npm run build", makefile, re.M)
    preflight = (REPO / "scripts/release_preflight.sh").read_text(encoding="utf-8").splitlines()
    builds = [n for n, line in enumerate(preflight) if _BUILDS.search(line) and not line.lstrip().startswith("#")]
    assert builds, "the preflight builds nothing any more"
    assert "export NEXT_TELEMETRY_DISABLED=1" in preflight[: builds[0]]
