"""A refused pension (UPO) file names its reason with a code (#1641).

The import refuses a file it cannot read, each time with a sentence (#1576). That sentence is the
server's own and in English, so the page shows the reader one of its own instead, and it needs a
code to choose it: seven of the eight reasons are a 422, and the status cannot tell them apart.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.investment import Investment

_HEAD = b"datum,opgebouwd_kapitaal,verwachte_uitkering_per_maand\n"


async def _pension(db: AsyncSession) -> str:
    db.add(
        Investment(
            id="inv_upo_refused",
            name="Pension",
            kind="pension",
            current_value=0.0,
            currency="EUR",
            is_active=True,
        )
    )
    await db.flush()
    return "inv_upo_refused"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "status_code", "code"),
    [
        pytest.param(b"x" * (1024 * 1024 + 1), 413, "upo.too_large", id="too-large"),
        pytest.param(b"\xff\xfe\xfa", 422, "upo.unreadable", id="not-text"),
        pytest.param(_HEAD, 422, "upo.empty", id="no-rows"),
        pytest.param(b"a,b\n1,2\n", 422, "upo.columns_missing", id="columns-missing"),
        pytest.param(_HEAD + b"2025-13-01,45000.00,\n", 422, "upo.date_invalid", id="date"),
        # A row shorter than its header answered 500 (#1775): `.strip()` on the None the reader
        # fills a missing cell with. It is refused under the code of the column it lacks.
        pytest.param(_HEAD + b"2025-01-01\n", 422, "upo.amount_invalid", id="row-short-capital"),
        pytest.param(
            _HEAD + b"2025-01-01,45000.00\n", 422, "upo.payout_invalid", id="row-short-payout"
        ),
        pytest.param(
            _HEAD + b"2025-01-01,1.234,\n", 422, "upo.amount_ambiguous", id="capital-two-ways"
        ),
        pytest.param(
            _HEAD + b"2025-01-01,45000.00,1.234\n", 422, "upo.amount_ambiguous", id="payout-two-ways"
        ),
        pytest.param(
            _HEAD + b"2025-01-01,twelve,\n", 422, "upo.amount_invalid", id="capital-no-figure"
        ),
        pytest.param(
            _HEAD + b"2025-01-01,45000.00,twelve\n", 422, "upo.payout_invalid", id="payout-no-figure"
        ),
    ],
)
async def test_a_refused_upo_file_names_its_reason_with_a_code(
    client: AsyncClient,
    db_session: AsyncSession,
    content: bytes,
    status_code: int,
    code: str,
) -> None:
    """The code is what the page reads; the server's sentence stays beside it, unchanged."""
    investment_id = await _pension(db_session)
    resp = await client.post(
        f"/api/v1/investments/{investment_id}/upo-import",
        files={"file": ("upo.csv", content, "text/csv")},
    )

    assert resp.status_code == status_code
    detail = resp.json()["detail"]
    assert detail["code"] == code
    assert detail["message"]
