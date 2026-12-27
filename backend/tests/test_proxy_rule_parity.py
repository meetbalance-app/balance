"""The installer and Settings → System read "a proxy outside the box" by one rule (#1814).

The installer decides from `TRUSTED_PROXY_IPS` whether local HTTPS comes on and whether the passkey
name may be written (`proxies_outside_the_box` in install.sh); Settings → System tells the operator
what was decided (`app.services.connection_status.proxies_outside_the_box`). Two readings of one line
that disagree would show a choice the installer never made. Each side has its own table of cases;
this runs every case of both tables through both readings.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.connection_status import proxies_outside_the_box
from tests.test_install_proxy_and_passkeys import PROXY_CASES as INSTALLER_CASES
from tests.test_install_proxy_and_passkeys import _proxies as installer_reading
from tests.test_system_connection import PROXY_CASES as PANEL_CASES

VALUES = sorted({value for value, _ in INSTALLER_CASES} | {value for value, _ in PANEL_CASES})


def test_both_tables_are_there_to_compare() -> None:
    assert len(INSTALLER_CASES) >= 10 and len(PANEL_CASES) >= 10
    assert len(VALUES) > max(len(INSTALLER_CASES), len(PANEL_CASES)) - 1


@pytest.mark.parametrize("value", VALUES)
def test_the_installer_and_the_panel_read_the_line_alike(tmp_path: Path, value: str) -> None:
    installer = installer_reading(tmp_path, f"TRUSTED_PROXY_IPS={value}\n")
    assert installer == proxies_outside_the_box(value), value
