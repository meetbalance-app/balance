#!/usr/bin/env python3
"""PreToolUse guard — run gitleaks on what a `git commit` will hold, before it runs.

Wired in settings.json on `Bash` with NO `if` condition, and that is a fix rather
than an oversight. It used to carry `if: "Bash(git commit*)"`, a PREFIX pattern —
so it fired on `git commit -m x` and not on `git add . && git commit -m x`, which
is how commits are actually written. Measured 22 August 2026: every commit of a
long session went through the compound form and this hook never ran once. The
substring check below is the real gate and always was; the `if` only decided
whether the process started. If gitleaks finds a secret in the staged tree, the
commit is denied. Never prints the secret. Fails OPEN if gitleaks is missing — the
pre-commit hook scans locally and CI runs a full-history gitleaks scan.

AND THE SUBSTRING CHECK WAS THE SAME MISTAKE ONE LAYER DOWN. `"git commit" in command` reads what
a command LOOKS like. `git -c core.editor=true commit -F msg` — the form every apply script
writes — does not contain that substring, so this scan skipped exactly the commits that carry a
reviewed patch. It asks `_invokes_git_commit` now, imported from the commit guard rather than
copied: two hooks agreeing about what a commit is only stays true if there is one answer.

AND IT SCANNED THE INDEX BEFORE THE COMMAND HAD FILLED IT (#1382). This runs before the command,
so `git add -A && git commit -m x` and `git commit -am x` were scanned against the index as it
stood before their own staging — the very files being committed were never read. The commit guard
met the same hole and closed it by modelling the command (`_will_stage`); this does the same with
the same patterns: a throwaway copy of the index gets the command's own `git add` (or, for
`commit -a`, every tracked change), and gitleaks reads that copy through `GIT_INDEX_FILE`. The
real index is never written, nor since #1943 the repository's objects: the copy's `git add` writes
its blobs into a git directory of the hook's own. Paths the commit itself names
(`git commit -m x a.txt`, `-i`, `-o`) are staged into the copy too, because git commits their
working-tree content. What the model cannot see: a `git add` or commit behind a variable or a
script, and a path relative to a directory other than the one the commit runs in — those are
scanned as they stand in the index, which is what this hook did for every commit before.

AND IT SCANNED ITS OWN CHECKOUT, WHATEVER THE COMMAND COMMITTED (#1943). `cd <clone> && git commit`,
`git -C <clone> commit` and a shell that already stood in a work clone were each scanned against
the index of the checkout holding this hook. Now every repository a commit in the command may land
in is scanned (`_places`): the shell starts where the payload says, a `cd` that begins the line or
follows a `;` moves it, one in a subshell, a branch, a loop or beside `&&`/`||` may not run, so
after it the shell may stand on either side, and one in a pipeline or behind a lone `&` moves
nothing; a command that names git runs there, or where its `env -C`, `sudo -D` or `git -C` sends
it, and so does each commit the commit guard's reading finds (`_git_calls`). A string handed to a
shell (`bash -c`, a heredoc) and a `$(…)` are read the same way. What it cannot follow refuses the
commit: a directory it cannot read (`cd "$X"`) or that is not there yet (the command may make it),
a relative `cd` under a CDPATH, `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` (on the line or behind
`env`/`sudo`), `--git-dir`, `--work-tree`, a git that xargs or find hands words, `eval`, `source`
and a function. And nothing of the scanned repository is trusted or run: its config, hooks and the rest
of `.git/info` are never read (the scan borrows its objects, HEAD, index and exclude patterns
through a git directory of the hook's own, so no fsmonitor, filter, textconv or external diff of
it runs, and whose own attributes diff every file as text, so a `-diff` or `binary` attribute hides
no hunk, #2177), and the rules are this checkout's `.gitleaks.toml`, read beside no `.gitleaksignore` of
its. A finding that only the reached repository's own config allows is refused until this
checkout's allows it too.

ONE BUDGET FOR THE WHOLE HOOK (`BUDGET_S`), below the timeout settings.json gives it: every git
call and the scan share one deadline, so a long list of named paths cannot run the harness's
clock out — a killed hook lets the commit through unscanned. `test_hook_wiring.py` holds the
setting above this number. When the budget itself runs out — the scan, or the staging model, still
running — the commit is REFUSED (#1370). It used to exit 0 there, which is the same unscanned pass
the budget exists to prevent, one step earlier. So is an error while it prepares or runs the scan
(#1943): a scan that did not finish is no clean scan. A missing gitleaks still fails open, as above.
Reading where a commit lands (`_places`) runs before any git call checks the deadline, and a long
or deeply nested command kept it busy past the harness's timeout (75 to 111 s), so an alarm at the
budget refuses a commit whose reading has not finished by then (#2554). It is armed before the
question whether the command commits at all, since an `eval` chain kept that reading busy as long;
until it answers, only a line that names git or a commit is refused, and any other passes as it did.
"""
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
# Below the 60 s settings.json gives this hook (see the docstring).
BUDGET_S = 50.0
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from guard_commit_message import (
        _GIT_ADD,
        _HEREDOC,
        _SHELL_STDIN_HEAD,
        _SWEEPS,
        _git_calls,
        _invokes_git_commit,
        _real_heredoc,
    )
except Exception:  # pragma: no cover — fail OPEN, as this hook does everywhere else
    _GIT_ADD = _HEREDOC = _SHELL_STDIN_HEAD = _SWEEPS = _git_calls = _real_heredoc = None

    def _invokes_git_commit(command: str) -> bool:
        return "commit" in command


# `git add -A`, `--all`, `.` and `:/` take untracked files as well; `-u` takes tracked changes only.
_TAKES_UNTRACKED = re.compile(r"(?:^|\s)(?:-A|--all|\.|:/)(?:\s|$)")
# `git commit` options whose value is the next word, so that word is not read as a flag cluster.
_COMMIT_VALUE_OPTS = {"-m", "-F", "-c", "-C", "-t", "--message", "--file", "--author", "--date",
                      "--template", "--reuse-message", "--reedit-message", "--fixup", "--squash",
                      "--cleanup", "--trailer"}


def _commit_takes_all(command: str) -> bool:
    """Whether a `git commit` here stages every tracked change itself: `-a`, `--all`, `-am …`."""
    return _commit_shape(command)[0]


def _commit_shape(command: str) -> tuple[bool, list[str]]:
    """What a `git commit` here takes by itself: every tracked change (`-a`, `--all`), and the paths
    it names (`git commit -m x a.txt`), whose working-tree content git commits without staging."""
    takes_all = False
    named: list[str] = []
    for segment in re.split(r"&&|\|\||;|\n", command):
        try:
            tokens = shlex.split(segment)
        except ValueError:
            continue
        if "commit" not in tokens:
            continue
        skip = False
        rest = tokens[tokens.index("commit") + 1:]
        for i, tok in enumerate(rest):
            if skip:
                skip = False
            elif tok == "--":
                named += rest[i + 1:]
                break
            elif tok == "--all":
                takes_all = True
            elif tok in _COMMIT_VALUE_OPTS:
                skip = True
            elif tok.startswith("--"):
                continue
            elif tok.startswith("-"):
                for ch in tok[1:]:
                    if ch == "a":
                        takes_all = True
                    # This letter takes the rest of the word as its value (`-uall`, `-Skey`).
                    if ch in "mFcCtuS":
                        break
            else:
                named.append(tok)
    return takes_all, named


def _staging(command: str) -> tuple[str | None, list[str]]:
    """What the command stages before its commit runs: a sweep (`-A` or `-u`), and the paths it
    names."""
    if _GIT_ADD is None or _SWEEPS is None or _HEREDOC is None:
        return None, []
    # A heredoc body is the commit message, and a message may well say "git add -A"; a `<<` in a
    # comment opens none (#2177).
    text = _HEREDOC.sub(
        lambda m: m.group(0) if not _real_heredoc(command, m)
        else " " + m["rest"] + ("\n" + m["body"] + "\n" if m["rest"].strip() else ""),
        command,
    )
    sweep: str | None = None
    paths: list[str] = []
    for m in _GIT_ADD.finditer(text):
        args = m.group(1)
        if _SWEEPS.search(args):
            sweep = "-A" if sweep == "-A" or _TAKES_UNTRACKED.search(args) else "-u"
            continue
        try:
            words = shlex.split(args)
        except ValueError:
            words = args.split()
        paths += [w for w in words if not w.startswith("-")]
    takes_all, named = _commit_shape(text)
    if sweep is None and takes_all:
        sweep = "-u"
    return sweep, paths + named


# What git would run of a repository's own while a question is asked of it (#1943).
_INERT = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")
# Variables that name the repository, the work tree or the index a commit uses, whatever directory
# the shell stands in.
_REPO_VARIABLES = {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}


def _git(args: list[str], cwd: Path, deadline: float) -> subprocess.CompletedProcess[str]:
    """One git question asked in `cwd`, with nothing of the repository's run (`_INERT`)."""
    return subprocess.run(["git", *_INERT, *args], cwd=str(cwd), capture_output=True, text=True,
                          timeout=min(5.0, _left(deadline)), env={**os.environ, "LC_ALL": "C"})


def _wrapper_dirs(argv: list[str]) -> list[str]:
    """The directories `env -C` and `sudo -D` (`--chdir`) start the command they run in."""
    import _shell_words as sw

    out: list[str] = []
    for i, word in enumerate(argv):
        name = word.rsplit("/", 1)[-1]
        flag = {"env": "-C", "sudo": "-D"}.get(name)
        j = i + 1
        while flag and j < len(argv) and (argv[j].startswith("-") or (name == "env" and "=" in argv[j])):
            option = argv[j]
            if option in (flag, "--chdir"):
                out.append(argv[j + 1] if j + 1 < len(argv) else "")
            elif option.startswith("--chdir="):
                out.append(option.split("=", 1)[1])
            elif option.startswith(flag) and len(option) > 2:
                out.append(option[2:])
            j += 2 if option in sw.WRAPPER_VALUE_FLAGS[name] else 1
    return out


# The words that open and close a compound command: a `cd` inside one may or may not run.
_COMPOUND = {"if": 1, "case": 1, "while": 1, "until": 1, "for": 1, "select": 1, "fi": -1, "esac": -1, "done": -1}
# Commands that run git with words of their own: a subcommand or a directory xargs reads from a pipe,
# a `{}` find or parallel fills in.
_FEEDERS = {"xargs", "find", "parallel"}
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh", "ash", "hush", "mksh"}
# How deep strings handed to shells are followed; past it, the commit is refused.
_NESTED = 4


def _reached(chain: list[str], bases: list[Path]) -> list[Path] | str:
    """The directories `chain` (one `cd`, or a `git -C` and the ones after it) reaches from each of
    `bases`; why that cannot be told when a step cannot be read, or a directory it reaches is not
    there to enter: the command may make it first (`mkdir`, `git init`, `git clone`), and a repository
    that is not there yet cannot be scanned (#1943 review)."""
    import _shell_words as sw

    for step in chain:
        if isinstance(step, sw.Unread) or re.search(r"[$`]", step):
            return f"`{step}`, a directory it cannot read"
        step = os.path.expanduser(step)
        bases = [Path(os.path.normpath(Path(step) if os.path.isabs(step) else b / step)) for b in bases]
    missing = next((b for b in bases if not (b.is_dir() and os.access(b, os.X_OK))), None)
    if missing is not None:
        return f"`{missing}`, which is no directory to enter yet (the command may make it)"
    return bases


def _handed(runs: list[str]) -> str | None:
    """The command line `runs` hands to another shell: `bash -c '…'` (`-lc`, `-o pipefail -c`, and
    `runuser`/`flock -c`, which `unwrap` makes one), or `su -c '…'`; None when it hands none."""
    name = runs[0].rsplit("/", 1)[-1] if runs else ""
    k = 1
    while name in _SHELLS and k < len(runs) and runs[k][:1] in ("-", "+"):
        if runs[k] in ("-o", "+o", "-O", "+O"):
            k += 2
            continue
        if runs[k][0] == "-" and not runs[k].startswith("--") and "c" in runs[k][1:]:
            return runs[k + 1] if k + 1 < len(runs) else ""
        k += 1
    if name == "su":
        return next((runs[j + 1] for j in range(1, len(runs) - 1) if runs[j] in ("-c", "--command")), None)
    return None


def _places(command: str, start: Path, nested: int = 0) -> list[Path] | str:
    """Every directory a commit in the command may run in, or why that cannot be told (#1943).

    The shell starts at `start`. A `cd` or `pushd` that begins the line or follows a `;`, and that a
    `;`, a newline or `&&` follows, moves it; one in a subshell, a branch, a loop or beside `&&` or
    `||` may not run, so from then on the shell may stand on either side of it; and one in a pipeline
    or behind a lone `&` runs in a subshell of its own and moves nothing (#1943 review). A command
    that names git runs where the shell may stand, or where its own `env -C`, `sudo -D` or `git -C`
    sends it, and so does each commit the commit guard's reading finds (`_git_calls`: an alias). A
    string handed to a shell (`bash -c`, `su -c`, a heredoc), and a `$(…)`, is read the same way from
    where it starts. Refused: a directory it cannot read or that is not there yet, a relative `cd`
    under a CDPATH, a variable or an option that names the repository or the index — on the line,
    or handed on by `env` or `sudo` — a git that xargs, find or parallel hands words of its own, and
    a command that moves the shell where this cannot follow (`eval`, `source`, a function).
    """
    import _shell_words as sw

    fed: list[str] = []  # the bodies of heredocs a shell reads as its commands

    def body(m: re.Match[str]) -> str:
        if _real_heredoc is not None and not _real_heredoc(command, m):
            return m.group(0)
        if "<<" in m["rest"]:
            fed.append("<<")  # a second heredoc on the line: its body is in this one's (#2235 review)
        head = command[command.rfind("\n", 0, m.start()) + 1:m.start()] + "<<"
        if m["rest"].strip() or _SHELL_STDIN_HEAD is not None and _SHELL_STDIN_HEAD.search(head):
            fed.append(m["body"])  # the rest of the opening line may hand the body to a shell
        return " " + m["rest"]

    text = _HEREDOC.sub(body, command) if _HEREDOC is not None else command
    if "<<" in fed:
        return "it opens a second heredoc on one line, whose body this scan cannot place"
    variables = sw.assignments(text)
    named = sorted(_REPO_VARIABLES & set(variables))
    if named:
        return f"it sets `{named[0]}`, which names the repository or the index a commit uses"
    if sw.functions(text)[0]:
        return "it defines a function, and a `cd` in one moves the shell that calls it"
    cdpath = any(variables.get("CDPATH", [])) or bool(os.environ.get("CDPATH"))
    possible, seen, landing = [start], [start], []
    env = sw.Env(variables)
    depth = 0  # how deep the line stands in subshells and compound commands
    parts = sw.split(text)
    handed: list[tuple[str, list[Path]]] = []  # (a command line another shell runs, where it starts)
    for n, (op, segment) in enumerate(parts):
        after = parts[n + 1][0] if n + 1 < len(parts) else ""
        tokens = sw._lex(segment)[0]
        words = [t[1].text for t in tokens if t[0] == "word" and isinstance(t[1], sw.Word)]
        first = next((k for k, t in enumerate(tokens) if t[0] == "word"), len(tokens))
        inside = depth + sum(1 for t in tokens[:first] if t[:2] == ("paren", "("))
        depth += sum({"(": 1, ")": -1}.get(str(t[1]), 0) for t in tokens if t[0] == "paren")
        depth += _COMPOUND.get(words[0], 0) if words else 0
        handed += [(inner, list(possible)) for inner in sw.substitutions(segment) if "git" in inner]
        cmd = sw.simple(segment)
        for argv in sw.argvs(cmd.words, env):
            runs = sw.unwrap(argv)
            given = argv[:len(argv) - len(runs)] if argv[len(argv) - len(runs):] == runs else argv
            named = sorted({w.split("=", 1)[0] for w in given if sw.ASSIGN_RE.match(w)} & _REPO_VARIABLES)
            if named:
                return f"it hands `{named[0]}` to the command it runs, which names the repository or the index"
            name = runs[0].rsplit("/", 1)[-1] if runs else ""
            if name in ("eval", "source", "."):
                return f"it runs `{name}`, which can move the shell where this scan cannot follow"
            if name in ("cd", "pushd", "popd"):
                end = runs.index("--") if "--" in runs else len(runs)
                options = [w for w in runs[1:end] if w[:1] in ("-", "+") and w != "-"]
                targets = [w for w in runs[1:end] if w not in options] + runs[end + 1:]
                if name == "popd" or targets[:1] == ["-"] or (name == "pushd" and not targets) or any(
                        re.fullmatch(r"[+-]\d+", w) for w in options):
                    possible = list(seen)  # back to a place it stood before: any of them
                    continue
                if len(targets) > 1 or any(not re.fullmatch(r"-[LPe@]+", w) for w in options):
                    return f"it runs `{' '.join(runs)}`, a move this scan does not read"
                target = targets[0] if targets else "~"
                if cdpath and not re.match(r"(?:/|~|\.\.?(?:/|$))", target):
                    return f"it moves to `{target}` under a CDPATH, which can send it anywhere"
                reached = _reached([target], possible)
                if isinstance(reached, str):
                    return f"it moves to {reached}"
                if after in ("|", "&"):
                    continue  # a pipeline's command and a background job run in a subshell
                sure = op in ("", ";", "\n") and after in ("", ";", "\n", "&&") and not inside and words[:1] == [name]
                possible = list(dict.fromkeys(reached if sure else possible + reached))
                seen = list(dict.fromkeys(seen + possible))
                continue
            bases: list[Path] | str = possible
            for wrapped in _wrapper_dirs(argv):
                bases = _reached([wrapped], possible)
                if isinstance(bases, str):
                    return f"it runs a command in {bases}"
            inner = _handed(runs)
            if inner is not None:
                handed.append((inner, bases))
                continue
            if "git" not in segment:
                continue
            call = sw.git_call(runs, sw.environment(variables, cmd))
            if name in _FEEDERS:
                call = next((c for c in (sw.git_call(runs[k:]) for k in range(1, len(runs))) if c is not None), None)
                if call is not None and (call.sub is None or "{" in call.sub or any("{" in d for d in call.cdirs)
                                         or {"-execdir", "-okdir"} & set(runs)):
                    return f"it runs git with words `{name}` hands it, which can name any repository"
            if call is not None and (call.git_dir is not None or call.work_tree is not None):
                return "it names the repository with `--git-dir` or `--work-tree`"
            if call is not None and call.cdirs:
                bases = _reached(list(call.cdirs), bases)
                if isinstance(bases, str):
                    return f"it runs git in {bases}"
            landing += bases
    handed += [(b, seen) for b in fed]  # a heredoc's shell may start wherever the shell stood
    for inner, bases in handed:
        for base in bases:
            found = _places(inner, base, nested + 1) if nested < _NESTED else "it nests shells deeper than this reads"
            if isinstance(found, str):
                return found
            landing += found
    trees = [tree for tree, sub, _args in (_git_calls(command, start)[0] if _git_calls else []) if sub == "commit"]
    for tree in trees:
        if re.search(r"[$`]", str(tree)):
            return f"it commits in `{tree}`, a directory it cannot read"
        # That reading takes the `-` of `cd -` and `cd -P` for a directory; the reading above has them.
        if not tree.is_dir() and not any(part.startswith("-") for part in tree.parts):
            return f"it commits in `{tree}`, which is no directory yet (the command may make it)"
    return list(dict.fromkeys([t for t in trees if t.is_dir()] + (landing or possible)))


def _repos(command: str, start: Path, deadline: float) -> list[tuple[Path, Path]] | str:
    """(the top of the repository, the directory in it the command's paths are read from) for every
    repository a commit in the command may land in, or why that cannot be told (#1943). A place in
    no repository holds no commit; one where git cannot open the repository it is in refuses."""
    places = _places(command, start)
    if isinstance(places, str):
        return places
    found: dict[Path, Path] = {}
    for place in places:
        out = _git(["rev-parse", "--show-toplevel"], place, deadline)
        if out.returncode == 0 and out.stdout.strip():
            found.setdefault(Path(out.stdout.strip()), place)
        elif "not a git repository" not in out.stderr:
            return f"git cannot open the repository at {place}: {out.stderr.strip()[:200]}"
    return list(found.items())


def _scan_env(top: Path, tree: Path, scratch: Path, sweep: str | None, paths: list[str],
              deadline: float) -> dict[str, str]:
    """The environment the scan reads the repository at `top` through, with the command's staging on
    it, its paths read from `tree`.

    A git directory of the hook's own in `scratch` borrows the repository's objects and its HEAD,
    and a copy of its index takes the command's `git add` (#1382). The repository's config, hooks and
    `.git/info` are never read, so no program they name runs — an fsmonitor, a filter, a textconv
    or an external diff (#1943) — and nothing is written into it: not its index, not its objects.
    The scan itself reads the index and HEAD only, through an empty work tree.
    """
    out = _git(["rev-parse", "--path-format=absolute", "--git-common-dir", "--git-path", "index",
                "--show-object-format"], tree, deadline)
    common, index, fmt = (out.stdout.split("\n") + ["", "", ""])[:3]
    if out.returncode != 0 or not common or not fmt:
        raise RuntimeError(f"git cannot open the repository at {top}")
    head = _git(["rev-parse", "--verify", "-q", "HEAD"], tree, deadline).stdout.strip()
    gitdir = scratch / "git" / ".git"
    subprocess.run(["git", *_INERT, "init", "-q", f"--object-format={fmt}", str(gitdir.parent)],
                   capture_output=True, check=True, timeout=min(5.0, _left(deadline)))
    (gitdir / "objects" / "info" / "alternates").write_text(f"{common}/objects\n")
    # Its exclude patterns are patterns, nothing that runs: without them `git add -A` takes files the
    # real one leaves out.
    (gitdir / "info").mkdir(exist_ok=True)
    if (Path(common) / "info" / "exclude").is_file():
        shutil.copyfile(Path(common) / "info" / "exclude", gitdir / "info" / "exclude")
    # A `-diff` or `binary` attribute — tracked, staged, or in a global attributes file — turns every
    # hunk the scan reads into "Binary files differ"; the git directory's own attributes come first,
    # and they say every file is diffed as text (#2177).
    (gitdir / "info" / "attributes").write_text("* diff\n")
    if head:
        (gitdir / "HEAD").write_text(f"{head}\n")
    copy = scratch / "index"
    if Path(index).is_file():
        shutil.copyfile(index, copy)
    env = {**os.environ, "GIT_DIR": str(gitdir), "GIT_WORK_TREE": str(top), "GIT_INDEX_FILE": str(copy),
           "GIT_CONFIG_COUNT": "2", "GIT_CONFIG_KEY_0": "core.fsmonitor", "GIT_CONFIG_VALUE_0": "false",
           "GIT_CONFIG_KEY_1": "core.hooksPath", "GIT_CONFIG_VALUE_1": "/dev/null"}
    if sweep and subprocess.run(["git", "add", sweep], cwd=str(tree), env=env,
                                capture_output=True, timeout=min(10.0, _left(deadline))).returncode != 0:
        raise RuntimeError(f"`git add {sweep}` could not be modelled in {top}")
    # One at a time: a path git refuses (ignored, or not there yet) must not drop the rest.
    for path in paths:
        if (tree / path).exists():
            subprocess.run(["git", "add", "--", path], cwd=str(tree), env=env,
                           capture_output=True, timeout=min(10.0, _left(deadline)))
    (scratch / "empty").mkdir()
    return {**env, "GIT_WORK_TREE": str(scratch / "empty")}


def _left(deadline: float) -> float:
    """Seconds left on the hook's one budget; a call past it raises TimeoutExpired at once."""
    return max(deadline - time.monotonic(), 0.01)


def _deny(reason: str) -> None:
    signal.setitimer(signal.ITIMER_REAL, 0)  # the answer is written whole, whatever the budget says
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))
    sys.exit(0)


def _out_of_time(_signum, _frame) -> None:
    _deny(
        f"BLOCKED — the secret scan of what this commit will hold did not finish inside its "
        f"{BUDGET_S:g}s budget, so the commit is refused rather than let through unscanned (#2554). "
        "Run the commit as a command of its own, from the repository it is for."
    )


def main():
    deadline = time.monotonic() + BUDGET_S
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # fail-open

    command = (data.get("tool_input") or {}).get("command") or ""
    if shutil.which("gitleaks") is None:
        sys.exit(0)  # fail-open: pre-commit + preflight still scan
    named = re.search(r"git|commit", command)
    signal.signal(signal.SIGALRM, _out_of_time if named else lambda *_: sys.exit(0))
    signal.setitimer(signal.ITIMER_REAL, _left(deadline))
    try:
        commits = _invokes_git_commit(command)
    except Exception:
        commits = True  # it could not tell in time (an alias lookup ran long): scan it anyway
    if not commits:
        sys.exit(0)  # matcher/`if` should gate this, but double-check
    signal.signal(signal.SIGALRM, _out_of_time)

    # `-c` NAMES THE CONFIG RATHER THAN RELYING ON THE WORKING DIRECTORY. Measured 2026-08-22:
    # gitleaks loads the `.gitleaks.toml` beside its source, and without one falls back to the
    # default rules with no warning. Naming the file costs one flag and takes this hook out of that
    # class of surprise for good. And it is THIS checkout's file, whichever repository is scanned
    # (#1943): a `.gitleaks.toml` or `.gitleaksignore` in the repository a commit lands in could
    # silence every finding, so the scan's source is an empty directory and the rules are named.
    cwd = data.get("cwd")
    start = Path(cwd) if isinstance(cwd, str) and os.path.isdir(cwd) else Path.cwd()
    sweep, paths = _staging(command)
    proc = top = None
    try:
        with tempfile.TemporaryDirectory() as work:
            repos = _repos(command, start, deadline)
            if isinstance(repos, str):
                _deny(
                    f"BLOCKED — the secret scan cannot tell which repository this commit lands in: "
                    f"{repos}. Run the commit as a command of its own, from the repository it is for."
                )
            for k, (top, tree) in enumerate(repos):
                env = _scan_env(top, tree, Path(work) / str(k), sweep, paths, deadline)
                proc = subprocess.run(
                    ["gitleaks", "protect", "--staged", "--redact", "--no-banner",
                     "-c", str(REPO_ROOT / ".gitleaks.toml"), "--source", env["GIT_WORK_TREE"]],
                    cwd=env["GIT_WORK_TREE"], capture_output=True, text=True,
                    timeout=min(30.0, _left(deadline)), env=env,
                )
                if proc.returncode != 0:
                    break
    except subprocess.TimeoutExpired:
        _deny(
            f"BLOCKED — the secret scan of what this commit will hold did not finish inside its "
            f"{BUDGET_S:g}s budget, so the commit is refused rather than let through unscanned. "
            "Run it again; if it keeps happening, stage less at once or run "
            "`gitleaks protect --staged` yourself before committing."
        )
    except Exception as exc:  # an error in the scan is no clean scan (#1943)
        _deny(
            f"BLOCKED — the secret scan of what this commit will hold failed: {type(exc).__name__}: "
            f"{str(exc)[:300]}. The commit is refused rather than let through unscanned; run "
            "`gitleaks protect --staged` in the repository yourself to see why."
        )
    signal.setitimer(signal.ITIMER_REAL, 0)  # the scan answered: its verdict stands, not the clock

    if proc is not None and proc.returncode != 0:
        _deny(
            f"BLOCKED — gitleaks flagged a potential secret in what this commit will hold in {top}: "
            "the staged changes plus whatever this command stages first. "
            "Do NOT commit. Never print the secret value: report only its file+"
            "location, remove it from the staged content (and from history if it was "
            "ever committed), then re-stage. Details are redacted; "
            f"gitleaks exit {proc.returncode}."
        )

    sys.exit(0)


if __name__ == "__main__":
    main()
