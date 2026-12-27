"""install.md says an update needs its repository reachable, in the refusal's own words (#2262 item 7).

anchor_remote_tip refuses an update whose repository root cannot read with `ls-remote` (offline, a
private repository without a token); Option 2 of install.md was silent about it. The sentence quotes
the refusal, and this holds the quote to install.sh's text.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUIDE = REPO / "docs" / "self-hosting" / "install.md"
INSTALL_SH = REPO / "install.sh"


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_option_2_quotes_the_refusal_install_sh_prints() -> None:
    guide = _flat(GUIDE.read_text(encoding="utf-8"))
    quoted = re.search(r'stops in step 3 with "([^"]+)"', guide)
    assert quoted, "install.md does not quote the refusal"
    script = INSTALL_SH.read_text(encoding="utf-8")
    start = script.index("\nanchor_remote_tip() {")
    body = script[start : script.index("\n}\n", start)]
    printed = _flat(" ".join(re.findall(r'^\s*echo "(?:ERROR: )?(.*)" >&2$', body, flags=re.MULTILINE)))
    printed = printed.replace("$REPO_URL_PERSISTED", "<the repository>")
    assert quoted.group(1) in printed, (quoted.group(1), printed)
    assert "must be reachable" in guide
