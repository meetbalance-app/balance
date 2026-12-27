"""The uninstall page removes everything the installer touches (#2022), and the installer writes its
logs to a directory of its own. The directory is read from `install.sh`, so moving it there without
the page fails here."""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_the_uninstall_page_removes_the_installers_log_directory() -> None:
    found = re.search(r'^LOG_DIR="([^"]+)"$', (REPO / "install.sh").read_text(encoding="utf-8"), re.MULTILINE)
    assert found, "install.sh no longer sets its log directory on one line"
    page = (REPO / "docs" / "self-hosting" / "uninstall.md").read_text(encoding="utf-8")
    assert f"sudo rm -rf {found.group(1)}" in page
