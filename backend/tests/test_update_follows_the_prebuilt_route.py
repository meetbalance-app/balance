"""#1523 — an update and its rollback take the route the install took, and the prebuilt one builds nothing.

The installer records a prebuilt artefact as BALANCE_PREBUILT_FRONTEND in backend/.env, and
apply_update.sh reads it there, because the in-app button starts the script with none of the
installer's environment. On that route the update copies the serving bundle aside and deploys the
artefact through install_prebuilt_bundle.sh --match-tree, and a rollback puts the copy back instead
of building the old source. These tests run the REAL blocks of apply_update.sh (the route, the
frontend step, on_error and recover_to_previous, extracted by their own fences, under the script's
own ERR trap) and the REAL bundle helper, in a sandbox git tree whose `npm` and `uv` only write
down how they were called. They read what is served afterwards and whether `npm` ran in frontend/.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest

from tests.test_update_stops_on_a_branch import APPLY_UPDATE, _block

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"
ROUTE = "# THE ROUTE THE INSTALL TOOK (#1523)."
# Whether the landing is served, read beside the route (#2085): the rollback rebuilds it only then.
LANDING_ON = "# THE LANDING ONLY WHERE IT IS SERVED (#2085)."
# The update channel and the routes it picks once the code has moved (#2085): with no release in
# these trees, the recorded artefact or a build, as before.
CHANNEL = "# THE UPDATE CHANNEL (#2085"
ROUTE_HELPERS = ("newest_release_tag", "release_slug", "landing_build_values", "release_attaches", "choose_routes")
FRONTEND_STEP = 'update_step "Building frontend"'
# The reader of backend/.env the blocks below call (#2221); nothing in an updater from before it.
ENV_VALUE = _block("env_value() {", "}") if "\nenv_value() {\n" in APPLY_UPDATE.read_text(encoding="utf-8") else ""
SMOKE_FAILS = 'trap - ERR\nrecover_to_previous "smoke check failed"\n'
# A user that does not exist, so the helper skips its chown instead of reaching for `balance`.
NO_CHOWN = {"BALANCE_SERVICE_USER": "no-such-user-1523", "GIT_CONFIG_GLOBAL": "/dev/null"}

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum")),
    reason="needs git, tar and sha256sum",
)


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True, capture_output=True, text=True).stdout.strip()


def _commit(tree: Path, message: str) -> str:
    _git("add", "-A", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", message, cwd=tree)
    return _git("rev-parse", "HEAD", cwd=tree)


def _tree(tmp_path: Path) -> tuple[Path, str]:
    """An install tree carrying the real bundle helper, committed once; returns (tree, that commit)."""
    tree = tmp_path / "install"
    for sub in ("backend/data", "frontend", "landing", "scripts"):
        (tree / sub).mkdir(parents=True)
    (tree / ".gitignore").write_text("frontend/.next/\nbackend/.env\nbackend/data/\n", encoding="utf-8")
    shutil.copy(HELPER, tree / "scripts" / HELPER.name)
    (tree / "frontend" / "page.tsx").write_text("the dashboard, before\n", encoding="utf-8")
    (tree / "landing" / "package.json").write_text("{}\n", encoding="utf-8")
    _git("init", "-q", cwd=tree)
    return tree, _commit(tree, "before")


def _bundle(standalone: Path, marker: str) -> None:
    standalone.mkdir(parents=True)
    (standalone / "server.mjs").write_text("// server\n", encoding="utf-8")
    (standalone / "balance-bundle.json").write_text("{}\n", encoding="utf-8")
    (standalone / "marker.txt").write_text(marker, encoding="utf-8")


def _serving(tree: Path, marker: str) -> None:
    """The bundle serving before the update, where the frontend unit starts it from."""
    _bundle(tree / "frontend" / ".next" / "standalone", marker)


def _artefact(tmp_path: Path, marker: str, commit: str | None) -> Path:
    """A packed bundle with its checksum beside it. `commit` goes into balance-artefact.json as
    pack_release_artefact.sh writes it; None leaves the manifest out."""
    staging = tmp_path / f"staging-{marker}" / "standalone"
    _bundle(staging, marker)
    if commit is not None:
        manifest = {"component": "frontend", "version": marker, "commit": commit}
        (staging / "balance-artefact.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    out = tmp_path / "artefacts"
    out.mkdir(exist_ok=True)
    bundle = out / f"balance-frontend-{marker}.tar.gz"
    with tarfile.open(bundle, "w:gz") as tar:
        tar.add(staging, arcname="standalone")
    digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
    (out / f"{bundle.name}.sha256").write_text(f"{digest}  {bundle.name}\n", encoding="utf-8")
    return bundle


def _record(tree: Path, value: str) -> None:
    """backend/.env as the installer leaves it on the prebuilt route."""
    (tree / "backend" / ".env").write_text(f"SECRET_KEY=kept\nBALANCE_PREBUILT_FRONTEND={value}\n", encoding="utf-8")


def _update(tmp_path: Path, tree: Path, prev: str, then: str = "") -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """apply_update.sh's route and frontend step under its own ERR trap, then `then`; returns the
    run and every npm and uv call, as `<tool> <directory> <arguments>`."""
    stubs = tmp_path / "stubs"
    stubs.mkdir(exist_ok=True)
    for tool in ("npm", "uv"):
        stub = stubs / tool
        stub.write_text(f'#!/bin/sh\necho "{tool} $(basename "$PWD") $*" >> "$CALLS_LOG"\n', encoding="utf-8")
        stub.chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    script = (
        "set -euo pipefail\n"
        + f'REPO_ROOT="{tree}"\n'
        + f'cd "{tree}"\n'
        + f'PREV_COMMIT="{prev}"\n'
        + 'STAMP="20260925T000000Z"\n'
        + 'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\n'
        + 'CURRENT_STAGE="starting"\n'
        + "FRONTEND_BUILT_FORWARD=0\n"
        + 'restart_services() { echo "RESTARTED"; }\n'
        + "restore_units() { :; }\n"
        + 'ensure_playwright_browser() { echo "playwright" >> "$CALLS_LOG"; }\n'
        + _block("json_escape() {", "}")
        + _block("write_status() {", "}")
        + _block("step_done() {", "}")
        + _block("update_step() {", "}")
        + _block("recover_to_previous() {", "}")
        + _block("on_error() {", "}")
        + ENV_VALUE
        + _block(ROUTE, "fi")
        + _block(LANDING_ON, "esac")
        + _block(CHANNEL, "fi")
        + "".join(_block(f"{name}() {{", "}") for name in ROUTE_HELPERS)
        + "choose_routes\n"
        + "trap 'on_error $LINENO $?' ERR\n"
        + _block(FRONTEND_STEP, "fi")
        + 'echo "SERVING: $(cat frontend/.next/standalone/marker.txt 2>/dev/null || echo none)"\n'
        + then
    )
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_PREBUILT_FRONTEND"}
    env.update({"PATH": f"{stubs}:{os.environ['PATH']}", "CALLS_LOG": str(log), **NO_CHOWN})
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True)
    return proc, log.read_text(encoding="utf-8").splitlines()


def _served(tree: Path) -> str:
    return (tree / "frontend" / ".next" / "standalone" / "marker.txt").read_text(encoding="utf-8")


def _status(tree: Path) -> dict[str, str]:
    return json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))


def _frontend_npm(calls: list[str]) -> list[str]:
    return [call for call in calls if call.startswith("npm frontend")]


def test_the_recorded_prebuilt_route_updates_and_rolls_back_without_building_the_frontend(tmp_path: Path) -> None:
    tree, before = _tree(tmp_path)
    _serving(tree, "serving-before")
    (tree / "frontend" / "page.tsx").write_text("the dashboard, after\n", encoding="utf-8")
    pulled = _commit(tree, "the update")
    _record(tree, str(_artefact(tmp_path, "new", pulled)))
    with (tree / "backend" / ".env").open("a", encoding="utf-8") as env:
        env.write("LANDING_PAGE=true\n")

    proc, calls = _update(tmp_path, tree, before, SMOKE_FAILS)

    assert proc.returncode == 0, proc.stderr
    assert "SERVING: new" in proc.stdout, "the update deployed the recorded artefact"
    assert _served(tree) == "serving-before", "the rollback put back the bundle that was serving"
    assert not (tree / "frontend" / ".next" / "standalone.before-update").exists()
    assert _git("rev-parse", "HEAD", cwd=tree) == before
    assert not _frontend_npm(calls), calls
    assert "npm landing run build" in calls, "the landing page it serves is still rebuilt from the old source"
    assert "RESTARTED" in proc.stdout
    status = _status(tree)
    assert status["stage"] == "rolled-back" and status["status"] == "failed"
    assert status["detail"] == "smoke check failed", "no recovery step failed"


def test_a_bundle_not_built_from_the_pulled_frontend_never_serves_and_the_update_rolls_back(tmp_path: Path) -> None:
    tree, before = _tree(tmp_path)
    _serving(tree, "serving-before")
    stale = _artefact(tmp_path, "stale", before)
    (tree / "frontend" / "page.tsx").write_text("the dashboard, after\n", encoding="utf-8")
    _commit(tree, "the update")
    _record(tree, str(stale))

    proc, calls = _update(tmp_path, tree, before)

    assert proc.returncode == 1, proc.stderr
    assert "SERVING:" not in proc.stdout
    assert "refusing: this tree's frontend is not the one this bundle was built from" in proc.stderr
    assert _served(tree) == "serving-before"
    assert _git("rev-parse", "HEAD", cwd=tree) == before
    detail = _status(tree)["detail"]
    assert detail.startswith("failed during frontend_build"), detail
    assert "recovery steps that failed" not in detail
    assert not _frontend_npm(calls), calls


def test_a_bundle_whose_frontend_the_update_did_not_touch_is_deployed(tmp_path: Path) -> None:
    """The update brought backend code only, as in install-test.yml's rollback leg."""
    tree, before = _tree(tmp_path)
    _serving(tree, "serving-before")
    bundle = _artefact(tmp_path, "same-frontend", before)
    (tree / "backend" / "migration.py").write_text("# a newer revision\n", encoding="utf-8")
    _commit(tree, "backend only")
    _record(tree, str(bundle))

    proc, calls = _update(tmp_path, tree, before)

    assert proc.returncode == 0, proc.stderr
    assert "SERVING: same-frontend" in proc.stdout
    assert not calls


def test_without_a_recorded_route_the_update_and_its_rollback_build_from_source_as_before(tmp_path: Path) -> None:
    tree, before = _tree(tmp_path)
    (tree / "frontend" / "page.tsx").write_text("the dashboard, after\n", encoding="utf-8")
    _commit(tree, "the update")
    (tree / "backend" / ".env").write_text("SECRET_KEY=kept\nLANDING_PAGE=true\n", encoding="utf-8")

    proc, calls = _update(tmp_path, tree, before, SMOKE_FAILS)

    assert proc.returncode == 0, proc.stderr
    assert calls.count("npm frontend run build") == 2, calls
    assert "npm landing run build" in calls
    assert not (tree / "frontend" / ".next" / "standalone.before-update").exists()
    assert _status(tree)["detail"] == "smoke check failed"


def test_the_environment_wins_over_the_record_for_one_run_and_quotes_are_read_as_dotenv_reads_them(tmp_path: Path) -> None:
    tree, _ = _tree(tmp_path)
    (tree / "backend" / ".env").write_text('BALANCE_PREBUILT_FRONTEND="0.3.9"\n', encoding="utf-8")

    def route(**extra: str) -> str:
        script = "set -euo pipefail\n" + f'REPO_ROOT="{tree}"\n' + ENV_VALUE + _block(ROUTE, "fi") + 'printf "%s" "$PREBUILT_FRONTEND"\n'
        env = {k: v for k, v in os.environ.items() if k != "BALANCE_PREBUILT_FRONTEND"} | extra
        return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True, check=True).stdout

    assert route() == "0.3.9"
    assert route(BALANCE_PREBUILT_FRONTEND="0.4.0") == "0.4.0"


def test_match_tree_refuses_a_bundle_that_does_not_name_its_commit_and_is_off_by_default(tmp_path: Path) -> None:
    tree, _ = _tree(tmp_path)
    bundle = _artefact(tmp_path, "anonymous", None)
    helper = str(tree / "scripts" / HELPER.name)
    env = {**os.environ, **NO_CHOWN}

    refused = subprocess.run(["bash", helper, "--file", str(bundle), "--match-tree"], env=env, capture_output=True, text=True)
    assert refused.returncode == 1
    assert "it names commit 'none'" in refused.stderr
    assert not (tree / "frontend" / ".next").exists(), "refused before anything was swapped"

    plain = subprocess.run(["bash", helper, "--file", str(bundle)], env=env, capture_output=True, text=True)
    assert plain.returncode == 0, plain.stderr
