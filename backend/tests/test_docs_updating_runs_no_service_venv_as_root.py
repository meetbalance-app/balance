"""The update guide never has the operator run the service user's venv or git as root (#2190, item 9).

`docs/self-hosting/updating.md`, "After the installer", told the operator to run
`sudo uv sync --frozen && sudo uv run alembic upgrade head` in `backend/` after an installer run that
stopped in step 4: root running the venv, the `.pth` files and the interpreter the service user may
have left there, which the installer itself stopped doing in #2162. The guide now gives the tree back
to that user and runs those commands, and git, as it, as the installer does.
"""

from __future__ import annotations

import re
from pathlib import Path

UPDATING = Path(__file__).resolve().parents[2] / "docs" / "self-hosting" / "updating.md"


def _after_the_installer() -> list[str]:
    """The command lines of the block under "After the installer"."""
    text = UPDATING.read_text(encoding="utf-8")
    section = text[text.index("**After the installer.**") :]
    block = section[section.index("```bash\n") + len("```bash\n") : section.index("```", section.index("```bash\n") + 3)]
    return [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def test_the_commands_after_a_stopped_installer_run_uv_and_git_as_the_service_user() -> None:
    lines = _after_the_installer()
    commands = [part.strip() for line in lines for part in re.split(r"&&|;", line.split("  #")[0])]
    uv_and_git = [c for c in commands if re.search(r"\b(uv|git)\b", c)]
    assert uv_and_git, lines
    as_root = [c for c in uv_and_git if not c.startswith("sudo setsid -w runuser -u balance -- ")]
    assert as_root == [], f"root runs the service user's venv or git: {as_root}"
    assert any(re.search(r"\buv sync --frozen\b", c) for c in uv_and_git), lines
    assert any(re.search(r"\buv run alembic upgrade head\b", c) for c in uv_and_git), lines
