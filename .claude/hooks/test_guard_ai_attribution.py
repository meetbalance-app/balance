#!/usr/bin/env python3
"""Behaviour lock for the attribution guard.

The rule it enforces has been broken three times, and each break had a different shape. All three
are pinned here:

  · #492 / #494 — the footer written straight into the command (`gh pr create --body "…"`);
  · #854 — the footer written into a FILE the command merely points at (`--body-file`), which the
    commit guard says in its own docstring it cannot see;
  · the clean-up that removed it, which carried the footer's text in a `grep` pattern and must
    therefore still be allowed through.

Every fixture below is a definition of what is refused, not an instance of it, and carries the
per-line marker so the tree scan reads it that way. Run directly or under pytest.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import tempfile

HOOK = pathlib.Path(__file__).with_name("guard_ai_attribution.py")
REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]

# Assembled at runtime, deliberately. The fixtures need the exact text the guard refuses; writing
# it out whole would put five more literal footers into the tree, and the guard's own marker exists
# for definitions, not for a test file that can simply not contain one.
ROBOT = "\N{ROBOT FACE}"
FOOTER = f"{ROBOT} Generated with [Cla" + "ude Code](https://claude" + ".com/claude-code)"
TRAILER = "Co-Authored-By: A Model <noreply@" + "anthropic.com>"


def _run(
    command: str,
    cwd: pathlib.Path | None = None,
    env: dict[str, str] | None = None,
    payload_cwd: pathlib.Path | None = None,
) -> tuple[int, str]:
    event: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": command}}
    if payload_cwd is not None:
        event["cwd"] = str(payload_cwd)
    payload = json.dumps(event)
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


def test_refuses_a_footer_on_the_command_line() -> None:
    code, out = _run(f'gh pr create --title "x" --body "does a thing\n\n{FOOTER}"')
    assert code == 2, f"the footer went through on the command line: {out}"
    assert "credits a tool" in out


def test_refuses_a_trailer_in_a_commit_message() -> None:
    code, out = _run(f'git commit -m "fix: a thing\n\n{TRAILER}"')
    assert code == 2, f"the trailer went through in a commit message: {out}"


def test_refuses_a_footer_in_a_heredoc() -> None:
    command = f"git commit -F - <<'MSG'\nfix: a thing\n\n{FOOTER}\nMSG"
    code, out = _run(command)
    assert code == 2, f"the footer went through in a heredoc: {out}"


def test_refuses_a_footer_in_the_file_the_command_points_at() -> None:
    """THE SHAPE THAT SHIPPED. The body lived in a file; the command carried nothing at all."""
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "body.md"
        body.write_text(f"## What & why\n\nIt does a thing.\n\n{FOOTER}\n")
        code, out = _run(f"gh pr create --title 'x' --body-file {body}")
        assert code == 2, f"the file the command pointed at was never opened: {out}"
        assert str(body) in out, f"the refusal does not say which file: {out}"


def test_a_file_named_by_a_variable_is_opened() -> None:
    """`--body-file "$B"` (#1370): the path was a variable, so the file behind it was never opened.
    A variable the command sets or the hook's environment holds, and `~`, are expanded and the file
    read; a path it still cannot resolve is refused, because the text behind it cannot be read."""
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "body.md"
        body.write_text(f"It does a thing.\n\n{FOOTER}\n")
        clean = pathlib.Path(tmp) / "clean.md"
        clean.write_text("It does a thing.\n")
        home = {"HOME": tmp, "BALANCE_TEST_BODY": str(body)}
        # Refused for what the file says, which proves it was opened …
        read = [
            f'B={body}; gh pr create --title x --body-file "$B"',
            f'export B={body} && gh pr create --title x --body-file="${{B}}"',
            f'D={tmp}; gh pr create --title x --body-file "$D/body.md"',
            f"M={body}; git commit -F \"$M\"",
            'gh pr create --title x --body-file "$BALANCE_TEST_BODY"',
            "gh pr create --title x --body-file ~/body.md",
        ]
        # … and refused because it cannot be opened.
        unopened = [
            'gh pr create --title x --body-file "$BALANCE_TEST_NEVER_SET"',
            'gh pr create --title x --body-file "$(mktemp)"',
            "gh pr create --title x --body-file ~/absent.md",
        ]
        missed = []
        for commands, reason in ((read, "credits a tool"), (unopened, "cannot open")):
            for command in commands:
                code, out = _run(command, env=home)
                if code != 2 or reason not in out:
                    missed.append(f"{command}  ->  {code}: {out.strip()[:80]}")
        assert not missed, "a file behind a variable went unread:\n  " + "\n  ".join(missed)
        # The twins: the same shapes over a clean file, and a `gh api` field that is no file.
        allowed = [
            f'B={clean}; gh pr create --title x --body-file "$B"',
            "gh pr create --title x --body-file ~/clean.md",
            'gh api repos/o/r/issues -F title="$T"',
            f'F={clean}; gh api repos/o/r/issues -F body=@"$F"',
        ]
        noisy = [c for c in allowed if _run(c, env=home)[0] != 0]
        assert not noisy, "a clean file behind a variable was refused:\n  " + "\n  ".join(noisy)


def test_refuses_the_equals_form_of_the_same_flag() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "body.md"
        body.write_text(f"{TRAILER}\n")
        code, out = _run(f"gh issue create --title 'x' --body-file={body}")
        assert code == 2, f"`--body-file=` is the same flag and was not read: {out}"


# #1733: the credit said with another verb or preposition, and a trailer the command line carries
# mid-line — in a `-m` of its own or a `--trailer`, where a line-anchored rule did not look. The tool
# names are assembled for the reason given above.
CLAUDE, CHATGPT, COPILOT = "Cla" + "ude", "Chat" + "GPT", "GitHub Co" + "pilot"
WORDING_VARIANTS = [
    f"Made with {CLAUDE}",
    f"made with {CHATGPT}.",
    f"Generated using {CLAUDE}",
    f"generated using {COPILOT}",
    f"Written with help from {CLAUDE}",
    f"written with some help from {CHATGPT}",
    f"Created using {CLAUDE} Code",
    f"built using {CLAUDE}",
    f"Made by {CLAUDE}",
    f"drafted with {CLAUDE}",
]
TRAILER_COMMANDS = [
    f'git commit -m "fix: a thing" -m "Co-authored-by: {CLAUDE}"',
    f'git commit -m "Co-authored-by: {CHATGPT} <bot@example.com>"',
    f"git commit -am 'fix' -m 'co-authored-by: {CLAUDE} Opus'",
    f'git commit -m "fix: a thing" --trailer "Co-authored-by: {CLAUDE}"',
    f'git commit -m "fix: a thing" --trailer "Co-authored-by={CLAUDE}"',
    f'git commit -m "fix: a thing" --trailer="Co-authored-by: {CLAUDE} <bot@example.com>"',
    # Git takes a long option by any prefix only it starts with (#2177, item 5).
    f'git commit -m "fix: a thing" --trai "Co-authored-by: {CLAUDE}"',
    f'git commit -m "fix: a thing" --tr="Co-authored-by={CLAUDE}"',
    f'git commit -m "fix: a thing" --mess "Co-authored-by: {CLAUDE}"',
    f'git commit --me="Co-authored-by: {CLAUDE}"',
]


def test_the_pattern_list_refuses_every_wording_variant() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from check_no_ai_attribution import scan_text

    missed = [text for text in WORDING_VARIANTS if not scan_text(text, "test")]
    assert not missed, "the pattern list let these credits through:\n  " + "\n  ".join(missed)


def test_refuses_every_wording_variant_on_the_command_line() -> None:
    missed = []
    for text in WORDING_VARIANTS:
        code, _ = _run(f'git commit -m "fix: a thing" -m "{text}"')
        if code != 2:
            missed.append(text)
    assert not missed, "the hook let these credits through:\n  " + "\n  ".join(missed)


def test_refuses_a_trailer_in_its_own_message_or_a_trailer_flag() -> None:
    missed = [command for command in TRAILER_COMMANDS if _run(command)[0] != 2]
    assert not missed, "the hook let these trailers through:\n  " + "\n  ".join(missed)


def test_a_marked_command_line_still_passes_with_a_trailer_in_a_flag() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from check_no_ai_attribution import ALLOW_MARKER

    command = TRAILER_COMMANDS[3]
    assert _run(command)[0] == 2
    code, out = _run(f"{command}  # {ALLOW_MARKER}")
    assert code == 0, f"the marker no longer lets its own line through: {out}"


def test_the_wider_wording_still_leaves_ordinary_prose_alone() -> None:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    from check_no_ai_attribution import scan_text

    innocent = [
        "The selection is made with the cursor keys.",
        "A report generated using the builder's template.",
        "Written with help from the owner's notes.",
        "Insights are made by the copilot's local engine.",
        'git commit -m "fix: x" --trailer "Refs: #12"',
    ]
    noisy = [text for text in innocent if scan_text(text, "test")]
    assert not noisy, "ordinary prose was refused:\n  " + "\n  ".join(noisy)
    code, out = _run('git commit -m "fix: x" --trailer "Refs: #12"')
    assert code == 0, out


# #1931: the shapes that still carried a credit past the hook. Each command below is refused; the
# twins after them, the same shapes over clean text, are let through.
REFUSED_1931 = [
    # ANSI-C quoting: the shell turns `\n` into a newline, so the trailer starts a line of its own.
    f"git commit -m $'fix: a thing\\n\\nCo-authored-by: {CLAUDE}'",
    f"git commit -m $'Co-authored-by: {CLAUDE}'",
    # A message on stdin from a printf or an echo in the same pipeline.
    f"printf 'fix: a thing\\n\\nCo-authored-by: {CLAUDE}\\n' | git commit -F -",
    f"printf '%s\\n' 'fix: a thing' '' 'Co-authored-by: {CLAUDE}' | git commit -F -",
    f"echo -e 'fix: a thing\\n\\nCo-authored-by: {CLAUDE}' | git commit --file=-",
    # Another trailer naming the tool, and a footer without its link or its emoji.
    f'git commit -m "fix: a thing" --trailer "Assisted-by: {CLAUDE}"',
    f'git commit -m "fix: a thing" --trailer "Assisted-by: {CLAUDE}:opus"',
    f'git commit -m "fix: a thing" -m "Generated with [{CLAUDE} Code]"',
    f'gh pr create --title x --body "Generated with [{CLAUDE} Code]"',
]
ALLOWED_1931 = [
    "git commit -m $'fix: a thing\\n\\nRefs: #12'",
    "printf 'fix: a thing\\n\\nRefs: #12\\n' | git commit -F -",
    "echo 'fix: a thing' | git commit -F -",
    'git commit -m "fix: a thing" --trailer "Reviewed-by: Mark"',
    "git commit -F - <<'MSG'\nfix: a thing\nMSG",
    "git commit -F - <<< 'fix: a thing'",
    # A read command with a Go template, and a grep's `-F`: neither names a file the hook must open.
    "gh api repos/o/r/pulls --template '{{range .}}{{.title}}{{end}}'",
    "grep -F 'a b' /tmp/x.txt && git commit -m 'fix: a thing'",
    "git am --continue",
    "git am --abort",
]


def test_the_shapes_of_1931_are_refused() -> None:
    missed = [c for c in REFUSED_1931 if _run(c)[0] != 2]
    assert not missed, "these credits went through:\n  " + "\n  ".join(missed)
    noisy = []
    for command in ALLOWED_1931:
        code, out = _run(command)
        if code != 0:
            noisy.append(f"{command}  ->  {out.strip()[:120]}")
    assert not noisy, "clean text was refused:\n  " + "\n  ".join(noisy)


def test_text_on_stdin_is_read_from_the_pipeline_or_refused() -> None:
    """`-F -` reads what the pipeline hands it (#1931): a `cat` of a file and a redirect are opened,
    and anything else this hook cannot read is refused, because the text cannot be checked."""
    with tempfile.TemporaryDirectory() as tmp:
        dirty = pathlib.Path(tmp) / "dirty.txt"
        dirty.write_text(f"fix: a thing\n\nCo-authored-by: {CLAUDE}\n")
        clean = pathlib.Path(tmp) / "clean.txt"
        clean.write_text("fix: a thing\n")
        refused = [
            (f"cat {dirty} | git commit -F -", "credits a tool"),
            (f"git commit -F - < {dirty}", "credits a tool"),
            (f"cat {dirty} | gh pr create --title x --body-file -", "credits a tool"),
            ("python3 make_message.py | git commit -F -", "cannot read"),
            ("git log -1 --format=%B | git commit -F -", "cannot read"),
            ("git commit -F -", "cannot read"),
        ]
        allowed = [f"cat {clean} | git commit -F -", f"git commit -F - < {clean}"]
        wrong = []
        for command, why in refused:
            code, out = _run(command)
            if code != 2 or why not in out:
                wrong.append(f"{command}  ->  {code}: {out.strip()[:100]}")
        for command in allowed:
            code, out = _run(command)
            if code != 0:
                wrong.append(f"{command}  ->  {code}: {out.strip()[:100]}")
        assert not wrong, "stdin was misread:\n  " + "\n  ".join(wrong)


def test_a_relative_file_is_found_from_the_commands_own_directory() -> None:
    """The payload says where the shell stands; the hook's own directory is not that (#1931). A
    relative path that resolves from neither is refused: the text behind it cannot be read."""
    with tempfile.TemporaryDirectory() as tmp:
        where = pathlib.Path(tmp)
        (where / "body.md").write_text(f"It does a thing.\n\n{FOOTER}\n")
        (where / "clean.md").write_text("It does a thing.\n")
        code, out = _run("gh pr create --title x --body-file body.md", payload_cwd=where)
        assert code == 2 and "credits a tool" in out, f"the file in the payload's cwd went unread: {out}"
        code, out = _run("git commit -F clean.md", payload_cwd=where)
        assert code == 0, f"a clean file in the payload's cwd was refused: {out}"
        code, out = _run("gh pr create --title x --body-file absent.md", payload_cwd=where)
        assert code == 2 and "cannot open" in out, f"a file found nowhere was let through: {out}"
        # Written by the same command from a heredoc: its text is in the command, and read there.
        command = "cat > fresh.md <<'EOF'\nIt does a thing.\nEOF\ngh pr create --title x --body-file fresh.md"
        code, out = _run(command, payload_cwd=where)
        assert code == 0, f"a body written from a heredoc in the same command was refused: {out}"
    # Behind a `cd` or a `git -C`, the file is the one in the directory the command reaches (#1931
    # review): a clean one there passes, one with the credit is refused, and a file of the same name
    # where the shell stood before is not the one read.
    with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as other:
        where, before = pathlib.Path(tmp), pathlib.Path(other)
        (where / "msg.txt").write_text("It does a thing.\n")
        (where / "body.md").write_text(f"It does a thing.\n\n{FOOTER}\n")
        (before / "msg.txt").write_text(f"It does a thing.\n\n{FOOTER}\n")
        clean = [
            f"cd {where} && git commit -F msg.txt",
            f"git -C {where} commit -F msg.txt",
            f"cd {where.parent} && git -C {where.name} commit -F msg.txt",
            f"cd {where.parent}; cd {where.name} && git commit --file=msg.txt",
            f"(cd {where} && git commit -F msg.txt)",
            f"cd {where} && cat msg.txt | git commit -F -",
        ]
        wrong = [f"{c}: {out}" for c in clean if (got := _run(c, payload_cwd=before))[0] != 0
                 for out in [got[1][:160]]]
        assert not wrong, "a clean file where it runs was refused:\n  " + "\n  ".join(wrong)
        credited = [
            f"cd {where} && gh pr create --title x --body-file body.md",
            f"cd {where}; git commit -F body.md",
            f"git -C {where} commit -F body.md",
        ]
        missed = [c for c in credited if "credits a tool" not in _run(c, payload_cwd=before)[1]]
        assert not missed, "a credit where the command runs went through:\n  " + "\n  ".join(missed)


# #1943: the shapes that still hid a file: a flag glued to its value or to other flags, or written
# shorter, a `$(cat …)`, a `bash -c`, an `eval`, an `xargs`, and a line continuation right after the
# file name. `{f}` is the file: each shape is refused over one that credits a tool, and passes over
# a clean one.
SHAPES_1943 = [
    "git commit -F{f}",
    "git commit -aF {f}",
    "git commit -sF{f}",
    "git commit --fil {f}",
    "git commit --fil={f}",
    "gh pr create --title x -F{f}",
    "gh pr create --title x -dF {f}",
    'git commit -m "$(cat {f})"',
    'gh issue comment 12 --body "$(cat {f})"',
    'gh issue comment 12 --body "$(< {f})"',
    'gh pr create --title x --body "`cat {f}`"',
    "bash -c 'git commit -F {f}'",
    "bash -lc 'gh pr create --title x --body-file {f}'",
    "sudo -u balance bash -o pipefail -c 'gh issue comment 12 --body-file {f}'",
    "eval 'gh pr create --title x --body-file {f}'",
    "echo {f} | xargs git commit -F",
    "printf '%s\\n' {f} | xargs gh pr create --title x --body-file",
    "echo {f} | xargs -I{{}} gh pr create --title x --body-file {{}}",
    "xargs -a names.txt git commit -F",
    "xargs git commit -F < names.txt",
    "gh pr create --title x --body-file {f}\\\n  --draft",
    "git commit -F {f}\\\n  -s",
]


def test_the_shapes_of_1943_are_read() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        where = pathlib.Path(tmp)
        (where / "credit.md").write_text(f"fix: a thing\n\n{TRAILER}\n")
        (where / "clean.md").write_text("fix: a thing\n")
        wrong = []
        for name, want, why in (("credit.md", 2, "credits a tool"), ("clean.md", 0, "")):
            (where / "names.txt").write_text(f"{name}\n")
            for shape in SHAPES_1943:
                command = shape.format(f=name)
                code, out = _run(command, payload_cwd=where)
                if code != want or why not in out:
                    wrong.append(f"{command!r} over {name}  ->  {code}: {out.strip()[:120]}")
        # The text behind them that cannot be read is refused; a word that only looks like a flag
        # glued to a file (`-mFixed` is the message "Fixed") is not a file, and the paths `xargs`
        # hands a commit that carries its own message are not its text.
        for command, want, why in (
            ('git commit -m "$(cat absent.md)"', 2, "cannot open"),
            ("python3 make_names.py | xargs git commit -F", 2, "cannot open"),
            ("python3 make_names.py | xargs -I@ gh pr create --title x --body-file @", 2, "cannot open"),
            ("git commit -mFixed", 0, ""),
            ("git commit -SFA1B2C3 -m 'fix: a thing'", 0, ""),
            ("python3 make_names.py | xargs git commit -m 'fix: a thing'", 0, ""),
        ):
            code, out = _run(command, payload_cwd=where)
            if code != want or why not in out:
                wrong.append(f"{command!r}  ->  {code}: {out.strip()[:120]}")
        assert not wrong, "the shapes of #1943 were misread:\n  " + "\n  ".join(wrong)


def test_a_large_file_is_read() -> None:
    """A file of 2 MB or more was passed unread (#1931); it is read now."""
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "big.md"
        body.write_text(("filler line\n" * 200_000) + f"\n{FOOTER}\n")
        assert body.stat().st_size >= 2_000_000
        code, out = _run(f"gh pr create --title x --body-file {body}")
        assert code == 2, f"a large file was passed unread: {out[:200]}"


def test_git_am_is_read_for_the_messages_it_commits() -> None:
    """`git am` writes the commit messages its patches carry (#1931)."""
    with tempfile.TemporaryDirectory() as tmp:
        dirty = pathlib.Path(tmp) / "dirty.mbox"
        dirty.write_text(f"From 0 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] fix\n\n{TRAILER}\n---\n")
        clean = pathlib.Path(tmp) / "clean.mbox"
        clean.write_text("From 0 Mon Sep 17 00:00:00 2001\nSubject: [PATCH] fix\n\nIt does a thing.\n---\n")
        assert _run(f"git am {dirty}")[0] == 2, "a patch carrying a trailer went through `git am`"
        assert _run(f"git am -3 {dirty}")[0] == 2, "the same behind an option"
        assert _run(f"cat {dirty} | git am")[0] == 2, "the same on stdin"
        assert _run(f"git am {clean}")[0] == 0, "a clean patch was refused"


def test_an_alias_is_read_as_the_command_it_names() -> None:
    """A git alias that commits reads its message file like `git commit` does (#1931 stop-2
    review): one the command defines, one in the environment, and one in git's config where the
    command runs. `git -c alias.ci=commit ci -F credit.txt` was refused before #1931 and was not
    after it."""
    with tempfile.TemporaryDirectory() as tmp:
        repo = pathlib.Path(tmp, "repo")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        for name, value in (("ci", "commit"), ("shipit", "!git commit"), ("optci", "-c a.b=c commit")):
            subprocess.run(["git", "-C", str(repo), "config", f"alias.{name}", value], check=True)
        (repo / "credit.txt").write_text(f"fix: a thing\n\n{TRAILER}\n")
        (repo / "clean.txt").write_text("fix: a thing\n")
        refused = [
            "git -c alias.ci=commit ci -F credit.txt",
            "git -c 'alias.ci=!git commit' ci -F credit.txt",
            "git config alias.ci commit && git ci --file=credit.txt",
            "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.ci GIT_CONFIG_VALUE_0=commit git ci -F credit.txt",
            "git ci -F credit.txt",
            "git shipit -F credit.txt",
            f"git -C {repo} ci -F credit.txt",
            # An expansion that starts with a global option, a shell alias whose git is spelled
            # another way, and `commit-tree` (#1931, third review).
            "git -c alias.k='-c a.b=c commit' k -F credit.txt",
            "git optci -F credit.txt",
            "git -c 'alias.k=!/usr/bin/git commit' k -F credit.txt",
            "git -c 'alias.k=!exec git commit' k -F credit.txt",
            "git -c 'alias.k=!env git commit' k -F credit.txt",
            "git -c 'alias.k=!env A=1 command git commit' k -F credit.txt",
            "git commit-tree HEAD^{tree} -F credit.txt",
            "git -c alias.ct=commit-tree ct HEAD^{tree} -F credit.txt",
        ]
        missed = [c for c in refused if (got := _run(c, payload_cwd=repo))[0] != 2 or "credits a tool" not in got[1]]
        allowed = ["git -c alias.ci=commit ci -F clean.txt", "git ci -F clean.txt", "git st"]
        noisy = [f"{c}: {got[1][:120]}" for c in allowed if (got := _run(c, payload_cwd=repo))[0] != 0]
        assert not missed, "a credit went through under an alias:\n  " + "\n  ".join(missed)
        assert not noisy, "clean text under an alias was refused:\n  " + "\n  ".join(noisy)


def test_an_error_after_the_rules_loaded_fails_closed() -> None:
    """An error while reading a command that posts text refuses it (#1931 stop-2 review): it exited
    1, which the harness reads as a hook error and lets the command through. A command that posts
    nothing still passes."""
    probe = (
        "import importlib.util, io, sys\n"
        f"sys.path.insert(0, {str(HOOK.parent)!r})\n"
        f"spec = importlib.util.spec_from_file_location('guard', {str(HOOK)!r})\n"
        "guard = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(guard)\n"
        "def broken(*a, **k):\n"
        "    raise RuntimeError('broken by the behaviour lock')\n"
        "guard._pieces = broken\n"
        "sys.stdin = io.StringIO(sys.argv[1])\nguard.main()\n"
    )
    # A poster handed to a shell is known as one only once it is read (#1943): its error refuses too.
    for command, want in (("git commit -m 'fix: a thing'", 2), ("gh pr create --title x --body y", 2),
                          ("bash -c 'gh pr create --title x --body-file b.md'", 2),
                          ("sudo bash -c \"git commit -F msg.txt\"", 2), ("bash -c 'git status'", 0),
                          ("ls -la", 0)):
        proc = subprocess.run(
            [sys.executable, "-c", probe, json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})],
            capture_output=True, text=True, timeout=20,
        )
        assert proc.returncode == want, f"{command}: exited {proc.returncode}, want {want}: {proc.stderr[-300:]}"
        if want == 2:
            assert "failed while reading" in proc.stderr, proc.stderr[-300:]


def test_past_the_readers_bound_a_poster_is_refused() -> None:
    """Past fifty-one nested `eval`s the shared reader stops (#2504), and a poster spelled so no
    pattern finds it, `$'gh'` or a line continuation, went through: past the bound the guard
    refuses (#2504 review)."""
    chain = "eval " * 52 + "true; "
    for command in (chain + f"$'gh' pr create -F b.md --body \"{TRAILER}\"",
                    chain + f"gh p\\\nr create --body \"{TRAILER}\""):
        code, out = _run(command)
        assert code == 2 and "PastCap" in out, f"{command[-60:]!r} -> {out[-300:]}"



def test_a_poster_spelled_through_a_variable_or_an_escape_is_read() -> None:
    """`$'\\x67h' pr`, `$G$H pr`, `$G pr` and `gh $V create` went through: the pre-filter saw no
    `gh`, and the reader no `gh` or no subcommand (#2547, item 5). Each is refused like the plain
    command, and an ordinary command with a variable in it keeps its answer."""
    with tempfile.TemporaryDirectory() as tmp:
        where = pathlib.Path(tmp)
        (where / "credit.md").write_text(f"fix: a thing\n\n{TRAILER}\n")
        (where / "good.md").write_text("fix: a thing\n")
        wrong = []
        for command, want in (
            (f"$'\\x67h' pr create --body \"x {TRAILER}\"", 2),
            (f"G=g H=h; $G$H pr create --body \"x {TRAILER}\"", 2),
            (f"G=gh; $G pr create --body \"x {TRAILER}\"", 2),
            ("gh $V create --body-file credit.md", 2),
            ("V=pr; gh $V create --body-file credit.md", 2),
            ("$X pr create --body-file credit.md", 2),
            (f"X=git; $X commit -m \"x {TRAILER}\"", 2),
            ("gh pr create --body-file credit.md", 2),
            # Every word through a variable the line sets, and a value that repeats the next one
            # sixty times four deep, which took 26 s of the 10 s (#2547 review).
            (f"G=g;H=h;P=p;R=r; $G$H $P$R create --body \"x {TRAILER}\"", 2),
            (f"G=g;I=i;T=t;C=com;O=mit; $G$I$T $C$O -m \"x {TRAILER}\"", 2),
            ("E=x; D='" + "$E" * 60 + "'; C='" + "$D" * 60 + "'; B='" + "$C" * 60 + "'; A='" + "$B" * 60
             + f"'; gh pr create --title x --body \"x {TRAILER}\" $A", 2),
            # A name set twice is read as neither value, a value of several words as those words,
            # and a `$X` the line cannot resolve as gh or git before any word it posts with
            # (#2547 review).
            (f"G=gh; $G pr create --body \"x {TRAILER}\"; G=x", 2),
            ("F=credit.md; gh pr create --body-file $F; F=good.md", 2),
            ('G="gh pr"; $G create --body-file credit.md', 2),
            ("G='gh pr create --body-file credit.md'; $G", 2),
            ("for X in gh; do $X -R o/r pr create --body-file credit.md; done", 2),
            ("$X -c a.b=c commit -F credit.md", 2),
            ("git $V -F credit.md", 2),
            ("M=x; M=y; echo $M", 0),
            ("$PY -m pytest -k commit", 0),
            ("gh pr edit $N --add-label x", 0),
            ("X=1; echo $X", 0),
            ('git commit -m "$MSG"', 0),
            ("git log $BR --oneline", 0),
            ("$X status", 0),
            ('echo "I am $USER"', 0),
        ):
            code, out = _run(command, payload_cwd=where, cwd=where)
            if code != want:
                wrong.append(f"{command!r}  ->  {code}: {out.strip()[:120]}")
        assert not wrong, "a poster through a variable was misread:\n  " + "\n  ".join(wrong)

def test_a_variable_set_where_the_reader_does_not_parse_holds_no_value() -> None:
    """A variable was read as the one value the reader parsed, while bash takes it from an
    assignment the reader skips: in a subshell, a `for`, `read`, `printf -v`, `declare -x`,
    `typeset`, a `+=`, or behind `IFS`. The poster went unseen and the trailer was posted (#2547
    review). Such a name holds no value, so the word is gh or git by the word after it, and a body
    file through it is refused; a quoted `"$F"` is read as one file."""
    with tempfile.TemporaryDirectory() as tmp:
        where = pathlib.Path(tmp)
        (where / "credit.md").write_text(f"fix: a thing\n\n{TRAILER}\n")
        (where / "good.md").write_text("fix: a thing\n")
        (where / "clean.txt").write_text("fix: a thing\n")
        (where / "clean.txt x").write_text(f"fix: a thing\n\n{TRAILER}\n")
        (where / "my body.md").write_text("fix: a thing\n")
        body = f'--title x --body "x {TRAILER}"'
        wrong = []
        for command, want in (
            (f"G=echo; (G=gh; $G pr create {body})", 2),
            (f'G=echo; for G in git; do $G commit -m fix -m "{TRAILER}"; done', 2),
            (f'declare -x SHELL=gh; $SHELL issue comment 1 --body "{TRAILER}"', 2),
            (f"G=echo; {{ G=gh; }}; $G pr create {body}", 2),
            (f"G=echo; if true; then G=gh; fi; $G pr create {body}", 2),
            (f"read G <<< gh; $G pr create {body}", 2),
            (f"printf -v G gh; $G pr create {body}", 2),
            (f"typeset G=gh; $G pr create {body}", 2),
            (f"G=g; G+=h; $G pr create {body}", 2),
            (f"typeset HOME=gh; $HOME pr create {body}", 2),
            ("IFS=/; G=a/gh; $G pr create --title x --body-file credit.md", 2),
            ("B=good.md; (B=credit.md; gh pr create --title x --body-file $B)", 2),
            ("for B in credit.md; do gh pr create --title x --body-file $B; done", 2),
            ("read B <<< credit.md; gh pr create --title x --body-file $B", 2),
            ('B=good.md; eval "B=credit.md"; gh pr create --title x --body-file $B', 2),
            ("B=good.md; B[0]=credit.md; gh pr create --title x --body-file $B", 2),
            # Every other spelling of the name counts as setting it (#2547 review).
            ("B=good.md; read B<<<credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; mapfile -t B<list.txt; gh pr create --title x --body-file $B", 2),
            ("B=good.md; eval B\\=credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; eval B''=credit.md; gh pr create --title x --body-file $B", 2),
            ('B=good.md; eval "B"=credit.md; gh pr create --title x --body-file $B', 2),
            ("B=good.md; eval \\B=credit.md; gh pr create --title x --body-file $B", 2),
            ("B=; : ${B:=credit.md}; gh pr create --title x --body-file $B", 2),
            (f'P=x; read "P" <<< pr; gh $P create {body}', 2),
            (f"P=x; read P<<<pr; gh $P create {body}", 2),
            (f"H=x; read H<<<h; g$H pr create {body}", 2),
            (f"P=x; eval P\\=pr; gh $P create {body}", 2),
            ("B=good.md; eval 'B'=credit.md; gh pr create --title x --body-file $B", 2),
            (f"$(which gh) pr create {body}", 2),
            (f"`command -v gh` pr create {body}", 2),
            (f"gi''t commit -m 'fix\n\n{TRAILER}'", 2),
            (f"g\\h pr create --title x --body 'x\n\n{TRAILER}'", 2),
            ("B=good.md; printf -vB credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; read -aB <<< credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; N=$'\\x42'; declare \"$N=credit.md\"; gh pr create --title x --body-file $B", 2),
            ('B=good.md; N=b; declare "${N^^}=credit.md"; gh pr create --title x --body-file $B', 2),
            (f"P=x; N=$'\\x50'; read \"$N\" <<< pr; gh $P create {body}", 2),
            (f"P=x; X=$'\\x50=pr'; eval \"$X\"; gh $P create {body}", 2),
            ("B=good.md; source ./env.sh; gh pr create --title x --body-file $B", 2),
            ("B=good.md; . ./env.sh; gh pr create --title x --body-file $B", 2),
            ("B=good.md; export $(cat env.txt); gh pr create --title x --body-file $B", 2),
            # The same, behind a quote or a backslash, or by a trap (#2547 review).
            ('B=good.md; X="B=credit.md"; trap "$X" DEBUG; gh pr create --title x --body-file $B', 2),
            ("B=good.md; \\. ./env.sh; gh pr create --title x --body-file $B", 2),
            ("B=good.md; sour''ce ./env.sh; gh pr create --title x --body-file $B", 2),
            ("B=good.md; ev''al B=credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; p''rintf -vB credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; r\\ead -aB <<< credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; ex''port $(cat env.txt); gh pr create --title x --body-file $B", 2),
            ('M=./clean.txt; git commit -F "$M"', 0),
            ('M=./clean.txt; git add . && git commit -F "$M"', 0),
            ('B=good.md; X="B=credit.md"; alias x="$X"; gh pr create --title x --body-file $B', 2),
            ('B=good.md; gh pr create --title "Fix local dev setup" --body-file "$B"', 0),
            ('B=good.md; gh pr create --title "read docs" --body-file "$B"', 0),
            # Behind a case pattern, the options of `time`, `command` or `builtin`, an assignment or a
            # `$(…)`, and a nameref, set the name too; a title's `(wip) source` does not (#2547 review).
            ("B=good.md; case x in x) . ./env.sh;; esac; gh pr create --title x --body-file $B", 2),
            ("B=good.md; case x in x) read -aB <<< credit.md;; esac; gh pr create --title x --body-file $B", 2),
            ("B=good.md; time -p printf -vB credit.md; gh pr create --title x --body-file $B", 2),
            ("B=good.md; command -p . ./env.sh; gh pr create --title x --body-file $B", 2),
            ("B=good.md; builtin -- source ./env.sh; gh pr create --title x --body-file $B", 2),
            ('B=good.md; X="a b" . ./env.sh; gh pr create --title x --body-file $B', 2),
            ("B=good.md; $(: ) . ./env.sh; gh pr create --title x --body-file $B", 2),
            ('B=good.md; P=B; declare -n R=$P; R=credit.md; gh pr create --title x --body-file $B', 2),
            ('B=good.md; P=B; typeset -n R=$P; R=credit.md; gh pr create --title x --body-file $B', 2),
            ('B=good.md; gh pr create --title "(wip) source map fix" --body-file "$B"', 0),
            ('B=good.md; gh pr create --title "fix (x) read more" --body-file "$B"', 0),
            ('B=good.md; export PATH="$HOME/bin:$PATH"; gh pr create --title x --body-file "$B"', 0),
            ("good=good.md; gh pr create --title x --body-file $good", 0),
            ("clean=./clean.txt; git commit -F \"$clean\"", 0),
            ('B=good.md; read -r L <<< "$B"; gh pr create --title x --body-file "$B"', 0),
            ('F="clean.txt x"; git commit -F "$F"', 2),
            ('F="clean.txt x"; gh pr create --title x --body-file "$F"', 2),
            ('F="clean.txt x"; gh pr create --title x --body-file="$F"', 2),
            ('G="--body-file credit.md"; gh pr create --title x $G', 2),
            ('F="my body.md"; gh pr create --title x --body-file "$F"', 0),
            ('F=good.md; gh pr create --title x --body-file "$F"', 0),
            ("git log $BASE..HEAD", 0),
            ("gh api repos/o/r/issues/$N --jq .body", 0),
            ("make $TARGET release", 0),
            ("echo $X", 0),
            ("for f in a b; do echo $f; done; git status", 0),
        ):
            code, out = _run(command, payload_cwd=where, cwd=where)
            if code != want:
                wrong.append(f"{command!r}  ->  {code}: {out.strip()[:120]}")
        assert not wrong, "a variable set out of the reader's sight was misread:\n  " + "\n  ".join(wrong)


def test_a_line_that_expands_far_is_answered_in_time() -> None:
    """A variable that grows past 64 KiB was built in full for every word that names it (5 KB of
    `$C` took 20 s), and the reader's own assignments took 40 s on a 4 KB line, both past the hook's
    10 s, where the harness lets the command through (#2547 review). The guard answers in time."""
    import time

    for command in (
        "E=" + "x" * 2000 + "; D='" + "$E" * 32 + "'; C='" + "$D" * 1000 + "'; echo " + "$C " * 600
        + f'; gh pr create --body "x {TRAILER}"',
        "E=" + "x" * 2000 + "; D=" + "$E" * 32 + "; C=" + "$D" * 1000 + f'; gh pr create --body "x {TRAILER}"',
        # Many `$` words, each looked up once (#2547 review).
        "A=1; echo" + " $Q" * 5000 + f'; gh pr create --body "x {TRAILER}"',
    ):
        started = time.monotonic()
        code, out = _run(command)
        took = time.monotonic() - started
        assert code == 2, out[-300:]
        assert took < 9, f"took {took:.1f} s"


def test_allows_an_ordinary_pull_request() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        body = pathlib.Path(tmp) / "body.md"
        body.write_text("## What & why\n\nIt does a thing.\n\nCloses: none — a defect report.\n")
        code, out = _run(f"gh pr create --title 'x' --body-file {body}")
        assert code == 0, f"an innocent pull request was refused: {out}"


def test_allows_the_product_naming_its_own_assistant() -> None:
    """The word alone is not the offence — this repository names its tooling all over its docs."""
    innocent = 'git commit -m "copilot: the body was written by an AI provider, per the schema"'
    code, out = _run(innocent)
    assert code == 0, f"a legitimate sentence about the product was refused: {out}"


def test_allows_a_clean_up_that_carries_the_text_it_deletes() -> None:
    """The repair must not be refused along with the offence — that is what the marker is for."""
    from importlib import import_module

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    marker = import_module("check_no_ai_attribution").ALLOW_MARKER

    dirty = f"gh pr edit 854 --body \"$(printf '%s' \"$B\" | grep -v '{FOOTER}')\""
    code, _ = _run(dirty)
    assert code == 2, "the clean-up shape must be refused without the marker, or the marker is idle"

    code, out = _run(f"{dirty}  # {marker}")
    assert code == 0, f"a marked clean-up was still refused: {out}"


def test_ignores_a_command_that_posts_nothing() -> None:
    for command in [f"echo '{FOOTER}'", f"grep -r '{TRAILER}' .", "ls -la"]:
        code, out = _run(command)
        assert code == 0, f"a command that reaches no reader was refused: {command}\n{out}"


def test_fails_closed_when_the_rules_cannot_be_loaded() -> None:
    """The opposite of every other guard here, and the docstring says why.

    Run from a directory whose `scripts/` holds no rule file: the import fails, and a command that
    posts text must stop rather than proceed unchecked.
    """
    with tempfile.TemporaryDirectory() as tmp:
        fake = pathlib.Path(tmp)
        (fake / "scripts").mkdir()
        proc = subprocess.run(
            [sys.executable, "-c", _ISOLATED_IMPORT_PROBE],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "gh pr create -t x"}}),
            capture_output=True,
            text=True,
            timeout=20,
            cwd=str(fake),
        )
        assert proc.returncode == 2, f"a missing rule file let the command through: {proc.stderr}"
        assert "fails closed" in proc.stderr


# The hook resolves its rules relative to its OWN location, which is the right behaviour and makes
# "the rules are missing" unreachable by moving the working directory. So the probe runs the hook's
# module with that one import blocked, which is the condition itself rather than a stand-in for it.
_ISOLATED_IMPORT_PROBE = f"""
import builtins, runpy, sys
real = builtins.__import__
def blocked(name, *a, **k):
    if name == "check_no_ai_attribution":
        raise ImportError("blocked by the behaviour lock")
    return real(name, *a, **k)
builtins.__import__ = blocked
sys.argv = ["guard"]
try:
    runpy.run_path({str(HOOK)!r}, run_name="__main__")
except SystemExit as exc:
    raise SystemExit(exc.code)
"""


def test_fails_open_on_bad_input() -> None:
    """An unreadable payload is not evidence of an offence."""
    for payload in ["not json", "{}", '{"tool_name":"Bash","tool_input":{}}']:
        proc = subprocess.run(
            [sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, timeout=20
        )
        assert proc.returncode == 0, payload


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
    print(f"attribution guard: {len(fns)} behaviours OK")
