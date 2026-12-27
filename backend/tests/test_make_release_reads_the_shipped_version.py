"""`make release` without `V=` tags the version the app ships (#1791).

The target read `get_settings().APP_VERSION`, and `APP_VERSION` left `Settings` on 5 September 2026
for `app/core/version.py`, so without `V=` it always answered "Could not determine version". It reads
that constant now: the shipped base the release commit bumps, and the one the running version is
resolved against. Not `current_version()`: before the first tag that is `0.3.<commit count>`, and
past a tag it is that tag again.

`make -n` prints the recipe with its variables expanded and runs none of it, so nothing is tagged or
pushed here.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from app.core.version import APP_VERSION

REPO_ROOT = Path(__file__).resolve().parents[2]


def _dry_run(*args: str) -> str:
    env = {key: value for key, value in os.environ.items() if key != "V"}
    result = subprocess.run(  # noqa: S603 — list form, no shell, and -n runs nothing
        ["make", "-n", "--no-print-directory", "release", *args],  # noqa: S607 — make from PATH
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout


def test_without_v_the_tag_is_the_shipped_version() -> None:
    printed = _dry_run().splitlines()
    assert f"git tag v{APP_VERSION}" in printed
    assert f"git push origin v{APP_VERSION}" in printed


def test_v_still_names_the_tag() -> None:
    printed = _dry_run("V=9.8.7").splitlines()
    assert "git tag v9.8.7" in printed
    assert "git push origin v9.8.7" in printed
