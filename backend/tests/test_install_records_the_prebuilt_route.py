"""#1523 — the installer records the prebuilt route where the update reads it.

The in-app button starts apply_update.sh with none of the installer's environment, so a route that
lived only in BALANCE_PREBUILT_FRONTEND at install time was gone by the first update, and a host
that took the prebuilt route because it cannot build ran `npm ci` and `next build` after all. These
tests run the REAL step 5 of install.sh (cut as test_install_prebuilt_bundle_match_tree.py cuts it),
with stubs in place of `npm` and install_prebuilt_bundle.sh that write down how they were called,
and then apply_update.sh's own route block over the `.env` the installer left. Since #2085 the
artefact goes in with `--match-tree`.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from tests.test_install_prebuilt_bundle_match_tree import _cut
from tests.test_install_proxy_and_passkeys import INSTALL_SH, _functions
from tests.test_update_stops_on_a_branch import APPLY_UPDATE
from tests.test_update_stops_on_a_branch import _block as _update_block

UPDATE_ROUTE = "# THE ROUTE THE INSTALL TOOK (#1523)."


def _update_env_value() -> str:
    """The update's reader of backend/.env (#2221); nothing in an updater from before it."""
    return _update_block("env_value() {", "}") if "\nenv_value() {\n" in APPLY_UPDATE.read_text(encoding="utf-8") else ""


def _sandbox(tmp_path: Path) -> tuple[Path, Path]:
    """An install whose bundle helper and `npm` only write down their calls; returns (root, log)."""
    root = tmp_path / "opt-balance"
    for sub in ("backend/scripts", "frontend", "landing", "scripts"):
        (root / sub).mkdir(parents=True)
    (root / "frontend" / "package-lock.json").write_text("{}\n", encoding="utf-8")
    (root / "frontend" / ".env.local.example").write_text("NEXT_PUBLIC_API_URL=\n", encoding="utf-8")
    (root / "scripts" / "install_pdf_renderer_deps.sh").write_text("true\n", encoding="utf-8")
    (root / "backend" / "scripts" / "install_scalar_assets.sh").write_text("true\n", encoding="utf-8")
    (root / "backend" / ".env").write_text("SECRET_KEY=kept\nAPI_TOKEN=kept\n", encoding="utf-8")
    (root / "scripts" / "install_prebuilt_bundle.sh").write_text('echo "helper $*" >> "$CALLS_LOG"\n', encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    npm = stubs / "npm"
    npm.write_text('#!/bin/sh\necho "npm $(basename "$PWD") $*" >> "$CALLS_LOG"\n', encoding="utf-8")
    npm.chmod(0o755)
    # No service user, whatever this host has: step 5 lends a build from source to that user (#2220).
    (stubs / "id").write_text('#!/bin/bash\n[[ "$*" == "-u balance" ]] && exit 1\nexec /usr/bin/id "$@"\n', encoding="utf-8")
    (stubs / "id").chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    return root, log


def _install(tmp_path: Path, root: Path, log: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    text = INSTALL_SH.read_text(encoding="utf-8")
    script = (
        "set -euo pipefail\nSUDO=''\n"
        + _functions(text)
        + _cut(text, "repo_web_url() {")
        + 'log_step() { echo "==> $1"; }\nui_jobs() { :; }\nui_job() { :; }\n'
        + f'ROOT_DIR="{root}"\n'
        + f'BACKEND_DIR="{root}/backend"\n'
        + f'FRONTEND_DIR="{root}/frontend"\n'
        + "FRONTEND_HOST=192.0.2.35\nusable_mb=8000\nREPO_URL_PERSISTED=https://github.com/example-owner/balance\nRELEASE_TAG=''\n"
        + _cut(text, "step_build() {")
        + "step_build\n"
    )
    full_env = {k: v for k, v in os.environ.items() if k != "BALANCE_PREBUILT_FRONTEND"}
    full_env.update({"PATH": f"{tmp_path / 'stubs'}:{os.environ['PATH']}", "CALLS_LOG": str(log), **env})
    return subprocess.run(["bash", "-c", script], cwd=tmp_path, env=full_env, capture_output=True, text=True)


def _recorded(root: Path) -> list[str]:
    text = (root / "backend" / ".env").read_text(encoding="utf-8")
    return [line for line in text.splitlines() if line.startswith("BALANCE_PREBUILT_FRONTEND=")]


def _the_update_reads(root: Path) -> str:
    script = "set -euo pipefail\n" + f'REPO_ROOT="{root}"\n' + _update_env_value() + _update_block(UPDATE_ROUTE, "fi") + 'printf "%s" "$PREBUILT_FRONTEND"\n'
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_PREBUILT_FRONTEND"}
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout


def test_a_prebuilt_install_records_the_artefact_where_the_update_reads_it(tmp_path: Path) -> None:
    root, log = _sandbox(tmp_path)
    (tmp_path / "balance-frontend-0.3.9.tar.gz").write_bytes(b"a bundle")

    proc = _install(tmp_path, root, log, {"BALANCE_PREBUILT_FRONTEND": "balance-frontend-0.3.9.tar.gz"})

    assert proc.returncode == 0, proc.stderr
    absolute = os.path.realpath(tmp_path / "balance-frontend-0.3.9.tar.gz")
    assert log.read_text(encoding="utf-8").splitlines() == [f"helper --source {absolute} --match-tree"], "deployed, nothing built"
    assert _recorded(root) == [f"BALANCE_PREBUILT_FRONTEND={absolute}"], "by its absolute path: the update runs from the install"
    assert "SECRET_KEY=kept" in (root / "backend" / ".env").read_text(encoding="utf-8")
    assert _the_update_reads(root) == absolute


def test_a_new_artefact_replaces_the_record_and_the_same_one_leaves_the_file_alone(tmp_path: Path) -> None:
    root, log = _sandbox(tmp_path)
    env_file = root / "backend" / ".env"
    env_file.write_text("SECRET_KEY=kept\nBALANCE_PREBUILT_FRONTEND=0.3.8\n", encoding="utf-8")

    assert _install(tmp_path, root, log, {"BALANCE_PREBUILT_FRONTEND": "0.3.9"}).returncode == 0
    assert _recorded(root) == ["BALANCE_PREBUILT_FRONTEND=0.3.9"]
    once = env_file.read_bytes()
    assert _install(tmp_path, root, log, {"BALANCE_PREBUILT_FRONTEND": "0.3.9"}).returncode == 0
    assert env_file.read_bytes() == once, "a repeat run does not grow the file"


def test_an_install_without_the_variable_builds_from_source_and_leaves_a_record_alone(tmp_path: Path) -> None:
    """Unset is the source build, exactly as before. Whether a re-run should follow the record
    instead is the owner's call (#1523): the installer moves the code before this step and has no
    rollback, so a stale artefact would meet newer code."""
    root, log = _sandbox(tmp_path)
    env_file = root / "backend" / ".env"
    env_file.write_text("SECRET_KEY=kept\nBALANCE_PREBUILT_FRONTEND=0.3.9\n", encoding="utf-8")
    before = env_file.read_bytes()

    proc = _install(tmp_path, root, log, {})

    assert proc.returncode == 0, proc.stderr
    assert log.read_text(encoding="utf-8").splitlines() == ["npm frontend ci", "npm frontend run build"]
    assert env_file.read_bytes() == before
