"""A stored rule pattern longer than the write-side cap must still read back (#631, swept in #608).

`RuleRead` already sheds `priority`'s `ge=0` bound, with the reason written beside it — a stored
value below it must stay readable rather than 500 the whole rule list. `pattern` carried
`max_length=500` in the same class, guarding against the same outcome, and was left behind in that
edit. These assertions go through the ENDPOINT, because a check on the model proves the value can
be built and nothing about the way out.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.rule import Rule

# `re.escape` can more than double a string, so the assistant writing `re.escape(merchant)` for a
# long merchant name produces a stored pattern the request model never saw.
_OVER_500 = "supermarkt" * 60


@pytest.mark.asyncio
async def test_a_stored_pattern_longer_than_the_write_cap_still_reads_back(
    db_session: AsyncSession, client: AsyncClient
) -> None:
    """Asserted beside an ordinary rule: the defect is one bad row taking a good one with it."""
    db_session.add(Rule(pattern="jumbo|lidl", match_field="description", priority=0, is_active=True))
    db_session.add(Rule(pattern=_OVER_500, match_field="description", priority=0, is_active=True))
    await db_session.commit()

    response = await client.get("/api/v1/rules")

    assert response.status_code == 200, response.text
    patterns = [row["pattern"] for row in response.json()]
    assert _OVER_500 in patterns, "the full stored pattern, not a truncation"
    assert "jumbo|lidl" in patterns, "and it did not take the rule beside it down"


@pytest.mark.asyncio
async def test_the_write_schema_still_refuses_an_over_long_pattern(client: AsyncClient) -> None:
    """Dropping the bound on the way OUT must not drop it on the way IN."""
    response = await client.post(
        "/api/v1/rules",
        json={"pattern": _OVER_500, "match_field": "description", "category_id": None},
    )
    assert response.status_code == 422, "still refused on input"
