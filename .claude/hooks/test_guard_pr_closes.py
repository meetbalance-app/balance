#!/usr/bin/env python3
"""Behaviour lock for the pull-request closes-line guard.

CI's check of the body (then the job `PR says what it closes`) went red on eight of its last
sixty runs, five branches, all on 12 and 13 September 2026 — every one for a number that sat in
a commit message or an added line before the push. This hook runs the same check at
`gh pr create --body-file`. The shapes pinned here are those five reds, reduced to one issue
number in a throwaway repository, with the issue states read from a file so no test waits on
GitHub. Run directly or under pytest.
"""

from __future__ import annotations

import json
import os
import pathlib
import shlex
import subprocess
import sys
import tempfile
import time

HOOK = pathlib.Path(__file__).with_name("guard_pr_closes.py")
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _git(cwd: pathlib.Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True, timeout=20,
        env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
             "GIT_COMMITTER_EMAIL": "t@x", "HOME": str(cwd)},
    )


def _repo(tmp: pathlib.Path, commit_message: str, added_line: str = "") -> pathlib.Path:
    """A repository with two commits: a base, and one that names whatever the test says."""
    repo = tmp / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.txt").write_text("base\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "base")
    (repo / "a.txt").write_text(f"base\n{added_line}\n")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", commit_message)
    return repo


def _run(command: str, cwd: pathlib.Path, states: dict[str, str], extra_env: dict | None = None) -> tuple[int, str]:
    states_file = cwd / "states.json"
    states_file.write_text(json.dumps(states))
    env = {
        **os.environ,
        "PR_CLOSES_RANGE": "HEAD~1..HEAD",
        "PR_CLOSES_STATES_FILE": str(states_file),
        **(extra_env or {}),
    }
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(
        [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, timeout=60,
        cwd=str(cwd), env=env,
    )
    return proc.returncode, proc.stdout + proc.stderr


def test_refuses_a_body_that_leaves_a_named_open_issue_unexplained() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: the thing (#4242)")
        body = tmp / "body.md"
        body.write_text("## What\n\nA thing.\n\nCloses: none — groundwork only.\n")
        code, out = _run(f"gh pr create --base main --title x --body-file {body}", repo, {"4242": "open"})
        assert code == 2, f"the unexplained #4242 went through: {out}"
        assert "#4242" in out and "The body carries a Closes line" in out


def test_refuses_the_number_that_sits_only_in_an_added_line() -> None:
    """The template example of 13 September: #764 was in no commit message, only in the diff."""
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "docs: an example", added_line="see #4242 for the shape")
        body = tmp / "body.md"
        body.write_text("Closes: none — docs only.\n")
        code, out = _run(f"gh pr edit 12 --body-file={body}", repo, {"4242": "open"})
        assert code == 2, f"the added line's #4242 went through: {out}"


def test_allows_a_body_that_explains_the_open_issue() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: the thing (#4242)")
        body = tmp / "body.md"
        body.write_text("Closes: none — groundwork.\nRefs (open): #4242 — the rest is the next PR's.\n")
        code, out = _run(f"gh pr create --base main --title x --body-file {body}", repo, {"4242": "open"})
        assert code == 0, out


def test_allows_a_body_that_closes_the_issue() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "fix: the thing (#4242)")
        body = tmp / "body.md"
        body.write_text("Closes: #4242\n")
        code, out = _run(f"gh pr create -F {body} --title x", repo, {"4242": "open"})
        assert code == 0, out


def test_a_closed_issue_may_be_cited_freely() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "chore: after #4242")
        body = tmp / "body.md"
        body.write_text("Closes: none — a follow-up to a closed one.\n")
        code, out = _run(f"gh pr create --body-file {body}", repo, {"4242": "closed"})
        assert code == 0, out


def test_reads_the_shapes_of_1943() -> None:
    """`gh -R o/r pr create`, a `bash -c '…'` and a relative `--body-file` after a `cd` went unread
    (#1943). Each is refused over a body that leaves #4242 unexplained and passes over one that
    explains it — the twin also shows the check ran in the repository the `cd` reached."""
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: the thing (#4242)")
        (repo / "bad.md").write_text("Closes: none — groundwork only.\n")
        (repo / "good.md").write_text("Closes: none — groundwork.\nRefs (open): #4242 — the next PR's.\n")
        shapes = [
            ("gh -R o/r pr create --title x --body-file {repo}/{f}", repo),
            ("gh --repo o/r pr edit 12 --body-file={repo}/{f}", repo),
            ("bash -c 'gh pr create --title x --body-file {repo}/{f}'", repo),
            ("sudo -u balance bash -lc 'gh pr edit 12 -F {repo}/{f}'", repo),
            ("cd {repo} && gh pr create --title x --body-file {f}", tmp),
            ("cd {repo}; gh -R o/r pr edit 12 -F {f}", tmp),
            ("bash -c 'cd {repo} && gh pr create --title x --body-file {f}'", tmp),
            # A short flag glued to its value or behind gh's flags that take none (#2177, item 5).
            ("gh pr create --title x -F{repo}/{f}", repo),
            ("gh pr create --title x -dF {repo}/{f}", repo),
            ("gh pr create --title x -dwF{repo}/{f}", repo),
            ("gh pr edit 12 -F={repo}/{f}", repo),
        ]
        wrong = []
        for name, want in (("bad.md", 2), ("good.md", 0)):
            for shape, cwd in shapes:
                command = shape.format(repo=repo, f=name)
                code, out = _run(command, cwd, {"4242": "open"})
                if code != want or (want == 2 and "#4242" not in out):
                    wrong.append(f"{command}  ->  {code}: {out.strip()[:120]}")
        assert not wrong, "the shapes of #1943 were misread:\n  " + "\n  ".join(wrong)



def _nested(command: str, wrapper: str, times: int) -> str:
    for _ in range(times):
        command = f"{wrapper} {shlex.quote(command)}"
    return command


def test_reads_the_shapes_of_2547() -> None:
    """A `gh pr create|edit` behind `$(…)` or backticks went unread, and so did one that `xargs`, a
    function's `"$@"` or a word it cannot read (`eval $X`) runs, and one nested five deep (#2547,
    item 4). The first are read and checked like the plain command; the rest are refused whatever
    the body holds, since the guard cannot say which file reaches `gh`."""
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: the thing (#4242)")
        (repo / "bad.md").write_text("Closes: none — groundwork only.\n")
        (repo / "good.md").write_text("Closes: none — groundwork.\nRefs (open): #4242 — the next PR's.\n")
        plain = "gh pr create --title x --body-file {repo}/{f}"
        read = ['echo "$(' + plain + ')"', "x=`gh pr edit 12 -F {repo}/{f}`", "$(" + plain + ")",
                "function f { " + plain + "; }; f",
                # A `cd` in a function it never calls leaves the body file where it was (#2547 review).
                "function f { cd /; }; gh pr create --title x --body-file {f}",
                "function f { pushd /; }; gh pr create --title x --body-file {f}",
                "function f { cd ..; }; gh pr create --title x --body-file {f}",
                "cat > n.txt <<'EOF'\nfunction g { cd /; }\nEOF\ngh pr create --title x --body-file {f}",
                # A quoted heredoc a shell reads as its script, or a `cat` that runs one (#2547 review).
                "bash <(cat <<'X'\n" + plain + "\nX\n)", "echo \"$(cat <<'X'\n" + plain + "\nX\n)\" | bash",
                "x=$(cat <<'X'\n" + plain + "\nX\n); $x", "cat() { bash; }; x=\"$(cat <<'X'\n" + plain + "\nX\n)\"",
                # A quoted heredoc's body a `$'…'` or a quote spells `gh` in, and a heredoc whose
                # reader is a function or a shell behind `>(…)` (#2547, security review).
                "eval \"$(cat <<'X'\n$'\\x67'h" + plain[2:] + "\nX\n)\"",
                "cat() { bash; }; cat <<'X'\n" + plain + "\nX", "cat <<'X' > >(bash)\n" + plain + "\nX",
                # An `xargs` later on the line keeps what was read before it (#2547 review).
                plain + "; ls | xargs echo", plain + "; ls | xargs -I{} echo {}"]
        refused = [
            "echo x | xargs " + plain, "xargs " + plain + " < /dev/null",
            'f() { "$@"; }; f ' + plain, "eval $X " + plain,
            "eval " * 5 + plain, "command eval " * 5 + plain, _nested(plain, "eval", 5),
            _nested(plain, "bash -c", 5),
            # Past fifty-one `eval`s with a `$` or a backtick in the chain, where the reader stops short.
            "eval $Y " * 55 + plain, "eval " * 55 + "`true` " + plain,
            # A subcommand it cannot read, and one spelled through variables past the depth it reads.
            "gh $SUB create --title x --body-file {repo}/{f}",
            "eval " * 6 + "'P=p; R=r; C=create; G=g; H=h; $G$H $P$R $C --body-file {repo}/{f}'",
            # A function's arguments, a word it cannot read where `pr` or the verb stands, a shell
            # `xargs` runs and an `eval` of a command's output (#2547 review).
            'f() { gh pr "$@"; }; f create --title x --body-file {repo}/{f}',
            "gh $R pr create --title x --body-file {repo}/{f}", "gh pr $V --title x --body-file {repo}/{f}",
            "echo x | xargs -0 sh -c 'gh pr create --title x --body-file {repo}/{f}'",
            'eval "$(echo gh pr create --title x --body-file {repo}/{f})"',
            # A body file or the arguments from a word it cannot read, a shell in a variable, and a
            # heredoc a shell runs (#2547 review).
            'f() { gh pr create "$@"; }; f --title x --body-file {repo}/{f}',
            'F=$(echo {repo}/{f}); gh pr create --title x --body-file "$F"',
            "$SHELL -c 'gh pr create --title x --body-file {repo}/{f}'",
            "bash <<'EOF'\nxargs sh -c 'gh pr create --title x --body-file {repo}/{f}'\nEOF",
            "cat <<'EOF' | bash\nxargs sh -c 'gh pr create --title x --body-file {repo}/{f}'\nEOF",
            "cat <<'EOF'\nx\nEOF\nxargs sh -c 'gh pr create --title x --body-file {repo}/{f}'",
            # A `$(…)` in a heredoc behind a bare delimiter is run, not text (#2547 review).
            'cat <<EOF\n$(f() { gh pr create "$@"; }; f --title x --body-file {repo}/{f})\nEOF',
            # The arguments behind other text in the word (#2547 review).
            'f() { gh pr create $(echo "$@"); }; f --title x --body-file {repo}/{f}',
            'f() { gh pr create ${X:-"$@"}; }; f --title x --body-file {repo}/{f}',
            'set -- -body-file={repo}/{f}; gh pr create --title x -"$@"',
            "f() { gh pr create \"$(cat <<'A'\nx\nA\necho \"$@\"\nA\n)\"; }; f --title x --body-file {repo}/{f}",
            "f() { gh pr create \"$(cat <<'A'\nA)$@\nA\n)\"; }; f --title x --body-file {repo}/{f}",
            "f() { gh pr create --label \"\\$(cat <<'A'\n$@\nA\n)\"; }; f --title x --body-file {repo}/{f}",
            # The `function` keyword spelling, also without `()` and in `eval` (#2547 review).
            'function f { gh pr create "$@"; }; f --title x --body-file {repo}/{f}',
            'function f { gh "$@"; }; f pr create --title x --body-file {repo}/{f}',
            'function f { gh pr "$@"; }; f create --title x --body-file {repo}/{f}',
            'function f { gh pr create --title x --body-file "$1"; }; f {repo}/{f}',
            'function f ( gh pr create "$@" ); f --title x --body-file {repo}/{f}',
            "eval 'function f { gh pr create \"$@\"; }'; f --title x --body-file {repo}/{f}",
            # A body file behind a `cd` it cannot follow, or one it cannot find (#2547 review).
            'cd "$(git rev-parse --show-toplevel)" && gh pr create --title x --body-file {f}',
            "cd nowhere; gh pr create --title x --body-file {f}",
            "gh pr create --title x --body-file {repo}/missing-{f}",
            # `gh` and `pr` both from words it cannot read (#2547 review).
            "${X:-gh} ${Y:-pr} create --title x --body-file {repo}/{f}",
            'read G <<< "gh pr"; $G create --title x --body-file {repo}/{f}',
            "${X:-gh} -R o/r ${Y:-pr} create --title x --body-file {repo}/{f}",
            "${X:-gh} --hostname h ${Y:-pr} create --title x --body-file {repo}/{f}",
            "${X:-gh} --hostname h pr create --title x --body-file {repo}/{f}",
            "${X:-gh} pr --title x create --body-file {repo}/{f}",
            # The word `xargs -I`, `-i` or `--replace` fills in (#2547 review).
            "echo gh | xargs -I{} {} pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs -I % % pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs -0I G G pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs -i {} pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs --replace=@ @ pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs -I{} sh -c '{} pr create --title x --body-file {repo}/{f}'",
            "echo gh | xargs -0i {} pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs -ri{} {} pr create --title x --body-file {repo}/{f}",
            "echo gh | xargs --repl=X X pr create --title x --body-file {repo}/{f}",
            # `pr`, the verb or the rest of the line from the word xargs fills or adds (#2547 review),
            # and a verb behind an option of gh's own.
            "echo pr | xargs -I{} gh {} create --title x --body-file {repo}/{f}",
            "echo 'pr create' | xargs -I{} sh -c 'gh {} --title x --body-file {repo}/{f}'",
            "echo create | xargs -I@ gh pr @ --title x --body-file {repo}/{f}",
            "echo pr create --title x --body-file {repo}/{f} | xargs gh",
            "echo create --title x --body-file {repo}/{f} | xargs gh pr",
            "echo gh | xargs -d '\\n' -P 4 --verbose -I {} {} pr create --title x --body-file {repo}/{f}",
            "${X:-gh} pr --repo=o/r create --title x --body-file {repo}/{f}",
        ]
        wrong = []
        for name, want in (("bad.md", 2), ("good.md", 0)):
            for shape in read + refused:
                command = shape.replace("{repo}", str(repo)).replace("{f}", name)
                code, out = _run(command, repo, {"4242": "open"})
                if code != (2 if shape in refused else want) or (want == 2 and shape in read and "#4242" not in out):
                    wrong.append(f"{command[-90:]}  ->  {code}: {out.strip()[:120]}")
        assert not wrong, "the shapes of #2547 were misread:\n  " + "\n  ".join(wrong)

def test_a_line_read_many_times_is_refused_in_time() -> None:
    """A variable with sixteen values reads the text it hands over sixteen times, and three of them in
    one another read it 4096 times: a 25 KB line took 189 s, past the hook's 120 s, and the harness
    let the body through (#2547 review). Past `_READS` readings the guard refuses."""
    values = ["command " * i + "eval" for i in range(16)]
    text = "true " + "x " * 10000
    for name in "DCB":
        text = f"${name} " + shlex.quote(text)
    command = "".join(f"{n}={shlex.quote(v)}; " for n in "ABCD" for v in values)
    command += "eval " + shlex.quote("$A " + shlex.quote(text)) + "; gh pr create --body-file b.md"
    with tempfile.TemporaryDirectory() as d:
        started = time.monotonic()
        proc = subprocess.run(
            [sys.executable, str(HOOK)], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
            capture_output=True, text=True, timeout=120, cwd=d,
        )
        took = time.monotonic() - started
    assert proc.returncode == 2 and "readings" in proc.stderr, proc.stderr[-300:]
    assert took < 10, f"took {took:.1f} s"


def test_a_line_of_many_gh_words_is_read_in_time() -> None:
    """One pattern for `gh`, then `pr`, then the verb backtracked over every `gh` with no `pr` after
    it: a 78 KB line ran past the hook's 120 s, and the harness let the body through (#2547 review).
    It is refused, by the check, the reading limit or the guard's own time limit, well inside that:
    which of the last two comes first depends on the runner's speed."""
    command = "".join(f"A={i}; " for i in range(16)) + "eval $X $A " + "gh " * 26000
    command += "; gh pr create --title x --body-file bad.md"
    with tempfile.TemporaryDirectory() as d:
        repo = _repo(pathlib.Path(d), "feat: the thing (#4242)")
        (repo / "bad.md").write_text("Closes: none — groundwork only.\n")
        started = time.monotonic()
        code, out = _run(command, repo, {"4242": "open"})
        took = time.monotonic() - started
    refused = ("#4242", "could not finish reading", "more readings")
    assert code == 2 and any(r in out for r in refused), out[-300:]
    assert took < 15, f"took {took:.1f} s"


def test_a_body_handed_over_many_times_is_checked_once_in_time() -> None:
    """Each `$(gh pr edit -F …)` was a check of its own, of up to 100 s each with no limit over them:
    2400 ran past the hook's 120 s, and the harness let the bad body through (#2547 review). Each
    body is checked once now, and all checks share one limit."""
    command = "gh pr create --title x --body-file bad.md" + ' --label "$(gh pr edit 1 -F good.md)"' * 2400
    with tempfile.TemporaryDirectory() as d:
        repo = _repo(pathlib.Path(d), "feat: the thing (#4242)")
        (repo / "bad.md").write_text("Closes: none — groundwork only.\n")
        (repo / "good.md").write_text("Closes: none — groundwork.\nRefs (open): #4242 — the next PR's.\n")
        started = time.monotonic()
        code, out = _run(command, repo, {"4242": "open"})
        took = time.monotonic() - started
    assert code == 2 and "#4242" in out, out[-300:]
    assert took < 30, f"took {took:.1f} s"


def test_a_reading_that_breaks_fails_closed() -> None:
    """The command is read by the shared reader now (#1943); an error in that reading refuses a
    command that may write a pull request, and passes one that names no `gh … pr`."""
    probe = (
        "import importlib.util, io, sys\n"
        f"sys.path.insert(0, {str(HOOK.parent)!r})\n"
        f"spec = importlib.util.spec_from_file_location('guard', {str(HOOK)!r})\n"
        "guard = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(guard)\n"
        "def broken(*a, **k):\n"
        "    raise RuntimeError('broken by the behaviour lock')\n"
        "guard._pr_body_files = broken\n"
        "sys.stdin = io.StringIO(sys.argv[1])\nguard.main()\n"
    )
    for command, want in (("gh pr create --body-file b.md", 2), ("bash -c 'gh -R o/r pr edit 1 -F b.md'", 2),
                          ("g''h p\\r create --body-file b.md", 2), ("echo gh\\x; $'\\x67h' pr create --body-file b.md", 2),
                          ("ls -la", 0)):
        proc = subprocess.run(
            [sys.executable, "-c", probe, json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})],
            capture_output=True, text=True, timeout=20,
        )
        assert proc.returncode == want, f"{command}: exited {proc.returncode}, want {want}: {proc.stderr[-300:]}"


def test_past_the_readers_bound_every_line_is_refused() -> None:
    """Past fifty nested `eval`s the shared reader stops (#2504), and then a `gh … pr` spelled
    through a variable or an escape is one no pattern finds: the guard refuses the line whatever
    it holds (#2504 review). Main read these lines and checked the body."""
    chain = "eval " * 52 + "true; "
    for command in (chain + "G=g; H=h; $G$H pr create --body-file b.md", chain + "V=pr; gh $V create -F b.md",
                    chain + "$'\\x67h' pr create -F b.md", chain + "ls -la"):
        with tempfile.TemporaryDirectory() as d:
            proc = subprocess.run(
                [sys.executable, str(HOOK)], input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
                capture_output=True, text=True, timeout=20, cwd=d,
            )
        assert proc.returncode == 2, f"{command[-50:]}: exited {proc.returncode}: {proc.stderr[-300:]}"
        assert "PastCap" in proc.stderr, proc.stderr[-300:]


def test_says_so_when_the_body_is_not_in_a_file() -> None:
    """Inline, editor or --fill: nothing to open here, and the gap is printed rather than assumed."""
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: the thing (#4242)")
        for command in ('gh pr create --title x --body "no file here"', "gh pr create --title x --body-file - <<< x"):
            code, out = _run(command, repo, {"4242": "open"})
            assert code == 0, out
            assert "runs in CI only" in out


def test_ignores_commands_that_write_no_pull_request() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: the thing (#4242)")
        for command in ["gh pr view 12", "git commit -m 'x (#4242)'", "gh issue create --body-file x.md",
                        # Text that names `gh pr create`, and a `$(…)` and an `xargs` that run no `gh pr` (#2547).
                        "git commit -m \"$(cat <<'EOF'\nfix: then run gh pr create; gh pr edit 3\nEOF\n)\"",
                        "cat > notes.md <<'EOF'\nrun gh pr create --title x\nEOF",
                        "gh pr view $(git branch --show-current)", "gh pr list | xargs -n1 echo",
                        "grep -rn 'gh pr create' .", 'echo "$(dirname "$(dirname "$(pwd)")")"',
                        # Nested past the depth it reads, with no `gh … pr` that may stand there.
                        "echo " + '"$(dirname ' * 5 + '"$(pwd)"' + ')"' * 5, "eval " * 6 + "git status",
                        _nested("ls", "bash -c", 5), "echo $(( $(wc -l < /etc/hosts) + 1 ))",
                        "for v in view checks; do gh pr $v 12; done", "gh $SUB list",
                        'eval "$(ssh-agent -s)"', "grep -rl x . | xargs grep -n 'gh pr create'",
                        "gh pr list | xargs -n1 gh pr view", 'run() { "$@"; }; run ls -la',
                        # A `-i` or `-e` of the program xargs runs fills in no word of its own.
                        "git ls-files | xargs grep -ir create", "git ls-files | xargs grep -ie edit",
                        # The shapes of #2547 as text: a heredoc body `cat` or `git` reads (#2547 review).
                        "cat > notes.md <<'EOF'\nf() { gh pr \"$@\"; }\nxargs sh -c 'gh pr create'\n"
                        "eval \"$(echo gh pr create)\"\ngh pr create --body-file \"$F\"\nEOF",
                        "git commit -F - <<'EOF'\nfix: xargs sh -c 'gh pr create' is refused\nEOF",
                        # Its `$(…)` and backticks text too, and braces a function name never starts at.
                        "git commit -F - <<'EOF'\nfix: `xargs -I@ gh pr edit @ --add-label x` is refused\nEOF",
                        "echo " + "${a}" * 12000,
                        # A body written in a quoted heredoc holds `$5` and `$1` as text (#2547 review).
                        "gh pr create --title x --body \"$(cat <<'EOF'\nA $5 fee, $1 each, \"$@\" too\nEOF\n)\"",
                        "gh pr edit 3 --body \"$(cat <<-\"EOF\"\n\tA $5 fee\n\tEOF\n)\" --title \"$(git log -1 --format=%s)\"",
                        # A word it cannot read runs a program whose own `create` or `edit` is no gh verb.
                        '"$(git rev-parse --show-toplevel)/backend/.venv/bin/python" -m app.cli user create --email a@b.c',
                        "$(command -v python3) manage.py create", "$HOME/bin/tool edit x",
                        "ls | xargs -I{} cp {} out/", "ls | xargs -I % grep -n create %",
                        # A verb as an option's value, and a program in a variable xargs runs (#2547 review).
                        '"$PY" -m pytest -k create', 'ls | xargs "$PY" -m ruff', 'ls | xargs -I{} "$PY" -m ruff {}',
                        "echo 1 | xargs -I{} gh pr view {}", "ls | xargs -I{} gh issue edit {} --add-label x"]:
            code, out = _run(command, repo, {"4242": "open"})
            assert code == 0, f"{command}: {out}"


def test_fails_closed_when_the_rule_file_is_missing() -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: x")
        body = tmp / "body.md"
        body.write_text("Closes: none — x.\n")
        code, out = _run(
            f"gh pr create --body-file {body}", repo, {}, {"PR_CLOSES_SCRIPT": str(tmp / "gone.py")}
        )
        assert code == 2, out
        assert "fails closed" in out


def test_fails_closed_when_the_check_does_not_answer() -> None:
    """A timeout was an uncaught exception, and that is a non-blocking hook error: the body went out
    unchecked. The harness gave the hook the same 120 s the check had, so its kill landed at the
    same moment and let the command through as well (#1382)."""
    with tempfile.TemporaryDirectory() as d:
        tmp = pathlib.Path(d)
        repo = _repo(tmp, "feat: x")
        body = tmp / "body.md"
        body.write_text("Closes: none — x.\n")
        slow = tmp / "slow.py"
        slow.write_text("import time\ntime.sleep(30)\n")
        code, out = _run(
            f"gh pr create --body-file {body}", repo, {},
            {"PR_CLOSES_SCRIPT": str(slow), "PR_CLOSES_TIMEOUT_S": "1"},
        )
        assert code == 2, out
        assert "did not answer" in out and "fails closed" in out


def test_fails_open_on_bad_input() -> None:
    for payload in ["not json", "{}", '{"tool_name":"Bash","tool_input":{}}']:
        proc = subprocess.run(
            [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, timeout=20
        )
        assert proc.returncode == 0, payload


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
    print(f"pr-closes guard: {len(fns)} behaviours OK")
