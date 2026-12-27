"""A receipt uploads when the data folder is outside `backend/`, and a failed upload leaves no file (#1736).

The stored path was always made relative to `backend/`, after the file was written: with the data
folder elsewhere (`BALANCE_DATA_DIR`, as the E2E harness and a second backend set it) that raised
once the file was on disk, so the upload answered 500 and left the file behind.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import attachments as attachments_endpoint
from app.models import transaction_attachment as model_module
from app.models.transaction_attachment import TransactionAttachment

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture
def outside(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The attachment root in a data folder that is not under `backend/`."""
    root = tmp_path / "elsewhere" / "data" / "attachments"
    root.mkdir(parents=True)
    for module in (attachments_endpoint, model_module):
        monkeypatch.setattr(module, "ATTACHMENTS_DIR", root, raising=False)

    async def _no_ocr(_attachment_id: int) -> None:
        return None

    monkeypatch.setattr(attachments_endpoint, "process_attachment_ocr", _no_ocr)
    return root


async def test_the_upload_succeeds_and_the_file_is_where_the_row_says(
    client: AsyncClient, db_session: AsyncSession, outside: Path
) -> None:
    response = await client.post(
        "/api/v1/transactions/attachments", files={"file": ("bon.png", PNG, "image/png")}
    )
    assert response.status_code == 201, response.text
    row = (await db_session.execute(select(TransactionAttachment))).scalars().one()
    stored = attachments_endpoint._readable_stored_file(row.storage_path)
    assert stored is not None and stored.read_bytes() == PNG
    download = await client.get(f"/api/v1/transactions/attachments/{row.id}/file")
    assert download.status_code == 200 and download.content == PNG


async def test_a_failed_upload_leaves_no_file(
    client: AsyncClient, outside: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("forced")

    monkeypatch.setattr(attachments_endpoint, "record_activity", _boom)
    with pytest.raises(RuntimeError, match="forced"):
        await client.post(
            "/api/v1/transactions/attachments", files={"file": ("bon.png", PNG, "image/png")}
        )
    assert [p for p in outside.rglob("*") if p.is_file()] == []
