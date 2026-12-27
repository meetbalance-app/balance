"""The hardening step reads its whole main flow before it hands the tree over (#2220, item 5).

install.sh runs `scripts/migrate_to_hardened_service.sh` as root straight from the tree, and bash
reads a script while it runs it, a command at a time. Its main flow stood at the top level, so
after `do_chown` gave the tree, this file included, to the service user, bash went on reading
`rebuild_venv`, `ensure_frontend_env` and `install_sudoers` from a file that user could rewrite.
The flow is now one function, called on the last line together with `exit`, so bash has read all
of it before the first step runs and reads nothing after it.

The script runs as a copy under another name, with a stand-in for every step, defined just before
the main flow: the stand-in `do_chown` appends a command to the copy, as the service user could.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

HARDEN = Path(__file__).resolve().parents[2] / "scripts" / "migrate_to_hardened_service.sh"
MAIN_MARKER = "# ── Main ──"
STEPS = ("ensure_user", "ensure_linger", "ensure_dirs", "ensure_readable_venv", "install_units", "do_chown",
         "rebuild_venv", "ensure_frontend_env", "install_sudoers")
PLANTED = "PLANTED-AFTER-THE-HAND-OVER"


def test_a_line_written_into_the_file_after_do_chown_never_runs(tmp_path: Path) -> None:
    text = HARDEN.read_text(encoding="utf-8")
    at = text.index(MAIN_MARKER)
    copy = tmp_path / "hardening-under-test.sh"
    stand_ins = "HAVE_ROOT=1\nfully_hardened() { return 1; }\nuser_and_units_hardened() { return 1; }\n" + "".join(
        f'{name}() {{ echo "step {name}"; }}\n' for name in STEPS if name != "do_chown"
    ) + f'do_chown() {{ echo "step do_chown"; printf \'echo {PLANTED}\\n\' >> "{copy}"; }}\n'
    copy.write_text(text[:at] + stand_ins + text[at:], encoding="utf-8")

    done = subprocess.run(["bash", str(copy)], capture_output=True, text=True, timeout=60, check=False)

    assert done.returncode == 0, done.stderr
    ran = [line.removeprefix("step ") for line in done.stdout.splitlines() if line.startswith("step ")]
    assert ran == list(STEPS), done.stdout
    assert PLANTED not in done.stdout, "bash read a line of the file after the hand-over"


def test_the_main_flow_is_one_function_called_with_exit_on_the_last_line() -> None:
    """The issue's static proof: `do_chown` is called inside a function, and the file ends with the
    call of that function and `exit` on one line."""
    lines = HARDEN.read_text(encoding="utf-8").rstrip("\n").splitlines()
    call = next(i for i, line in enumerate(lines) if line.strip() == "do_chown")
    opener = next(i for i in range(call, -1, -1) if re.fullmatch(r"[a-z_]+\(\) \{", lines[i]))
    assert "}" not in lines[opener + 1 : call], "do_chown is called at the top level"
    name = lines[opener].split("(")[0]
    assert re.fullmatch(rf'{name} "\$@"; exit( \$\?)?', lines[-1]), lines[-1]
