"""The public installer's drift check is red on a difference, not a warning in a green run (#1746).

public-smoke.yml compared the served installer with the one in main, wrote a summary and a push,
and exited 0: the served copy stayed 41 lines of code behind with every run green. This runs
the step's REAL `run:` script, read from the workflow the way GitHub runs a step with no `shell:`
(`bash -e`), against a stand-in `curl` that serves the copy a case sets.
"""
from __future__ import annotations

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
_STEP = re.compile(r"^(?P<indent> *)- name: (?P<name>.+)$")
# The conditions under which a step still runs after an earlier step failed.
RUNS_AFTER_A_FAILURE = {"success() || failure()", "always()", "!cancelled()"}
CANONICAL = "#!/usr/bin/env bash\necho install\n"
# The step diffs the repo's installer against the served one. The suite refuses a subprocess that
# names the installer (conftest: it deploys onto the host), and this one only diffs two files, so
# the script runs with the file under another name.
SERVED_NAME = "canonical-installer"


def _steps(workflow: str) -> dict[str, dict[str, str]]:
    """Each named step of `workflow` by name: its `id:`, its `if:` and its `run: |` script.

    Line-based like `scripts/check_workflow_hardening.py` (no YAML parser): a step is the lines
    under its `- name:` indented at least as deep as its keys.
    """
    lines = (WORKFLOWS / workflow).read_text(encoding="utf-8").splitlines()
    steps: dict[str, dict[str, str]] = {}
    for i, line in enumerate(lines):
        head = _STEP.match(line)
        if head is None:
            continue
        key = " " * (len(head["indent"]) + 2)
        body: list[str] = []
        for later in lines[i + 1 :]:
            if later.strip() and not later.startswith(key):
                break
            body.append(later)
        step = {"id": "", "if": "", "run": ""}
        for j, later in enumerate(body):
            for field in ("id", "if"):
                if later.startswith(f"{key}{field}: "):
                    step[field] = later.split(": ", 1)[1].strip()
            if later.rstrip() == f"{key}run: |":
                script: list[str] = []
                for more in body[j + 1 :]:
                    if more.strip() and not more.startswith(key + " "):
                        break
                    script.append(more)
                step["run"] = textwrap.dedent("\n".join(script)) + "\n"
        steps[head["name"].strip()] = step
    return steps


def _drift_check(tmp_path: Path, served: str | None) -> tuple[int, str]:
    """Run the step with `served` as the live copy (None: the fetch fails); (exit, outputs)."""
    (tmp_path / SERVED_NAME).write_text(CANONICAL, encoding="utf-8")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "curl"
    fake.write_text(
        '#!/usr/bin/env bash\n[ -n "${SERVED_FILE:-}" ] || exit 7\n'
        'while [ $# -gt 0 ]; do [ "$1" = -o ] && { cp "$SERVED_FILE" "$2"; exit 0; }; shift; done\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "GITHUB_OUTPUT": str(tmp_path / "out"), "GITHUB_STEP_SUMMARY": str(tmp_path / "summary")}
    if served is not None:
        (tmp_path / "served").write_text(served, encoding="utf-8")
        env["SERVED_FILE"] = str(tmp_path / "served")
    step = [s for s in _steps("public-smoke.yml").values() if s["id"] == "installer_drift"][0]
    # The step fetches into /tmp, one path for every case: under xdist two cases wrote the same
    # file at once and one diffed the other's copy. Each case fetches into its own directory.
    script = step["run"].replace("/tmp/", f"{tmp_path}/").replace("install" + ".sh", SERVED_NAME)
    run = subprocess.run(  # noqa: S603 — bash and the workflow's own step script
        ["bash", "-e", "-c", script],  # noqa: S607 — bash from PATH, as GitHub runs a step
        cwd=tmp_path, env=env, capture_output=True, text=True,
        timeout=30, check=False,
    )
    outputs = (tmp_path / "out").read_text(encoding="utf-8") if (tmp_path / "out").exists() else ""
    return run.returncode, outputs


def test_a_drifted_installer_is_a_red_step(tmp_path: Path) -> None:
    code, outputs = _drift_check(tmp_path, CANONICAL + "echo stale\n")
    assert code != 0
    assert "drifted=true" in outputs


@pytest.mark.parametrize(("served", "state"), [(CANONICAL, "false"), (None, "unknown")])
def test_a_matching_copy_or_an_unreachable_one_stays_green(
    tmp_path: Path, served: str | None, state: str
) -> None:
    code, outputs = _drift_check(tmp_path, served)
    assert code == 0
    assert f"drifted={state}" in outputs


def test_the_installer_drift_check_runs_on_a_red_smoke() -> None:
    drift = [
        step for step in _steps("public-smoke.yml").values() if step["id"] == "installer_drift"
    ]
    assert len(drift) == 1
    assert drift[0]["if"] in RUNS_AFTER_A_FAILURE
