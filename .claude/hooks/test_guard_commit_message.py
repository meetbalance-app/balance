#!/usr/bin/env python3
"""Behaviour lock for the commit guard.

It refuses two things: a commit MESSAGE that would put a private path or an internal name into
public history, and a commit that would CARRY a path this session may not change — through its
index, `-a`, the paths it names, or a `git add` in the same command (#1370).

The index half had a hole for three weeks, and it is the reason this file exists. The hook runs
BEFORE the command, so `git diff --cached` describes the index as it is *now* — and
`git add <path> && git commit -m x` stages the file after that look. Empty index at the gate,
full index at the commit, protected file straight through. A check that inspects state the
command is about to CREATE has to model the command, not the state.

Cases that need a dirty working tree create one in a throwaway repo, so nothing here depends on
what /opt/balance happens to be holding. Run directly or under pytest.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HOOK = pathlib.Path(__file__).with_name("guard_commit_message.py")
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

# A path the rule list protects, and one it does not — both must exist in the repo's own layout
# so the imported regexes match the way they do in a real session.
PROTECTED = "frontend/src/components/dashboard/category-trend-card.tsx"
FREE = "frontend/src/lib/i18n/messages/nl.json"


def _run(
    command: str, cwd: pathlib.Path | None = None, env: dict[str, str] | None = None,
) -> tuple[int, str]:
    # THE REPO COMES FROM THE WORKING DIRECTORY, not from an environment variable. That variable
    # was a door: point it at an empty repo and every protected path in the real one disappears,
    # which turns the one hook standing on the commit into a no-op. A hook is a child of the agent
    # runtime, so its working directory is the one thing the command being checked cannot set.
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(HOOK)],
        input=payload,
        capture_output=True,
        text=True,
        timeout=20,
        cwd=str(cwd or REPO_ROOT),
        env=None if env is None else {**os.environ, **env},
    )
    return proc.returncode, proc.stdout + proc.stderr


def _fake_repo(tmp: pathlib.Path, dirty: list[str]) -> pathlib.Path:
    """A git repo with `dirty` as uncommitted modifications, at the real paths."""
    subprocess.run(["git", "init", "-q", str(tmp)], check=True)
    subprocess.run(["git", "-C", str(tmp), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(tmp), "config", "user.name", "t"], check=True)
    for rel in dirty:
        p = tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("before\n")
    subprocess.run(["git", "-C", str(tmp), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp), "commit", "-qm", "seed"], check=True)
    for rel in dirty:
        (tmp / rel).write_text("after\n")
    return tmp


def test_message_refuses_a_private_path() -> None:
    # The fixture has to BE the shape the hook rejects, so it trips `check_public_tree.py` as
    # well — correctly, because a literal pointer into the gitignored tree is exactly what that
    # gate exists for. Marked with the gate's own per-line exception rather than smuggled past it
    # by assembling the string at runtime: this names no real draft, and the reason is readable
    # here instead of hidden in a concatenation.  balance:allow-public
    code, out = _run('git commit -m "see private/plans/some-plan.md for why"')  # balance:allow-public
    assert code == 2, out


def test_message_allows_an_ordinary_subject() -> None:
    """IN ITS OWN REPO, like every other case that depends on a tree state.

    This one ran against the REAL index, against this file's own stated contract. So it asserted
    "an ordinary subject is allowed" while actually measuring "no protected path happens to be
    staged right now". Those agree almost always -- and come apart in exactly the situation the
    index half of this guard exists to create: the maintainer staging a reviewed patch to auth or
    money in order to commit it themselves. The whole preflight then goes red on the one workflow
    the guard prescribes, which is how a gate teaches people to route around it. Measured
    2026-08-19, while landing three such patches.
    """
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [FREE])
        code, out = _run('git commit -m "fix: the empty state names its threshold"', cwd=repo)
        assert code == 0, out


def test_a_command_without_a_commit_is_ignored() -> None:
    code, out = _run("git status --porcelain")
    assert code == 0, out


def test_nested_evals_are_read_in_time() -> None:
    """The words after `eval` are read once: each `eval` read the line after it again, so twenty
    nested ones ran past the hook's timeout (4 October 2026)."""
    code, out = _run("eval " * 30 + "git status --porcelain")
    assert code == 0, out


def test_past_fifty_handed_over_commands_it_refuses_in_time() -> None:
    """`eval` x 1500 in front of a commit lexed the rest of the line once per `eval` until the
    recursion broke, seven to nineteen seconds on, and a crash lets the commit through unread. Past
    fifty commands handed over in one another the guard now reads no further and refuses (#2504).

    Reading to that bound is 1.2 s of CPU alone, and under the full gate's load (15 to 18 on 16 cores)
    the hook's own clock budget ended first (#2703). That refusal is right too, but proves no bound:
    the reading is then done again in this process, with the clock budget moved an hour on, and must
    end at the bound within half the hook's budget in CPU time."""
    for command in ("eval " * 1500 + "git commit -m x", ("eval " * 50 + "command ") * 2 + "git commit -m x",
                    "eval '" + "$(eval " * 1500 + "git commit -m x" + ")" * 1500 + "'"):
        started = time.monotonic()
        code, out = _run(command)
        assert code == 2 and ("fifty" in out or "ran out of its" in out), out
        took = time.monotonic() - started
        assert took < _settings_timeout("guard_commit_message.py"), f"took {took:.1f} s: the harness lets it through"
        if "fifty" in out:
            continue
        spec = _importlib_util.spec_from_file_location("guard_commit_message_unclocked", HOOK)
        guard = _importlib_util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        guard._STARTED = time.monotonic() + 3600
        began = time.process_time()
        try:
            guard._git_calls(command)
            raise AssertionError(f"read past fifty handed-over commands: {command[:40]}…")
        except guard._PastBound:
            pass
        spent = time.process_time() - began
        # Half the budget: the hook pays its imports and the message's reading from the same budget.
        assert spent < guard.BUDGET_S / 2, f"reading to the bound took {spent:.1f} s of CPU: half the hook's budget"


def test_the_reading_has_a_bound_of_its_own() -> None:
    """`command eval` x 6000 in front of a commit took 6.5 to 18 s of the hook's 10 s, and a hook the
    harness stops lets the commit through unread. The whole hook now runs on its own budget and
    refuses when it ends (#2547, item 6); x 30000 shows the bound holds however long the line is."""
    budget = 6.0  # the guard's `BUDGET_S`
    for times in (6000, 30000):
        started = time.monotonic()
        code, out = _run("command eval " * times + "git commit -m x")
        took = time.monotonic() - started
        assert code == 2 and "Commit refused" in out, out[-300:]
        assert took < budget + 2, f"x {times} took {took:.1f} s: past the guard's own budget"


def test_a_commit_inside_a_substitution_is_read() -> None:
    """`"$(git commit -m …)"` commits, and its message was not read: shlex sees one word (#2547,
    item 6). It is refused like the plain form; a substitution that commits nothing, or a heredoc
    that only names one, keeps its answer."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [FREE])
        for command, want in (
            ("\"$(git commit -m 'see private/plans/x.md')\"", 2),  # balance:allow-public
            ("echo \"$(git commit -m 'see private/plans/x.md')\"", 2),  # balance:allow-public
            ("x=`git commit -m 'see private/plans/x.md'`", 2),  # balance:allow-public
            ("git commit -m \"fix: $(date +%F) the empty state\"", 0),
            ("echo \"$(git log -1 --format=%s)\"", 0),
            # An `eval` of a `$(…)` twenty deep: each text is read once, not once per way it is handed.
            ("echo \"$(" + "eval \"$(" * 20 + "git status" + ")\"" * 20 + ")\"", 0),
            ("cat > notes <<'EOF'\nrun \"$(git commit -m 'see private/plans/x.md')\"\nEOF", 0),  # balance:allow-public
        ):
            code, out = _run(command, cwd=repo)
            assert code == want, f"{command!r} -> {code}: {out[-300:]}"


def test_a_case_on_the_line_refuses() -> None:
    """(#2235 review) A `case` pattern's `)` hides the command after it, `cd` and commit too, from
    the reading, so a line with a `case` refuses, in a `$(…)` or a `-c` string as well."""
    with tempfile.TemporaryDirectory() as td:
        clean = _fake_repo(pathlib.Path(td, "clean"), [PROTECTED])
        subprocess.run(["git", "-C", str(clean), "checkout", "-q", "--", "."], check=True)
        other = _fake_repo(pathlib.Path(td, "other"), [PROTECTED])
        go = f"cd {other} && git commit -am y"
        for form in (
            f"case x in x) {go};; esac",
            f"echo $(case x in x) {go};; esac)",
            f'echo "$(case x in (x) {go};; esac)"',
            f'bash -c "case x in x) {go};; esac"',
            f'case "a b" in *) {go};; esac',
            f"case $(echo a) in *) {go};; esac",
            f"case a # c\nin *) {go};; esac",
            f"eval 'ca''se a in a) {go};; es''ac'",
            f"echo 'x; git commit -m '; case a in *) {go};; esac; echo ' z'",
            f"case a in *) {go};; esac>/dev/null",
            f"case a in *) {go};; esac<&-",
            f"echo `case a in *) {go};; esac`",
            f"E=esac; eval \"case a in *) {go};; $E\"",
            f"true #; git commit -m '\ncase a in *) {go};; esac\necho ' z'",
        ):
            code, out = _run(form, cwd=clean)
            assert code == 2 and "holds a `case`" in out, f"{form!r}: {code} {out}"
        for form in ('git commit -m "fix: the case x in y"', 'git commit -m "fix: read esac"',
                     "cat <<'EOF' > m.txt\nin this case we\nEOF\ngit commit -F m.txt"):
            code, out = _run(form, cwd=clean)
            assert code == 0, out


def test_nested_substitutions_behind_a_cd_that_may_fail_are_read_in_time() -> None:
    """(#2235 review) A `$(…)` in a `$(…)` behind `cd a || cd b` was read anew from every place each
    level reached, inner places included: three deep took five seconds, four ran out of time."""
    for depth in (3, 4):
        command = "git status"
        for _ in range(depth):
            command = f"cd a || cd b; echo $({command})"
        started = time.monotonic()
        code, out = _run(command + "; git commit -m y")
        assert code == 0, out
        assert time.monotonic() - started < 10, (depth, time.monotonic() - started)


def test_add_then_commit_in_one_command_is_refused() -> None:
    """THE HOLE. The file is not staged when the hook looks; the command stages it."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED, FREE])
        code, out = _run(f"git add {PROTECTED} && git commit -m x", cwd=repo)
        assert code == 2, out
        assert PROTECTED in out


def test_add_all_then_commit_in_one_command_is_refused() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED, FREE])
        for sweep in ("-A", "--all", "-u", ".", ":/"):
            code, out = _run(f"git add {sweep} && git commit -m x", cwd=repo)
            assert code == 2, f"{sweep}: {out}"


def test_a_directory_argument_that_contains_the_file_is_refused() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED, FREE])
        code, out = _run("git add frontend/src/components/dashboard && git commit -m x", cwd=repo)
        assert code == 2, out


def test_staging_only_free_paths_is_allowed() -> None:
    """The flow this guard must NOT break: commit your own work while a reviewed patch waits."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED, FREE])
        code, out = _run(f"git add {FREE} && git commit -m x", cwd=repo)
        assert code == 0, out


def test_a_clean_tree_commits_freely() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [FREE])
        subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-qm", "x"], check=True)
        code, out = _run("git add -A && git commit -m x", cwd=repo)
        assert code == 0, out


# ── The four ways a commit is written ──────────────────────────────────────────────────────────
#
# `"git commit" in command` saw the first of these and none of the other three. The second is what
# every apply script writes, so the check standing on the commit had been inert for exactly the
# commands it exists to watch. Assembled from parts rather than written out, because a literal
# `git`+`commit` inside this file's own source would make every shell command that carries this
# file read as a commit to the very hook under test. The file is STAGED first here, so these prove
# the commit is seen, not that `-a` is: that has its own test below, with the file left unstaged.
_G = "g" + "it"
COMMIT_FORMS = [
    f"{_G} com" + "mit -m 'x'",
    f"{_G} -c core.editor=true com" + "mit -F msg.txt",
    f"cd frontend && {_G} com" + "mit -m 'z'",
    f"{_G} -C . -c user.name=x com" + "mit -m 'y'",
    # Handed to another shell, or glued to a bracket (#1382): shlex reads each as a word that is
    # not `git`, so none of these was a commit to this hook — or to the secret scan, which asks it.
    f"bash -c '{_G} com" + "mit -m x'",
    f"eval '{_G} com" + "mit -m x'",
    f"({_G} com" + "mit -m x)",
]


def test_every_form_of_commit_is_refused_with_a_protected_path() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])
        subprocess.run(["git", "-C", str(repo), "add", PROTECTED], check=True)
        for form in COMMIT_FORMS:
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"
            assert "a path this session may not change" in out, f"{form!r} refused for the wrong reason: {out}"


def test_a_command_that_only_mentions_the_word_is_ignored() -> None:
    """A pipeline that greps for the word, and a bare stage, are not commits."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])
        subprocess.run(["git", "-C", str(repo), "add", PROTECTED], check=True)
        for form in [
            f"{_G} log --oneline | grep com" + "mit",
            f"{_G} add . && echo done",
            f"bash -c '{_G} log -1'",
            f"eval '{_G} status'",
        ]:
            code, out = _run(form, cwd=repo)
            assert code == 0, f"{form!r} was refused: {out}"


def test_naming_an_apply_script_opens_nothing() -> None:
    """The route that was here (#1370): an apply script opened the index check by being NAMED.

    The pattern searched the whole command text, so the script's path in an `echo`, in a trailing
    comment, or as the argument of a `bash` the Bash guard refuses anyway switched the check off
    for the commit beside it. The maintainer runs an apply script in their own shell, where no hook
    fires, so nothing is lost with the route gone.
    """
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])
        subprocess.run(["git", "-C", str(repo), "add", PROTECTED], check=True)
        script = "priv" + "ate/plans/overdracht-2026-08-23/apply-533.sh"
        for form in (
            f"echo {script} && git commit -m x",
            f"git commit -m x  # {script}",
            f"bash {script} && git commit -m x",
        ):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} opened the gate: {out}"


# ── What the commit CARRIES, not only what the index holds (#1370) ──────────────────────────────
#
# Each of these took a protected file into a commit while the check looked only at the index as it
# stood: `-a` takes tracked changes the index does not hold, a pathspec takes the files it names,
# and a `git add` behind `-C`, `-c` or `cd` stages paths the old pattern read as spelled from the
# repo root. `COMMIT_FORMS` above stages the file first, so its `-am` case never showed whether `-a`
# itself was seen; the first test below leaves the file unstaged.


def test_commit_all_takes_an_unstaged_protected_file() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])  # modified, not staged
        for flags in ("-am x", "-a -m x", "--all -m x", "-qam x"):
            code, out = _run(f"git commit {flags}", cwd=repo)
            assert code == 2, f"commit {flags!r} was allowed: {out}"
        # Without -a the change stays out of the commit, which is the author's own to make.
        code, out = _run("git commit -m x", cwd=repo)
        assert code == 0, out


def test_a_commit_that_names_its_paths_takes_them() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED, FREE])
        for spec in (
            PROTECTED,
            f"-- {PROTECTED}",
            f"-i {PROTECTED}",
            f"--only {PROTECTED}",
            "frontend/src/components/dashboard",
            "'frontend/src/components/dashboard/*.tsx'",
        ):
            code, out = _run(f"git commit -m x {spec}", cwd=repo)
            assert code == 2, f"a commit naming {spec!r} was allowed: {out}"
        code, out = _run(f"git commit -m x {FREE}", cwd=repo)
        assert code == 0, out


def test_an_add_behind_git_options_or_a_cd_is_read() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED, FREE])
        inside = PROTECTED.split("/", 1)[1]  # the same file, spelled from frontend/
        for form in (
            f"git -C frontend add {inside} && git commit -m x",
            f"cd frontend && git add {inside} && git commit -m x",
            f"git -c core.autocrlf=false add {PROTECTED} && git commit -m x",
            "git add frontend/src/components/dashboard/*.tsx && git commit -m x",
            "git add 'frontend/**' && git commit -m x",
            "git add * && git commit -m x",
            "git add $(git diff --name-only) && git commit -m x",
        ):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"


def test_the_tree_a_commit_runs_in_follows_the_shell() -> None:
    """(#2177, item 7) A subshell's `cd` stays in the subshell, and `pushd`/`popd`, `env -C` and
    `sudo -D` move the git after them: the index is judged in the tree git commits in. A `cd` that
    may not run (behind `then`, `do`, `&&` or `||`) and a `pushd` that turns the stack leave the
    commit in either tree, and it is judged in both (#2177 review)."""
    with tempfile.TemporaryDirectory() as td:
        here, there = pathlib.Path(td, "here"), pathlib.Path(td, "there")
        here.mkdir()
        there.mkdir()
        cases = [
            (f"(cd {there}); git commit -a", here),
            (f"(cd {there} && true); git commit -a", here),
            (f"( cd {there} ) && git commit -a", here),
            (f"(cd {there}; git commit -a)", there),
            (f"pushd {there} && git commit -a", there),
            (f"pushd {there} && popd && git commit -a", here),
            (f"env -C {there} git commit -a", there),
            (f"sudo -D {there} git commit -a", there),
            # A new root or a remapped tree (any firejail or bwrap, a unit's bind) is judged where the
            # shell stands, as before #2560: its start directory names no tree here (#2560 review).
            (f"firejail --private-cwd={there} git commit -a", here),
            (f"bwrap --bind / / --chdir {there} git commit -a", here),
            (f"systemd-run -p BindPaths={here}:{there} --working-directory={there} git commit -a", here),
            (f"unshare -R / -w {there} git commit -a", here),
            # A tree a wrapper starts in that is not read leaves the commit judged here (#2560 review).
            ("systemd-run --scope git commit -a", here),
            ("unshare -R / git commit -a", here),
            (f"unshare -w {there} -w . git commit -a", here),
            (f"env -C {there} -C . git commit -a", here),
            (f"systemd-run --working-directory={there} git commit -a", there),
            (f"systemd-run --working-directory={there} -d git commit -a", here),
            (f"systemd-run --working-directory={there} --same git commit -a", here),
            (f"if true; then cd {there}; fi; git commit -a", {here, there}),
            (f"for d in x; do cd {there}; done; git commit -a", {here, there}),
            (f"if false; then cd {there}; fi; git commit -a", {here, there}),
            (f"while false; do cd {there}; done; git commit -a", {here, there}),
            (f"for d in; do cd {there}; done; git commit -a", {here, there}),
            (f"true || cd {there}; git commit -a", {here, there}),
            (f"[ -d /nonexistent ] && cd {there}; git commit -a", {here, there}),
            (f"pushd {there}; pushd +1; git commit -a", {here, there}),
            (f"pushd {there}; pushd; git commit -a", {here, there}),
            # A `cd` in a pipeline or behind a lone `&` runs in a subshell of its own (#2177 review).
            (f"cd {there} | cat; git commit -a", here),
            (f"cd {there} & git commit -a", here),
            (f"cd {there} && true & git commit -a", here),
            (f"cd {there} || true & git commit -a", here),
            (f"cd {there} && git commit -a", there),
            (f"x=$(cd {there}); git commit -a", here),
            # A `cd` to a directory that is not there fails, and the shell commits where it was
            # (#2228, item 8); so too when a `mkdir` or `git clone` before would make it, since that
            # may fail, unless `&&` chains them (#2235, item 11).
            (f"cd {td}/nonexistent; git commit -a", {here, pathlib.Path(td, "nonexistent")}),
            (f"cd {td}/nonexistent\ngit commit -a", {here, pathlib.Path(td, "nonexistent")}),
            (f"cd {td}/nonexistent || git commit -a", {here, pathlib.Path(td, "nonexistent")}),
            (f"cd {td}/nonexistent && git commit -a", pathlib.Path(td, "nonexistent")),
            (f"cd {td}/nonexistent && true; git commit -a", {here, pathlib.Path(td, "nonexistent")}),
            (f"cd {td}/nonexistent && true || true; git commit -a", {here, pathlib.Path(td, "nonexistent")}),
            (f"mkdir -p {td}/new; cd {td}/new; git commit -a", {here, pathlib.Path(td, "new")}),
            (f"git init {td}/fresh; cd {td}/fresh; git commit -a", {here, pathlib.Path(td, "fresh")}),
            (f"cd {td}; git clone https://example.invalid/o/cl.git; cd cl; git commit -a",
             {pathlib.Path(td), pathlib.Path(td, "cl")}),
            (f"cd {td}; git clone https://example.invalid/o/cl.git\ncd cl\ngit commit -a",
             {pathlib.Path(td), pathlib.Path(td, "cl")}),
            (f"mkdir -p {td}/new && cd {td}/new && git commit -a", pathlib.Path(td, "new")),
            (f"cd {td} && git clone https://example.invalid/o/cl.git && cd cl && git commit -a",
             pathlib.Path(td, "cl")),
        ]
        wrong = []
        for command, want in cases:
            _guard._STARTED = time.monotonic()  # the hook's budget runs per process; here, per command
            trees = [tree for tree, sub, _args in _guard._git_calls(command, here)[0] if sub == "commit"]
            if (set(trees) if isinstance(want, set) else trees) != (want if isinstance(want, set) else [want]):
                wrong.append(f"{command!r}: {trees} (want {want})")
    assert not wrong, "the commit was placed in the wrong tree:\n  " + "\n  ".join(wrong)


def test_a_cd_that_may_not_run_leaves_the_commit_here() -> None:
    """(#2177 review) bash commits where it stands when the `cd` before the commit does not run, or
    when `pushd` turns its stack back: a STOP path waiting here is refused, whatever the `cd` names."""
    with tempfile.TemporaryDirectory() as td:
        here = _fake_repo(pathlib.Path(td, "here"), [PROTECTED])
        other = _fake_repo(pathlib.Path(td, "other"), [FREE])
        for form in (
            f"if false; then cd {other}; fi; git commit -a -m x",
            f"while false; do cd {other}; done; git commit -a -m x",
            f"for d in; do cd {other}; done; git commit -a -m x",
            f"true || cd {other}; git commit -a -m x",
            f"pushd {other}; pushd +1; git commit -a -m x",
            f"cd {td}/nonexistent; git commit -a -m x",  # (#2228, item 8)
            f"git clone https://example.invalid/o/cl.git {td}/cl; cd {td}/cl; git commit -a -m x",  # (#2235, item 11)
            f"mkdir -p {td}/new; cd {td}/new; git commit -a -m x",  # (#2235, item 11)
            f"git clone https://example.invalid/o/cl.git {td}/cl2; cd {td}/cl2/..; git commit -a -m x",  # (#2235 review)
            # A `cd` that fails skips what `&&` chains to it, not what follows the chain (#2235 review).
            f"cd {td}/nonexistent && true; git commit -a -m x",
            f"pushd {td}/nonexistent && true; git commit -a -m x",
            f"cd {td}/nonexistent && true || true; git commit -a -m x",
            # The folder a `mkdir` makes lies in this repo, so the commit carries its work (#2235 review).
            "mkdir -p sub && cd sub && git commit -a -m x",
            # A name past the file system's limit raised, and the hook's exit of 1 let it run (#2235 review).
            f"git -C {td}/{'a' * 300} commit -m y; git commit -a -m x", f"cd {td}/{'a' * 300}; git commit -a -m x",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} was allowed: {out}"
            assert "a" * 300 in form or "would carry a path" in out, f"{form!r} was refused for another reason: {out}"
        code, out = _run(f"cd {other}; git commit -a -m x", cwd=here)
        assert code == 0, out
        # bash takes `link/../x` as the file system reads it when the lexical folder is not there, so it
        # lands in this repo; and a commit the reading cannot place is asked of every place the shell
        # may stand, not only of the last `cd` (#2235 review).
        (here / "a").mkdir()
        (here / "x").mkdir()
        pathlib.Path(td, "link").symlink_to(here / "a")
        subprocess.run(["git", "-C", str(here), "add", PROTECTED], check=True)
        for form in (
            f"cd {td}/link/../x && git commit -a -m x",
            f"true || cd {other}; echo $(git commit -m x)",
            f"echo $(git commit -m x) && cd {other}",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} was allowed: {out}"
            assert "would carry a path" in out, f"{form!r} was refused for another reason: {out}"
        # A folder the line makes lies in the repo of its nearest folder that is there.
        code, out = _run(f"mkdir {here}/new; cd {here}/new; echo $(git commit -m x)", cwd=other)
        assert code == 2 and "would carry a path" in out, out
        # Through a link, the folder the `mkdir` makes is the one beside the link's target.
        code, out = _run(f"mkdir -p {td}/link/../n && cd {td}/link/../n && git commit -a -m x", cwd=other)
        assert code == 2 and "would carry a path" in out, out
        # A posix shell reads `linkQ/../x` lexically only: that `cd` fails there and the commit stays here.
        (other / "a").mkdir()
        (other / "x").mkdir()
        pathlib.Path(td, "linkQ").symlink_to(other / "a")
        for form in (
            f"cd {td}/linkQ/../x; git commit -a -m x",
            f'sh -c "cd {td}/linkQ/../x; git commit -a -m x"',
            f'bash --posix -c "cd {td}/linkQ/../x; git commit -a -m x"',
            f'sh -c "cd {td}/linkQ/../x && true; git commit -a -m x"',
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} was allowed: {out}"
            assert "would carry a path" in out, f"{form!r} was refused for another reason: {out}"
        # Where the folder beside the link's target is there, a `mkdir` may still make the lexical one,
        # and bash then lands in that (#2235 review).
        (other / "y").mkdir()
        (here / "linkC").symlink_to(other / "a")
        code, out = _run(f"mkdir {here}/y && cd {here}/linkC/../y && git commit -a -m x", cwd=other)
        assert code == 2 and "would carry a path" in out, out
        # A commit in a `$(…)` is asked of every place the shell may stand, beside a commit or a history
        # writer that was placed, and inside a command handed to another shell (#2235 review).
        for form in (
            f"cd {here}; echo $(git commit -a -m y); git -C {other} commit --allow-empty -m z",
            f"git revert --no-edit HEAD; cd {here}; echo $(git commit -a -m y)",
            f"mkdir {here}/n6 && cd {here}/n6 && echo $(git commit -a -m y) && git -C {other} commit --allow-empty -m z",
            f"sh -c 'cd {here}; echo $(git commit -a -m y)'",
        ):
            code, out = _run(form, cwd=other)
            assert code == 2, f"{form!r} was allowed: {out}"
            assert "would carry a path" in out, f"{form!r} was refused for another reason: {out}"


def test_a_link_the_line_makes_and_a_long_line_of_cds_refuse() -> None:
    """(#2235 review) The reading resolves a link as it is before the line runs, so a `cd` through
    `name/..` beside a command that may make or re-point that link refuses; a line of `cd`s too long
    to place within the time budget refuses before the hook's timeout kills it; and a `$(…)` is
    asked of every place the shell may stand, with `-a` when an alias or a quote may hide one."""
    with tempfile.TemporaryDirectory() as td:
        here = _fake_repo(pathlib.Path(td, "here"), [FREE])
        other = _fake_repo(pathlib.Path(td, "other"), [PROTECTED])
        (other / "a" / "b").mkdir(parents=True)
        (other / "y").mkdir()
        (here / "a").mkdir()
        (here / "y").mkdir()
        (here / "linkC").symlink_to(here / "a")
        for form in (
            f"ln -s {other}/a {here}/linkN && cd {here}/linkN/../y && git commit -a -m x",
            f"ln -sfn {other}/a {here}/linkC && cd {here}/linkC/../y && git commit -a -m x",
            f"ln -s {other}/a/b {td}/lk && cd {td}/lk/../../y && git commit -a -m x",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2 and "re-point that link" in out, f"{form!r}: {code} {out}"
        code, out = _run(f"cd {here}/linkC/../y && git commit -a -m x", cwd=here)
        assert code == 0, out
        started = time.monotonic()
        code, out = _run("true || cd s; " * 300 + "git commit -a -m x", cwd=here)
        assert code == 2 and time.monotonic() - started < 10, (time.monotonic() - started, out)
        for form in ("cd " + "a" * 50000 + "; ln -s x y; git commit -m x", "ln x y; " + "cd " * 50000 + "a/.."):
            started = time.monotonic()
            _run(form, cwd=here)  # the link check scans a long path in one pass, not in a cubic one
            assert time.monotonic() - started < 10, (form[:20], time.monotonic() - started)
        _git(other, "config", "alias.ca", "commit -a")
        for form in (
            f"cd {other}; echo $(git ca -m y); git commit --allow-empty -m z",
            f'cd {other}; echo $(git co""mmit -a -m y); git commit --allow-empty -m z',
            f"cd {other}; echo $(git commit -a -m y); git commit --allow-empty -m z",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} was allowed: {out}"
            assert "would carry a path" in out, f"{form!r} was refused for another reason: {out}"


def test_a_heredoc_message_and_a_line_that_commits_nothing_pass_the_link_check() -> None:
    """(#2235 review) The link check reads what runs: a line that commits nothing, a message or a
    data heredoc, and a `$(…)` that only reads pass; a heredoc a body line ends early does not hide
    what follows it, and `cd`s that each double the places refuse fast."""
    with tempfile.TemporaryDirectory() as td:
        here = _fake_repo(pathlib.Path(td, "here"), [PROTECTED])
        (here / "a").mkdir()
        (here / FREE).parent.mkdir(parents=True, exist_ok=True)
        (here / FREE).write_text("free\n")  # beside the STOP path's unstaged work an `-a` would carry
        for form in (
            "cd a/.. && cp x y && git status",
            "npm install && cd a/.. && git status",
            f"git add {FREE} && git commit -m \"$(cat <<'EOF'\nfix: cd link/.. after ln\nEOF\n)\"",
            f"git add {FREE} && git commit -m \"$(cat <<'EOF'\nguard: read git commit -a in a subshell\nEOF\n)\"",
            "cat > s.sh <<'EOF'\ncd \"$(dirname \"$0\")/..\"\ninstall -m 755 a b\nEOF\n"
            f"git add s.sh {FREE} && git commit -m s",
            f"cd {here}/a && git add ../{FREE} && git commit -m \"release $(git describe --always)\"",
            f'git add {FREE} && git commit -m "docs: cd build/.. before cp"',
            f"git add {FREE} && git commit -m 'x' -m 'cd a/.. then ln'",
        ):
            code, out = _run(form, cwd=here)
            assert code == 0, f"{form!r} was refused: {out}"
        code, out = _run(
            "git commit -m \"$(cat <<'EOF'\nx\nEOF\ncd a/..; ln -s /tmp a\nEOF\n)\"", cwd=here
        )
        assert code == 2 and "re-point that link" in out, out
        for form in ("git commit -m 'ok' && ln -sfn / L && cd L/.. && git commit -qm x",
                     "git commit -m \"$(ln -sfn / L && cd L/.. && git commit -qm x)\"",
                     "bash -c \"git commit -m \"'cd L/..; ln -sfn / L'",
                     "echo 'x; git commit -m 'ln -sfn / L && cd L/.. && git commit -qm y' z'",
                     "echo 'x; git commit -m '; ln -sfn / L && cd L/.. && git commit -qam x; echo ' z'",
                     "true #; git commit -m '\nln -sfn / L && cd L/.. && git commit -qam x\necho ' z'"):
            code, out = _run(form, cwd=here)
            assert code == 2 and "re-point that link" in out, f"{form!r}: {out}"
        started = time.monotonic()
        code, out = _run("true; " + "".join(f"cd n{i}; " for i in range(22)) + "git commit -a -m x", cwd=here)
        assert code == 2 and time.monotonic() - started < 10, (time.monotonic() - started, out)


def test_only_a_message_heredoc_leaves_the_link_check() -> None:
    """(#2235 security review) A `$(cat <<'W'` in a comment or a single-quoted string is no
    message, a `cat` the line defines anew may run its body, and an unquoted heredoc runs its `$(…)`:
    none of them hides the commit inside from the link check; a real `-m` message still passes."""
    with tempfile.TemporaryDirectory() as td:
        here = _fake_repo(pathlib.Path(td, "here"), [PROTECTED])
        (here / "a").mkdir()
        for form in (
            "# $(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)",
            "echo '$(cat <<'\"W\"\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)'",
            "# -m \"$(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)\"",
            "echo ' -m \"$(cat <<'W'\n'; ln -sfn / L && cd L/.. && git commit -qm x; : '\nW\n)\"'",
            "echo \"$(echo \" #\")\"; ln -sfn / L && cd L/.. && git commit -qm x",
            "cat() { bash; }; git commit -m \"$(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)\"",
            "cat > /dev/null <<EOF\n$(cd a && git commit -a -m y)\nEOF\ngit commit -m z",
            # The body stays in where the line may hand it to a shell or make `cat` another command.
            "echo -m \"$(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)\" | bash",
            "eval git commit -m \"$(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)\"",
            "hash -p /bin/bash cat; git commit -m \"$(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)\"",
            "PATH=/x:$PATH git commit -m \"$(cat <<'W'\nln -sfn / L && cd L/.. && git commit -qm x\nW\n)\"",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} passed: {out}"
        code, out = _run("git commit -m \"$(cat <<'EOF'\nfix: cd a/.. then ln\nEOF\n)\"", cwd=here)
        assert code == 0, out
        # A quote inside `"$(…)"` opens no comment: the commit after it is read (#2235 review).
        other = _fake_repo(pathlib.Path(td, "other"), [PROTECTED])
        code, out = _run(f'echo "$(echo " #")"; cd {other} && git commit -a -m x', cwd=here)
        assert code == 2, out
        # Nor does one after a `case` pattern's `)`, which closes no `$(`.
        code, out = _run(f'echo "$(case a in a) echo " #";; esac)"; cd {other} && git commit -a -m x', cwd=here)
        assert code == 2, out
        # Nor one whose comment holds what may end the string bash is in, a `#` inside a word, a
        # quote a message body opens, a `$(…)` an unquoted heredoc runs, or a `-c` beside an `-m`.
        for form in (
            "echo `echo #`; git commit -am x",
            'echo "`echo #`"; git commit -am x',
            "echo $'\\' #'; git commit -am x",
            'echo "${x:-" #"}"; git commit -am x',
            "echo a\\ #b; git commit -am x",
            "git commit -m \"$(cat <<'EOF'\ndon't\nEOF\n)\" && echo ' #' && git commit -am y",
            "cat > /dev/null <<EOF\n$(git commit -am y)\nEOF",
            f"git commit -m x; bash -cm \"$(cat <<'W'\ncd {other} && git commit -qam x\nW\n)\"",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} passed: {out}"


def test_a_heredoc_or_comment_quote_swallows_no_command_after_it() -> None:
    """(#2235 second review) Read from a clean checkout, so only the commit in the dirty clone can
    refuse: a quote or `#` in an unquoted heredoc's body, in a `"EOF"` or `<<-` one, or in a comment
    opens nothing that hides the lines after it; a `$(…)` in such a body still runs, and so does the
    body of a heredoc a `-c` or `eval` runs, whatever reads it. A heredoc ends only at its word alone
    on a line. A `$(…)` commits where its own `cd` or `-C` goes.
    Ordinary messages still pass."""
    with tempfile.TemporaryDirectory() as td:
        clean = _fake_repo(pathlib.Path(td, "clean"), [PROTECTED])
        subprocess.run(["git", "-C", str(clean), "checkout", "-q", "--", "."], check=True)
        other = _fake_repo(pathlib.Path(td, "other"), [PROTECTED])
        go = f"cd {other} && git commit -am x"
        for form in (
            f"cat > /dev/null <<EOF\nit's\nEOF\n{go}",
            f'cat > /dev/null <<EOF\nsay "hi\nEOF\n{go}',
            f'cat > /dev/null <<"EOF"\nit\'s\nEOF\n{go}',
            f"cat > /dev/null <<-EOF\n\tit's\n\tEOF\n{go}",
            f"true # it's\n{go}",
            f'true # say "hi\n{go}',
            f"cat > /dev/null <<EOF\n# $(cd {other} && git commit -am y\n)\nEOF",
            f"cat > /dev/null <<EOF\nit's `cd {other} && git commit -am y`\nEOF",
            f"bash -c \"$(cat <<'W'\n{go}\nW\n)\"",
            f"eval \"$(cat <<'W'\n{go}\nW\n)\"",
            f"sh -xc \"$(cat <<'W'\n{go}\nW\n)\"",
            f'echo "$(cd {other} && git commit -am y)"',
            f"echo $(git -C {other} commit -am y)",
            f"x=$(cd {other}; git commit -am y)",
            f"cat > /dev/null <<EOF\nx\nEOFX it's\nEOF\n{go}",
            f"cat > /dev/null <<EOF\nx\n\tEOF it's\nEOF\n{go}",
            f"bash -c \"$(sed '' <<'W'\n{go}\nW\n)\"",
            f"eval \"$(cat - <<'W'\nx\nWX\n{go}\nW\n)\"",
            f"cat <<'EOF' > /dev/null\nit's\nEOF\n{go}",
            f'cat <<EOF > /dev/null\nsay "hi\nEOF\n{go}',
            f"cat <<'EOF' | true\nit's\nEOF\n{go}",
            f"cat <<'EOF' | bash\n{go}\nEOF",
            f"cat <<EOF 2>/dev/null | sh\n{go}\nEOF",
            f"cat <<<EOF >/dev/null\n{go}\nEOF",
            f"echo a\\<<b c\n{go}\nb",
            f"echo $[1<<y]\n{go}\ny",
            f"cat <<EOF-x >/dev/null\nit's\nEOF-x\n{go}",
            f"cat <<E\"OF\" >/dev/null\nit's\nEOF\n{go}",
            f"cat <<'E OF' >/dev/null\nit's\nE OF\n{go}",
            f"cat <<A <<B\nx\nA\nit's\nB\n{go} # it's",
            f"cat > /dev/null <<EOF\nEOF\n{go}\ncat > /dev/null <<EOF\nEOF",
            f"cat <<A >/dev/null\nx <<W\nA\n{go}\nW",
            f"cat <<A >/dev/null\nit's '<<W'\nA\n{go}\nW",
            f"cat <<A | cat\nx <<W\nA\n{go}\nW",
            f"bash <<'X'\ncat <<'E' >/dev/null\nit's\nE\n{go}\nX",
            f"bash <<'X'\ncat >/dev/null <<E\nsay \"hi\nE\n{go}\nX",
        ):
            code, out = _run(form, cwd=clean)
            assert code == 2, f"{form!r} passed: {out}"
        many = range(1500)  # one line of heredocs, read in one pass, not one pass per heredoc
        form = "cat " + " ".join(f"<<W{n}" for n in many) + " >/dev/null\nx\n" + "\n".join(f"W{n}" for n in many)
        # The hook's CPU time (it and the git it runs), not the clock: the full gate's load stretched
        # the clock past 3 s on a run that passes alone (#2661). The bound and the work are the same.
        began = sum(os.times()[2:4])
        code, out = _run(f"{form}\n{go}", cwd=clean)
        assert code == 2 and sum(os.times()[2:4]) - began < 3, out
        assert "ran out of its" not in out, "refused by its budget, not by reading the line"
        for form in (
            "git commit -m \"$(cat <<'EOF'\nfix: cd a/.. then ln\nEOF\n)\"",
            "git commit -F - <<EOF\nfix: don't break\nEOF",
            "git commit -m ok # it's fine",
            "cat > /dev/null <<EOF\nit's $(date)\nEOF\ngit commit -m x",
            "git commit -F - <<'EOF' && echo ok\nfix: don't break\nEOF",
            "cat <<'EOF' | git commit -F -\nfix: don't break\nEOF",
        ):
            code, out = _run(form, cwd=clean)
            assert code == 0, f"{form!r} refused: {out}"
        for form in (  # no git on the line: heredocs it cannot open hold no commit (#2235 review)
            "python3 - <<'EOF' 2>&1 | grep -v \"<<\"\nprint(1)\nEOF",
            "cat <<'EOF' | sed 's/<</x/'\na << b\nEOF",
            "cat <<A <<B\nx\nA\ny\nB",
            "bash <<'X'\ncat <<'E'\nhi\nE\nX",
        ):
            code, out = _run(form, cwd=clean)
            assert code == 0, f"{form!r} refused: {out}"


def test_a_heredoc_ends_where_bash_ends_it() -> None:
    """(#3032) Read from a clean checkout, so only the commit in the dirty clone can refuse. Under an
    unquoted word a body line ending in a backslash joins the next (`EO\\` and `F` end a `<<EOF`, a
    `<<-EOF` too), and inside a `$(…)` bash 5.2 ends a body at `EOF)`, quoted word or not: the commit
    after such a line was read as the body. A heredoc behind a descriptor (`bash 0<<'EOF'`) or fed to a
    shell through `< <(cat <<'EOF' … )` is the shell's commands. Every line is judged, never run; a body
    bash reads to its own word alone still passes."""
    with tempfile.TemporaryDirectory() as td:
        clean = _fake_repo(pathlib.Path(td, "clean"), [PROTECTED])
        subprocess.run(["git", "-C", str(clean), "checkout", "-q", "--", "."], check=True)
        other = _fake_repo(pathlib.Path(td, "other"), [PROTECTED])
        go = f"cd {other} && git commit -am x"
        wrong = []
        for form in (
            f"cat > /dev/null <<EOF\nEO\\\nF\n{go}\nEOF",
            f"cat > /dev/null <<-EOF\n\tEO\\\nF\n{go}\nEOF",
            f"cat > /dev/null <<EOF\nfixture-canary\\\nEOF\n{go}\nEOF",
            f"x=$(cat <<'EOF'\nfixture-canary\nEOF)\n{go}\nEOF",
            f"x=$(cat <<-EOF\nfixture-canary\n\tEOF )\n{go}\nEOF",
            f"git commit -m \"$(cat <<'EOF'\nfixture-canary\nEOF)\"\n{go}\nEOF\n)\"",
            f"bash 0<<'EOF'\n{go}\nEOF",
            f"bash < <(cat <<'EOF'\n{go}\nEOF\n)",
            f"x=`cat <<'EOF'\nfixture-canary\nEOF`\n{go}\nEOF\n`",  # the second review's shapes
            f"\"bash\" <<'EOF'\n{go}\nEOF",
            f"b\\ash <<'EOF'\n{go}\nEOF",
            f"ba''sh <<'EOF'\n{go}\nEOF",
            f"$SHELL <<'EOF'\n{go}\nEOF",
            f"bash <<<\"$(cat <<'EOF'\n{go}\nEOF\n)\"",
            f". /dev/stdin <<'EOF'\n{go}\nEOF",
            f"source <(cat <<'EOF'\n{go}\nEOF\n)",
        ):
            code, out = _run(form, cwd=clean)
            if code != 2:
                wrong.append(f"passed: {form!r}: {out}")
        for form in (
            f"cat > /dev/null <<'EOF'\nEO\\\nF\n{go}\nEOF",
            "git commit -m \"$(cat <<'EOF'\nfixture-canary\nEOF\n)\"",
        ):
            code, out = _run(form, cwd=clean)
            if code != 0:
                wrong.append(f"refused: {form!r}: {out}")
    assert not wrong, "a heredoc's end:\n  " + "\n  ".join(wrong)


def test_the_questions_are_asked_of_the_repo_the_command_reaches() -> None:
    """A `cd <clone>` or `git -C <clone>` commits THERE, so the index and the tree read must be
    that repo's, not those of the checkout the hook was started in."""
    with tempfile.TemporaryDirectory() as td:
        here = _fake_repo(pathlib.Path(td, "here"), [FREE])
        clone = _fake_repo(pathlib.Path(td, "clone"), [PROTECTED])
        for form in (
            f"git -C {clone} add -A && git -C {clone} commit -m x",
            f"cd {clone} && git add -A && git commit -m x",
            f"cd {clone} && git commit -am x",
        ):
            code, out = _run(form, cwd=here)
            assert code == 2, f"{form!r} was allowed: {out}"
        # The other way round: a file staged where the hook stands is not in a commit made elsewhere.
        subprocess.run(["git", "-C", str(clone), "add", PROTECTED], check=True)
        code, out = _run(f"git -C {here} commit -m x", cwd=clone)
        assert code == 0, out


def test_no_environment_variable_can_redirect_this_hook() -> None:
    """The door that was here. The repo under inspection must not be nameable by the caller."""
    # Comments explaining the door that was here are the point of keeping the name; what must be
    # gone is a READ. So the assertion is made against the code with comments stripped, or it would
    # forbid the record of why.
    code = "\n".join(
        line for line in HOOK.read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )
    for reach in ("environ", "getenv"):
        assert reach not in code, f"`{reach}` is a redirect waiting to happen"


def test_fails_open_on_bad_input() -> None:
    for payload in ["not json", "{}", '{"tool_name":"Bash","tool_input":{}}']:
        proc = subprocess.run(
            [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, timeout=20
        )
        assert proc.returncode == 0, payload


# ── The shapes the review of #1370 found the first reading missed ─────────────────────────────


def test_an_add_inside_a_shell_string_is_read() -> None:
    """A `git add` inside `bash -c "…"` stages the file as surely as one outside it. The segment
    splitter used to cut the quoted string in half, both halves failed to tokenise, and the add
    disappeared with them."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])  # modified, not staged
        for form in (
            'bash -c "git add -A && git commit -m x"',
            "sudo -u balance bash -c 'git add -A && git commit -m x'",
        ):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"


def test_the_heredoc_message_shape_keeps_its_dash_a() -> None:
    """The message shape this repository writes: `-am "$(cat <<'EOF' … EOF )"`. Split on the
    newline inside the quotes, the commit came apart and its `-a` went with it; and behind a `cd`
    the question was asked of the wrong repo."""
    message = "\"$(cat <<'EOF'\nfix: a message\nEOF\n)\""
    with tempfile.TemporaryDirectory() as td:
        here = _fake_repo(pathlib.Path(td, "here"), [FREE])
        clone = _fake_repo(pathlib.Path(td, "clone"), [PROTECTED])  # modified, not staged
        code, out = _run(f"git commit -am {message}", cwd=clone)
        assert code == 2, f"-am with a heredoc message was allowed: {out}"
        code, out = _run(f"cd {clone} && git commit -am {message}", cwd=here)
        assert code == 2, f"the same behind a cd was allowed: {out}"
        # Without -a the unstaged file stays out, heredoc or not.
        code, out = _run(f"git commit -m {message}", cwd=clone)
        assert code == 0, out


def test_a_trailing_comment_is_no_pathspec() -> None:
    """`# see .` after a commit is a shell comment. Read as words, the `.` named the whole tree and
    refused a commit that carried nothing protected."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])  # modified, not staged
        code, out = _run("git commit -m x  # see .", cwd=repo)
        assert code == 0, out


def test_an_attached_short_value_is_not_dash_a() -> None:
    """`-S<keyid>` and `-u<mode>` carry their value in the same cluster, so an `a` there is part of
    the value: `-Sdeadbeef` signs, `-uall` lists untracked files, and neither takes every change."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])  # modified, not staged
        for flags in ("-Sdeadbeef -m x", "-uall -m x"):
            code, out = _run(f"git commit {flags}", cwd=repo)
            assert code == 0, f"commit {flags!r} was refused: {out}"
        code, out = _run("git commit -Sdeadbeef -am x", cwd=repo)
        assert code == 2, f"a real -a after the signing key was allowed: {out}"


def test_the_probe_round_on_the_fixes() -> None:
    """A second review of #1370 fed probes to the first fixes; each of these was decided wrongly
    by them and rightly by the guard before them, and so must stay decided."""
    carried = (
        "bash <<'EOF'\ngit add -A\ngit commit -m wip\nEOF",  # a heredoc fed to a shell is code
        "git status --short  # what's left\ngit add -A\ngit commit -m wip",  # a quote in a comment
        "su balance -c 'git add -A && git commit -m wip'",
        'bash -l -c "git add -A && git commit -m wip"',
        "(git add -A && git commit -m wip)",
        "git commit -m wip#2 -a",  # a `#` inside a word starts no comment
    )
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])  # modified, not staged
        for form in carried:
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td, "here"), [PROTECTED])  # modified, not staged
        fresh = pathlib.Path(td, "fresh")
        form = f"git init -q {fresh} && git -C {fresh} commit --allow-empty -qm seed"
        code, out = _run(form, cwd=repo)
        assert code == 0, f"a commit in a repo that does not exist yet was refused: {out}"


# ── The shapes the triage of 29 September found still open (#1370) ──────────────────────────────
#
# Each refusal below has an allowed twin beside it: a guard that refused these by refusing more
# than they are would be a second defect, and the one that gets a guard switched off.


def _git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _clean_repo(tmp: pathlib.Path) -> pathlib.Path:
    """A repo on `main` holding both paths, committed, with nothing modified."""
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp)], check=True)
    _git(tmp, "config", "user.email", "t@t")
    _git(tmp, "config", "user.name", "t")
    for rel in (PROTECTED, FREE):
        (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp / rel).write_text("before\n")
    _git(tmp, "add", "-A")
    _git(tmp, "commit", "-qm", "seed")
    return tmp


def test_a_rename_away_from_a_protected_path_is_refused() -> None:
    """`git mv <protected> <elsewhere>` stages a rename, and a rename was read by its NEW name only:
    the protected path it removes went into the commit unseen."""
    with tempfile.TemporaryDirectory() as td:
        repo = _clean_repo(pathlib.Path(td))
        _git(repo, "mv", PROTECTED, "frontend/src/moved.tsx")
        code, out = _run("git commit -m x", cwd=repo)
        assert code == 2, f"a staged rename away from a protected path was allowed: {out}"
        assert PROTECTED in out, out
    with tempfile.TemporaryDirectory() as td:
        repo = _clean_repo(pathlib.Path(td))
        _git(repo, "mv", FREE, "frontend/src/lib/i18n/messages/nl-moved.json")
        code, out = _run("git commit -m x", cwd=repo)
        assert code == 0, f"a rename of a free path was refused: {out}"


def test_a_git_alias_for_a_commit_is_read() -> None:
    """An alias is a commit under another name: in the command (`-c alias.ci=commit`), in the
    repo's config, with options of its own (`commit -a`), or as a shell line (`!git commit`)."""
    with tempfile.TemporaryDirectory() as td:
        repo = _clean_repo(pathlib.Path(td))
        (repo / PROTECTED).write_text("after\n")  # modified, not staged
        _git(repo, "config", "alias.ci", "commit")
        _git(repo, "config", "alias.ca", "commit -a")
        _git(repo, "config", "alias.sc", "!git commit -a")
        _git(repo, "config", "alias.st", "status")
        for form in ("git ca -m x", "git sc -m x", "git -c alias.cc='commit -a' cc -m x"):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"
        _git(repo, "add", PROTECTED)
        for form in ("git ci -m x", "git -c alias.k=commit k -m x"):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"
        # An alias to something else is not a commit, and a commit alias carrying only free work
        # is an ordinary commit.
        code, out = _run("git st --short", cwd=repo)
        assert code == 0, out
    with tempfile.TemporaryDirectory() as td:
        repo = _clean_repo(pathlib.Path(td))
        (repo / PROTECTED).write_text("after\n")  # modified, not staged: stays out without -a
        (repo / FREE).write_text("after\n")
        _git(repo, "config", "alias.ci", "commit")
        _git(repo, "add", FREE)
        code, out = _run("git ci -m x", cwd=repo)
        assert code == 0, out


def test_xargs_hands_git_words_it_cannot_read() -> None:
    """What `xargs` appends to a `git add` or a `git commit` is read from a pipe this hook never
    sees, so it counts as the whole tree, the way `$(…)` already does."""
    with tempfile.TemporaryDirectory() as td:
        repo = _clean_repo(pathlib.Path(td))
        (repo / PROTECTED).write_text("after\n")  # modified, not staged
        for form in (
            "git diff --name-only | xargs git add && git commit -m x",
            "git diff --name-only | xargs git commit -m x",
            "echo commit -am x | xargs git",
        ):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"
        # xargs feeding a reader, or an add with no commit behind it, carries nothing.
        for form in ("git ls-files | xargs grep -l TODO", "git diff --name-only | xargs git add"):
            code, out = _run(form, cwd=repo)
            assert code == 0, f"{form!r} was refused: {out}"


def _history_repo(tmp: pathlib.Path) -> tuple[pathlib.Path, dict[str, str]]:
    """A clean repo whose history and branches each carry one kind of change.

    `main`: seed, then `touch` (the protected file), then `free` (the free one). Branches fetched
    from throwaway clones: `stop` changes the protected file, `side` only the free one, and
    `origin/reviewed` — a remote-tracking ref, so a published commit — changes the protected file.
    The two patches are `stop` and `side` as `format-patch` writes them.
    """
    repo = _clean_repo(tmp / "repo")
    (repo / PROTECTED).write_text("touch\n")
    _git(repo, "commit", "-qam", "touch")
    touch = _git(repo, "rev-parse", "HEAD")
    (repo / FREE).write_text("free\n")
    _git(repo, "commit", "-qam", "free")
    marks: dict[str, str] = {"touch": touch}
    for name, rel, ref in (
        ("stop", PROTECTED, "refs/heads/stop"),
        ("side", FREE, "refs/heads/side"),
        ("reviewed", PROTECTED, "refs/remotes/origin/reviewed"),
    ):
        other = tmp / name
        subprocess.run(["git", "clone", "-q", str(repo), str(other)], check=True)
        (other / rel).write_text(f"{name}\n")
        _git(other, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", name)
        _git(repo, "fetch", "-q", str(other), f"HEAD:{ref}")
        patch = tmp / f"{name}.patch"
        patch.write_text(_git(other, "format-patch", "-1", "--stdout") + "\n")
        marks[name] = str(patch)
    return repo, marks


def test_cherry_pick_merge_revert_and_am_are_read() -> None:
    """Four commands write a commit without `git commit`, so a protected path reached history past
    this guard. Each is now asked what it carries: the commits it picks, reverts or merges, and the
    files an `am` patch names. A merge or a pick skips what a remote-tracking branch already holds —
    that change was reviewed where it landed — while a revert and a patch always write anew."""
    with tempfile.TemporaryDirectory() as td:
        repo, marks = _history_repo(pathlib.Path(td))
        refused = (
            "git cherry-pick stop",
            "git cherry-pick main..stop",
            "git merge stop",
            "git merge --no-ff -m 'merge' stop",
            f"git revert --no-edit {marks['touch']}",
            "git revert --no-edit origin/reviewed",  # a revert of a published change is a new one
            f"git am {marks['stop']}",
            f"git am < {marks['stop']}",
            f"cat {marks['stop']} | git am",  # a patch on a pipe cannot be read, so it is refused
            "git -c alias.cp=cherry-pick cp stop",
            "git cherry-pick -Snkey stop",  # `-S` takes the rest of the word: this is no `-n`
        )
        for form in refused:
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"
        allowed = (
            "git cherry-pick side",
            "git merge side",
            "git merge origin/reviewed",
            "git cherry-pick -x origin/reviewed",
            "git revert --no-edit HEAD",
            f"git am {marks['side']}",
            "git cherry-pick -n stop",  # writes no commit; the commit after it is read as usual
            "git merge --squash stop",
            "git merge --abort",
            "git am --abort",
            "git cherry-pick --quit",
        )
        for form in allowed:
            code, out = _run(form, cwd=repo)
            assert code == 0, f"{form!r} was refused: {out}"
        # `--continue` commits what the index holds, as a plain commit does.
        (repo / PROTECTED).write_text("resolved\n")
        _git(repo, "add", PROTECTED)
        for form in ("git cherry-pick --continue", "git merge --continue", "git am --continue"):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was allowed: {out}"


def _settings_timeout(script: str) -> float:
    settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    for entry in settings["hooks"]["PreToolUse"]:
        for hook in entry["hooks"]:
            if hook["command"].rstrip('"').endswith(script):
                return float(hook["timeout"])
    raise AssertionError(f"{script} is not wired")


def test_running_out_of_time_refuses_rather_than_passes() -> None:
    """A hook the harness kills at its timeout is a non-blocking error: the commit goes ahead
    unread. So the guard keeps its own budget below that timeout and refuses when it runs out.
    Measured with a `git` that hangs on the index questions and answers everything else."""
    with tempfile.TemporaryDirectory() as td:
        repo = _clean_repo(pathlib.Path(td, "repo"))
        shim = pathlib.Path(td, "bin")
        shim.mkdir()
        real_git = subprocess.run(["which", "git"], capture_output=True, text=True).stdout.strip()
        (shim / "git").write_text(
            "#!/bin/sh\n"
            'case " $* " in *" status "*|*" diff "*) exec sleep 60 ;; esac\n'
            f'exec {real_git} "$@"\n'
        )
        (shim / "git").chmod(0o755)
        harness = _settings_timeout("guard_commit_message.py")
        env = {**os.environ, "PATH": f"{shim}:{os.environ.get('PATH', '/usr/bin:/bin')}"}
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}})
        try:
            proc = subprocess.run(
                [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True,
                timeout=harness, cwd=str(repo), env=env,
            )
        except subprocess.TimeoutExpired:
            raise AssertionError(
                f"the guard was still running at the harness's {harness:g}s — a killed hook lets "
                "the commit through"
            ) from None
        assert proc.returncode == 2, proc.stdout + proc.stderr
        assert "budget" in proc.stderr, proc.stderr


def test_text_that_only_mentions_a_commit_is_no_commit() -> None:
    """A heredoc that is data and a shell comment are text: a note that says `git commit` was read
    as a commit and refused for what the index holds, while it committed nothing."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td), [PROTECTED])
        _git(repo, "add", PROTECTED)
        for form in (
            f"cat > {td}/notes.md <<'EOF'\nthen git commit -m x\nEOF",
            "echo staged  # then git commit -m x",
        ):
            code, out = _run(form, cwd=repo)
            assert code == 0, f"{form!r} was refused: {out}"
        # The twin: a heredoc a shell runs is commands, and its commit is read.
        code, out = _run("bash <<'EOF'\ngit commit -m x\nEOF", cwd=repo)
        assert code == 2, out
        # And a `<<` in a comment or in arithmetic opens no heredoc: the commit after it runs (#2177).
        for form in ("echo note # <<EOF\ngit commit -m x\nEOF", "echo $(( 1 << EOF ))\ngit commit -m x\nEOF"):
            code, out = _run(form, cwd=repo)
            assert code == 2, f"{form!r} was let through: {out}"


# ── The message shapes the extractor could not read (#857) ──────────────────────────────────────
#
# `message_text` had two regexes: `-m "…"` / `-m '…'`, and a heredoc body. When it came back empty
# the guard exited 0 with the comment "editor or -F: the push gate still covers it", so four common
# shapes were treated exactly like a message that does not exist. `-am` is not exotic — it appears
# in the guard's own docstring as a shape it correctly detects AS A COMMIT. It detected the commit,
# extracted nothing from it, and passed.
#
# The backstop is real: `check_public_tree.py` scans commit messages at push time. The difference is
# a refusal while the message is still a string in a shell command versus a refusal after the commit
# exists, when the fix is an amend or a rebase — which is the entire reason this hook was written.

import importlib.util as _importlib_util

_spec = _importlib_util.spec_from_file_location("guard_commit_message", HOOK)
_guard = _importlib_util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(_guard)


def _extract(command: str) -> str:
    return _guard.message_text(command).strip()


def test_every_message_shape_is_read() -> None:
    """Measured 5 September 2026 by running the old two patterns against these commands: the last
    four extracted nothing at all."""
    marker = "MESSAGE-BODY"
    cases = [
        (f'git commit -m "{marker} plain quoted"', True),
        (f"git commit -m '{marker} single quoted'", True),
        (f"git commit -am '{marker} dash a m combined'", True),
        (f'git commit --message="{marker} equals form"', True),
        (f'git commit --message "{marker} space form"', True),
        (f'git commit -m"{marker} no space"', True),
        (f"git commit -am'{marker} combined no space'", True),
    ]
    missed = [cmd for cmd, _ in cases if marker not in _extract(cmd)]
    assert not missed, "these shapes carry a message the guard cannot see:\n  " + "\n  ".join(missed)


def test_a_message_in_a_file_is_read() -> None:
    """`-F <file>` reads the file, the way `guard_ai_attribution.py` already does for `--body-file`."""
    with tempfile.TemporaryDirectory() as tmp:
        path = pathlib.Path(tmp, "msg.txt")
        path.write_text("MESSAGE-BODY from a file\n", encoding="utf-8")

        assert "MESSAGE-BODY" in _extract(f"git commit -F {path}")
        assert "MESSAGE-BODY" in _extract(f"git commit --file={path}")
        # The piped form names the file one segment earlier, and the guard follows it there.
        assert "MESSAGE-BODY" in _extract(f"cat {path} | git commit -F -")
        # Git takes a long option by any prefix only it starts with (#2177, item 5).
        for command in (f"git commit --fil {path}", f"git commit --fi={path}", "git commit --mess 'MESSAGE-BODY x'",
                        "git commit --m='MESSAGE-BODY y'"):
            assert "MESSAGE-BODY" in _extract(command), f"not read: {command}"


def test_a_heredoc_still_reads() -> None:
    """The shape this repository actually uses, which must not regress while the others are added."""
    command = "git commit -F - <<'EOF'\nMESSAGE-BODY in a heredoc\nEOF"
    assert "MESSAGE-BODY" in _extract(command)


def test_a_command_with_no_message_extracts_nothing() -> None:
    """An empty extraction still means "no message here" — it must not start meaning "everything"."""
    assert _extract("git commit") == ""
    assert _extract("git commit --amend --no-edit") == ""
    assert _extract("git status") == ""


# THE WORDLIST LIVES OUTSIDE THE TREE since #1571, so these cases bring their own: a synthetic
# name in a throwaway file, handed over the way CI hands over its secret (PUBLIC_TREE_WORDLIST).
_SYNTHETIC_NAME = "zz-test-only-box-7c1e"


def test_message_refuses_a_name_from_the_wordlist() -> None:
    with tempfile.TemporaryDirectory() as td:
        words = pathlib.Path(td) / "words.txt"
        words.write_text(f"# test\n{_SYNTHETIC_NAME}\n", encoding="utf-8")
        repo = _fake_repo(pathlib.Path(td) / "repo", [FREE])
        code, out = _run(f'git commit -m "sync from {_SYNTHETIC_NAME}"', cwd=repo,
                         env={"PUBLIC_TREE_WORDLIST": str(words)})
        assert code == 2, out
        assert "an internal name" in out


def test_a_missing_wordlist_is_said_out_loud() -> None:
    """The owner's words for #1571: no wordlist is never a quiet pass. The commit goes through,
    and the session and the person both see that no internal name was looked for."""
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td) / "repo", [FREE])
        code, out = _run(f'git commit -m "sync from {_SYNTHETIC_NAME}"', cwd=repo,
                         env={"PUBLIC_TREE_WORDLIST": str(pathlib.Path(td) / "absent.txt")})
        assert code == 0, out
        assert "R2 NOT CHECKED" in json.loads(out.splitlines()[0])["systemMessage"]


def test_a_missing_wordlist_still_refuses_a_private_path() -> None:
    with tempfile.TemporaryDirectory() as td:
        repo = _fake_repo(pathlib.Path(td) / "repo", [FREE])
        code, out = _run('git commit -m "see private/plans/x.md"', cwd=repo,  # balance:allow-public
                         env={"PUBLIC_TREE_WORDLIST": str(pathlib.Path(td) / "absent.txt")})
        assert code == 2, out


# At the END, so every test above runs when the file is run directly, the way CI and the preflight
# run it. It sat before the #857 message-shape tests, and those four never ran that way.
if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
    print(f"commit guard: {len(fns)} behaviours OK")
