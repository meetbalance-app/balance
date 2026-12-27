"""#2085 — the update channel `main`: the installer follows origin/main with it, and records it.

The owner's decision of 5 October 2026: installations follow the release tags, and DEV keeps
following `main` and building. That is an explicit setting, BALANCE_UPDATE_CHANNEL=main, recorded in
backend/.env the way BALANCE_PREBUILT_FRONTEND is (#1523): install.sh writes a value given in its
environment there, through its one-line writer, and apply_update.sh reads it there, since the in-app
button starts it with none of the installer's environment. With it, install.sh's step 3 resets
`main` to origin/main as before #2085, and step 5 builds; without it, both take the newest release.

These run install.sh's REAL clone/reset block and release helpers (test_install_remote_url's
harness) and its REAL step 5 (test_install_records_the_prebuilt_route's), and apply_update.sh's own
reading of the channel over the `.env` the installer left.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.test_install_follows_the_newest_release import _installed_at, _run, _upstream
from tests.test_install_records_the_prebuilt_route import _install as _step_5
from tests.test_install_records_the_prebuilt_route import _sandbox
from tests.test_update_stops_on_a_branch import _block as _update_block

UPDATE_CHANNEL = "# THE UPDATE CHANNEL (#2085"


def test_a_new_installation_on_the_channel_main_follows_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    upstream, _, commits = _upstream(tmp_path)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    monkeypatch.setenv("BALANCE_UPDATE_CHANNEL", "main")

    found = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["main"], "main", ""), \
        "main, past every release, and no release bundle for step 5: it builds"


def test_an_installation_that_records_the_channel_main_follows_origin_main(tmp_path: Path) -> None:
    upstream, seed, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])
    (install_dir / "backend").mkdir()
    (install_dir / "backend" / ".env").write_text("SECRET_KEY=kept\nBALANCE_UPDATE_CHANNEL=main\n", encoding="utf-8")

    found = _run(tmp_path, root_dir=seed, install_dir=install_dir, upstream=upstream)

    assert (found["HEAD"], found["BRANCH"], found["RELEASE"]) == (commits["main"], "main", "")


def test_on_a_release_commit_the_channel_main_still_builds(tmp_path: Path) -> None:
    """main can stand on a release's commit; step 5 is told no release, so it builds, as DEV does."""
    upstream, seed, commits = _upstream(tmp_path)
    install_dir = _installed_at(tmp_path, upstream, commits["v0.1.0"])
    (install_dir / "backend").mkdir()
    (install_dir / "backend" / ".env").write_text("BALANCE_UPDATE_CHANNEL=main\n", encoding="utf-8")
    script = (
        "set -euo pipefail\nSUDO=''\n"
        + f'INSTALL_DIR="{install_dir}"\n'
        + "".join(_install_fn(name) for name in ("env_value", "follows_main", "release_at_head"))
        + 'release_at_head "$INSTALL_DIR"\n'
    )
    proc = subprocess.run(["bash", "-c", script], env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"},
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == ""


def _install_fn(name: str) -> str:
    """The function `name` of install.sh; nothing where the installer under test has none."""
    from tests.test_install_remote_url import INSTALL_SH, _block

    return _block(f"{name}() {{", "}") if f"\n{name}() {{\n" in INSTALL_SH.read_text(encoding="utf-8") else ""


# ── The record ────────────────────────────────────────────────────────────────────────────────


def _recorded(root: Path) -> list[str]:
    text = (root / "backend" / ".env").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.startswith("BALANCE_UPDATE_CHANNEL=")]


def _update_env_value() -> str:
    """The update's reader of backend/.env (#2221); nothing in an updater from before it."""
    from tests.test_update_stops_on_a_branch import APPLY_UPDATE

    return _update_block("env_value() {", "}") if "\nenv_value() {\n" in APPLY_UPDATE.read_text(encoding="utf-8") else ""


def _the_update_reads(root: Path) -> str:
    script = (
        "set -euo pipefail\n" + f'REPO_ROOT="{root}"\n' + _update_env_value() + _update_block(UPDATE_CHANNEL, "fi")
        + 'printf "%s" "${UPDATE_CHANNEL,,}"\n'
    )
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_UPDATE_CHANNEL"}
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout


def test_the_installer_records_the_channel_where_the_update_reads_it(tmp_path: Path) -> None:
    root, log = _sandbox(tmp_path)

    proc = _step_5(tmp_path, root, log, {"BALANCE_UPDATE_CHANNEL": "main"})

    assert proc.returncode == 0, proc.stderr
    assert _recorded(root) == ["BALANCE_UPDATE_CHANNEL=main"]
    assert "SECRET_KEY=kept" in (root / "backend" / ".env").read_text(encoding="utf-8")
    assert _the_update_reads(root) == "main"
    assert log.read_text(encoding="utf-8").splitlines() == ["npm frontend ci", "npm frontend run build"], "it builds"


def test_a_new_channel_replaces_the_record_the_same_one_leaves_the_file_alone_and_none_keeps_it(tmp_path: Path) -> None:
    root, log = _sandbox(tmp_path)
    env_file = root / "backend" / ".env"
    env_file.write_text("SECRET_KEY=kept\nBALANCE_UPDATE_CHANNEL=releases\n", encoding="utf-8")

    assert _step_5(tmp_path, root, log, {"BALANCE_UPDATE_CHANNEL": "main"}).returncode == 0
    assert _recorded(root) == ["BALANCE_UPDATE_CHANNEL=main"]
    once = env_file.read_bytes()
    assert _step_5(tmp_path, root, log, {"BALANCE_UPDATE_CHANNEL": "main"}).returncode == 0
    assert env_file.read_bytes() == once, "a repeat run does not grow the file"
    assert _step_5(tmp_path, root, log, {}).returncode == 0
    assert env_file.read_bytes() == once, "a run without the variable leaves the record as it is"


def test_a_channel_with_a_line_break_is_refused_and_not_written(tmp_path: Path) -> None:
    """The one-line rule of core/env_lines (#1739), which the installer's writer follows."""
    root, log = _sandbox(tmp_path)
    env_file = root / "backend" / ".env"
    before = env_file.read_bytes()

    proc = _step_5(tmp_path, root, log, {"BALANCE_UPDATE_CHANNEL": "main\nSECRET_KEY=stolen"})

    assert proc.returncode != 0
    assert "holds a line break" in proc.stderr
    assert env_file.read_bytes() == before
