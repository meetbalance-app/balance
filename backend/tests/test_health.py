"""
tests/test_health.py — Smoke tests for Phase 1.

Verifies:
- /health endpoint returns 200
- All ORM models can be imported without error
- Database tables are created correctly in test SQLite
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_health_endpoint(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert "version" in data


@pytest.mark.asyncio
async def test_all_tables_exist(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    )
    tables = {row[0] for row in result.all()}
    expected = {
        "accounts",
        "categories",
        "transactions",
        "rules",
        "net_worth_snapshots",
    }
    assert expected.issubset(tables), f"Missing tables: {expected - tables}"


@pytest.mark.asyncio
async def test_foreign_keys_enforced(db_session: AsyncSession) -> None:
    result = await db_session.execute(text("PRAGMA foreign_keys"))
    fk_enabled = result.scalar()
    assert fk_enabled == 1, "Foreign keys must be enabled in test database"
