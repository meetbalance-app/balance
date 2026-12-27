"""A receipt image past the OCR's pixel budget is refused before it is decoded (#2832, A2-3).

Pillow's own guard only warns between about 89 and 179 million pixels, and the OCR then built up to
seven full-size variants of the image, each read three times by Tesseract: at the top of that range
an estimated 1 to 2 GB and several minutes for one small PNG. The image's header names its size, so
an image past `_IMAGE_MAX_PIXELS` is refused there and its OCR marked failed; no variant is built.
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services import receipt_ocr
from tests.test_receipt_ocr_failures import _SessionContext


def _png_header(width: int, height: int) -> bytes:
    """A PNG that names its size and holds no pixels: a few dozen bytes, read only to its header."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit greyscale
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def _never(*_args: object, **_kwargs: object) -> list[str]:
    raise AssertionError("the image was decoded or its variants built")


#: 81 million pixels: past the budget, below the level where Pillow even warns.
_BETWEEN = (9_000, 9_000)


def test_the_budget_lies_between_a_phone_photo_and_pillows_warning() -> None:
    assert 50_000_000 < receipt_ocr._IMAGE_MAX_PIXELS < Image.MAX_IMAGE_PIXELS
    assert _BETWEEN[0] * _BETWEEN[1] > receipt_ocr._IMAGE_MAX_PIXELS


def test_an_image_past_the_budget_is_refused_before_it_is_decoded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.png"
    path.write_bytes(_png_header(*_BETWEEN))
    monkeypatch.setattr(receipt_ocr, "_extract_text_candidates_from_pil", _never)
    monkeypatch.setattr(receipt_ocr, "_build_image_variants", _never)
    monkeypatch.setattr(Image.Image, "load", _never)

    with pytest.raises(receipt_ocr.ImageTooLarge):
        receipt_ocr._extract_text_candidates_blocking(path, "image/png")


def test_an_image_within_the_budget_is_still_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "receipt.png"
    Image.new("L", (40, 30), 255).save(path)
    seen: list[tuple[int, int]] = []

    def read(image: Image.Image) -> list[str]:
        seen.append(image.size)
        return ["TOTAL 1,00"]

    monkeypatch.setattr(receipt_ocr, "_extract_text_candidates_from_pil", read)
    assert receipt_ocr._extract_text_candidates_blocking(path, "image/png") == ["TOTAL 1,00"]
    assert seen == [(40, 30)]


@pytest.mark.asyncio
async def test_the_attachment_of_such_an_image_is_marked_failed_without_its_variants(
    db_session: AsyncSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "receipt.png"
    path.write_bytes(_png_header(*_BETWEEN))
    attachment = TransactionAttachment(
        filename=path.name,
        storage_path=str(path),
        content_type="image/png",
        file_size=path.stat().st_size,
        ocr_status=AttachmentOcrStatus.processing,
    )
    db_session.add(attachment)
    await db_session.commit()
    await db_session.refresh(attachment)
    monkeypatch.setattr(receipt_ocr, "AsyncSessionLocal", lambda: _SessionContext(db_session))
    monkeypatch.setattr(receipt_ocr, "_missing_runtime_binaries", lambda *_args, **_kwargs: [])
    built: list[object] = []
    # The task turns any exception into a failed OCR, so the variants are recorded, not refused.
    monkeypatch.setattr(receipt_ocr, "_build_image_variants", lambda image: built.append(image) or [])

    await receipt_ocr.process_attachment_ocr(attachment.id)
    assert built == [], "the variants were built"

    refreshed = await db_session.get(TransactionAttachment, attachment.id)
    assert refreshed is not None
    await db_session.refresh(refreshed)
    assert refreshed.ocr_status == AttachmentOcrStatus.ocr_failed
    assert receipt_ocr._classify_ocr_error(receipt_ocr.ImageTooLarge("x")) == "image_too_large"
