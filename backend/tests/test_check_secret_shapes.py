"""Without gitleaks the secret-shape check says it measured nothing, and does not pass (#1592).

It printed SKIP and exited 0, so a job without the binary showed a green step that had looked at
nothing — which is where it sat in CI until #1617 moved it beside the one install of gitleaks. It
now exits 66 with a NOT RUN line: listed as not measured by the preflight, red in any workflow.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_secret_shapes.sh"


def test_without_gitleaks_it_says_not_run_and_does_not_pass(tmp_path: Path) -> None:
    # A copy, run in a scratch directory: the script compares `git status` before and after, and
    # another test writes into the real tree on purpose (test_no_test_writes_the_tree.py), so run
    # there this could go red for a reason that is not this one.
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / SCRIPT.name
    shutil.copyfile(SCRIPT, script)
    # A PATH holding only what the script calls before it looks for the binary, so gitleaks is
    # absent whichever directory this box keeps it in.
    shims = tmp_path / "bin"
    shims.mkdir()
    for tool in ("dirname", "mktemp", "git", "rm"):
        found = shutil.which(tool)
        assert found, f"{tool} is not on this box"
        (shims / tool).symlink_to(found)
    bash = shutil.which("bash")
    assert bash
    done = subprocess.run(
        [bash, str(script)],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        # No repository above the scratch directory is read either.
        env={**os.environ, "PATH": str(shims), "GIT_CEILING_DIRECTORIES": str(tmp_path.parent)},
    )
    assert done.returncode == 66, done.stdout + done.stderr
    assert done.stdout.startswith("NOT RUN — gitleaks is not installed"), done.stdout


# #1734: the probe staged the legacy OpenAI shape and the Anthropic one, and none of the newer
# OpenAI shapes, so a ruleset that missed them stayed green. Each shape needs a row that expects it
# CAUGHT, and the ruleset this repository adds must match the value that row builds.
NEWER_PREFIXES = ("sk-ant-api03-", "sk-proj-", "sk-svcacct-")


def _rows(expected: str) -> list[str]:
    """The body of every `expect <expected> "<label>" \\ "<body>"` row in the probe."""
    text = SCRIPT.read_text(encoding="utf-8")
    return re.findall(rf'expect {expected} "[^"]*" \\\n\s*"(.*)"', text)


def test_the_probe_stages_every_newer_key_shape() -> None:
    caught = _rows("found")
    missing = [prefix for prefix in NEWER_PREFIXES if not any(prefix in body for body in caught)]
    assert not missing, f"no row expects these shapes caught: {missing}"


def test_the_repository_ruleset_matches_the_newer_openai_shapes() -> None:
    """The v8.16 gitleaks a Debian box installs has no rule for these shapes (measured 28 September
    2026: a value of each form came back clean), so the repository's own ruleset carries one, the
    way it carries the Anthropic rule. Read here with Python's `re`; the probe measures the binary."""
    rules = tomllib.loads((SCRIPT.parents[1] / ".gitleaks.toml").read_text(encoding="utf-8"))["rules"]
    patterns = [re.compile(rule["regex"]) for rule in rules]
    body = "Ab3_-" * 30
    for prefix in ("sk-" + "proj-", "sk-" + "svcacct-"):
        value = prefix + body[:74] + "T3Blbk" + "FJ" + body[:74]
        assert any(p.search(f'const key = "{value}";') for p in patterns), prefix
        assert not any(p.search(f"keys start with {prefix} and are long") for p in patterns), prefix
