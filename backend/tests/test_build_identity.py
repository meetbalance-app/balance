"""`GET /api/version` answers the build's commit and date, or "unknown", and nothing else (#3037)."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.version import build_identity


async def test_the_route_answers_what_the_build_set(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BALANCE_BUILD_COMMIT", "9A6E4EE8")
    monkeypatch.setenv("BALANCE_BUILD_DATE", "2026-11-21T10:15:00Z")
    response = await client.get("/api/version")
    assert response.status_code == 200
    assert response.json() == {"commit": "9a6e4ee8", "built_at": "2026-11-21T10:15:00Z"}


async def test_without_a_build_both_are_unknown_and_no_session_is_asked(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("BALANCE_BUILD_COMMIT", raising=False)
    monkeypatch.delenv("BALANCE_BUILD_DATE", raising=False)
    response = await client.get("/api/version")
    assert response.status_code == 200
    assert response.json() == {"commit": "unknown", "built_at": "unknown"}


def test_a_full_sha_is_shortened(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BALANCE_BUILD_COMMIT", "9a6e4ee8" * 5)
    monkeypatch.setenv("BALANCE_BUILD_DATE", "2026-11-21")
    assert build_identity() == {"commit": "9a6e4ee89a6e", "built_at": "2026-11-21"}


@pytest.mark.parametrize(
    ("commit", "built_at"),
    [
        ("", ""),
        ("   ", "  "),
        ("abc", "21-11-2026"),
        ("9a6e4ee8" * 6, "2026-11-21 10:15"),
        ("v0.4.0", "yesterday"),
        ("9a6e4ee8\n/srv/app", "2026-11-21\nhost"),
        ("9a6e4ee8-dirty", "2026-11-21T10:15:00Z/build-host"),
        ("ghij123", "2026-11-21T10:15:00+0100"),
        # Non-ASCII digits are not a date or a commit.
        ("\u0669a6e4ee8", "\u0662\u0660\u0662\u0666-\u0661\u0661-\u0662\u0661"),
    ],
)
def test_a_value_of_another_shape_is_unknown_never_echoed(
    monkeypatch: pytest.MonkeyPatch, commit: str, built_at: str
) -> None:
    monkeypatch.setenv("BALANCE_BUILD_COMMIT", commit)
    monkeypatch.setenv("BALANCE_BUILD_DATE", built_at)
    assert build_identity() == {"commit": "unknown", "built_at": "unknown"}
