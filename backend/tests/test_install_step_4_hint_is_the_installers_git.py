"""Step 4's refusal names the git of the user who ran the installer, whose tree it is then (#2238, item 4).

The triage read step 4's last refusal ("Put it back (git -C $BACKEND_DIR status shows what
changed)") as root's git on the service user's tree, as #2223 had found for step 3's hints. Measured,
it is not: step 3 handed the tree to the run's owner (INSTALL_OWNER, the user behind sudo or the
one running it), and this block hands back to that user what step 4 lent the service user before it
checks and refuses. So the plain git is the one that runs there for whoever ran the installer, and
`sudo runuser -u balance -- git` would meet a tree that user does not own. This runs the real block
with the service user present and a refusal forced, and runs the git it names.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from tests.test_install_remote_url import INSTALL_SH, _block, _git

MARKER = "# BACK IN THIS RUN'S HANDS, AS STEP 3 LEFT THEM, AND CHECKED (#2162)."
SERVICE_USER = f'id() {{ if [[ "$*" == "-u balance" ]]; then echo {os.getuid()}; return 0; fi; command id "$@"; }}\n'


def test_the_refusal_names_the_git_of_the_installers_user_and_that_git_reads_the_tree(tmp_path: Path) -> None:
    tree = tmp_path / "opt-balance"
    (tree / "backend").mkdir(parents=True)
    (tree / "backend" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    _git("init", "-q", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "add", "-A", cwd=tree)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed", cwd=tree)
    script = (
        "set -euo pipefail\nSUDO=\"\"\n" + SERVICE_USER
        + 'INSTALL_OWNER="$(id -un)"\nINSTALL_GROUP="$(id -gn)"\n'
        + f'BACKEND_DIR="{tree}/backend"\nBACKEND_AS=(runuser -u balance --)\nBACKEND_HELD=()\n'
        + "end_service_user_processes() { :; }\nenv_ring_refusal() { echo 'backend/.env is a link'; }\n"
        + 'backend_top() { :; }\nbackend_top_before=""\n'
        + _block(MARKER, "fi")
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    hint = re.search(r"Put it back \((.+?) shows what changed\)", " ".join(proc.stderr.split()))
    assert hint is not None, proc.stderr
    assert hint.group(1) == f"git -C {tree}/backend status", hint.group(1)
    assert "runuser" not in proc.stderr
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    read = subprocess.run(hint.group(1).split(), capture_output=True, text=True, env=env, timeout=30)
    assert read.returncode == 0 and "dubious ownership" not in read.stderr, read.stderr


def test_the_block_hands_backend_to_the_installers_user_before_it_refuses() -> None:
    """What makes the plain git right: INSTALL_OWNER is who ran the installer, and the block gives
    backend/ back to that user before its refusal."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert 'INSTALL_OWNER="${SUDO_USER:-${USER:-root}}"' in text
    block = _block(MARKER, "fi")
    chown = block.index('${SUDO} chown "$INSTALL_OWNER":"$INSTALL_GROUP" "$BACKEND_DIR"')
    assert chown < block.index("Put it back"), block
