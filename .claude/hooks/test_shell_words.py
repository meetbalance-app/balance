#!/usr/bin/env python3
"""Behaviour lock for the one reading of a command the guards share (`_shell_words.py`, #1943).

The push gate and the discard rule each read a line their own way, and bash a third: a line
continuation, `$'…'`, a redirection before git's subcommand, `true&git push`, a variable or a
function as the subcommand. The reader answers each the way bash does, and says `Unread` where it
cannot know, so a guard can refuse or ask rather than read the unknown as harmless. Each case below
is a question bash answers one way; the guards' own test files hold what they decide with it.

Run directly or under pytest.
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import _shell_words as sw  # noqa: E402 — the hooks directory is on sys.path only from the line above

# (line, the commands bash runs in it, each as the words it hands the command)
SPLITS = [
    ("git -C /srv/a \\\n  push origin main", [["git", "-C", "/srv/a", "push", "origin", "main"]]),
    ("git $'push' origin", [["git", "push", "origin"]]),
    ("git $'\\x70u\\163h'", [["git", "push"]]),
    ("git 2>&1 push", [["git", "push"]]),
    ("git >/dev/null 2> err.txt push", [["git", "push"]]),
    ("true&git push", [["true"], ["git", "push"]]),
    ("a && b || c; d | e |& f", [["a"], ["b"], ["c"], ["d"], ["e"], ["f"]]),
    ("ls &> out.txt && echo ok", [["ls"], ["echo", "ok"]]),
    ('git commit -m "x; git push"', [["git", "commit", "-m", "x; git push"]]),
    ("echo 'a|b' \"c&&d\" e\\;f", [["echo", "a|b", "c&&d", "e;f"]]),
    ("echo $(cd a; git status) done", [["echo", "$(cd a; git status)", "done"]]),
    ("git commit -m \"$(cat <<'EOF'\nit's here; ok\nEOF\n)\" && git push",
     [["git", "commit", "-m", "$(cat <<'EOF'\nit's here; ok\nEOF\n)"], ["git", "push"]]),
    ("echo a # it's a comment; git push\necho b", [["echo", "a"], ["echo", "b"]]),
    ("(cd backend && git status)", [["cd", "backend"], ["git", "status"]]),
    ("pu\\\nsh", [["push"]]),
    # An ANSI-C quote inside a substitution ends at an unescaped `'` (#1943 review): `\'` is text.
    ("echo \"$(echo $'a\\'b')\"; git push", [["echo", "$(echo $'a\\'b')"], ["git", "push"]]),
    ("echo ${x:-$'a\\'b'}; git push", [["echo", "${x:-$'a\\'b'}"], ["git", "push"]]),
    # `${IFS}` splits a word as bash's own default splits it, and an array the line fills is its
    # elements (#2177, item 1).
    ("git${IFS}push", [["git", "push"]]),
    ('a=(git "push it" $x); "${a[@]}" origin', [["git", "push it", "$x", "origin"]]),
    ("a=(git push); ${a[*]}", [["git", "push"]]),
]

# (line, variables the line gives a value, as the reader holds them)
ASSIGNMENTS = [
    ("x=push; git \"$x\"", {"x": ["push"]}),
    ("export A=1 B=two; readonly C=$A", {"A": ["1"], "B": ["two"], "C": ["1"]}),
    ("for c in status push; do git $c; done", {"c": ["status", "push"]}),
    ("X=push git --config-env=alias.x=X x", {"X": ["push"]}),
    ("P=$(which git)", {"P": ["$(which git)"]}),
    ("a=1; a+=2", {"a": ["1", "12"]}),
]


def _commands(line: str, env: sw.Env | None = None) -> list[list[str]]:
    out = []
    for _op, segment in sw.split(line):
        cmd = sw.simple(segment)
        if cmd.words:
            out.append(sw.argvs(cmd.words, env or sw.Env(sw.assignments(line)))[0])
    return out


def test_a_line_is_cut_and_read_as_bash_reads_it() -> None:
    wrong = [f"{line!r}: {got} != {want}" for line, want in SPLITS if (got := _commands(line)) != want]
    assert not wrong, "read otherwise than bash reads it:\n  " + "\n  ".join(wrong)


def test_a_redirection_is_no_word() -> None:
    cmd = sw.simple("git 2>&1 >/dev/null push < in.txt")
    assert [w.text for w in cmd.words] == ["git", "push"]
    assert [(op, t.text if t else None) for op, t in cmd.redirections] == [
        ("2>&", "1"), (">", "/dev/null"), ("<", "in.txt")]
    assert [w.text for w in sw.simple("echo a2>f").words] == ["echo", "a2"], "a2 is a word, not a descriptor"


def test_the_variables_a_line_sets() -> None:
    wrong = []
    for line, want in ASSIGNMENTS:
        got = {k: v for k, v in sw.assignments(line).items() if k in want}
        if got != want:
            wrong.append(f"{line!r}: {got} != {want}")
    assert not wrong, "variables read wrongly:\n  " + "\n  ".join(wrong)
    assert isinstance(sw.assignments("P=$(which git)")["P"][0], sw.Unread), "a value that has to run"


def test_a_word_it_cannot_know_is_unread() -> None:
    env = sw.Env({"S": ["push"], "P": ["git push"], "E": [""]})
    cases = [
        ("$S", [["push"]]), ('"$S"', [["push"]]), ("$P", [["git", "push"]]), ('"$P"', [["git push"]]),
        ("$E", [[]]), ('"$E"', [[""]]), ("${S:-x}", [["push"]]), ("${E:-git}", [["git"]]),
    ]
    wrong = [f"{w}: {got}" for w, want in cases if (got := sw.expand(sw.simple(w).words[0], env)) != want]
    assert not wrong, "known values expanded wrongly:\n  " + "\n  ".join(wrong)
    for unknown in ("$UNSET", '"$UNSET"', "$(echo push)", "`echo push`", "${G:-git}", "$1", '"$@"',
                    '"$(git --exec-path)/git-push"', "${#S}"):
        fields = sw.expand(sw.simple(unknown).words[0], env)
        assert all(isinstance(f, sw.Unread) for r in fields for f in r), f"{unknown} was read as known"
    assert isinstance(sw.expand(sw.simple("$S").words[0], env)[0][0], sw.Expanded), "a value is marked"
    # (#2177 review) An unquoted value bash matches against the files there, an element of an array
    # filled by glob or by index, and an element assigned on its own: unknown.
    globbed = sw.Env({"G": ["pu?h"], "A": ["(git pu?h)"], "I": ["([0]=git)"], "E": ["git", "a[1]=push"]})
    for word in ("$G", '"${A[@]}"', '"${I[@]}"'):
        fields = sw.expand(sw.simple(word).words[0], globbed)
        assert any(isinstance(f, sw.Unread) for r in fields for f in r), f"{word} was read as known"
    assert isinstance(sw.expand(sw.simple('"$G"').words[0], globbed)[0][0], sw.Expanded), "quoted: no glob"
    assert isinstance(sw.assignments("a=git; a[1]=push")["a"][-1], sw.Unread), "an element assigned alone"
    for line in ("a=(git); read -ra a", "a=(git); mapfile -t a", "a=x; printf -v a '%s' y", "a=(x); declare a[1]=y"):
        assert isinstance(sw.assignments(line)["a"][-1], sw.Unread), f"filled by a builtin: {line}"

def test_the_arguments_of_a_function_call() -> None:
    found, rest = sw.functions('f() { git "$@"; }; f push origin')
    assert found == {"f": [' git "$@"; ']} and rest.strip() == "; f push origin"
    body = sw.simple(sw.split(found["f"][0])[0][1])
    assert sw.argvs(body.words, sw.Env(params=["push", "a b"])) == [["git", "push", "a b"]]
    assert sw.argvs(body.words, sw.Env(params=None)) == [["git", sw.Unread("$@")]]
    found, rest = sw.functions("function g {\n  git status\n}\ng")
    assert set(found) == {"g"} and rest.strip() == "g"
    assert sw.functions("echo f() { x")[0] == {}, "no definition where no command starts"
    assert sw.functions("f() { echo {; }")[0] == {}, "a body that never closes is no definition"
    # A name defined twice keeps both bodies (#1943 review): a call before the second ran the first.
    assert sw.functions("f() { a; }; f; f() { b; }; f")[0] == {"f": [" a; ", " b; "]}


def test_the_subcommand_git_runs() -> None:
    def sub(line: str, unknown_is_git: bool = False) -> object:
        cmd = sw.simple(line)
        call = sw.git_call(sw.unwrap(sw.argvs(cmd.words, sw.Env(sw.assignments(line)))[0]),
                           sw.environment(sw.assignments(line), cmd), unknown_is_git)
        return None if call is None else call.sub

    cases = [
        ("git -C a -c x=y --git-dir=g --work-tree w push", "push"),
        ("/usr/lib/git-core/git-push origin", "push"),
        ('"$(git --exec-path)/git-reset" --hard', "reset"),
        ("sudo -u balance git --no-pager push", "push"),
        ("git --exec-path", None),
        ("git --exec-path=/x push", "push"),
        ("git --version", "version"),
    ]
    wrong = [f"{line!r}: {got!r}" for line, want in cases if (got := sub(line)) != want]
    assert not wrong, "subcommand read wrongly:\n  " + "\n  ".join(wrong)
    assert isinstance(sub("git $(echo push)"), sw.Unread)
    assert sub("$G push") is None, "an unknown command word is no git unless the guard says so"
    # (#2177) The string `env -S` splits is the command, and the words env and sudo set and the
    # directory they start it in are its environment and its tree.
    for line in ("env -S 'git push'", "env -S'git push'", "env --split-string='git push'", "env -vS 'git push'",
                 "sudo env --split='git push'"):
        assert sub(line) == "push", f"{line!r}: {sub(line)!r}"
    assert sw.unwrapped(["env", "-C", "/a", "X=1", "sudo", "-D", "b", "Y=2", "git", "status"]) == (
        ["git", "status"], {"X": "1", "Y": "2"}, ["/a", "b"])
    assert sw.unwrapped(["sudo", "--chdir=/c", "env", "--chdir", "d", "git"])[2] == ["/c", "d"]
    # (#2177, item 2) `time -p`, `coproc`, `watch` (through `sh -c`, or itself with `-x`), and a
    # wrapper's cluster whose last letter takes the next word.
    for argv, want in ((["time", "-p", "git", "push"], ["git", "push"]), (["coproc", "git", "push"], ["git", "push"]),
                       (["coproc", "N", "{", "git", "push"], ["git", "push"]),
                       (["watch", "-tn", "1", "git", "push"], ["sh", "-c", "git push"]),
                       (["watch", "-x", "git", "push"], ["git", "push"]), (["sudo", "-iu", "x", "git"], ["git"])):
        assert sw.unwrap(argv) == want, f"{argv}: {sw.unwrap(argv)}"
    assert sw.unwrapped(["sudo", "-nD", "/x", "git"])[2] == ["/x"]
    # A long option by a prefix getopt_long takes it by (#2560).
    assert sw.unwrapped(["env", "--ch", "/a", "sudo", "--chd=/b", "git"]) == (["git"], {}, ["/a", "/b"])
    for argv in (["systemd-run", "--uni", "job", "git"], ["sudo", "--us", "x", "git"],
                 ["timeout", "--sig", "KILL", "5", "git"], ["npx", "--pack", "x", "git"]):
        assert sw.unwrap(argv) == ["git"], f"{argv}: {sw.unwrap(argv)}"
    # The directory unshare, bwrap and systemd-run start it in; a unit without `-d` and a new root
    # are no tree it reads.
    for argv in (["unshare", "-w", "/c", "git"], ["unshare", "--wd=/c", "git"],
                 ["systemd-run", "-d", "--working-directory=/c", "git"], ["systemd-run", "-Pd", "--wor", "/c", "git"]):
        assert sw.unwrapped(argv)[2] == ["/c"], f"{argv}: {sw.unwrapped(argv)}"
    # A value glued to a cluster, as getopt reads it (#2560 review).
    for argv in (["sudo", "-nD/c", "git"], ["unshare", "-fw/c", "git"], ["env", "-iC", "/c", "git"]):
        assert sw.unwrapped(argv)[2] == ["/c"], f"{argv}: {sw.unwrapped(argv)}"
    # bwrap, a new root and a unit's mount property remap the tree: a `Remapped` after the start
    # directory, so an absolute one places nothing (#2560 sync review).
    for argv in (["bwrap", "--chdir", "/c", "git"], ["unshare", "-R", "/r", "-w", "/c", "git"],
                 ["unshare", "--wd=/c", "--root=/r", "git"], ["sudo", "-R", "/r", "-D", "/c", "git"],
                 ["firejail", "--chroot=/r", "--private-cwd=/c", "git"],
                 ["systemd-run", "--working-directory=/c", "-p", "BindPaths=/a:/c", "git"],
                 ["systemd-run", "--working-directory=/c", "--property=RootDirectory=/r", "git"],
                 ["systemd-run", "--working-directory=/c", "-PpTemporaryFileSystem=/c", "git"]):
        got = sw.unwrapped(argv)[2]
        assert got[:-1] == ["/c"] and type(got[-1]) is sw.Remapped, f"{argv}: {got}"
    assert sw.unwrapped(["systemd-run", "--working-directory=/c", "-p", "CPUQuota=50%", "git"])[2] == ["/c"]
    # Every bwrap and firejail, `unshare --r` (getopt's `--root`), any property outside the few that
    # move nothing, and another machine, host or capsule, by prefix and glued (#2560 review).
    for argv in (["firejail", "git"], ["firejail", "--bind=/a,/c", "git"], ["unshare", "--r", "/r", "git"],
                 ["systemd-run", "-p", "Environment=GIT_DIR=/x", "git"], ["systemd-run", "-pEnvironmentFile=/e", "git"],
                 ["systemd-run", "-M", "box", "git"], ["systemd-run", "--mach=box", "git"], ["systemd-run", "-PHh", "git"],
                 ["systemd-run", "--host", "h", "git"], ["systemd-run", "-C", "c", "git"], ["systemd-run", "--caps=c", "git"]):
        assert type(sw.unwrapped(argv)[2][-1]) is sw.Remapped, f"{argv}: {sw.unwrapped(argv)}"
    assert sw.unwrapped(["systemd-run", "-d", "--collect", "-p", "MemoryMax=1G", "git"])[2] == ["."]
    # systemd-run's `-E`/`--setenv` give git its variables.
    got = sw.unwrapped(["systemd-run", "-E", "GIT_DIR=/x/.git", "--setenv=GIT_WORK_TREE=/x", "-PEA=1", "git"])
    assert got[1] == {"GIT_DIR": "/x/.git", "GIT_WORK_TREE": "/x", "A": "1"}, got
    # A name it cannot read may be any; and the unit expands `$NAME` in the command's words unless
    # told not to (#2560 review).
    for given in (sw.Unread("$K=/x"), sw.Unread("$E")):
        assert type(sw.unwrapped(["systemd-run", "-Pd", "-E", given, "git"])[2][-1]) is sw.Remapped, given
    runs = sw.unwrapped(["systemd-run", "-Pd", "-E", "A=reset", "git", "$A", "${A}x", "plain"])[0]
    assert [type(w) for w in runs] == [str, sw.Unread, sw.Unread, str], runs
    for off in (["--expand-environment=no"], ["--expand-env", "false"]):
        runs = sw.unwrapped(["systemd-run", "-Pd", *off, "git", "$A"])[0]
        assert runs == ["git", "$A"] and type(runs[1]) is str, (off, runs)
    # A value glued to its option keeps a word's unread type (#2560 sync review).
    for argv in (["env", sw.Unread("-C$X"), "git"], ["sudo", sw.Unread("-nD$X"), "git"],
                 ["unshare", sw.Unread("-w$X"), "git"]):
        assert [type(d) for d in sw.unwrapped(argv)[2]] == [sw.Unread], f"{argv}: {sw.unwrapped(argv)}"
    assert sw.unwrapped(["systemd-run", "-Pd", "git"])[2] == ["."]
    # systemd-run's `-d` and `--working-directory`: the last one counts (#2560 review).
    for argv in (["systemd-run", "--working-directory=/c", "-d", "git"], ["systemd-run", "--wor=/c", "--same", "git"],
                 ["systemd-run", "--working-directory", "/c", "-Pd", "git"]):
        assert sw.unwrapped(argv)[2] == ["."], f"{argv}: {sw.unwrapped(argv)}"
    # `-d` taken as a unit's name is no `--same-dir`.
    for argv in (["systemd-run", "-P", "git"], ["unshare", "-R", "/", "git"], ["unshare", "--root=/", "git"],
                 ["unshare", "-fR/", "git"], ["systemd-run", "-u", "-d", "git"],
                 ["systemd-run", "-d", "--working-directory=", "git"]):
        got = sw.unwrapped(argv)[2]  # an `Unread`, or the `Remapped` a new root gives (#2560 review)
        assert len(got) == 1 and isinstance(got[0], sw.Unread), f"{argv}: {got}"
    assert sub("$G push", unknown_is_git=True) == "push"
    call = sw.git_call(["git", "--config-env=alias.x=X", "-c", "alias.y=status", "x"], {"X": "push"})
    assert call is not None and call.config == [("alias.x", "push"), ("alias.y", "status")]
    unset = sw.git_call(["git", "--config-env", "alias.x=NOPE", "x"], {})
    assert unset is not None and isinstance(unset.config[0][1], sw.Unread), "a variable it cannot see"
    moved = sw.git_call(["git", "reset", "--hard"], {"GIT_DIR": "/r/.git", "GIT_WORK_TREE": "/r"})
    assert moved is not None and (moved.git_dir, moved.work_tree) == ("/r/.git", "/r")


def test_what_it_cannot_follow_is_unknown_never_cut() -> None:
    """(#1943 review) A limit or a pattern is no reason to read a word as harmless: a list longer than
    the reader follows, a glob and a brace expansion are `Unread`; a case clause's command is read."""
    many = sw.assignments("for s in " + " ".join(f"s{n}" for n in range(20)) + " push; do :; done")
    # Every value is kept, for a guard that judges each (#1943 review); a word that would take more
    # readings than are followed is unknown, and so is a value grown past the bound by `+=`.
    assert many["s"] == [f"s{n}" for n in range(20)] + ["push"], many["s"]
    assert isinstance(sw.expand(sw.simple("$s").words[0], sw.Env(many))[0][0], sw.Unread)
    grown = sw.assignments("; ".join(f"x={n}" for n in range(17)) + "; x+=y")
    assert any(isinstance(v, sw.Many) for v in grown["x"]), grown["x"]
    few = sw.assignments("for s in a b push; do :; done")
    assert few["s"] == ["a", "b", "push"]
    for line in ("git {push,status}", "git pu?h", "git p*", "git pu[s]h"):
        assert isinstance(_commands(line)[0][1], sw.Unread), f"{line}: read as known"
    assert _commands("git '{push,status}'") == [["git", "{push,status}"]], "a quoted pattern is text"
    assert _commands('case "$x" in a) git push;; b) git status;; esac') == [
        ["git", "push"], ["git", "status"], ["esac"]]
    assert _commands('case "$x" in\n  (a) git push ;;\nesac') == [["case", "$x", "in"], ["git", "push"], ["esac"]]
    assert _commands("(git push)") == [["git", "push"]], "a subshell's parentheses take nothing away"
    assert sw.unwrap(["sudo", "-u", "x"] * 20 + ["git", "push"]) == ["git", "push"], "wrappers past any count"


def test_set_k_hands_a_command_its_assignment_arguments() -> None:
    """(#2228, item 11) After `set -k` an assignment among a command's arguments is its environment,
    not an argument; a `set` whose options it cannot read may switch it on."""
    for line in ("set -k; x", "set -ek; x", "set -o keyword; x", 'set "$O"; x', "builtin set -k"):
        assert sw.keyword_mode(line), line
    for line in ("set -e; x", "set -euo pipefail", "set -- -k", "echo set -k", "set +o keyword"):
        assert not sw.keyword_mode(line), line
    cmd = sw.with_keywords(sw.simple("git zz origin A=1 B='x y'"))
    assert [w.text for w in cmd.words] == ["git", "zz", "origin"], [w.text for w in cmd.words]
    assert [(name, value.text) for name, value, _appends in cmd.prefix] == [("A", "1"), ("B", "x y")]


def test_a_word_ifs_splits_unknowably_is_said() -> None:
    """(#2228, item 12) An operation on IFS, or an unquoted expansion under an IFS the line sets,
    splits where this reader cannot know: the word is a `Split`. An `IFS=` prefix on `read`,
    `mapfile` or `readarray` is that command's, not the line's; on an eval, a source, a function or
    any other command it is the line's (the review of #2228)."""
    for line in ("IFS=, eval '$x'", "IFS=, f", "IFS=, command eval '$x'", "IFS=, source /dev/stdin"):
        assert "IFS" in sw.assignments(line), line
    assert "IFS" not in sw.assignments("IFS=, builtin read -r a b; IFS= mapfile -t arr")
    assert isinstance(_commands("git${IFS:0:1}push")[0][0], sw.Split)
    line = "IFS=,; x=git,push; $x"
    assert isinstance(sw.argvs(sw.simple("$x").words, sw.Env(sw.assignments(line)))[0][0], sw.Split)
    assert _commands("git${IFS}push") == [["git", "push"]], "IFS unset is bash's default"
    assert "IFS" not in sw.assignments("IFS= read -r line; echo $line")
    quoted = sw.argvs(sw.simple('"$x"').words, sw.Env(sw.assignments(line)))[0][0]
    assert quoted == "git,push" and not isinstance(quoted, sw.Unread), "a quoted expansion is not split"


def test_arithmetic_runs_what_a_value_holds() -> None:
    """(#2228, item 15) Arithmetic reads a variable's value as an expression, and a subscript in it
    runs its substitution: the bodies an arithmetic context reaches through the line's variables."""
    for line in ("x='a[$(b c)]'; echo $((x))", "x='a[$(b c)]'; (( x ))", "x='a[$(b c)]'; [[ $x -eq 1 ]]",
                 "x='a[$(b c)]'; let y=x", "x='a[$(b c)]'; y=x; echo $((y + 1))", "x='a[`b c`]'; echo ${a[x]}"):
        assert sw.arithmetic_bodies(line, sw.assignments(line)) == ["b c"], line
    # …and so do an offset, a subscript assigned, a `declare -i` name and `$[…]` (the review of #2228).
    for line in ("x='a[$(b c)]'; s=abc; echo ${s:x}", "x='a[$(b c)]'; arr[x]=1",
                 "x='a[$(b c)]'; declare -i n; n=x", "x='a[$(b c)]'; echo $[x]"):
        assert "b c" in sw.arithmetic_bodies(line, sw.assignments(line)), line
    for line in ("x='$(b c)'; echo \"$x\"", "x='a[$(b c)]'; [[ $x == 1 ]]", "x=\"$(b c)\"; echo $((x))"):
        assert sw.arithmetic_bodies(line, sw.assignments(line)) == [], line


def test_an_eval_or_a_source_may_refill_a_scalar() -> None:
    """(#2228, item 19) On the command line (`refills`), an eval of text it cannot read and a source
    give a scalar set before them a value this cannot know; in a script read without it, they do not."""
    for line in ('x=status; eval "$c"', "x=status; . ./set.sh", "x=status; source ./set.sh"):
        assert any(isinstance(v, sw.Unread) for v in sw.assignments(line, refills=True)["x"]), line
        assert sw.assignments(line)["x"] == ["status"], line
    assert sw.assignments("x=status; eval 'echo hi'", refills=True)["x"] == ["status"], "a literal eval sets nothing"


def test_an_eval_chain_past_fifty_is_not_read_on() -> None:
    """(#2504) Each nested eval lexed the rest of the line again, so 1500 cost seconds until the
    recursion broke. Fifty-one nested ones are read; past them the reader stops at its bound
    (`PastCap`), whatever the chain holds and however it is spelled, and each guard refuses or asks
    there. An `eval` that is only an argument nests nothing and is read on (#2504 review)."""
    assert sw.assignments("x=status; " + "eval " * 51 + "y=1", refills=True)["x"] == ["status"]
    assert "y" in sw.assignments("eval " * 51 + "y=1"), "fifty-one nested ones are still read"
    # a name only the second eval joins across a line continuation, read as before
    for refills in (False, True):
        assigned = sw.assignments("eval eval \"'D\\\\''\nD=x;'\" : " + "eval " * 50, refills=refills)
        assert any(isinstance(v, sw.Unread) for v in assigned["DD"]), refills
    past = ["eval " * 52 + "echo hi", "eval " * 1500 + "echo hi", "D=/tmp; " + "eval " * 52 + "true",
            "eval " * 52 + "\"'D\\\\''\nD=x;'\"", "eval " * 52 + "D{D,}=x", "eval " * 52 + "D{C..E}=x",
            "eval '" + "eval " * 52 + "y=1'", ("eval " * 50 + "command ") * 3 + "y=1"]
    for line in past:
        for refills in (False, True):
            try:
                sw.assignments(line, refills=refills)
            except sw.PastCap:
                continue
            raise AssertionError(f"read past fifty nested evals ({refills}): {line[-40:]!r}")


def test_a_mapfile_callback_is_a_command_line() -> None:
    """(#2228, item 16) `mapfile -C` and `readarray -C` run their callback for each line read."""
    assert sw.mapfile_callback(["-C", "a b #", "-c", "1", "arr"]) == "a b #"
    assert sw.mapfile_callback(["-tC", "a b", "arr"]) == "a b"
    assert sw.mapfile_callback(["-t", "-Ca b", "arr"]) == "a b"
    assert sw.mapfile_callback(["-d", "C", "arr"]) is None, "a delimiter is no callback"
    assert sw.mapfile_callback(["-t", "arr"]) is None


def test_a_quote_that_never_closes_is_said() -> None:
    assert sw.simple("git push 'origin").unterminated
    assert sw.simple('echo "$(git push').unterminated
    assert not sw.simple("git push 'origin'").unterminated


def test_what_runs_inside_a_substitution_ends_where_the_word_ends() -> None:
    """(#1943 review) The guards took a substitution's body from a reader of their own, which stopped
    at the first `)` and the next backtick: a comment, an escaped `)` or a heredoc holding a `)`, and
    an escaped backtick, left the command after it outside the body and inside the word."""
    cases = [
        ("OUT=$(  # step 1) publish\n  git push\n)", ["  # step 1) publish\n  git push\n"]),
        ("x=$(echo # )\ngit push\n)", ["echo # )\ngit push\n"]),
        ("x=$(echo \\) ; git push)", ["echo \\) ; git push"]),
        ("x=$(cat <<EOF\n)\nEOF\ngit push\n)", ["cat <<EOF\n)\nEOF\ngit push\n"]),
        ("x=`echo \\`date\\` ; git push`", ["echo `date` ; git push"]),
        ('echo "a $(git push) b" <(git status) ${x:-$(git log)}', ["git push", "git status", "git log"]),
        ("a=(x $(git push))", ["git push"]),
        ("echo a # $(git push)\necho 'it $(is) text'", []),
    ]
    wrong = [f"{line!r}: {got}" for line, want in cases if (got := sw.substitutions(line)) != want]
    # In the body of a heredoc whose delimiter is unquoted, a quote is text and a substitution runs.
    body = "it's $(git push) and `git status` \\$(not this) ${y:-$(git log)}"
    if (got := sw.substitutions(body, heredoc=True)) != ["git push", "git status", "git log"]:
        wrong.append(f"heredoc body: {got}")
    assert not wrong, "substitution bodies read wrongly:\n  " + "\n  ".join(wrong)


def test_a_comment_is_taken_out_and_nothing_else() -> None:
    """A `#` that starts a word ends the line for bash; one inside a word, a quote, a substitution or
    a parameter is text (#1943: a `pipefail` in a comment counted as set)."""
    for line, want in (
        ("npm run lint | tail  # set -o pipefail", "npm run lint | tail  "),
        ("# set -o pipefail\nnpm run lint | tail", "\nnpm run lint | tail"),
        ("a \\\n# a comment after a continuation\nb", "a \\\n\nb"),
        ("echo 'a # b' \"c # d\" e#f $(echo g # h\n) ${#x} $#", None),
    ):
        assert sw.uncommented(line) == (line if want is None else want), line


def test_a_prefix_that_expands_to_nothing_is_unread() -> None:
    """`for a in; do x=$a cmd; done`: `$a` has no value to expand to, so `x` is one this reader cannot
    know — an `IndexError` here refused every such line as a crash (#2236)."""
    env = sw.environment({"a": []}, sw.simple("x=$a cmd"))
    assert isinstance(env["x"], sw.Unread), env

if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
    print(f"shell words: {len(fns)} behaviours OK ({len(SPLITS)} lines cut and read)")
