"""A run whose git cannot read the installation's branch says what git refused (#3026).

Run from inside the installation, step 3 reads the branch first. When that read failed, its error
was thrown away and the refusal read "on branch '?', not main": its reader went looking for a branch,
while the cause was, for example, an include in `.git/config` that the service user's git is not
allowed to follow (#2731). The refusal itself stays; only its words change. What git said is quoted
on one line, with every URL credential taken out, since the configuration it quotes is the service
user's to write.

These run the real step 3 of install.sh in place, with the stand-ins of
test_install_git_runs_as_the_service_user.py for a box with a service user, and those of
test_install_remote_url.py for a first install.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from tests.test_install_git_runs_as_the_service_user import (  # noqa: F401 — the world fixture, requested by name
    _git,
    _installation,
    _run,
    _step_3,
    world,
)
from tests.test_install_remote_url import INSTALL_SH, _block, _run_in_place


def _refused(root: Path, key: str) -> tuple[str, str, int, str, str]:
    install, fork, _newest = _installation(root)
    _git("config", key, "/dev/null", cwd=install)
    before = _git("rev-parse", "HEAD", cwd=install)
    proc = _run(
        root, _step_3(install, install) + "echo REACHED-THE-BUILD\n", for_real=False, fork=fork
    )
    return proc.stdout, proc.stderr, proc.returncode, before, _git("rev-parse", "HEAD", cwd=install)


def test_an_include_in_the_config_is_named_in_the_refusal(world: Path) -> None:  # noqa: F811 — the fixture imported above, requested by name
    stdout, stderr, code, before, after = _refused(world, "include.path")

    assert code == 1, stdout + stderr
    assert "REACHED-THE-BUILD" not in stdout
    assert after == before
    assert "on branch '?'" not in stderr
    refusal = next(line for line in stderr.splitlines() if "NOT UPDATING" in line)
    assert "NOT UPDATING (git could not read the branch in " in refusal, stderr
    assert "names another file for git to read (include.path)" in refusal, stderr
    assert refusal.endswith("and not installing either: this run stops here (#2190)."), refusal


def test_a_credential_in_what_git_refused_is_not_shown(world: Path) -> None:  # noqa: F811 — the fixture imported above, requested by name
    stdout, stderr, code, _before, _after = _refused(
        world,
        "includeIf.hasconfig:remote.*.url:https://someone:fixture-secret@example.invalid/x.path",
    )

    assert code == 1, stdout + stderr
    assert "fixture-secret" not in stderr and "someone" not in stderr, stderr
    refusal = next(line for line in stderr.splitlines() if "NOT UPDATING" in line)
    assert (
        "names another file for git to read" in refusal
        and "https://example.invalid/x.path" in refusal
    ), refusal


def test_without_a_service_user_git_own_error_is_shown(tmp_path: Path) -> None:
    """A first install: root's git reads the branch, and its own error reaches the message."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    _git(
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@t",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "seed",
        cwd=seed,
    )
    install = tmp_path / "opt-balance"
    _git("clone", "-q", "-b", "main", str(seed), str(install), cwd=tmp_path)
    before = _git("rev-parse", "HEAD", cwd=install)
    _git("config", "core.repositoryformatversion", "99", cwd=install)

    _head, not_updated, stderr = _run_in_place(
        tmp_path, install_dir=install, env={"GH_TOKEN": "", "BALANCE_REPO_URL": str(seed)}
    )

    assert "on branch '?'" not in stderr
    assert not_updated.startswith(f"git could not read the branch in {install}: "), not_updated
    assert "repositoryformatversion" in not_updated or "repo version" in not_updated, not_updated
    assert (
        f"NOT UPDATING ({not_updated}): building the code that is already in {install}." in stderr
    ), stderr
    config = install / ".git" / "config"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "repositoryformatversion = 99", "repositoryformatversion = 0"
        ),
        encoding="utf-8",
    )
    assert _git("rev-parse", "HEAD", cwd=install) == before


def test_what_git_said_is_cleaned_before_it_is_quoted(tmp_path: Path) -> None:
    """The line that cleans git's words, as install.sh has it: control bytes out before the
    credential strip (a byte between a credential and its `@` hid it), one line, 400 characters."""
    [line] = [
        line
        for line in INSTALL_SH.read_text(encoding="utf-8").splitlines()
        if "branch_why=" in line
    ]
    said = tmp_path / "said"
    said.write_bytes(
        b"ERROR: fatal: https://someone:fixture-canary\r@example.invalid/x \x1b[31mred\x1b[0m \xff\n"
        + b"second line "
        + b"y" * 1000
        + b"\n"
    )
    script = (
        _block("strip_url_credentials() {", "}")
        + f'branch_err="{said}"\n'
        + line
        + '\nprintf "%s" "$branch_why"\n'
    )
    why = subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        check=True,
        env={"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
    ).stdout

    assert b"fixture-canary" not in why and b"someone" not in why, why
    assert why.startswith(b"fatal: https://example.invalid/x [31mred[0m  second line yyy"), why
    assert all(32 <= byte < 127 for byte in why), why
    assert len(why) == 400
