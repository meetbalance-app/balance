"""The installer's `generate_secret` imports nothing from the directory it runs in (#2190, item 6).

It ran `python3 -` as root. With a script on stdin, Python puts the working directory first on
`sys.path`, so a `secrets.py` in `/opt/balance`, where an operator starts the installer from a
checkout the service user owns, was imported by root in place of the standard library's, and the
SECRET_KEY it printed was whatever that file chose. `python3 -I` leaves the working directory off.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from tests.test_install_proxy_and_passkeys import _functions
from tests.test_install_remote_url import INSTALL_SH


def test_a_secrets_module_in_the_working_directory_is_not_imported(tmp_path: Path) -> None:
    """The issue's proof: a planted `secrets.py` in the working directory is not imported."""
    marker = tmp_path / "imported-as-root"
    (tmp_path / "secrets.py").write_text(
        f"open({str(marker)!r}, 'w').close()\ndef token_hex(n):\n    return 'chosen-by-the-planter'\n",
        encoding="utf-8",
    )
    script = "set -euo pipefail\nSUDO=''\n" + _functions(INSTALL_SH.read_text(encoding="utf-8")) + "generate_secret\n"
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}

    done = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)

    assert done.returncode == 0, done.stderr
    assert not marker.exists(), "root imported the secrets.py of the working directory"
    assert re.fullmatch(r"[0-9a-f]{64}", done.stdout.strip()), done.stdout
