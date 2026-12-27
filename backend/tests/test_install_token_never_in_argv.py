"""A token the installer is given never reaches git's arguments or .git/config.

A command's arguments are readable by every user of the box (the process list, /proc/<pid>/cmdline)
and land in logs; .git/config outlives the run. So the token, or a credential inside
BALANCE_REPO_URL or an existing origin, is taken out of the address and handed to git only by a
credential helper that reads a file of its own. These tests run install.sh's own pieces with a
`git` on PATH that writes down every command line it is given and then runs the real git.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

INSTALL_SH = Path(__file__).resolve().parents[2] / "install.sh"
UPSTREAM = "https://github.com/meetbalance-app/balance"
TOKEN = "fake-token-NeverInArgv-0123456789"
DERIVE_START = "# The repository a run fetches from, and its credential"
DERIVE_END = 'REPO_URL_PERSISTED="$(strip_url_credentials "$REPO_URL")"'


def _lines() -> list[str]:
    return INSTALL_SH.read_text(encoding="utf-8").splitlines()


def _block(start_line: str, end_line: str) -> str:
    lines = _lines()
    start = lines.index(start_line)
    return "\n".join(lines[start : lines.index(end_line, start + 1) + 1]) + "\n"


def _function(name: str) -> str:
    return _block(f"{name}() {{", "}")


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True,
                          env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"}).stdout.strip()


@pytest.fixture
def box(tmp_path: Path) -> dict[str, Path]:
    """A seed repository the public address is rewritten to, and a git that logs its arguments."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    _git("-c", "user.email=t@example.invalid", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "one", cwd=seed)
    _git("tag", "v1.0.0", cwd=seed)
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text(f'[url "{seed}"]\n\tinsteadOf = {UPSTREAM}\n[protocol "file"]\n\tallow = always\n', encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    argv_log = tmp_path / "argv.log"
    real_git = subprocess.run(["bash", "-c", "command -v git"], check=True, capture_output=True, text=True).stdout.strip()
    (stubs / "git").write_text(f'#!/bin/bash\nprintf "%s\\n" "$*" >> "{argv_log}"\nexec "{real_git}" "$@"\n', encoding="utf-8")
    (stubs / "git").chmod(0o755)
    return {"tmp": tmp_path, "seed": seed, "gitconfig": gitconfig, "stubs": stubs, "argv": argv_log}


def _run(box: dict[str, Path], body: str, args: list[str] | None = None, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    script = (
        f'set -euo pipefail\nSUDO=""\n'
        "trap '[[ -z \"${GIT_CRED_DIR:-}\" ]] || rm -rf \"$GIT_CRED_DIR\"' EXIT\n"
        f'REPO_URL_DEFAULT="{UPSTREAM}"\nINSTALL_DIR="{box["tmp"] / "opt-balance"}"\n'
        + _block('GH_TOKEN=""', 'unset GIT_TRACE_CURL GIT_CURL_VERBOSE GIT_TRACE_REDACT')
        + _block(DERIVE_START, DERIVE_END)
        + _function("repo_url_from_existing_origin")
        + _function("git_credential_open")
        + body
    )
    base = {k: v for k, v in os.environ.items() if k not in ("BALANCE_REPO_URL", "BALANCE_GH_TOKEN_FILE")}
    return subprocess.run(
        ["bash", "-c", script, "installer-under-test", *(args or [])],
        env={**base, "PATH": f"{box['stubs']}:{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": str(box["gitconfig"]),
             "GIT_TERMINAL_PROMPT": "0", **(env or {})},
        capture_output=True, text=True, timeout=60, check=False,
    )


# The command lines install.sh itself runs against the repository, in their own form.
CLONE_AND_ASK = (
    "repo_url_from_existing_origin\ngit_credential_open\n"
    'env "${GIT_CRED_ENV[@]}" git ls-remote --tags --refs "$REPO_URL" "v*" >/dev/null\n'
    'printf "protocol=https\\nhost=github.com\\n\\n" | env "${GIT_CRED_ENV[@]}" git credential fill\n'
    'git "${GIT_CRED[@]}" clone -q "$REPO_URL" "$INSTALL_DIR"\n'
    'git -C "$INSTALL_DIR" remote set-url origin "$REPO_URL_PERSISTED"\n'
    'git -C "$INSTALL_DIR" "${GIT_CRED[@]}" fetch -q origin --prune\n'
    # What git would be handed for github.com, through the same arguments.
    'printf "protocol=https\\nhost=github.com\\n\\n" | git "${GIT_CRED[@]}" credential fill\n'
    'echo "CRED_MODES=$(stat -c %a "$GIT_CRED_DIR" "$GIT_CRED_DIR/credential" | tr "\\n" " ")"\n'
)


@pytest.mark.parametrize("how", ["argument", "token-file", "env-file"])
def test_the_token_reaches_git_only_through_the_helper(box: dict[str, Path], how: str) -> None:
    token_file = box["tmp"] / "token"
    token_file.write_text(TOKEN + "\n", encoding="utf-8")
    args, env = {
        "argument": ([TOKEN, "--verbose"], {}),
        "token-file": ([f"--token-file={token_file}"], {}),
        "env-file": ([], {"BALANCE_GH_TOKEN_FILE": str(token_file)}),
    }[how]
    done = _run(box, CLONE_AND_ASK, args=args, env=env)
    assert done.returncode == 0, done.stderr

    assert f"password={TOKEN}" in done.stdout, "git is handed the token for github.com"
    assert "username=x-access-token" in done.stdout
    logged = box["argv"].read_text(encoding="utf-8")
    assert "clone" in logged and "ls-remote" in logged and "fetch" in logged
    assert TOKEN not in logged, "the token was in a git command line"
    config = (box["tmp"] / "opt-balance" / ".git" / "config").read_text(encoding="utf-8")
    assert TOKEN not in config and "credential" not in config, "the token or its helper was kept in .git/config"
    assert _git("remote", "get-url", "origin", cwd=box["tmp"] / "opt-balance") == UPSTREAM

    modes = re.search(r"^CRED_MODES=(\d+) (\d+)", done.stdout, re.M)
    assert modes and modes.groups() == ("700", "600"), "the credential and its directory are the run's alone"


def test_the_helper_answers_no_other_host(box: dict[str, Path]) -> None:
    done = _run(box, "git_credential_open\n"
                     'printf "protocol=https\\nhost=git.example.org\\n\\n" | GIT_ASKPASS=/bin/false git "${GIT_CRED[@]}" credential fill || echo REFUSED\n',
                args=[TOKEN])
    assert "REFUSED" in done.stdout and TOKEN not in done.stdout + done.stderr


def test_a_mixed_case_address_is_served_for_the_host_git_asks_for(box: dict[str, Path]) -> None:
    """git asks for the host as the address writes it, so the helper answers for that spelling (#2382)."""
    done = _run(box, 'git_credential_open\n'
                     'printf "protocol=https\\nhost=GitHub.com\\n\\n" | GIT_ASKPASS=/bin/false git "${GIT_CRED[@]}" credential fill\n',
                args=[TOKEN], env={"BALANCE_REPO_URL": "HTTPS://GitHub.com/me/balance"})
    assert done.returncode == 0, done.stderr
    assert f"password={TOKEN}" in done.stdout
    assert "WARNING" not in done.stderr


def test_a_credential_in_the_origin_is_its_own_and_never_an_argument(box: dict[str, Path]) -> None:
    """An install of a fork whose origin holds a credential, and a token given as well: the fork's
    credential is the one handed over, for the fork's host only; the token is for the public repository."""
    install_dir = box["tmp"] / "opt-balance"
    _git("init", "-q", str(install_dir), cwd=box["tmp"])
    _git("remote", "add", "origin", "https://me:p%40ss@git.example.org/me/balance", cwd=install_dir)
    done = _run(box, "repo_url_from_existing_origin\ngit_credential_open\n"
                     'printf "%s\\n" "$REPO_URL" "${GIT_CRED[*]}"\n'
                     'printf "protocol=https\\nhost=git.example.org\\n\\n" | git "${GIT_CRED[@]}" credential fill\n',
                args=[TOKEN])
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines[0] == "https://git.example.org/me/balance"
    assert "p@ss" not in lines[1] and "p%40ss" not in lines[1] and TOKEN not in lines[1]
    assert "username=me" in done.stdout and "password=p@ss" in done.stdout
    assert TOKEN not in done.stdout


def test_without_a_token_git_is_given_no_helper(box: dict[str, Path]) -> None:
    done = _run(box, 'git_credential_open\necho "n=${#GIT_CRED[@]} dir=$GIT_CRED_DIR"\n')
    assert done.stdout.strip() == "n=0 dir="


def test_an_unreadable_token_file_stops_the_run(box: dict[str, Path]) -> None:
    done = _run(box, "echo REACHED\n", args=[f"--token-file={box['tmp'] / 'missing'}"])
    assert done.returncode != 0 and "REACHED" not in done.stdout
    assert "token file" in done.stderr


def test_every_command_that_reaches_the_repository_carries_the_helper() -> None:
    """clone, fetch and ls-remote of the repository's address, wherever install.sh runs them."""
    found = []
    for n, line in enumerate(_lines(), 1):
        code = line.split("#", 1)[0] if line.lstrip().startswith("#") else line
        if re.search(r"\bgit\b.*\b(clone|fetch|ls-remote|pull)\b", code) and not code.lstrip().startswith("echo"):
            found.append((n, line))
    assert found, "no network git command found: the check reads the wrong thing"
    for n, line in found:
        if 'clone "$ROOT_DIR"' in line:
            continue  # a clone of the local checkout this run came from
        assert '"${GIT_CRED[@]}"' in line or 'env "${GIT_CRED_ENV[@]}"' in line, \
            f"install.sh:{n} reaches the repository without the helper: {line.strip()}"


def test_no_address_is_built_with_the_token_and_the_run_cleans_up() -> None:
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert not re.search(r"\$\{?GH_TOKEN\}?@", text), "an address is built with the token in it"
    on_exit = _function("on_exit")
    assert 'rm -rf "$GIT_CRED_DIR"' in on_exit, "on_exit removes the credential's directory"


@pytest.mark.parametrize("userinfo", ["me:a%5Cb\\\\x", "me:a%00b"])
def test_a_credential_with_a_backslash_or_nul_is_refused(box: dict[str, Path], userinfo: str) -> None:
    done = _run(box, "echo REACHED\n", env={"BALANCE_REPO_URL": f"https://{userinfo}@git.example.org/me/balance"})
    assert done.returncode != 0 and "REACHED" not in done.stdout


@pytest.mark.parametrize(("url", "user", "password", "left"), [
    ("https://u:p@ss@git.example.org/me/balance", "u", "p@ss", "https://git.example.org/me/balance"),
    ("HTTPS://tok@git.example.org/me/balance", "x-access-token", "tok", "HTTPS://git.example.org/me/balance"),
])
def test_the_whole_userinfo_is_taken_out(box: dict[str, Path], url: str, user: str, password: str, left: str) -> None:
    """git reads the userinfo to the last @, and a scheme in any case."""
    done = _run(box, 'git_credential_open\necho "URL=$REPO_URL"\n'
                     'printf "protocol=https\\nhost=git.example.org\\n\\n" | git "${GIT_CRED[@]}" credential fill\n',
                env={"BALANCE_REPO_URL": url})
    assert done.returncode == 0, done.stderr
    assert f"URL={left}" in done.stdout and f"username={user}" in done.stdout and f"password={password}" in done.stdout


def test_a_token_with_a_control_character_is_refused(box: dict[str, Path]) -> None:
    done = _run(box, "echo REACHED\n", args=["ghp_a\x07b"])
    assert done.returncode != 0 and "REACHED" not in done.stdout


def test_the_copy_is_handed_the_token_in_a_file_not_its_command_line() -> None:
    assert "exec_a_copy " in _function("run_from_a_copy")
    body = _function("exec_a_copy")
    exec_line = next(line for line in body.splitlines() if "exec bash" in line)
    assert '"$@"' not in exec_line and "args[@]" in exec_line
    assert 'BALANCE_GH_TOKEN_FILE="$copy/token"' in body
