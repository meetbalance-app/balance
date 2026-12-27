"""The landing page is fetched or built only where the app serves it: LANDING_PAGE on (#2085).

The backend serves the landing only with LANDING_PAGE on in backend/.env (off by default), yet
install.sh step 5, every update of apply_update.sh and every rollback ran `npm ci` and a strict
prerender in landing/ on every box. Now the installer and the update leave it alone where it is off.
Where it is on, an installation on a release takes the release's landing bundle (`--match-tree`, as
the dashboard's), unless the box builds its landing with values of its own: the release's landing
carries no analytics, which are opt-in at build time (landing/src/umami.ts), so a box that sets a
VITE_ value builds its own as before.

install.sh's REAL step 5 runs as in test_install_prebuilt_bundle_match_tree.py; apply_update.sh's
REAL blocks (the reading of LANDING_PAGE, the frontend and landing steps, recover_to_previous) run as
in test_update_follows_the_prebuilt_route.py. `INSTALL_SH_UNDER_TEST` points the first at another
copy of the installer (main's, to show them red).
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.test_install_prebuilt_bundle_match_tree import (
    RELEASES,
    frontend_bundle,
    landing_bundle,
    make_tree,
    npm_in,
    run_step_5,
)
from tests.test_update_follows_the_prebuilt_route import _tree as _update_tree
from tests.test_update_stops_on_a_branch import APPLY_UPDATE

LANDING_REFUSED = "refusing: this tree's landing is not the one this bundle was built from"
LANDING_ON_MARKER = "# THE LANDING ONLY WHERE IT IS SERVED (#2085)."


def _landing_page(tree: Path, value: str | None) -> None:
    if value is not None:
        (tree / "backend" / ".env").write_text(f"SECRET_KEY=kept\nLANDING_PAGE={value}\n", encoding="utf-8")


def _jobs(calls: list[str]) -> str:
    return next(call for call in calls if call.startswith("JOBS: "))


def _served_landing(tree: Path) -> str | None:
    page = tree / "landing" / "dist" / "index.html"
    return page.read_text(encoding="utf-8") if page.exists() else None


# ── install.sh, step 5 ──────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("value", [None, "false", "0", "no", ""], ids=["absent", "false", "0", "no", "empty"])
def test_an_installation_without_the_landing_neither_builds_nor_fetches_it(tmp_path: Path, value: str | None) -> None:
    tree, _, after = make_tree(tmp_path)
    _landing_page(tree, value)
    landing_bundle(tmp_path / "release", "balance-landing-9.9.9.tar.gz", after, "release landing")

    for release_tag in ("", "v9.9.9"):
        proc, calls = run_step_5(tmp_path, tree, release_tag=release_tag)
        assert proc.returncode == 0, proc.stderr
        assert not npm_in(calls, "landing"), calls
        assert not [call for call in calls if "balance-landing-" in call], calls
        assert "Landing page" not in _jobs(calls)
        assert _served_landing(tree) is None


@pytest.mark.parametrize("value", ["true", "True", "1", "yes", "on", '"true"'])
def test_an_installation_with_the_landing_builds_it_as_before_without_a_release(tmp_path: Path, value: str) -> None:
    tree, _, _ = make_tree(tmp_path)
    _landing_page(tree, value)

    proc, calls = run_step_5(tmp_path, tree)

    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "landing") == ["npm landing ci", "npm landing run build"]
    assert _jobs(calls) == "JOBS: Dashboard packages PDF renderer Landing page Dashboard build"


def test_an_installation_on_a_release_takes_the_releases_landing(tmp_path: Path) -> None:
    tree, _, after = make_tree(tmp_path)
    _landing_page(tree, "true")
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "release dashboard")
    landing_bundle(tmp_path / "release", "balance-landing-9.9.9.tar.gz", after, "release landing")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9")

    assert proc.returncode == 0, proc.stderr
    assert _served_landing(tree) == "release landing"
    assert not npm_in(calls, "landing") and not npm_in(calls, "frontend"), "nothing is built on the box"
    assert f"curl {RELEASES}/v9.9.9/balance-landing-9.9.9.tar.gz" in calls
    assert _jobs(calls) == "JOBS: Prebuilt dashboard PDF renderer Landing page"


def test_a_release_landing_built_from_another_landing_is_refused(tmp_path: Path) -> None:
    tree, before, after = make_tree(tmp_path)
    _landing_page(tree, "true")
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "release dashboard")
    landing_bundle(tmp_path / "release", "balance-landing-9.9.9.tar.gz", before, "stale landing")

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert LANDING_REFUSED in proc.stderr
    assert _served_landing(tree) is None
    assert not npm_in(calls, "landing")


@pytest.mark.parametrize("where", ["env file", "environment"])
def test_a_landing_built_with_values_of_its_own_is_built_on_the_box_as_before(tmp_path: Path, where: str) -> None:
    """Analytics are opt-in at build time; the release's landing has none, so it never replaces a
    landing that sets them."""
    tree, _, after = make_tree(tmp_path)
    _landing_page(tree, "true")
    frontend_bundle(tmp_path / "release", "balance-frontend-9.9.9-linux-x64.tar.gz", after, "release dashboard")
    landing_bundle(tmp_path / "release", "balance-landing-9.9.9.tar.gz", after, "release landing")
    env: dict[str, str] = {}
    if where == "env file":
        (tree / "landing" / ".env.local").write_text("VITE_UMAMI_SRC=https://stats.example/s.js\n", encoding="utf-8")
    else:
        env["VITE_UMAMI_ID"] = "an-id"

    proc, calls = run_step_5(tmp_path, tree, release_tag="v9.9.9", env=env)

    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "landing") == ["npm landing ci", "npm landing run build"]
    assert _served_landing(tree) is None, "the release's landing never replaces it"
    assert not npm_in(calls, "frontend"), "the dashboard still comes from the release"


# ── apply_update.sh: the forward run and the rollback ─────────────────────────────────────────


def _cut(start: str, stop: str) -> str:
    """apply_update.sh from the line holding `start` up to, not including, the line holding `stop`."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    first = next(i for i, line in enumerate(lines) if start in line)
    last = next(i for i in range(first + 1, len(lines)) if stop in lines[i])
    return "\n".join(lines[first:last]) + "\n"


def _landing_on_piece() -> str:
    """The reading of LANDING_PAGE, to its `esac`, where the updater under test has it (main's has none)."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    if not any(LANDING_ON_MARKER in line for line in lines):
        return ""
    first = next(i for i, line in enumerate(lines) if LANDING_ON_MARKER in line)
    return "\n".join(lines[first : lines.index("esac", first) + 1]) + "\n"


def _channel_pieces() -> str:
    """The update channel's reading and the routes it picks once the code has moved (#2085), with
    the call that picks them, where the updater under test has them; no release in these trees."""
    text = APPLY_UPDATE.read_text(encoding="utf-8")
    if "\nchoose_routes() {\n" not in text:
        return ""
    lines = text.splitlines()
    first = next(i for i, line in enumerate(lines) if line.startswith("# THE UPDATE CHANNEL (#2085"))
    block = "\n".join(lines[first : lines.index("fi", first) + 1]) + "\n"
    for name in ("newest_release_tag", "release_slug", "landing_build_values", "release_attaches", "choose_routes"):
        start = lines.index(f"{name}() {{")
        block += "\n".join(lines[start : lines.index("}", start + 1) + 1]) + "\n"
    return block + "choose_routes\n"


def _update(tmp_path: Path, landing: str | None, then: str = "", *,
            with_commit: bool = False) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """The update's frontend and landing steps on a tree whose code moved, then `then`; returns the
    run and every npm call as `npm <directory> <arguments>`, `with_commit` with the commit the
    landing's build was handed (#2284) after it."""
    tree, before = _update_tree(tmp_path)
    (tree / "frontend" / "page.tsx").write_text("the dashboard, after\n", encoding="utf-8")
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-qam",
                    "the update"], cwd=tree,
                   env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}, check=True)
    (tree / "backend" / ".env").write_text("SECRET_KEY=kept\n" + (f"LANDING_PAGE={landing}\n" if landing is not None else ""),
                                           encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir(exist_ok=True)
    for tool in ("npm", "uv"):
        commit = " commit=${BALANCE_LANDING_COMMIT:-}" if with_commit and tool == "npm" else ""
        (stubs / tool).write_text(f'#!/bin/sh\necho "{tool} $(basename "$PWD") $*{commit}" >> "$CALLS_LOG"\n',
                                  encoding="utf-8")
        (stubs / tool).chmod(0o755)
    log = tmp_path / "calls.log"
    log.write_text("", encoding="utf-8")
    text = APPLY_UPDATE.read_text(encoding="utf-8")

    def fn(name: str) -> str:
        lines = text.splitlines()
        start = next(i for i, line in enumerate(lines) if line.startswith(f"{name}() {{"))
        return "\n".join(lines[start : lines.index("}", start + 1) + 1]) + "\n"

    script = (
        "set -euo pipefail\n"
        f'REPO_ROOT="{tree}"\ncd "{tree}"\nPREV_COMMIT="{before}"\nSTAMP="20260925T000000Z"\n'
        'UPDATE_STATUS_FILE="$REPO_ROOT/backend/data/update_status.json"\nCURRENT_STAGE="starting"\n'
        "FRONTEND_BUILT_FORWARD=0\nPREBUILT_FRONTEND=''\nPREBUILT_ROLLBACK_DIR=\"$REPO_ROOT/frontend/.next/standalone.before-update\"\n"
        'restart_services() { echo "RESTARTED"; }\nrestore_units() { :; }\n'
        'ensure_playwright_browser() { echo "playwright" >> "$CALLS_LOG"; }\n'
        + fn("json_escape") + fn("write_status") + fn("step_done") + fn("update_step") + fn("recover_to_previous")
        + (fn("env_value") if "\nenv_value() {\n" in text else "")
        + _landing_on_piece()
        + _channel_pieces()
        + _cut('update_step "Building frontend" frontend_build', 'update_step "Applying hardened service setup')
        + then
    )
    env = {k: v for k, v in os.environ.items() if k != "BALANCE_PREBUILT_FRONTEND"}
    env.update({"PATH": f"{stubs}:{os.environ['PATH']}", "CALLS_LOG": str(log), "GIT_CONFIG_GLOBAL": "/dev/null"})
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env=env, capture_output=True, text=True)
    return proc, log.read_text(encoding="utf-8").splitlines()


ROLLBACK = 'trap - ERR\nrecover_to_previous "smoke check failed"\n'


@pytest.mark.parametrize("landing", [None, "false"], ids=["absent", "false"])
def test_an_update_without_the_landing_builds_it_neither_forward_nor_in_the_rollback(tmp_path: Path, landing: str | None) -> None:
    proc, calls = _update(tmp_path, landing, ROLLBACK)

    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "frontend").count("npm frontend run build") == 2, "forward and back, as before"
    assert not npm_in(calls, "landing"), calls
    assert "playwright" in calls, "the PDF renderer's browser is still reconciled"


def test_each_landing_build_names_the_commit_the_updater_read(tmp_path: Path) -> None:
    """The updater's git reads the commit, not the build's (#2284): forward the new one, in the
    rollback the one it went back to."""
    heads = 'echo "{}=$(git rev-parse HEAD)"\n'
    proc, calls = _update(tmp_path, "true", heads.format("forward") + ROLLBACK + heads.format("back"), with_commit=True)

    assert proc.returncode == 0, proc.stderr
    read = dict(line.split("=", 1) for line in proc.stdout.splitlines() if line.startswith(("forward=", "back=")))
    forward, before = read["forward"], read["back"]
    builds = [call for call in calls if call.startswith("npm landing run build")]
    assert builds == [f"npm landing run build commit={forward}", f"npm landing run build commit={before}"], calls
    assert forward != before
    assert [call for call in calls if call.startswith("npm frontend ")] == [
        "npm frontend ci --prefer-offline commit=", "npm frontend run build commit="] * 2, calls


def test_an_update_with_the_landing_builds_it_forward_and_in_the_rollback(tmp_path: Path) -> None:
    proc, calls = _update(tmp_path, "true", ROLLBACK)

    assert proc.returncode == 0, proc.stderr
    assert npm_in(calls, "landing").count("npm landing run build") == 2, calls
