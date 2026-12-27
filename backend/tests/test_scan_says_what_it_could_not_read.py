"""A scan says what it could not read, and a mixed PDF is read whole (#1644).

#1618 read a scanned statement on every page, and three things still left the review without a
word. A page OCR got no text from dropped out of the joined text; a scan of more than 24 pages was
cut at the cap; and a PDF with a text layer on some pages and scans on the others was read from its
text layer alone once that held two dates and two amounts, so its scanned pages were never read.
The preflight now carries `scan`: the pages without text, the pages past the cap, and whether the
header's totals could be checked. The dialog's half is in `import-transactions-dialog.test.tsx`.

The tools are stood in for, as in `test_scanned_statement_every_page.py`, so the tests read the same
on a box without them: pdftotext prints each page's text layer (nothing for a scanned page),
pdftoppm hands back a page whose width says which page it is, pdfinfo counts the pages, and
tesseract reads back the lines the test put on a page.
"""

from __future__ import annotations

import subprocess
from datetime import date, timedelta
from pathlib import Path

import pdf2image
import pytesseract
import pytest
from httpx import AsyncClient
from PIL import Image

from app.services import receipt_ocr
from tests.test_bank_importers import _ABN_TOTALS_HEADER, _ABN_TOTALS_ROWS, _ABN_TWO_LINE_HEADER

IBAN = "NL12ABNA0123456789"
#: The bytes do not matter: every tool that reads them is stood in for.
PDF = b"%PDF-1.7\n"
#: A page image is this wide plus its page number, so tesseract can tell which page it holds.
WIDTH = 600


def _day(page: int, n: int) -> date:
    """The n-th of a page's two bookings: a day apart from 1 January 2026, in page order."""
    return date(2026, 1, 1) + timedelta(days=2 * (page - 1) + n - 1)


def _page_lines(page: int) -> list[str]:
    """One page of an ABN AMRO statement: its head, then its two bookings."""
    if page == 1:
        head = ["ABN AMRO Rekeningafschrift", f"IBAN: {IBAN}"]
    else:
        head = [f"ABN AMRO Rekeningafschrift Blad {page}"]
    return head + [f"{_day(page, n):%d-%m-%Y} Shop {page} {100 + page},{n:02d} AF" for n in (1, 2)]


def _booked(pages: list[int]) -> list[str]:
    """The booking dates the preview lists for these pages, in page order."""
    return [_day(page, n).isoformat() for page in pages for n in (1, 2)]


def _stand_in(
    monkeypatch: pytest.MonkeyPatch, *, text_layer: list[str], scanned: dict[int, list[str]]
) -> list[int]:
    """Stand in for poppler and tesseract; returns the pages OCR asks pdftoppm for, in order.

    `text_layer` is what pdftotext prints for each page, and the PDF has that many pages. `scanned`
    holds the lines tesseract reads off a page; a page it does not hold gives no text.
    """
    asked: list[int] = []

    def _rasterise(_pdf_path: str, *, first_page: int, **_options: object) -> list[Image.Image]:
        asked.append(first_page)
        if first_page > len(text_layer):
            return []  # pdf2image's answer past the last page
        return [Image.new("L", (WIDTH + first_page, 40), color=255)]

    def _tesseract(image: Image.Image, config: str = "", **_options: object) -> str:
        return "\n".join(scanned.get(image.width - WIDTH, []))

    monkeypatch.setattr(receipt_ocr, "_pdf_text_layer_pages", lambda _path: text_layer)
    monkeypatch.setattr(pdf2image, "convert_from_path", _rasterise)
    def _pdfinfo(_pdf_path: str, **_options: object) -> dict[str, object]:
        # pdfinfo's count, and each page's size in its own words: A4, drawn at 200 dpi.
        info: dict[str, object] = {"Pages": len(text_layer)}
        for number in range(1, len(text_layer) + 1):
            info[f"Page {number:4d} size"] = "595.276 x 841.89 pts (A4)"
        return info

    monkeypatch.setattr(pdf2image, "pdfinfo_from_path", _pdfinfo)
    monkeypatch.setattr(pytesseract, "image_to_string", _tesseract)
    return asked


async def _preflight(client: AsyncClient) -> dict:
    response = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("scan.pdf", PDF, "application/pdf")},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_a_page_that_gave_no_text_is_named(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three scanned pages, and the second gives OCR no text. It dropped out of the joined text,
    and the review counted rows, never pages: nothing said page 2 was missing."""
    asked = _stand_in(
        monkeypatch, text_layer=["", "", ""], scanned={1: _page_lines(1), 3: _page_lines(3)}
    )

    body = await _preflight(client)

    assert body["scan"] == {"pages_without_text": [2], "pages_past_cap": [], "totals_checked": False}
    assert [row["booking_date"] for row in body["rows"]] == _booked([1, 3])
    assert asked == [1, 2, 3]  # every page, and no ask past the last one pdfinfo names


async def test_a_scan_past_the_cap_names_the_pages_it_did_not_read(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Twenty-five scanned pages: OCR reads 24 of them, and the 25th was cut without a word."""
    pages = list(range(1, 26))
    asked = _stand_in(
        monkeypatch, text_layer=[""] * 25, scanned={page: _page_lines(page) for page in pages}
    )

    body = await _preflight(client)

    assert body["scan"]["pages_past_cap"] == [25]
    assert body["scan"]["pages_without_text"] == []
    assert [row["booking_date"] for row in body["rows"]] == _booked(pages[:24])
    # The 25th page was never rendered: the cap still bounds the work, and the review says so.
    assert asked == pages[:24]


async def test_the_scanned_page_of_a_mixed_pdf_is_read(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Page 1 has a text layer and page 2 is a scan. The text layer held two dates and two amounts,
    stood for the whole file, and page 2's bookings never reached the review."""
    asked = _stand_in(
        monkeypatch, text_layer=["\n".join(_page_lines(1)) + "\n", ""], scanned={2: _page_lines(2)}
    )

    body = await _preflight(client)

    assert [row["booking_date"] for row in body["rows"]] == _booked([1, 2])
    # Only the scanned page went to OCR; the other was read from its text layer.
    assert asked == [2]
    assert body["scan"] == {"pages_without_text": [], "pages_past_cap": [], "totals_checked": False}


async def test_a_scan_whose_header_totals_were_read_says_they_were_checked(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other side of `totals_checked`: OCR read the header's four totals, the rows were checked
    against them, and the dialog has nothing to add to what `totals` says."""
    statement = _ABN_TWO_LINE_HEADER + _ABN_TOTALS_HEADER + _ABN_TOTALS_ROWS
    _stand_in(monkeypatch, text_layer=[""], scanned={1: statement.splitlines()})

    body = await _preflight(client)

    assert body["totals"]["adds_up"] is True
    assert body["scan"] == {"pages_without_text": [], "pages_past_cap": [], "totals_checked": True}


def _pdftotext_prints(monkeypatch: pytest.MonkeyPatch, printed: str) -> None:
    """pdftotext, stood in for at the process: it prints `printed` for any file."""
    monkeypatch.setattr(receipt_ocr.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        receipt_ocr.subprocess,
        "run",
        lambda command, **_options: subprocess.CompletedProcess(command, 0, printed, ""),
    )


def test_the_text_layer_is_read_page_by_page(monkeypatch: pytest.MonkeyPatch) -> None:
    """pdftotext ends every page with a form feed, a scanned page's too, so a scanned first page is
    the blank page ahead of the others. The whole text stripped, as it was read before, lost it."""
    _pdftotext_prints(monkeypatch, "\fpage two\n\f\f")

    assert receipt_ocr._pdf_text_layer_pages(Path("mixed.pdf")) == ["", "page two\n", ""]


def test_a_text_layer_on_every_page_is_read_as_before(monkeypatch: pytest.MonkeyPatch) -> None:
    """A PDF with a text layer on every page goes nowhere near OCR, and the parser gets pdftotext's
    text as it always did: stripped, with its page breaks in it, and no scan to speak of."""
    printed = "  " + "\n".join(_page_lines(1)) + "\n\f" + "\n".join(_page_lines(2)) + "\n\f"
    _pdftotext_prints(monkeypatch, printed)
    ocr_runs: list[object] = []
    monkeypatch.setattr(receipt_ocr, "_ocr_pdf_pages", lambda *args: ocr_runs.append(args))

    text = receipt_ocr.extract_text_from_document_bytes(PDF, "application/pdf", "statement.pdf")

    assert text == printed.strip()
    assert type(text) is str
    assert ocr_runs == []
