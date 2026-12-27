"""The local gate walks two paths CI walks (#2189, point 2).

The box has only mawk, so an awk program gawk refuses passed every local stage and failed in CI;
and every local stage runs as root, so the non-root branches of the restore and update tests
never ran before CI. `scripts/check_awk_programs.py` parses the repo's awk programs under gawk,
here a stand-in that refuses the name gawk refuses; `scripts/unprivileged_restore_update_tests.sh`
runs the restore and update tests as uid 65534, here with `id` and `unshare` standing in.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
AWK_CHECK = REPO / "scripts" / "check_awk_programs.py"
UNPRIVILEGED = REPO / "scripts" / "unprivileged_restore_update_tests.sh"
PREFLIGHT = REPO / "scripts" / "release_preflight.sh"

# gawk stops on a `-v load=` (it reserves the name for `@load`); this one does too, and records
# every program it is handed.
_GAWK = f"""#!{shutil.which("bash")}
printf '%s\\n' "$*" >> "$GAWK_LOG"
for arg in "$@"; do
  case "$arg" in load=*) echo "gawk: fatal: cannot use gawk builtin \\`load' as variable name" >&2; exit 2 ;; esac
done
exit 0
"""


def _bin(tmp_path: Path, **stubs: str) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    for name, body in stubs.items():
        (folder / name).write_text(body, encoding="utf-8")
        (folder / name).chmod(0o755)
    return folder


def _awk(tmp_path: Path, *files: Path, gawk: bool = True) -> subprocess.CompletedProcess[str]:
    folder = _bin(tmp_path, **({"gawk": _GAWK} if gawk else {}))
    return subprocess.run(
        [sys.executable, str(AWK_CHECK), *map(str, files)],
        env={"PATH": str(folder), "GAWK_LOG": str(tmp_path / "gawk.log")},
        capture_output=True, text=True, timeout=60,
    )


def test_the_awk_stage_refuses_a_program_gawk_refuses(tmp_path: Path) -> None:
    script = tmp_path / "box_load.sh"
    script.write_text(
        "#!/usr/bin/env bash\n"
        "line() {\n"
        '  awk -v load="$1" -v cores="$2" \'BEGIN {\n'
        '    printf "load %s on %s cores\\n", load, cores\n'
        "  }'\n"
        "}\n"
        "free -m | awk -F: '/^Mem:/{print $2}'\n",
        encoding="utf-8",
    )

    answer = _awk(tmp_path, script)

    assert answer.returncode == 1, answer.stdout + answer.stderr
    assert f"{script}:3: gawk: fatal: cannot use gawk builtin `load' as variable name" in answer.stdout
    assert "refused 1 of 2 awk program(s)" in answer.stdout
    handed = (tmp_path / "gawk.log").read_text(encoding="utf-8")
    assert "-v load=0 -v cores=0 -- BEGIN {" in handed, "the program goes to gawk with its own -v names"
    assert "--pretty-print=/dev/null" in handed, "parsed, never run"


def test_the_awk_stage_parses_every_program_of_the_repo(tmp_path: Path) -> None:
    runner = REPO / "scripts" / "lib" / "stage_runner.sh"

    answer = _awk(tmp_path, runner)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert "-v avg=0 -v cores=0 -v a=0 -v b=0 -- BEGIN {" in (tmp_path / "gawk.log").read_text(encoding="utf-8")


def test_without_gawk_the_awk_stage_says_so_and_passes(tmp_path: Path) -> None:
    answer = _awk(tmp_path, REPO / "scripts" / "lib" / "stage_runner.sh", gawk=False)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert "NOT RUN: gawk is not installed" in answer.stdout


def _unprivileged(tmp_path: Path, uid: str, namespace: bool) -> subprocess.CompletedProcess[str]:
    log = tmp_path / "unshare.log"
    folder = _bin(
        tmp_path,
        id=f'#!/usr/bin/env bash\n[ "$1" = -un ] && echo runner || echo {uid}\n',
        unshare=(
            "#!/usr/bin/env bash\n"
            f'printf \'%s\\n\' "$*" >> "{log}"\n'
            + ("exit 0\n" if namespace else "exit 1\n")
        ),
    )
    return subprocess.run(
        ["bash", str(UNPRIVILEGED)],
        env={**os.environ, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True, text=True, timeout=60,
    )


def test_as_root_the_restore_and_update_tests_run_again_as_uid_65534(tmp_path: Path) -> None:
    answer = _unprivileged(tmp_path, "0", namespace=True)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    probe, run = (tmp_path / "unshare.log").read_text(encoding="utf-8").splitlines()
    assert probe == "--user --map-user=65534 true"
    assert run.startswith("--user --map-user=65534 env -u VIRTUAL_ENV .venv/bin/python -m pytest")
    for name in ("test_restore_pre_update_snapshot.py", "test_update_names_its_copy.py"):
        assert f"tests/{name}" in run.split()


def test_where_the_box_allows_no_namespace_the_stage_says_so_and_passes(tmp_path: Path) -> None:
    answer = _unprivileged(tmp_path, "0", namespace=False)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert "NOT RUN: this box allows no user namespace" in answer.stdout
    assert (tmp_path / "unshare.log").read_text(encoding="utf-8").splitlines() == ["--user --map-user=65534 true"]


def test_not_root_the_stage_has_nothing_to_add(tmp_path: Path) -> None:
    answer = _unprivileged(tmp_path, "1001", namespace=True)

    assert answer.returncode == 0, answer.stdout + answer.stderr
    assert "running as runner already" in answer.stdout
    assert not (tmp_path / "unshare.log").exists()


def test_the_gate_runs_both_stages() -> None:
    gate = PREFLIGHT.read_text(encoding="utf-8")
    assert 'run_stage "awk programs parse under gawk" python3 scripts/check_awk_programs.py' in gate
    assert (
        'slow_stage "backend: restore and update tests as a non-root user" '
        "bash scripts/unprivileged_restore_update_tests.sh"
    ) in gate
