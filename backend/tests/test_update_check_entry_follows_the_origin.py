"""#2237 item 8 — the integrations catalog and Help say what the update check asks since #2224.

Since #2224 the check asks the GitHub repository the installation's origin names (a fork's own) and
asks nothing for an origin off GitHub. The catalog still called its GitHub entry Active on every box
with the operator's actions on, and Help said the check is "Active on every self-hosted box" and
the one call Balance makes "to the project itself".
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import version as version_module
from app.core.config import get_settings
from app.services.integrations_catalog import build_integration_catalog

HELP = Path(__file__).resolve().parents[2] / "docs" / "help"


async def _github_status(db: AsyncSession) -> object:
    return next(row["status"] for row in await build_integration_catalog(db) if row["key"] == "github")


@pytest.mark.asyncio
async def test_the_github_entry_is_off_for_an_origin_off_github(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(version_module, "origin_slug", lambda: None)
    assert await _github_status(db_session) == "off"


@pytest.mark.asyncio
async def test_the_github_entry_is_active_for_a_github_origin_with_the_operators_actions_on(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(version_module, "origin_slug", lambda: "someone/balance-fork")
    assert get_settings().OPERATOR_ACTIONS is True
    assert await _github_status(db_session) == "in_use"
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    assert await _github_status(db_session) == "off"


def _paragraph(page: str, needle: str) -> str:
    found = [block for block in re.split(r"\n\s*\n", page) if needle in block]
    assert len(found) == 1, f"expected one paragraph holding {needle!r}, found {len(found)}"
    return found[0]


@pytest.mark.parametrize(("lang", "active", "asks", "one_call"), [
    ("en", "The update check is Active where updates come from GitHub",
     "asks the GitHub repository it updates from", "the update check to GitHub"),
    ("de", "Die Update-Prüfung ist Aktiv, wo die Updates von GitHub kommen",
     "fragt Balance das GitHub-Repository, aus dem es aktualisiert", "die Update-Prüfung bei GitHub"),
])
def test_help_says_whom_the_update_check_asks_and_where_it_is_active(lang: str, active: str, asks: str,
                                                                     one_call: str) -> None:
    page = (HELP / "security.md" if lang == "en" else HELP / lang / "security.md").read_text(encoding="utf-8")
    assert active in page
    assert "every self-hosted box" not in page and "jedem selbst betriebenen Rechner" not in page
    assert asks in _paragraph(page, "**GitHub (updates)**.")
    assert one_call in page
    assert "to the project itself" not in page and "beim Projekt selbst" not in page
