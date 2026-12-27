"""Local TLS off is read as the app reads backend/.env (#2261 item 8).

Step 6 took `TLS_CERT_FILE=` (empty) as the operator's choice to keep local TLS off only on a line
starting `TLS_CERT_FILE=`: an `export TLS_CERT_FILE=` or a lower-case spelling, both of which the app
reads as empty, made the installer issue a certificate and turn local TLS on again. `env_set_empty`
reads it through env_last, the app's own grammar.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, _block

PIECES = ('env_value() {', 'env_last() {', 'env_set_empty() {')


def _empty(tmp_path: Path, env_text: str) -> bool:
    (tmp_path / ".env").write_text(env_text, encoding="utf-8")
    script = (
        f"set -euo pipefail\nSUDO=''\nBACKEND_DIR=\"{tmp_path}\"\n"
        + "".join(_block(piece, "}") for piece in PIECES)
        + "env_set_empty TLS_CERT_FILE\n"
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30)
    assert proc.returncode in (0, 1), proc.stderr
    return proc.returncode == 0


@pytest.mark.parametrize("env_text", [
    "TLS_CERT_FILE=\n",
    "export TLS_CERT_FILE=\n",
    "tls_cert_file=\n",
    'TLS_CERT_FILE=""\n',
    "TLS_CERT_FILE=/etc/balance/tls/cert.pem\nexport TLS_CERT_FILE=\n",
], ids=["plain", "export", "lower-case", "quoted", "a-later-line-wins"])
def test_every_spelling_the_app_reads_as_empty_keeps_local_tls_off(tmp_path: Path, env_text: str) -> None:
    assert _empty(tmp_path, env_text)


@pytest.mark.parametrize("env_text", [
    "OTHER=1\n",
    "TLS_CERT_FILE=/etc/balance/tls/cert.pem\n",
    "TLS_CERT_FILE=\nTLS_CERT_FILE=/etc/balance/tls/cert.pem\n",
], ids=["no-line", "a-certificate", "a-later-certificate-wins"])
def test_a_certificate_or_no_line_is_not_local_tls_off(tmp_path: Path, env_text: str) -> None:
    assert not _empty(tmp_path, env_text)


def test_step_6_turns_local_tls_on_only_where_the_app_reads_it_set() -> None:
    """The helper is what step 6 asks: its TLS branch reads env_set_empty, not a grep of its own."""
    assert "\nelif env_set_empty TLS_CERT_FILE; then\n" in INSTALL_SH.read_text(encoding="utf-8")
