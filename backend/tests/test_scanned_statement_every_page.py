"""A scanned statement is imported from every page, in page order (#1618).

A PDF without a usable text layer goes through OCR a page at a time. The loop stopped at the first
page whose best read held eight dates and eight amounts, which any full page of a statement does,
and the parser got the best read of ONE page. Three scanned pages of ten bookings imported the ten
of the first, and three short pages the rows of one of them, without a word.

The scan is made here: three pages drawn with Pillow and saved as a PDF of images, with no text
layer. The two host tools are stood in for, so the test reads the same on a box without them:
poppler hands back the page the test drew, and tesseract reads back the lines drawn on it, which it
knows by the page's size.
"""

from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import pdf2image
import pytesseract
import pytest
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

IBAN = "NL12ABNA0123456789"
PAGES = 3
# Grey paper and dark-grey ink, as a scanner delivers them. OCR reads each page twice, as it is and
# stretched to full contrast, and these colours make those two different images.
PAPER, INK = 200, 60


def _page_lines(page: int, rows: int) -> list[str]:
    """One page of an ABN AMRO statement: its head, then `rows` bookings dated in page order."""
    if page == 1:
        head = ["ABN AMRO Rekeningafschrift", f"IBAN: {IBAN}"]
    else:
        head = [f"ABN AMRO Rekeningafschrift Blad {page}"]
    first = (page - 1) * rows
    bookings = [
        f"{first + n:02d}-03-2026 Shop {first + n} {page}{n:02d},00 AF" for n in range(1, rows + 1)
    ]
    return head + bookings


def _scanned_statement(
    rows: int, monkeypatch: pytest.MonkeyPatch
) -> tuple[bytes, list[int], list[bool]]:
    """The scan the reader uploads, the pages OCR asks poppler for in the order it asks, and for
    each read tesseract is asked for, whether it was of the stretched copy."""
    drawn: dict[tuple[int, int], list[str]] = {}
    images: list[Image.Image] = []
    for page in range(1, PAGES + 1):
        lines = _page_lines(page, rows)
        # Each page a pixel wider than the one before: its size says which page tesseract holds.
        image = Image.new("L", (620 + page, 40 + 20 * len(lines)), color=PAPER)
        draw = ImageDraw.Draw(image)
        for number, line in enumerate(lines):
            draw.text((20, 20 + 20 * number), line, fill=INK)
        drawn[image.size] = lines
        images.append(image)
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:])
    scan = buffer.getvalue()

    asked: list[int] = []
    read_stretched: list[bool] = []

    def _rasterise(pdf_path: str, *, first_page: int, **_options: object) -> list[Image.Image]:
        # Poppler, stood in for: the uploaded file's page as the test drew it, and no page past
        # the last one, which is how pdf2image answers.
        asked.append(first_page)
        if Path(pdf_path).read_bytes() != scan or first_page > len(images):
            return []
        return [images[first_page - 1].copy()]

    def _tesseract(image: Image.Image, config: str = "", **_options: object) -> str:
        # Tesseract, stood in for: the lines drawn on the page. The stretched copy reads one line
        # short, so a page's best read can be told from its two reads joined, which would list its
        # rows twice. It is known by its darkest pixel, darker than the ink drawn: its lightest is
        # 254 in Pillow 12, not 255, so the top of the range tells nothing.
        stretched = image.getextrema()[0] < INK
        read_stretched.append(stretched)
        lines = drawn[image.size]
        return "\n".join(lines[:-1] if stretched else lines)

    def _pdfinfo(_pdf_path: str, **_options: object) -> dict[str, object]:
        # Poppler's page count and sizes, stood in for too: each page as drawn, at 72 dpi.
        info: dict[str, object] = {"Pages": len(images)}
        for number, image in enumerate(images, start=1):
            info[f"Page {number:4d} size"] = f"{image.width} x {image.height} pts"
        return info

    monkeypatch.setattr(pdf2image, "convert_from_path", _rasterise)
    monkeypatch.setattr(pdf2image, "pdfinfo_from_path", _pdfinfo)
    monkeypatch.setattr(pytesseract, "image_to_string", _tesseract)
    return scan, asked, read_stretched


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows",
    [
        pytest.param(10, id="full-pages"),  # the first page alone passed the old early exit
        pytest.param(3, id="short-pages"),  # every page was read, and the best one was kept
    ],
)
async def test_every_page_of_a_scanned_statement_is_imported(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    rows: int,
) -> None:
    """#1618's acceptance: a scanned statement of three pages gives the rows of all three, in page
    order, and the commit imports every one. Before: 10 rows of 30, and 3 of 9."""
    scan, asked, read_stretched = _scanned_statement(rows, monkeypatch)
    db_session.add(
        Account(
            id="acc_scan",
            iban=IBAN,
            name="Scanned statement",
            balance=0.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="checking",
        )
    )
    await db_session.commit()
    days = [date(2026, 3, day) for day in range(1, PAGES * rows + 1)]

    preflight = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        files={"file": ("scan.pdf", scan, "application/pdf")},
    )
    assert preflight.status_code == 200, preflight.text
    body = preflight.json()
    assert body["account_resolution"]["matched_account_id"] == "acc_scan"
    assert body["total_rows"] == PAGES * rows
    assert [row["booking_date"] for row in body["rows"]] == [day.isoformat() for day in days]
    assert [row["amount"] for row in body["rows"]] == pytest.approx(
        [-(100 * page + n) for page in range(1, PAGES + 1) for n in range(1, rows + 1)]
    )
    # Every page went to OCR, in page order, and none past the last page pdfinfo names.
    assert asked == [1, 2, 3]
    # Each page was read twice, as drawn and stretched, and the stand-in told the two apart: had it
    # not, the two reads would be one text and joining them would go unnoticed.
    assert read_stretched == [False, True] * PAGES

    commit = await client.post(
        "/api/v1/transactions/import/bank/commit",
        data={
            "target_account_id": "acc_scan",
            "selected_tokens_json": json.dumps([row["import_token"] for row in body["rows"]]),
        },
        files={"file": ("scan.pdf", scan, "application/pdf")},
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["imported"] == PAGES * rows
    stored = (
        await db_session.execute(
            select(Transaction.booking_date).where(Transaction.account_id == "acc_scan")
        )
    ).scalars().all()
    assert sorted(stored) == days
