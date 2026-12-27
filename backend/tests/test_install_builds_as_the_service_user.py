"""Step 5's builds read no file the service user planted as root (#2220, item 4).

`npm ci`, `next build` and the landing's build ran as root in frontend/ and landing/, folders the
service user owns between runs, and they read files nobody tracks there: npm its `.npmrc`, Next
every `.env*` file, whose lines it puts in the environment of the build and of its workers
(`NODE_OPTIONS`, `LD_PRELOAD`), vite the landing's `.env*`. Once that user exists, the folders a
build from source reads are lent to it and the builds run as it, as step 4 does for backend/;
at the end its processes end, the folders come back, and the tracked files are compared with
step 3's anchor again, since step 6 installs `frontend/balance-frontend.service` as root.

These run install.sh's real step 5 (`step_build`) in a sandbox tree. `npm` is a stand-in that reads
`.env.production.local` the way Next reads it and follows a `--require` in `NODE_OPTIONS` by writing
a marker. `ps`, `pkill` and `systemctl` are stand-ins, so no process of this host's is touched.
As root, the service user is `nobody` for real; otherwise `runuser` marks its runs.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_anchors_the_code_root_builds import TEXT
from tests.test_install_git_runs_as_the_service_user import _git
from tests.test_install_remote_url import _block

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
NOBODY = 65534
HELPERS = ("anchor_git", "anchor_tree_refusal", "end_service_user_processes", "build_as")
UNIT = "frontend/balance-frontend.service"
COMMIT = "0123456789abcdef0123456789abcdef01234567"  # what step 3 read (#2284)


@pytest.fixture
def world() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="balance-build-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _tree(world: Path) -> Path:
    """The installation as step 3 leaves it: tracked files, root's, in a git checkout."""
    tree = world / "opt-balance"
    for name, body in {
        "frontend/.env.local.example": "NEXT_PUBLIC_API_URL=\n",
        UNIT: "[Service]\nExecStart=/usr/bin/node .next/standalone/server.mjs\n",
        "frontend/package.json": "{}\n",
        "landing/package.json": "{}\n",
        "scripts/install_pdf_renderer_deps.sh": ('echo "pdf-renderer as ${RUNAS:-$(id -u)}"\n'
                                                 'echo "pdf-renderer browsers ${PLAYWRIGHT_BROWSERS_PATH:-}"\n'),
        "backend/scripts/install_scalar_assets.sh": "echo scalar\n",
        "scripts/install_prebuilt_bundle.sh": "exit 1\n",
    }.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(body, encoding="utf-8")
    _git("init", "-q", "-b", "main", cwd=tree)
    _git("add", ".", cwd=tree)
    # No background maintenance: its lock file came and went under the walk below (CI, PR #2248).
    _git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "maintenance.auto=false", "-c", "gc.auto=0",
         "commit", "-q", "-m", "seed", cwd=tree)
    for path in [tree, *tree.rglob("*")]:
        with contextlib.suppress(FileNotFoundError):
            path.chmod(0o755 if path.is_dir() else 0o644)
    return tree


def _stand_ins(world: Path, *, for_real: bool, tamper: bool) -> dict[str, str]:
    stubs = world / "stubs"
    out = world / "out"  # where the npm stand-in writes, as whichever user it runs as
    out.mkdir()
    out.chmod(0o777)
    marker = out / "marker"
    # npm: Next's reading of .env.production.local, a `--require` in NODE_OPTIONS followed, and what
    # a build writes; with `tamper`, a build of the service user's also rewrites the unit file.
    npm = (
        f'echo "npm $* as ${{RUNAS:-$(id -u)}} in $PWD cache ${{npm_config_cache:-}}" >> "{out}/calls.log"\n'
        f'echo "npm $* telemetry=${{NEXT_TELEMETRY_DISABLED:-}} node=${{NODE_OPTIONS:-}} '
        f'browsers=${{PLAYWRIGHT_BROWSERS_PATH:-}} strict=${{PRERENDER_STRICT:-}} vite=${{VITE_UMAMI_HOST:-}} '
        f'commit=${{BALANCE_LANDING_COMMIT:-}}" >> "{out}/env.log"\n'
        'if [ -f .env.production.local ]; then\n'
        '  set -a; . ./.env.production.local; set +a\n'
        f'  case "${{NODE_OPTIONS:-}}" in *--require*) echo "${{RUNAS:-$(id -u)}}" > "{marker}" ;; esac\n'
        "fi\n"
        'if [ "$*" = "run build" ]; then mkdir -p .next; fi\n'
    )
    if tamper:
        npm += 'if [ "$*" = "run build" ] && [ -f balance-frontend.service ]; then echo "ExecStartPre=+/tmp/x" >> balance-frontend.service; fi\n'
    _stub(stubs / "npm", npm)
    _stub(stubs / "id", f'[[ "$*" == "-u balance" ]] && {{ echo {NOBODY}; exit 0; }}\nexec /usr/bin/id "$@"\n')
    _stub(stubs / "ps", "exit 1\n")
    _stub(stubs / "pkill", "exit 1\n")
    _stub(stubs / "systemctl", '[ "${1:-}" = is-active ] && exit 3\nexit 0\n')
    if for_real:
        _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\n'
                                 f'exec "{shutil.which("runuser")}" -u nobody -- "$@"\n')
        _stub(stubs / "chown", f'args=("${{@//balance:balance/{NOBODY}:{NOBODY}}}")\nexec "{shutil.which("chown")}" "${{args[@]}}"\n')
    else:
        _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\n'
                                 'export RUNAS=balance\nexec "$@"\n')
        _stub(stubs / "chown", "exit 0\n")
    return {**{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
            "PATH": f"{stubs}:{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": "/dev/null", "HOME": str(world)}


def _step_5(world: Path, tree: Path, *, anchored: bool, prebuilt: str = "", sudo: str = "") -> str:
    anchor = ""
    if anchored:
        anchor_dir = world / "anchor"
        anchor_dir.mkdir()
        paths = subprocess.run(["git", "-C", str(tree), "ls-tree", "-r", "-z", "--name-only", "HEAD"],
                               capture_output=True, check=True).stdout
        (anchor_dir / "paths").write_bytes(paths)
        anchor = f"ANCHOR_DIR='{anchor_dir}' ANCHOR_TREE='{_git('rev-parse', 'HEAD^{tree}', cwd=tree)}'\n"
    helpers = "".join(_block(f"{name}() {{", "}") for name in HELPERS if f"\n{name}() {{\n" in TEXT)
    return (
        f"set -euo pipefail\nSUDO='{sudo}' INSTALL_OWNER=root INSTALL_GROUP=root USER_MANAGER='' ANCHOR_DIR='' ANCHOR_TREE=''\n"
        f"ROOT_DIR='{tree}' INSTALL_DIR='{tree}' FRONTEND_DIR='{tree}/frontend' BACKEND_DIR='{tree}/backend'\n"
        f"FRONTEND_HOST=192.0.2.10 usable_mb=8000 RELEASE_TAG='' ALERT_TIMERS=() LANDING_COMMIT={COMMIT}\n"
        "unset BALANCE_PREBUILT_FRONTEND BALANCE_UPDATE_CHANNEL\n"
        + (f"BALANCE_PREBUILT_FRONTEND='{prebuilt}'\n" if prebuilt else "") + anchor
        + "log_step() { :; }\nui_jobs() { :; }\nui_job() { :; }\nset_or_append_env() { :; }\nenv_last() { :; }\n"
        "repo_web_url() { :; }\nlanding_page_on() { return 0; }\nlanding_build_values() { return 1; }\n"
        "pause_alert_timers() { :; }\n"
        + helpers + _block("step_build() {", "}") + 'step_build\necho "REACHED-STEP-6"\n'
    )


def _plant(tree: Path, world: Path) -> None:
    """What the service user leaves in frontend/ between runs: an env file Next reads."""
    (tree / "frontend" / ".env.production.local").write_text(f'NODE_OPTIONS="--require {world}/planted.js"\n', encoding="utf-8")


def test_the_builds_run_as_the_service_user_and_the_planted_env_file_reaches_no_root_process(world: Path) -> None:
    tree = _tree(world)
    _plant(tree, world)
    env = _stand_ins(world, for_real=False, tamper=False)

    proc = subprocess.run(["bash", "-c", _step_5(world, tree, anchored=True)], cwd=world, env=env,
                          capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    calls = (world / "out" / "calls.log").read_text(encoding="utf-8").splitlines()
    builds = [line for line in calls if line.startswith("npm ")]
    assert len(builds) == 4, calls  # npm ci and the build, for the dashboard and for the landing
    assert [line for line in builds if " as balance in " not in line] == [], "root ran an npm of the build"
    assert "pdf-renderer as balance" in proc.stdout, proc.stdout
    assert (world / "out" / "marker").read_text(encoding="utf-8").strip() == "balance", "the planted require ran as root"


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can lend a folder to another user")
@pytest.mark.skipif(shutil.which("runuser") is None, reason="needs runuser")
def test_as_root_the_marker_the_planted_env_file_writes_is_not_roots(world: Path) -> None:
    """The issue's proof, for real: the service user is `nobody`, the folders are lent and taken back."""
    tree = _tree(world)
    _plant(tree, world)
    env = _stand_ins(world, for_real=True, tamper=False)

    proc = subprocess.run(["bash", "-c", _step_5(world, tree, anchored=True)], cwd=world, env=env,
                          capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    assert "REACHED-STEP-6" in proc.stdout
    assert (world / "out" / "marker").stat().st_uid == NOBODY, "the planted require ran as root"
    assert (tree / UNIT).stat().st_uid == 0, "frontend/ was not taken back before step 6"
    assert (tree / "frontend" / ".next").stat().st_uid == 0


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can lend a folder to another user")
@pytest.mark.skipif(shutil.which("runuser") is None, reason="needs runuser")
def test_a_tracked_file_the_build_changed_stops_the_run_before_step_6(world: Path) -> None:
    """Checked on the way back: a build of the service user's that rewrites the unit file step 6
    installs as root stops the run."""
    tree = _tree(world)
    env = _stand_ins(world, for_real=True, tamper=True)

    proc = subprocess.run(["bash", "-c", _step_5(world, tree, anchored=True)], cwd=world, env=env,
                          capture_output=True, text=True, timeout=60)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "REACHED-STEP-6" not in proc.stdout
    assert "a tracked file in" in proc.stderr, proc.stderr


def test_a_prebuilt_dashboard_with_a_landing_built_here_lends_only_the_landing(world: Path) -> None:
    """The dashboard comes as a verified bundle, root's to deploy, and its PDF renderer is root's as
    before; the landing is built from source, as the service user, with its npm cache in landing/."""
    tree = _tree(world)
    (tree / "backend" / ".env").write_text("", encoding="utf-8")
    (tree / "landing" / ".env.production.local").write_text(f'NODE_OPTIONS="--require {world}/planted.js"\n',
                                                          encoding="utf-8")
    _stub(tree / "scripts" / "install_prebuilt_bundle.sh", "exit 0\n")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "the bundle deploys", cwd=tree)
    env = _stand_ins(world, for_real=False, tamper=False)

    proc = subprocess.run(["bash", "-c", _step_5(world, tree, anchored=True, prebuilt=str(world / "bundle.tar.gz"))],
                          cwd=world, env=env, capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    builds = (world / "out" / "calls.log").read_text(encoding="utf-8").splitlines()
    assert builds == [f"npm ci as balance in {tree}/landing cache {tree}/landing/.npm-cache",
                      f"npm run build as balance in {tree}/landing cache {tree}/landing/.npm-cache"], builds
    assert "pdf-renderer as balance" not in proc.stdout, "the bundle's renderer is root's to install"
    assert (world / "out" / "marker").read_text(encoding="utf-8").strip() == "balance"


def test_run_through_sudo_the_builds_keep_the_variables_this_run_sets(world: Path) -> None:
    """The one-liner as a normal user runs the builds through sudo, whose env_reset drops every
    variable set or exported in front of it: telemetry went to Vercel again (#1961), the landing
    prerender lost its browser and its strictness, the memory cap and the operator's VITE_ values
    were gone. The stand-in sudo resets the environment the way sudo does. The commit step 3 read
    reaches the landing's build, and only that one (#2284)."""
    tree = _tree(world)
    env = {**_stand_ins(world, for_real=False, tamper=False), "VITE_UMAMI_HOST": "https://stats.example.org"}
    _stub(world / "stubs" / "sudo", 'exec env -i PATH="$PATH" "$@"\n')

    proc = subprocess.run(["bash", "-c", _step_5(world, tree, anchored=True, sudo="sudo")], cwd=world, env=env,
                          capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    browsers = f"{tree}/frontend/.playwright-browsers"
    seen = (world / "out" / "env.log").read_text(encoding="utf-8").splitlines()
    node = "node=--max-old-space-size=1536"
    vite = "vite=https://stats.example.org"
    assert seen == [
        f"npm ci telemetry= {node} browsers= strict= {vite} commit=",
        f"npm ci telemetry= {node} browsers={browsers} strict= {vite} commit=",
        f"npm run build telemetry= {node} browsers={browsers} strict=1 {vite} commit={COMMIT}",
        f"npm run build telemetry=1 {node} browsers={browsers} strict= {vite} commit=",
    ], seen
    assert f"pdf-renderer browsers {browsers}" in proc.stdout, proc.stdout
