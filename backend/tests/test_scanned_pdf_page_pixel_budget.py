"""A small PDF cannot make OCR draw a page of gigabytes.

OCR draws each page of a scanned PDF (a statement, or a receipt) with poppler at the statement
resolution, 200 dpi, and poppler draws the whole page at once. The page's size is the file's own
word: a PDF of 444 bytes whose one page is 9,000 points square was drawn as 25,000 x 25,000 pixels,
2.4 GB of memory and 15 seconds, and the 24-page cap counts pages, not pixels, so a file of 24 such
pages ran one after another. A page larger than the pixel budget is now drawn at the lower
resolution that fits it, an ordinary page at 200 dpi as before, and poppler has a time limit.

Poppler is stood in for, so the test reads the same on a box without it: its page sizes in the
words `pdfinfo` prints them, and a drawn page that is never looked at.
"""

from __future__ import annotations

import math
from pathlib import Path

import pdf2image
import pytest

from app.services import receipt_ocr

#: A4, a till receipt 8 cm wide and 2 m long, and the page of the 444-byte file.
A4 = (595.276, 841.89)
RECEIPT = (226.77, 5669.29)
HUGE = (9000, 9000)
#: The most pixels a page may be drawn at.
BUDGET = 40_000_000


class _Drawn:
    def close(self) -> None:
        return None


def _poppler(monkeypatch: pytest.MonkeyPatch, sizes: list[tuple[float, float]]) -> list[tuple]:
    """Poppler for a PDF of pages of `sizes`; what it was asked to draw, as (page, dpi, timeout)."""
    drawn: list[tuple] = []

    def _pdfinfo(_pdf_path: str, **_options: object) -> dict[str, object]:
        info: dict[str, object] = {"Pages": len(sizes)}
        for number, (width, height) in enumerate(sizes, start=1):
            info[f"Page {number:4d} size"] = f"{width:g} x {height:g} pts"
        return info

    def _rasterise(_pdf_path: str, *, first_page: int, dpi: int, **options: object) -> list[_Drawn]:
        drawn.append((first_page, dpi, options.get("timeout"), options.get("use_cropbox")))
        return [_Drawn()] if first_page <= len(sizes) else []

    monkeypatch.setattr(pdf2image, "pdfinfo_from_path", _pdfinfo)
    monkeypatch.setattr(pdf2image, "convert_from_path", _rasterise)
    monkeypatch.setattr(receipt_ocr, "_extract_statement_page_candidates", lambda _image: ["read"])
    return drawn


def _pixels(size: tuple[float, float], dpi: int) -> int:
    # Each side rounded up, as poppler draws it.
    return math.ceil(size[0] / 72 * dpi) * math.ceil(size[1] / 72 * dpi)


def test_a_page_of_9000_points_square_is_drawn_within_the_pixel_budget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drawn = _poppler(monkeypatch, [HUGE] * 3)
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    ocr = receipt_ocr._ocr_pdf_pages(pdf)

    assert [page for page, *_ in drawn] == [1, 2, 3]
    assert sorted(ocr.reads) == [1, 2, 3]
    for _, dpi, *_ in drawn:
        assert 0 < _pixels(HUGE, dpi) <= BUDGET, dpi


def test_an_ordinary_page_is_drawn_at_the_statement_resolution_beside_a_huge_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drawn = _poppler(monkeypatch, [A4, HUGE, RECEIPT])
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    receipt_ocr._ocr_pdf_pages(pdf)

    dpis = {page: dpi for page, dpi, *_ in drawn}
    assert dpis[1] == 200 and dpis[3] == 200
    assert _pixels(HUGE, dpis[2]) <= BUDGET


def test_the_scanned_pages_of_a_mixed_pdf_keep_the_budget_too(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drawn = _poppler(monkeypatch, [A4, HUGE, A4])
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    receipt_ocr._ocr_pdf_pages(pdf, [2, 3])

    assert [page for page, *_ in drawn] == [2, 3]
    assert _pixels(HUGE, drawn[0][1]) <= BUDGET and drawn[1][1] == 200


def test_poppler_has_a_time_limit_on_every_page(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    drawn = _poppler(monkeypatch, [A4, A4])
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    receipt_ocr._ocr_pdf_pages(pdf)

    assert drawn and all(timeout is not None and 0 < timeout <= 120 for _, _, timeout, _ in drawn)


def test_poppler_draws_the_box_pdfinfo_measured(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """pdfinfo's page size is the crop box, and pdftoppm draws the media box unless told: a page
    with a 100-point crop box on a 9,000-point media box measured small and was drawn 25,000 px."""
    drawn = _poppler(monkeypatch, [A4, A4])
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    receipt_ocr._ocr_pdf_pages(pdf)

    assert drawn and all(use_cropbox is True for *_, use_cropbox in drawn)


def test_a_page_no_resolution_fits_is_not_drawn(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A page of 1.8 million points square is 625 million pixels even at 1 dpi: it is not drawn."""
    drawn = _poppler(monkeypatch, [A4, (1_800_000, 1_800_000), A4])
    pdf = tmp_path / "scan.pdf"
    pdf.write_bytes(b"%PDF-1.4\n")

    receipt_ocr._ocr_pdf_pages(pdf)

    assert [page for page, *_ in drawn] == [1]
    assert all(_pixels(A4, dpi) <= BUDGET for _, dpi, *_ in drawn)
