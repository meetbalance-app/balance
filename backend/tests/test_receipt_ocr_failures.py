from __future__ import annotations

from pathlib import Path

import pdf2image
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.services import receipt_ocr


class _SessionContext:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def __aenter__(self) -> AsyncSession:
        return self._session

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        return False


async def _make_attachment(db_session: AsyncSession, path: Path) -> TransactionAttachment:
    path.write_bytes(b"fake-image-content")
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
    return attachment


@pytest.mark.asyncio
async def test_process_attachment_ocr_marks_failed_when_runtime_dependencies_missing(
    db_session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attachment = await _make_attachment(db_session, tmp_path / "runtime-missing.png")

    monkeypatch.setattr(receipt_ocr, "AsyncSessionLocal", lambda: _SessionContext(db_session))
    monkeypatch.setattr(receipt_ocr, "_missing_runtime_binaries", lambda *_args, **_kwargs: ["tesseract"])

    await receipt_ocr.process_attachment_ocr(attachment.id)

    refreshed = await db_session.get(TransactionAttachment, attachment.id)
    assert refreshed is not None
    assert refreshed.ocr_status == AttachmentOcrStatus.ocr_failed
    assert refreshed.ocr_amount_candidates is None


@pytest.mark.asyncio
async def test_process_attachment_ocr_marks_failed_on_runtime_extractor_error(
    db_session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attachment = await _make_attachment(db_session, tmp_path / "runtime-error.png")

    monkeypatch.setattr(receipt_ocr, "AsyncSessionLocal", lambda: _SessionContext(db_session))
    monkeypatch.setattr(receipt_ocr, "_missing_runtime_binaries", lambda *_args, **_kwargs: [])

    def _raise(*_args, **_kwargs):
        raise RuntimeError("ocr runtime crashed")

    monkeypatch.setattr(receipt_ocr, "_extract_text_candidates_blocking", _raise)

    await receipt_ocr.process_attachment_ocr(attachment.id)

    refreshed = await db_session.get(TransactionAttachment, attachment.id)
    assert refreshed is not None
    assert refreshed.ocr_status == AttachmentOcrStatus.ocr_failed
    assert refreshed.ocr_amount_candidates is None


def test_extract_text_from_document_bytes_pdf_reads_multiple_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page_calls: list[int] = []

    class _DummyImage:
        def close(self) -> None:
            return None

    def _fake_convert_from_path(*_args, **kwargs):
        page = int(kwargs["first_page"])
        page_calls.append(page)
        if page <= 2:
            return [_DummyImage()]
        return []

    def _fake_extract_statement_page_candidates(image):
        _ = image
        current_page = page_calls[-1]
        return [f"PAGE_{current_page}"]

    monkeypatch.setattr(pdf2image, "convert_from_path", _fake_convert_from_path)
    monkeypatch.setattr(
        pdf2image,
        "pdfinfo_from_path",
        lambda *_args, **_kwargs: {
            "Pages": 2,
            "Page    1 size": "595.276 x 841.89 pts (A4)",
            "Page    2 size": "595.276 x 841.89 pts (A4)",
        },
    )
    monkeypatch.setattr(
        receipt_ocr,
        "_extract_statement_page_candidates",
        _fake_extract_statement_page_candidates,
    )

    extracted = receipt_ocr.extract_text_from_document_bytes(
        b"%PDF-1.7\n%fake",
        "application/pdf",
        "statement.pdf",
    )

    # Every page pdfinfo names, and no ask past the last one.
    assert page_calls == [1, 2]
    # Every page, in page order (#1618): one page's text used to stand for the whole statement.
    assert extracted == "PAGE_1\nPAGE_2"


def test_extract_text_from_document_bytes_prefers_pdf_text_layer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        receipt_ocr,
        "_pdf_text_layer_pages",
        lambda _path: ["ABN AMRO\n29-04\n30-04\nSEPA\n2.500,00\n500,00"],
    )

    called = {"ocr": False}

    def _fake_ocr_pages(
        _path: Path, _page_numbers: list[int] | None = None
    ) -> receipt_ocr.OcrPages:
        called["ocr"] = True
        return receipt_ocr.OcrPages(reads={1: ["ocr-output"]}, past_cap=[])

    monkeypatch.setattr(receipt_ocr, "_ocr_pdf_pages", _fake_ocr_pages)

    extracted = receipt_ocr.extract_text_from_document_bytes(
        b"%PDF-1.7\n%fake",
        "application/pdf",
        "statement.pdf",
    )

    assert extracted == "ABN AMRO\n29-04\n30-04\nSEPA\n2.500,00\n500,00"
    assert called["ocr"] is False


def test_extract_text_from_document_bytes_returns_text_layer_if_ocr_runtime_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        receipt_ocr,
        "_pdf_text_layer_pages",
        lambda _path: ["ABN AMRO\n29-04\nSEPA\n500,00"],
    )
    monkeypatch.setattr(receipt_ocr, "_missing_runtime_binaries", lambda *_args, **_kwargs: ["tesseract"])

    extracted = receipt_ocr.extract_text_from_document_bytes(
        b"%PDF-1.7\n%fake",
        "application/pdf",
        "statement.pdf",
    )

    assert extracted == "ABN AMRO\n29-04\nSEPA\n500,00"


def _bars(tilt: float):
    """A white canvas with evenly-spaced horizontal black bars (stand-in text lines), tilted."""
    from PIL import Image, ImageDraw

    img = Image.new("L", (400, 400), color=255)
    draw = ImageDraw.Draw(img)
    for y in range(40, 400, 40):
        draw.rectangle([40, y, 360, y + 8], fill=0)
    return img.rotate(tilt, resample=Image.Resampling.BICUBIC, fillcolor=255)


def test_estimate_skew_angle_recovers_tilt() -> None:
    """A receipt photographed at a known tilt is straightened: the estimator returns the
    correcting angle (#123)."""
    tilted = _bars(-6).convert("L")
    angle = receipt_ocr._estimate_skew_angle(tilted)
    # The bars were tilted -6°, so straightening them needs ≈ +6°.
    assert 4 <= angle <= 8


def test_build_image_variants_adds_deskewed_variant_only_when_tilted() -> None:
    """A tilted image yields the extra deskewed pair; a straight one is left as-is."""
    straight = receipt_ocr._build_image_variants(_bars(0))
    tilted = receipt_ocr._build_image_variants(_bars(-6))
    try:
        assert len(tilted) == len(straight) + 2  # deskewed + its autocontrast
    finally:
        for v in (*straight, *tilted):
            v.close()
