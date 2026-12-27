"""A restart that fails in step 6: the error box does not say Balance still runs the old version.

`systemctl restart` stops the old backend before it starts the new one, so when the start fails (an
ExecStartPre that fails as the service user, a path the sandbox refuses) nothing runs, and errexit
ends the run on the restart's own line. The box chose its "Balance now" line from a flag set only
after the restart returned, so on an update whose database step had run it said Balance was "still
running the version from before" while nothing ran at all.

The restart's lines run as install.sh has them, cut out of step 6, behind a systemctl that fails the
restart the way systemd does; the other steps are the harness's stand-ins for an update
(installer_screen_harness.py).
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h

RESTART = "${SUDO} systemctl restart balance.service balance-frontend.service"

# What systemctl says and returns when a unit's start job fails. Every other verb succeeds, and the
# unit list names Balance, so the run is an update.
SYSTEMCTL = (
    "#!/bin/bash\n"
    '[[ "${1:-}" == list-unit-files ]] && echo "balance.service enabled enabled"\n'
    'if [[ "${1:-}" == restart ]]; then\n'
    '  echo "Job for balance.service failed because the control process exited with error code." >&2\n'
    "  exit 1\n"
    "fi\n"
    "exit 0\n"
)


@pytest.fixture
def tmp() -> Iterator[Path]:
    """A short directory, so the log's path is as long as the real one (/var/log/balance/…)."""
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        yield Path(d)


def _restart_block() -> list[str]:
    """Step 6's restart as install.sh has it: from the comment above it to the first blank line."""
    lines = h.INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("# restart (not just enable --now)"))
    end = next(i for i in range(start, len(lines)) if not lines[i].strip())
    block = lines[start:end]
    assert RESTART in block, block
    return block


def test_a_failed_restart_is_not_called_the_version_from_before(tmp: Path) -> None:
    steps = h.STEPS_UPDATE + "\nstep_start() {\n" + "\n".join(_restart_block()) + "\n}\n"
    script, env = h.prepare(tmp, steps, update=True)
    (tmp / "stubs" / "systemctl").write_text(SYSTEMCTL, encoding="utf-8")
    code, out = h.run_pipe(script, env)
    flat = re.sub(r"\s+", " ", out)
    assert code == 1, out
    assert "Stopped at step 6 of 6: Securing and starting Balance" in flat, out
    assert "Job for balance.service failed" in flat, "the restart that ran is the cut one, and it failed"
    assert "Still running the version from before" not in flat, out
    assert "Balance now Restarted on the new version, but not answering." in flat, out
