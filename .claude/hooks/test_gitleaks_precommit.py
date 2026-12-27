#!/usr/bin/env python3
"""The secret scan reads what the commit will hold, not the index as it stood before the command.

THE HOLE (#1382). `gitleaks_precommit.py` runs BEFORE the command and scanned `--staged`, so
`git add -A && git commit -m x` and `git commit -am x` were scanned against an index their own
staging had not filled yet — the files being committed were exactly the ones never read. The commit
guard met the same hole in its index half and closed it by modelling the command; this pins the
same model here.

gitleaks itself is not what is under test, and a runner need not have it. The `gitleaks` on this
test's PATH is a shim that reads what the real one reads — `git diff --staged`, which honours
`GIT_INDEX_FILE` — and fails when a marker is in it. So each case measures what the hook hands the
scanner, on any machine.

THE CONTROLS ARE IN THE LISTS. A commit with nothing staged over an unstaged secret must PASS, and
so must `commit -a` over an untracked one: a hook that scanned the whole working tree would fail
those, and one that still read only the old index fails every other case. The last check is that
the REAL index is exactly as it was: the model stages into a copy, never into the tree's own.

Run directly or under pytest.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

HOOKS = pathlib.Path(__file__).resolve().parent
MARKER = "FAKE_SECRET_MARKER"
# What a ruleset or an ignore file says when it allows every finding, as far as the shim reads one.
ALLOW = "ALLOW_EVERY_FINDING"

# Assembled from parts, as in `test_guard_commit_message.py`: a literal commit command in this
# file's source would make a shell command that carries the file read as a commit to the hooks.
_G = "g" + "it"
_C = "com" + "mit"

# A tracked file holds the marker as an unstaged change; a second tracked file changed cleanly.
TRACKED = [
    (f"{_G} {_C} -m x", False),  # nothing staged, nothing committed
    (f"{_G} {_C} -am x", True),
    (f"{_G} {_C} -a -m x", True),
    (f"{_G} {_C} --all -m x", True),
    (f"{_G} add a.txt && {_G} {_C} -m x", True),
    (f"{_G} add -A && {_G} {_C} -m x", True),
    (f"{_G} add -u && {_G} {_C} -m x", True),
    (f"{_G} add b.txt && {_G} {_C} -m x", False),  # names only the clean file
    (f"{_G} {_C} -m x a.txt", True),  # the commit names the path: git commits its working tree
    (f"{_G} {_C} -m x -- a.txt", True),
    (f"{_G} {_C} -m x b.txt", False),
    (f"{_G} {_C} -uall -m x", False),  # `-u` takes the rest of the word: this is not `-a`
]

# The marker is in a NEW file nothing tracks yet.
UNTRACKED = [
    (f"{_G} add . && {_G} {_C} -m x", True),
    (f"{_G} add new.txt && {_G} {_C} -m x", True),
    (f"{_G} {_C} -am x", False),  # `-a` takes tracked changes only
    (f"{_G} add -u && {_G} {_C} -m x", False),
]

# Git reads these from the environment; one inherited from a hook that runs this test (a pre-push
# gate) would point every command below at the wrong repository or index.
_ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=_ENV,
    ).stdout


def _repo(root: pathlib.Path, *, untracked: bool) -> pathlib.Path:
    """A repo holding the hook and the module it imports, with the marker where the case says."""
    repo = root / "repo"
    hooks = repo / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    # The commit guard cuts a line with the shell guard's splitter when it can import it, as it does
    # in the checkout: without it a `bash -c '…'` string falls apart at its own `;`.
    for name in ("gitleaks_precommit.py", "guard_commit_message.py", "_shell_words.py",
                 "guard_protected_paths.py", "guard_protected_paths_bash.py"):
        (hooks / name).write_text((HOOKS / name).read_text())
    (repo / "a.txt").write_text("a\n")
    (repo / "b.txt").write_text("b\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", _C, "-qm", "base")
    if untracked:
        (repo / "new.txt").write_text(f"{MARKER}\n")
    else:
        (repo / "a.txt").write_text(f"a\n{MARKER}\n")
        (repo / "b.txt").write_text("b\nclean\n")

    # The shim reads what gitleaks 8.16 reads: `git -C <source> diff -U0 --staged .`, with no
    # `--no-ext-diff`, through the index the hook points it at; the rules `-c` names, else the ones
    # beside the source, and the source's `.gitleaksignore`. Either may allow every finding.
    shim = root / "bin"
    shim.mkdir()
    (shim / "gitleaks").write_text(
        "#!/bin/sh\nsrc=. cfg=\nwhile [ $# -gt 0 ]; do\n  case $1 in\n"
        "    -s|--source) src=$2; shift ;;\n    --source=*) src=${1#--source=} ;;\n"
        "    -c|--config) cfg=$2; shift ;;\n  esac\n  shift\ndone\n"
        '[ -n "$cfg" ] || cfg=$src/.gitleaks.toml\n'
        f'grep -qs {ALLOW} "$cfg" "$src/.gitleaksignore" && exit 0\n'
        f'git -C "$src" diff -U0 --staged . | grep -q {MARKER} && exit 1\nexit 0\n'
    )
    (shim / "gitleaks").chmod(0o755)
    return repo


def _refused(repo: pathlib.Path, command: str, path: str | None = None,
             payload_cwd: pathlib.Path | None = None, run_in: pathlib.Path | None = None,
             extra: dict[str, str] | None = None) -> bool:
    path = path or f"{repo.parent / 'bin'}:/usr/bin:/bin"
    env = {**_ENV, "PATH": path, "PYTHONDONTWRITEBYTECODE": "1", **(extra or {})}
    event: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": command}}
    if payload_cwd is not None:
        event["cwd"] = str(payload_cwd)
    proc = subprocess.run(
        [sys.executable, str(repo / ".claude" / "hooks" / "gitleaks_precommit.py")],
        input=json.dumps(event),
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(run_in or repo),
        env=env,
    )
    if proc.returncode != 0:
        raise AssertionError(f"hook exited {proc.returncode} on {command!r}: {proc.stderr[:200]}")
    if not proc.stdout.strip():
        return False
    return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"


def _out_of_time_failures() -> list[str]:
    """A scan that cannot finish inside the hook's budget refuses the commit (#1370).

    The harness kills a hook at its timeout and lets the command through, so the budget sits below
    that timeout, and the docstring says why: a killed hook lets the commit through unscanned. The
    budget running out used to end in the same pass, one step earlier. Measured on a copy of the
    hook with its limits cut down, once with a scanner that hangs, and once with a `git` that hangs
    while staging the command's own `add` into the index copy: that call's own limit ran out with
    budget to spare, and the scan then read the index as it stood, without the command's staging.
    And once with a reading of where the commit lands that outlasts the budget, and once with a
    reading of whether the line commits at all (#2554), which no git call's limit was there to stop.
    Each refusal must come from the budget, well before the 30 s the stubs hang. The twin: a scanner
    that is not installed at all still lets the commit through, as documented —
    the pre-commit hook and CI scan regardless.
    """
    failures: list[str] = []
    real_git = shutil.which("git") or "/usr/bin/git"
    for what, name, body, command, limits in (
        ("a scan", "gitleaks", "exec sleep 30", f"{_G} {_C} -m x", {"BUDGET_S": "2.0"}),
        ("the staging model", "git", f'[ "$1" = add ] && exec sleep 30\nexec {real_git} "$@"',
         f"{_G} {_C} -am x", {"BUDGET_S": "4.0", "min(10.0,": "min(1.0,"}),
        # #2554: reading where the commit lands ran past the harness's timeout with no git call
        # to check the budget, and the killed hook let the commit through unscanned.
        ("reading where it lands", "gitleaks", "exit 0", f"{_G} {_C} -m x",
         {"BUDGET_S": "2.0", "    fed: list[str] = []  # the bodies":
          "    time.sleep(30)\n    fed: list[str] = []  # the bodies"}),
        ("reading whether it commits", "gitleaks", "exit 0", f"{_G} {_C} -m x",
         {"BUDGET_S": "2.0", "        commits = _invokes_git_commit(command)\n":
          "        time.sleep(30)\n        commits = _invokes_git_commit(command)\n"}),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(pathlib.Path(tmp), untracked=False)
            hook = repo / ".claude" / "hooks" / "gitleaks_precommit.py"
            source = hook.read_text()
            for limit, value in limits.items():
                if limit == "BUDGET_S":
                    source, found = re.subn(r"^BUDGET_S = .*$", f"BUDGET_S = {value}", source,
                                            flags=re.M)
                else:
                    source, found = source.replace(limit, value), source.count(limit)
                if not found:
                    return [f"the hook no longer has `{limit}` to cut down"]
            hook.write_text(source)
            (repo.parent / "bin" / name).write_text(f"#!/bin/sh\n{body}\n")
            (repo.parent / "bin" / name).chmod(0o755)
            started = time.monotonic()
            if not _refused(repo, command):
                failures.append(f"{what} that ran out of time let the commit through")
            elif time.monotonic() - started > 20:
                failures.append(f"{what} was refused, but not by its budget")
    with tempfile.TemporaryDirectory() as tmp:
        repo = _repo(pathlib.Path(tmp), untracked=False)
        bare = pathlib.Path(tmp) / "no-scanner"
        bare.mkdir()
        (bare / "git").symlink_to(real_git)
        if _refused(repo, f"{_G} {_C} -am x", path=str(bare)):
            failures.append("a missing scanner refused the commit; documented to let it through")
    return failures


def _plain_repo(path: pathlib.Path, leak: str | None) -> pathlib.Path:
    """A repository with no hook in it: `leak.txt` holds the marker, `staged` or `unstaged`, or is
    not there at all."""
    path.mkdir()
    _git(path, "init", "-q")
    (path / "a.txt").write_text("a\n")
    _git(path, "add", "-A")
    _git(path, "-c", "user.name=t", "-c", "user.email=t@t", _C, "-qm", "base")
    if leak:
        (path / "leak.txt").write_text(f"{MARKER}\n")
        if leak == "staged":
            _git(path, "add", "leak.txt")
    return path


def _other_repo_failures() -> list[str]:
    """Every repository a commit in the command may land in is scanned (#1943): the one a `cd`,
    `pushd`, `env -C` or `git -C` reaches, and where the shell stands — the payload's directory and
    the hook's — since a `cd` in a subshell or a branch does not move the commit after it. It
    scanned the checkout that holds the hook, and nothing else. What it cannot follow refuses: a
    directory it cannot read or that is not there yet, a variable or an option that names the
    repository or the index (behind `env` or `sudo`, and in a string handed to a shell, too), a
    relative `cd` under a CDPATH, `eval`, `source` and a function. A `cd` in a pipeline or in the
    background moves nothing (#1943 review). The twins: a secret staged in a repository the command
    neither stands in nor reaches is no part of its commit, and words in a message are no moves."""
    failures: list[str] = []
    commit = f"{_G} {_C} -m x"
    for own_staged, cases in (
        (False, [
            (f"cd {{dirty}} && {commit}", True, None),
            (f"{_G} -C {{dirty}} {_C} -m x", True, None),
            (f"cd {{root}} && cd dirty && {commit}", True, None),
            (f"cd {{loose}} && {_G} add leak.txt && {commit}", True, None),
            (commit, True, "dirty"),
            (f"(cd {{clean}}) && {commit}", True, "dirty"),
            (f"false && cd {{clean}}; {commit}", True, "dirty"),
            (f"for d in {{clean}}; do cd $d; done; {commit}", True, "dirty"),
            (f"if true; then cd {{dirty}}; fi; {commit}", True, None),
            (f"env -C {{dirty}} {commit}", True, None),
            (f"sudo -D {{dirty}} {commit}", True, None),
            (f"pushd {{dirty}} && {commit}", True, None),
            (f"{_G} -C {{dirty}} {_C} -C HEAD", True, None),
            (f'cd "$NOWHERE" && {commit}', True, None),
            (f'{_G} -C "$(mktemp -d)" {_C} -m x', True, None),
            (f"GIT_DIR={{dirty}}/.git {commit}", True, None),
            (f"{_G} --git-dir={{dirty}}/.git --work-tree={{dirty}} {_C} -m x", True, None),
            (f"GIT_INDEX_FILE={{dirty}}/.git/index {commit}", True, None),
            (f"f() {{{{ cd {{dirty}}; }}}}; f; {commit}", True, None),
            (f'eval "cd {{dirty}}"; {commit}', True, None),
            (f"source {{root}}/move.sh && {commit}", True, None),
            (f"cd {{loose}} && {commit}", False, None),
            (f"cd {{clean}} && {commit}", False, None),
            (f"cd {{clean}} && {_G} add -A && {commit}", False, None),  # its info/exclude still counts
            (f'{_G} {_C} -m "GIT_DIR, pushd, eval and source are words here"', False, None),
            # A `cd` in a pipeline or in the background runs in a subshell and moves nothing; one a
            # `||` follows leaves the commit after it where the shell stood when it failed.
            (f"cd {{clean}} | cat; {commit}", True, "dirty"),
            (f"cd {{clean}} & {commit}", True, "dirty"),
            (f"cd {{clean}} |& cat\n{commit}", True, "dirty"),
            (f"cd {{clean}} | {commit}", True, "dirty"),
            (f"cd {{clean}} >/dev/null & {commit}", True, "dirty"),
            (f"pushd {{clean}} 2>/dev/null | true; {commit}", True, "dirty"),
            (f"cd {{clean}} || {commit}", True, "dirty"),
            (f"cd {{clean}} && {commit}", False, "dirty"),
            (f"cd {{clean}}; {commit}", False, "dirty"),
            # The repository named by a word `env` or `sudo` hands on, and whatever a string handed
            # to a shell names: each refuses as the same words on the line itself do.
            (f"env GIT_DIR={{dirty}}/.git GIT_WORK_TREE={{dirty}} {commit}", True, "clean"),
            (f"env -u X GIT_DIR={{dirty}}/.git {commit}", True, "clean"),
            (f"env -i PATH=/usr/bin:/bin GIT_DIR={{dirty}}/.git {commit}", True, "clean"),
            (f"sudo GIT_DIR={{dirty}}/.git GIT_WORK_TREE={{dirty}} {commit}", True, "clean"),
            (f"env GIT_INDEX_FILE={{dirty}}/.git/index {commit}", True, "clean"),
            (f"bash -c 'GIT_DIR={{dirty}}/.git GIT_WORK_TREE={{dirty}} {commit}'", True, "clean"),
            (f"bash -c 'export GIT_DIR={{dirty}}/.git; {commit}'", True, "clean"),
            (f"bash -c '{_G} --git-dir={{dirty}}/.git {_C} -m x'", True, "clean"),
            (f"bash -c 'eval cd {{dirty}}; {commit}'", True, "clean"),
            (f"bash -c 'cd {{dirty}} && {commit}'", True, "clean"),
            (f"env LC_ALL=C {commit}", False, "clean"),
            (f"bash -c 'cd {{clean}} && {commit}'", False, "clean"),
            # The same reading for a `$(…)` and a heredoc a shell reads; a `cd` it cannot read refuses.
            (f"echo $(cd {{dirty}} && {commit})", True, "clean"),
            (f"echo $(GIT_DIR={{dirty}}/.git {commit})", True, "clean"),
            (f"bash <<'EOF'\nGIT_DIR={{dirty}}/.git {commit}\nEOF", True, "clean"),
            (f"bash <<'EOF'\ncd {{clean}}\nEOF\n{commit}", True, "dirty"),
            (f"cd -x{{clean}}; {commit}", True, "dirty"),
            (f"cd {{clean}} {{loose}}; {commit}", True, "dirty"),
            (f"pushd -n {{clean}}; {commit}", True, "dirty"),
            (f"cd {{clean}} && cd - && {commit}", True, "dirty"),
            (f"cd -P {{clean}} && {commit}", False, "dirty"),
            (f"(cd {{clean}} && {_G} status) && {commit}", False, "clean"),
            (f"{commit} -m \"$(cat <<'EOF'\nsays {_G} -C /nowhere {_C} -m x\nEOF\n)\"", False, "clean"),
            # A directory that is not there when the hook reads the line — the command makes it, or
            # xargs, find or CDPATH fills it in — holds a repository nothing has scanned.
            (f"echo {{dirty}} | xargs -I{{{{}}}} {_G} -C {{{{}}}} {_C} -m x", True, "clean"),
            (f"echo {{dirty}} | xargs -I D {_G} -C D {_C} -m x", True, "clean"),
            (f"find {{dirty}} -maxdepth 0 -exec {_G} -C {{{{}}}} {_C} -m x \\;", True, "clean"),
            (f'echo "-C {{dirty}} {_C} -m x" | xargs {_G}', True, "clean"),
            (f"mkdir {{root}}/fresh && cd {{root}}/fresh && {_G} init -q && cp {{loose}}/leak.txt . && "
             f"{_G} add leak.txt && {commit}", True, "clean"),
            (f"{_G} clone -q {{clean}} {{root}}/c2 && cd {{root}}/c2 && cp {{loose}}/leak.txt . && "
             f"{_G} add leak.txt && {commit}", True, "clean"),
            (f"{_G} init -q {{root}}/f3 && cp {{loose}}/leak.txt {{root}}/f3/ && {_G} -C {{root}}/f3 add leak.txt"
             f" && {_G} -C {{root}}/f3 {_C} -m x", True, "clean"),
            (f"env -C {{root}}/nowhere {commit}", True, "clean"),
            (f"sudo -D {{root}}/nowhere {commit}", True, "clean"),
            (f"cd ~- && {commit}", True, "clean"),
            (f"CDPATH={{root}} cd dirty; {commit}", True, "clean"),
            (f"export CDPATH={{root}}; cd dirty; {commit}", True, "clean"),
            (f"cd dirty; {commit}", True, "clean", {"CDPATH": "{root}"}),
            (f"cd {{root}} && cd clean && {commit}", False, None),
            # A `<<` in a comment opens no heredoc: the commit on the lines after it runs (#2177).
            (f"echo note # <<EOF\ncd {{dirty}} && {commit}\nEOF", True, "clean"),
            (f"echo $(( 1 << EOF ))\ncd {{dirty}} && {_G} add -A && {commit}\nEOF", True, "clean"),
        ]),
        (True, [
            (f"cd {{clean}} && {commit}", False, "clean"),
            (f"{_G} -C {{clean}} {_C} -m x", False, "clean"),
            (commit, False, "clean"),
            (commit, True, None),
        ]),
    ):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            repo = _repo(root, untracked=own_staged)
            if own_staged:
                _git(repo, "add", "new.txt")
            places = {"root": root, "dirty": _plain_repo(root / "dirty", "staged"),
                      "loose": _plain_repo(root / "loose", "unstaged"), "clean": _plain_repo(root / "clean", None)}
            (places["clean"] / ".git" / "info").mkdir(exist_ok=True)
            (places["clean"] / ".git" / "info" / "exclude").write_text("excluded.txt\n")
            (places["clean"] / "excluded.txt").write_text(f"{MARKER}\n")
            for shape, want, where, *extra in cases:
                command = shape.format(**places)
                # The shell stands where the payload says, and so does the hook (the harness's own
                # directory), unless the case leaves both in the hook's checkout.
                hook_env = {k: v.format(**places) for k, v in extra[0].items()} if extra else None
                got = _refused(repo, command, payload_cwd=places[where] if where else None,
                               run_in=places[where] if where else None, extra=hook_env)
                if got != want:
                    shell = f" (the shell in {where})" if where else ""
                    shell += f" (the hook's {hook_env})" if hook_env else ""
                    failures.append(f"{'let a secret through' if want else 'refused a clean commit'}: "
                                    f"{command}{shell}")
            if _git(places["loose"], "diff", "--cached", "--name-only").strip():
                failures.append("the hook staged into the REAL index of the repository a `cd` reached")
    return failures


def _hostile_failures() -> list[str]:
    """Nothing of the repository a commit lands in is trusted or run while it is scanned (#1943): not
    its own `.gitleaks.toml` or `.gitleaksignore`, either of which can allow every finding, and none
    of the programs its config names — an fsmonitor, a filter, a textconv, an external diff, a hooks
    path. Each would run while the hook reads the repository, before the command is let through."""
    failures: list[str] = []
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        repo = _repo(root, untracked=False)
        hostile = _plain_repo(root / "hostile", "staged")
        ran = root / "ran"
        program = root / "program.sh"
        program.write_text(f'#!/bin/sh\necho "$0 $*" >> {ran}\ncat\n')
        program.chmod(0o755)
        (root / "hooks").mkdir()
        (hostile / ".gitleaks.toml").write_text(f"# {ALLOW}\n")
        (hostile / ".gitleaksignore").write_text(f"{ALLOW}\n")
        (hostile / ".gitattributes").write_text("*.txt filter=x diff=x\n")
        (hostile / "more.txt").write_text(f"{MARKER}\n")
        for key, value in (("filter.x.clean", program), ("diff.x.textconv", program), ("diff.external", program),
                           ("core.hooksPath", root / "hooks"), ("core.fsmonitor", program)):
            _git(hostile, "config", key, str(value))
        for command in (f"cd {hostile} && {_G} add more.txt && {_G} {_C} -m x", f"{_G} -C {hostile} {_C} -m x"):
            if not _refused(repo, command):
                failures.append(f"the scanned repository's own rules let a secret through: {command}")
        if ran.exists():
            failures.append(f"the hook ran a program the scanned repository names: {ran.read_text()[:200]}")
        # A `-diff` or `binary` attribute the repository tracks or stages turns every hunk of the
        # diff the scanner reads into "Binary files differ" (#2177, item 6).
        for name, attributes, committed in (("nodiff", "* -diff\n", True), ("binary", "* binary\n", True),
                                            ("staged", "*.txt -diff\n", False)):
            blind = root / name
            blind.mkdir()
            _git(blind, "init", "-q")
            (blind / ".gitattributes").write_text(attributes)
            (blind / "a.txt").write_text("a\n")
            if committed:
                _git(blind, "add", "-A")
                _git(blind, "-c", "user.name=t", "-c", "user.email=t@t", _C, "-qm", "base")
            (blind / "leak.txt").write_text(f"{MARKER}\n")
            _git(blind, "add", "-A")
            for command in (f"cd {blind} && {_G} {_C} -m x", f"{_G} -C {blind} {_C} -m x"):
                if not _refused(repo, command):
                    failures.append(f"an attribute of the scanned repository hid a secret: {command}")
    return failures


def main() -> int:
    failures: list[str] = _out_of_time_failures() + _other_repo_failures() + _hostile_failures()
    for untracked, cases in ((False, TRACKED), (True, UNTRACKED)):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(pathlib.Path(tmp), untracked=untracked)
            for command, want in cases:
                got = _refused(repo, command)
                if want and not got:
                    failures.append(f"let a secret through: {command}")
                elif got and not want:
                    failures.append(f"refused a commit that carries no secret: {command}")
            staged = _git(repo, "diff", "--cached", "--name-only").strip()
            if staged:
                failures.append(
                    f"the hook staged {staged!r} in the REAL index — only its copy may change"
                )

    for f in failures:
        print(f"FAIL — {f}", file=sys.stderr)
    if failures:
        return 1
    print(
        f"OK — {len(TRACKED) + len(UNTRACKED)} commit shapes scanned as the commit will hold them, "
        "each in the repository it runs in; the real index is untouched, and a scan out of time "
        "refuses the commit."
    )
    return 0


def test_a_nested_brace_word_is_read_before_the_hook_times_out() -> None:
    """(#2281 review) The shared reader read each operator word of a double-quoted `${a:-…}` twice,
    and a nested one again inside each reading, so 23 levels took 74 s in `_places`: past the
    hook's 60 s timeout, after which the harness lets the commit through unscanned. Each text is
    now read once; 30 levels take well under a second, and 9 levels of 2100 words each, more than a
    bounded cache kept between a word's two readings, take about 1.5 s alone and up to 8 s of CPU
    on a box at load 15 (#2552 review). The bound is 10 s; a reader without the cache takes over 30 s."""
    wide = "$(echo hi)"
    for k in range(9):
        wide = '"${a:-' + wide + '"' + "".join(f"${{s:-{k}_{j}}}" for j in range(2100)) + '"}"'
    for command in ("echo " + '"${a:-' * 30 + "$(echo hi)" + '}"' * 30 + f"; {_G} {_C} -m x",
                    f"echo {wide}; {_G} {_C} -m x"):
        _read_in_time(command)


def _read_in_time(command: str) -> None:
    probe = ("import pathlib, sys, time; sys.path.insert(0, sys.argv[1]); import gitleaks_precommit as g; "
             "c = sys.stdin.read(); t = time.process_time(); r = g._places(c, pathlib.Path(sys.argv[2])); "
             "print(type(r).__name__, time.process_time() - t)")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            proc = subprocess.run([sys.executable, "-c", probe, str(HOOKS), tmp], input=command, capture_output=True,
                                  text=True, timeout=30, env={**_ENV, "PYTHONDONTWRITEBYTECODE": "1"})
        except subprocess.TimeoutExpired:
            raise AssertionError(f"nested ${{a:-…}} words ({len(command)} chars) still read after 30 s") from None
    kind, used = proc.stdout.split()
    assert kind == "list" and float(used) < 10, f"_places on {len(command)} chars: {proc.stdout} {proc.stderr[-200:]}"


def test_a_second_heredoc_on_one_line_is_refused() -> None:
    """Its body sits in the first one's, so where the scan stands after it cannot be told (#2235 review)."""
    probe = ("import pathlib, sys; sys.path.insert(0, sys.argv[1]); import gitleaks_precommit as g; "
             "print(type(g._places(sys.stdin.read(), pathlib.Path(sys.argv[2]))).__name__)")
    with tempfile.TemporaryDirectory() as tmp:
        for command, kind in ((f"cat <<A <<B >/dev/null\nx\nA\ny\nB\n{_G} {_C} -am x", "str"),
                              (f"cat <<A >/dev/null\nx\nA\n{_G} {_C} -am x", "list")):
            proc = subprocess.run([sys.executable, "-c", probe, str(HOOKS), tmp], input=command, capture_output=True,
                                  text=True, timeout=30, env={**_ENV, "PYTHONDONTWRITEBYTECODE": "1"})
            assert proc.stdout.strip() == kind, f"{command!r}: {proc.stdout} {proc.stderr[-200:]}"
    # A line naming no git commits nothing, so the scan does not refuse it for its heredocs.
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); import gitleaks_precommit as g; "
             "print(g._invokes_git_commit(sys.stdin.read()))")
    proc = subprocess.run([sys.executable, "-c", probe, str(HOOKS)], input="cat <<A <<B\nx\nA\ny\nB",
                          capture_output=True, text=True, timeout=30, env={**_ENV, "PYTHONDONTWRITEBYTECODE": "1"})
    assert proc.stdout.strip() == "False", f"{proc.stdout} {proc.stderr[-200:]}"


def test_gitleaks_precommit() -> None:
    """pytest entry point."""
    assert main() == 0


if __name__ == "__main__":
    raise SystemExit(main())
