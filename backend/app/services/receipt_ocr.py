from __future__ import annotations

import asyncio
import logging
import math
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import BASE_DIR
from app.core.database import AsyncSessionLocal
from app.core.money import to_float_for_unconverted
from app.core.timezone import today_local
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.schemas.money import Score
from app.services.receipt_parser import ReceiptParseResult, parse_receipt_text
from app.services.statement_text import decode_statement
from app.services.transaction_search import amount_within

# PIL, pytesseract (which loads numpy), pdf2image and numpy are imported where a scan is read, not
# at every start: the start's own OCR backfill usually has nothing to read (#2291).
if TYPE_CHECKING:
    from PIL import Image

logger = logging.getLogger(__name__)

# THE BAND'S EDGE IS INSIDE IT (#1737): a receipt exactly two cents off its payment matches. The
# band is read on the twin at each currency's decimals (#1852), so the edge is exact and needs no
# float margin.
_AMOUNT_TOLERANCE = Decimal("0.02")
_OCR_PSM_CONFIGS = ("--psm 6", "--psm 11", "--psm 4")
_TESSERACT_TIMEOUT_S = 30
_BINARY_THRESHOLDS = (165, 190)
_BACKFILL_LOCK = asyncio.Lock()
# Bank statement pages are uniform A4 columnar text from a scanner or print-to-PDF.
# PSM 6 (single uniform block) is optimal; the photo-receipt variants are wasteful.
_STATEMENT_OCR_DPI = 200
_STATEMENT_OCR_PSM = "--psm 6"
_STATEMENT_DATE_RE = re.compile(
    r"\b(?:\d{1,2}[-/]\d{1,2}(?:[-/](?:\d{2}|\d{4}))?|\d{4}-\d{2}-\d{2})\b"
    # A card statement's "12 aug." (#1552): a day and a Dutch month abbreviation, so an ICS
    # statement's dates count and its good text layer is not taken for a weak one.
    r"|\b\d{1,2}\s(?:jan|feb|mrt|apr|mei|jun|jul|aug|sep|sept|okt|nov|dec)\b",
    re.IGNORECASE,
)
_STATEMENT_AMOUNT_RE = re.compile(r"\b[+-]?\d+(?:[.,]\d{2})\b")
_BANK_PDF_MAX_PAGES = 24
# THE PAGE IS THE FILE'S OWN WORD, AND POPPLER DRAWS IT WHOLE: one page 9,000 points square, in a
# PDF of 444 bytes, was 25,000 x 25,000 pixels at the statement resolution, 2.4 GB and 15 seconds,
# and the page cap above counts pages, not pixels. A page past this budget is drawn at the lower
# resolution that fits it; A4 at 200 dpi is 3.9 million pixels, a 2 m till receipt 9.9 million.
_PDF_PAGE_MAX_PIXELS = 40_000_000
# A RECEIPT IMAGE IS MEASURED BEFORE IT IS DECODED (#2832, A2-3): Pillow only warns between about
# 89 and 179 million pixels, and the variants below hold up to seven full-size copies, each read
# three times. The image's header names its size; past this budget the image is refused unread and
# its OCR marked failed. Phone photos reach about 50 million pixels.
_IMAGE_MAX_PIXELS = 64_000_000
# How long poppler may take to name the page sizes, or to draw one page.
_POPPLER_TIMEOUT_S = 60
_PDFINFO_PAGE_SIZE = re.compile(r"Page\s+(\d+) size")
_PDFINFO_POINTS = re.compile(r"(\d+(?:\.\d+)?(?:e[+-]?\d+)?) x (\d+(?:\.\d+)?(?:e[+-]?\d+)?) pts")
_STATEMENT_TEXT_SCORE_THRESHOLD = (2, 2)


class ImageTooLarge(ValueError):
    """A receipt image past `_IMAGE_MAX_PIXELS`, refused before it is decoded (#2832)."""


def _classify_ocr_error(exc: Exception) -> str:
    import pytesseract
    from pdf2image.exceptions import PDFInfoNotInstalledError, PDFPageCountError, PDFSyntaxError

    if isinstance(exc, pytesseract.TesseractNotFoundError):
        return "missing_tesseract"
    if isinstance(exc, pytesseract.TesseractError):
        return "tesseract_error"
    if isinstance(exc, (PDFInfoNotInstalledError, PDFPageCountError, PDFSyntaxError)):
        return "pdf_runtime_error"
    if isinstance(exc, ImageTooLarge):
        return "image_too_large"
    if isinstance(exc, (OSError, subprocess.SubprocessError, RuntimeError, ValueError)):
        return "ocr_runtime_error"
    return "unexpected_ocr_error"


def _probe_binary(binary: str, version_args: list[str]) -> dict[str, str | bool | None]:
    path = shutil.which(binary)
    if path is None:
        return {
            "available": False,
            "path": None,
            "version": None,
            "error": "binary not found on PATH",
        }

    try:
        proc = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
            [binary, *version_args],
            capture_output=True,
            text=True,
            timeout=4,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {
            "available": False,
            "path": path,
            "version": None,
            "error": str(exc),
        }
    except Exception as exc:  # noqa: BLE001 — the probe reports OCR unavailable, with the error
        return {
            "available": False,
            "path": path,
            "version": None,
            "error": str(exc),
        }

    output = (proc.stdout or proc.stderr or "").splitlines()
    version = output[0].strip() if output else None
    if proc.returncode != 0 and not version:
        return {
            "available": False,
            "path": path,
            "version": None,
            "error": f"version probe exited with code {proc.returncode}",
        }

    return {
        "available": True,
        "path": path,
        "version": version,
        "error": None,
    }


def get_ocr_runtime_health() -> dict[str, object]:
    """Return host OCR runtime status for tesseract and pdftoppm."""
    checks = {
        "tesseract": _probe_binary("tesseract", ["--version"]),
        "pdftoppm": _probe_binary("pdftoppm", ["-v"]),
    }
    missing = [name for name, status in checks.items() if status.get("available") is not True]
    return {
        "ready": len(missing) == 0,
        "missing": missing,
        "checks": checks,
        "recommended_install_command": "make setup-system-deps",
    }


def _absolute_attachment_path(storage_path: str) -> Path:
    candidate = Path(storage_path)
    if candidate.is_absolute():
        return candidate
    return BASE_DIR / candidate


def _required_runtime_binaries(file_path: Path, content_type: str) -> list[str]:
    required = ["tesseract"]
    if content_type == "application/pdf" or file_path.suffix.lower() == ".pdf":
        required.append("pdftoppm")
    return required


def _missing_runtime_binaries(file_path: Path, content_type: str) -> list[str]:
    missing: list[str] = []
    for binary in _required_runtime_binaries(file_path, content_type):
        if shutil.which(binary) is None:
            missing.append(binary)
    return missing


def _dedupe_text_candidates(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for text in items:
        stripped = text.strip()
        if not stripped or stripped in seen:
            continue
        seen.add(stripped)
        unique.append(stripped)
    return unique


_DESKEW_MAX_ANGLE = 8  # a hand-photographed receipt rarely tilts more than this
_DESKEW_SEARCH_WIDTH = 800  # downscale for the (OCR-free) angle search — speed, not accuracy


def _estimate_skew_angle(gray: Image.Image) -> float:
    """Estimate text-line skew via projection-profile variance: the rotation whose per-row ink
    profile changes most sharply has text rows best aligned to the horizontal. OCR-free and fast."""
    import numpy as np
    from PIL import Image

    small = gray
    if small.width > _DESKEW_SEARCH_WIDTH:
        ratio = _DESKEW_SEARCH_WIDTH / small.width
        small = small.resize((_DESKEW_SEARCH_WIDTH, max(1, round(small.height * ratio))))
    best_angle, best_score = 0.0, -1.0
    for angle in range(-_DESKEW_MAX_ANGLE, _DESKEW_MAX_ANGLE + 1):
        rotated = np.asarray(small.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=255))
        ink = (rotated < 128).sum(axis=1).astype(np.float64)  # dark pixels per row
        score = np.diff(ink).var()  # sharp row-to-row change ⇒ well-aligned text lines
        if score > best_score:
            best_score, best_angle = float(score), float(angle)
    return best_angle


def _deskew(gray: Image.Image) -> Image.Image | None:
    """Return a straightened copy when a meaningful skew is detected, else None."""
    from PIL import Image

    angle = _estimate_skew_angle(gray)
    if abs(angle) < 1:
        return None
    return gray.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255, expand=True)


def _build_image_variants(image: Image.Image) -> list[Image.Image]:
    from PIL import ImageOps

    base = ImageOps.exif_transpose(image).convert("L")
    variants: list[Image.Image] = [base, ImageOps.autocontrast(base)]

    # Straighten a tilted photo so tesseract's line detection isn't fighting the skew. Additive:
    # the deskewed image is one more OCR candidate and the best-scoring read wins, so it can only
    # help — and it is skipped entirely when the receipt is already square.
    deskewed = _deskew(base)
    if deskewed is not None:
        variants.append(deskewed)
        variants.append(ImageOps.autocontrast(deskewed))

    for threshold in _BINARY_THRESHOLDS:
        variants.append(base.point(lambda px, t=threshold: 255 if px > t else 0))

    return variants


def _tesseract_read(variant: Image.Image, config: str) -> str:
    import pytesseract

    try:
        return pytesseract.image_to_string(variant, config=config, timeout=_TESSERACT_TIMEOUT_S)
    except RuntimeError as exc:
        if str(exc) != "Tesseract process timeout":
            raise
        logger.warning("ocr: a Tesseract read ran past %ss and was stopped", _TESSERACT_TIMEOUT_S)
        return ""


def _extract_text_candidates_from_pil(image: Image.Image) -> list[str]:
    variants = _build_image_variants(image)
    texts: list[str] = []
    try:
        for variant in variants:
            for config in _OCR_PSM_CONFIGS:
                text = _tesseract_read(variant, config)
                if text.strip():
                    texts.append(text)
    finally:
        for variant in variants:
            variant.close()

    return _dedupe_text_candidates(texts)


def _extract_text_candidates_from_image(file_path: Path) -> list[str]:
    from PIL import Image

    # `open` reads the header alone: the size is known here, and nothing is decoded yet.
    with Image.open(file_path) as image:
        width, height = image.size
        if width * height > _IMAGE_MAX_PIXELS:
            raise ImageTooLarge(
                f"Image of {width} x {height} pixels is past the OCR budget of {_IMAGE_MAX_PIXELS}."
            )
        return _extract_text_candidates_from_pil(image)


def _extract_statement_page_candidates(image: Image.Image) -> list[str]:
    """Optimised OCR for a single bank statement page.

    Bank statements are uniform, high-contrast A4 columnar text — very different
    from receipt photos.  We only need two image variants (base greyscale and
    autocontrast) with PSM 6 (single uniform block), cutting Tesseract calls
    from 12 (4 variants × 3 PSMs) down to 2 per page.
    """
    from PIL import ImageOps

    base = ImageOps.exif_transpose(image).convert("L")
    variants = [base, ImageOps.autocontrast(base)]
    texts: list[str] = []
    try:
        for variant in variants:
            text = _tesseract_read(variant, _STATEMENT_OCR_PSM)
            if text.strip():
                texts.append(text)
    finally:
        for variant in variants:
            variant.close()
    return _dedupe_text_candidates(texts)


@dataclass(slots=True)
class OcrPages:
    """What OCR read from a PDF, page by page (#1644)."""

    #: Each page OCR read, by its number from 1, in page order: its reads, none where the page
    #: gave no text.
    reads: dict[int, list[str]]
    #: The pages past the cap, which OCR did not read.
    past_cap: list[int]


def _drawn_pixels(width: Fraction, height: Fraction, dpi: int) -> int:
    """The pixels poppler draws a page of `width` x `height` points at `dpi`: each side rounded up.
    Exact: a side that comes to a whole pixel is that pixel, not one more for a binary fraction."""
    return math.ceil(width * dpi / 72) * math.ceil(height * dpi / 72)


def _page_resolutions(file_path: Path, last_page: int) -> dict[int, int] | None:
    """The resolution each page up to `last_page` is drawn at: the statement's, or the lower one
    that keeps the page within the pixel budget. None where poppler is not installed (nothing is
    drawn then either: pdf2image asks pdfinfo first); a page poppler names no size for, or one no
    resolution fits, is not in the answer. pdfinfo's size is the page's crop box, so the crop box
    is what `_ocr_pdf_pages` draws: a small crop box on a huge media box measured as small and was
    drawn huge."""
    from pdf2image import pdfinfo_from_path
    from pdf2image.exceptions import PDFInfoNotInstalledError

    try:
        info = pdfinfo_from_path(
            str(file_path), first_page=1, last_page=last_page, timeout=_POPPLER_TIMEOUT_S
        )
    except PDFInfoNotInstalledError:
        return None
    resolutions: dict[int, int] = {}
    for key, value in info.items():
        page = _PDFINFO_PAGE_SIZE.fullmatch(key.strip())
        points = _PDFINFO_POINTS.match(str(value))
        if page is None or points is None:
            continue
        width, height = Fraction(points[1]), Fraction(points[2])
        dpi = _STATEMENT_OCR_DPI
        pixels = _drawn_pixels(width, height, dpi)
        if pixels > _PDF_PAGE_MAX_PIXELS:
            dpi = math.floor(dpi * math.sqrt(_PDF_PAGE_MAX_PIXELS / pixels))
            # Poppler rounds each side up, so the estimate is checked, and lowered where it is over.
            while dpi > 0 and _drawn_pixels(width, height, dpi) > _PDF_PAGE_MAX_PIXELS:
                dpi -= 1
        if dpi > 0:
            # A page too large for the budget even at 1 dpi is not drawn at all.
            resolutions[int(page[1])] = dpi
    return resolutions


def _ocr_pdf_pages(file_path: Path, page_numbers: list[int] | None = None) -> OcrPages:
    """OCR a PDF page by page, up to the cap: every page's reads, kept per page, in page order.

    Every page (#1618), not up to the first page whose best read holds eight dates and eight
    amounts, which any full page of a statement does. `page_numbers` reads only those pages, a mixed
    PDF's scanned ones, and the pages past the cap are named (#1644).
    """
    from pdf2image import convert_from_path, pdfinfo_from_path

    reads: dict[int, list[str]] = {}
    # For bank statements we need full-document extraction; cap pages for memory safety.
    wanted = (
        range(1, _BANK_PDF_MAX_PAGES + 1)
        if page_numbers is None
        else page_numbers[:_BANK_PDF_MAX_PAGES]
    )
    resolutions = _page_resolutions(file_path, max(wanted)) if wanted else {}
    for page_number in wanted:
        dpi = _STATEMENT_OCR_DPI if resolutions is None else resolutions.get(page_number)
        if dpi is None:
            # Past the last page, a page without a size, or one too large: none is drawn.
            break
        pages = convert_from_path(
            str(file_path),
            dpi=dpi,
            first_page=page_number,
            last_page=page_number,
            fmt="png",
            single_file=True,
            thread_count=1,
            use_cropbox=True,
            timeout=_POPPLER_TIMEOUT_S,
        )
        if not pages:
            break

        try:
            reads[page_number] = _extract_statement_page_candidates(pages[0])
        finally:
            for page in pages:
                page.close()

    if page_numbers is not None:
        past_cap = page_numbers[_BANK_PDF_MAX_PAGES:]
    elif len(reads) == _BANK_PDF_MAX_PAGES:
        # The loop stopped at the cap: the page count says what it left unread (#1644).
        page_count = int(pdfinfo_from_path(str(file_path), timeout=_POPPLER_TIMEOUT_S)["Pages"])
        past_cap = list(range(_BANK_PDF_MAX_PAGES + 1, page_count + 1))
    else:
        past_cap = []
    return OcrPages(reads=reads, past_cap=past_cap)


def _extract_text_candidates_from_pdf(file_path: Path) -> list[str]:
    return _dedupe_text_candidates(
        [text for reads in _ocr_pdf_pages(file_path).reads.values() for text in reads]
    )


def _pdf_text_layer_pages(file_path: Path) -> list[str] | None:
    """The PDF's text layer page by page, in page order; a page without one is blank (#1644).

    pdftotext ends every page with a form feed, a scanned page's too, so the pages are what lies
    between them; the whole text stripped would lose a scanned first page.
    """
    if shutil.which("pdftotext") is None:
        return None

    try:
        proc = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
            ["pdftotext", "-layout", str(file_path), "-"],  # noqa: S607 — subprocess: list-form, no shell, controlled PATH
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    if proc.returncode != 0:
        return None

    return (proc.stdout or "").removesuffix("\f").split("\f")


def _extract_text_candidates_blocking(file_path: Path, content_type: str) -> list[str]:
    if content_type == "application/pdf" or file_path.suffix.lower() == ".pdf":
        return _extract_text_candidates_from_pdf(file_path)
    return _extract_text_candidates_from_image(file_path)


def _looks_like_pdf(content: bytes, content_type: str | None, filename: str | None) -> bool:
    if content_type and content_type.lower() == "application/pdf":
        return True
    if filename and filename.lower().endswith(".pdf"):
        return True
    return content.startswith(b"%PDF-")


def _score_statement_candidate(text: str) -> tuple[int, int, int]:
    return (
        len(_STATEMENT_DATE_RE.findall(text)),
        len(_STATEMENT_AMOUNT_RE.findall(text)),
        len(text),
    )


class ScannedText(str):
    """Text OCR read from a PDF, and the pages it could not give (#1644).

    A str, so the parser reads it as any other text. The preflight reads the two lists beside it and
    the import dialog says them, so no page drops out of the review without a word.
    """

    #: Pages OCR read and got no text from, numbered from 1.
    pages_without_text: list[int]
    #: Pages past the OCR cap, which were not read, numbered from 1.
    pages_past_cap: list[int]

    def __new__(
        cls, text: str, *, pages_without_text: list[int], pages_past_cap: list[int]
    ) -> ScannedText:
        scanned = super().__new__(cls, text)
        scanned.pages_without_text = pages_without_text
        scanned.pages_past_cap = pages_past_cap
        return scanned


def _read_scanned_pages(path: Path, layer_pages: list[str], scanned: list[int]) -> ScannedText:
    """A mixed PDF (#1644): its text layer, with each scanned page's best OCR read in its place."""
    try:
        ocr = _ocr_pdf_pages(path, scanned)
    except Exception as exc:  # noqa: BLE001 — the text layer still answers, and the pages OCR could not read are named
        logger.warning("OCR pass over the scanned pages of a PDF failed: %s", exc)
        ocr = OcrPages(reads={}, past_cap=scanned[_BANK_PDF_MAX_PAGES:])
    # A read ends its page with a line break, as pdftotext's pages end: its last line must not run
    # into the first line of the next page.
    pages = [
        max(ocr.reads[number], key=_score_statement_candidate) + "\n"
        if ocr.reads.get(number)
        else page
        for number, page in enumerate(layer_pages, start=1)
    ]
    return ScannedText(
        "\f".join(pages).strip(),
        pages_without_text=[n for n in scanned if n not in ocr.past_cap and not ocr.reads.get(n)],
        pages_past_cap=ocr.past_cap,
    )


def extract_text_from_document_bytes(
    content: bytes,
    content_type: str | None = None,
    filename: str | None = None,
) -> str:
    """Extract plain text from uploaded content.

    - Non-PDF files are decoded as UTF-8 text.
    - PDF files are read from their text layer, and OCR'ed where it has none: every page of a
      scan, the scanned pages of a mixed PDF (#1644). Text OCR read is a `ScannedText`.
    """
    if not content:
        return ""

    if not _looks_like_pdf(content, content_type, filename):
        return decode_statement(content)

    with tempfile.TemporaryDirectory(prefix="balance-bank-ocr-") as tmpdir:
        base_name = Path(filename or "statement.pdf").name or "statement.pdf"
        path = Path(tmpdir) / base_name
        if path.suffix.lower() != ".pdf":
            path = path.with_suffix(".pdf")
        path.write_bytes(content)

        layer_pages = _pdf_text_layer_pages(path) or []
        text_layer = "\f".join(layer_pages).strip()
        if text_layer:
            date_hits, amount_hits, _ = _score_statement_candidate(text_layer)
            if (
                date_hits >= _STATEMENT_TEXT_SCORE_THRESHOLD[0]
                and amount_hits >= _STATEMENT_TEXT_SCORE_THRESHOLD[1]
            ):
                # A MIXED PDF (#1644): a page without a text layer is a scanned one, and OCR reads
                # it in its place. The text layer stood for the whole file once it held two dates
                # and two amounts, and the scanned pages were never read.
                scanned = [n for n, page in enumerate(layer_pages, start=1) if not page.strip()]
                if not scanned:
                    return text_layer
                return _read_scanned_pages(path, layer_pages, scanned)

        try:
            ocr = _ocr_pdf_pages(path)
        except Exception as exc:  # noqa: BLE001 — the text layer or the runtime check below still answers; the reason must not vanish with it
            logger.warning("OCR pass over a PDF failed, falling back to its text layer: %s", exc)
            ocr = OcrPages(reads={}, past_cap=[])

        # EVERY PAGE, IN PAGE ORDER (#1618): each page's best read, joined. A page that gave no
        # text is named beside the text (#1644).
        ocr_text = "\n".join(
            max(reads, key=_score_statement_candidate) for reads in ocr.reads.values() if reads
        ).strip()

        if not ocr_text:
            if text_layer:
                return text_layer

            missing_runtime = _missing_runtime_binaries(path, "application/pdf")
            if missing_runtime:
                raise RuntimeError(
                    "Missing OCR runtime dependencies for PDF import: "
                    + ", ".join(sorted(missing_runtime))
                )
            raise ValueError("No text could be extracted from the PDF.")

    # A weak text layer still wins a tie with what OCR read.
    if text_layer and _score_statement_candidate(text_layer) >= _score_statement_candidate(ocr_text):
        return text_layer
    return ScannedText(
        ocr_text,
        pages_without_text=[n for n, reads in ocr.reads.items() if not reads],
        pages_past_cap=ocr.past_cap,
    )


def _score_parsed_candidate(text: str, parsed: ReceiptParseResult) -> float:
    score = 0.0
    if parsed.amount is not None:
        score += 100.0
    if parsed.date is not None:
        score += 40.0

    score += min(len(parsed.amount_candidates), 5) * 5.0
    score += min(len(parsed.date_candidates), 3) * 3.0
    score += min(len(text), 400) / 40.0
    return score


def _pick_best_parse_result(text_candidates: list[str]) -> tuple[str, ReceiptParseResult] | None:
    candidates = _dedupe_text_candidates(text_candidates)
    if not candidates:
        return None

    if len(candidates) > 1:
        candidates.append("\n".join(candidates[:3]))

    best: tuple[Score, str, ReceiptParseResult] | None = None
    for text in candidates:
        parsed = parse_receipt_text(text)
        score = _score_parsed_candidate(text, parsed)
        if best is None or score > best[0]:
            best = (score, text, parsed)

    if best is None:
        return None
    return best[1], best[2]


def _serialize_amount_debug_candidates(parsed: ReceiptParseResult) -> list[dict[str, float | int | bool]]:
    return [
        {
            "amount": to_float_for_unconverted(candidate.amount),
            "score": candidate.score,
            "has_decimals": candidate.has_decimals,
            "has_currency": candidate.has_currency,
            "line_has_total_keyword": candidate.line_has_total_keyword,
        }
        for candidate in parsed.amount_ranked_candidates[:5]
    ]


async def _find_auto_match_transaction(
    *,
    amount: Decimal | None,
    receipt_date: date | None,
    session: AsyncSession,
    currency: str | None = None,
) -> Transaction | None:
    if amount is None:
        return None

    q = (
        select(Transaction)
        .where(
            Transaction.is_internal_transfer.is_(False),
            Transaction.duplicate_of_id.is_(None),
            # A receipt is a payment: the row it belongs to took money OUT (#1577). A refund or a
            # salary of the same figure is not what it paid for.
            Transaction.amount_minor < 0,
            amount_within(
                -(amount.copy_abs() + _AMOUNT_TOLERANCE), -(amount.copy_abs() - _AMOUNT_TOLERANCE)
            ),
        )
    )
    if currency is not None:
        # The same figure in another currency is not the same money (#1344); a receipt that shows
        # no currency, or two, is compared as before (#1577).
        q = q.where(func.upper(func.coalesce(Transaction.currency, "EUR")) == currency)

    if receipt_date is not None:
        q = q.where(
            Transaction.booking_date >= receipt_date - timedelta(days=3),
            Transaction.booking_date <= receipt_date + timedelta(days=3),
        )
    else:
        q = q.where(Transaction.booking_date >= today_local() - timedelta(days=120))

    candidates = (
        await session.execute(
            q.order_by(Transaction.booking_date.desc(), Transaction.id.desc()).limit(25)
        )
    ).scalars().all()

    if not candidates:
        return None

    if receipt_date is not None:
        exact_day = [txn for txn in candidates if txn.booking_date == receipt_date]
        if len(exact_day) == 1:
            return exact_day[0]

    if len(candidates) == 1:
        return candidates[0]

    return None


async def process_attachment_ocr(attachment_id: int) -> None:
    """Background OCR task for one attachment.

    Reads the local file, runs Tesseract OCR, parses amount/date and attempts an
    automatic match against recent transactions.
    """
    try:
        async with AsyncSessionLocal() as session:
            attachment = await session.get(TransactionAttachment, attachment_id)
            if attachment is None:
                return

            path = _absolute_attachment_path(attachment.storage_path)
            if not path.is_file():
                attachment.ocr_status = AttachmentOcrStatus.ocr_failed
                attachment.ocr_amount_candidates = None
                await session.commit()
                return

            missing_runtime = _missing_runtime_binaries(path, attachment.content_type)
            if missing_runtime:
                logger.warning(
                    "OCR failed for attachment %s: missing runtime dependencies: %s",
                    attachment_id,
                    ", ".join(missing_runtime),
                )
                attachment.ocr_status = AttachmentOcrStatus.ocr_failed
                attachment.ocr_amount_candidates = None
                await session.commit()
                return

            import pytesseract
            from pdf2image.exceptions import (
                PDFInfoNotInstalledError,
                PDFPageCountError,
                PDFSyntaxError,
            )

            try:
                text_candidates = await asyncio.to_thread(
                    _extract_text_candidates_blocking,
                    path,
                    attachment.content_type,
                )
            except (
                pytesseract.TesseractNotFoundError,
                pytesseract.TesseractError,
                PDFInfoNotInstalledError,
                PDFPageCountError,
                PDFSyntaxError,
                OSError,
                subprocess.SubprocessError,
                RuntimeError,
                ValueError,
            ) as exc:
                logger.warning(
                    "OCR failed for attachment %s (%s): %s",
                    attachment_id,
                    _classify_ocr_error(exc),
                    exc,
                )
                attachment.ocr_status = AttachmentOcrStatus.ocr_failed
                attachment.ocr_amount_candidates = None
                await session.commit()
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "OCR failed for attachment %s (%s): %s",
                    attachment_id,
                    _classify_ocr_error(exc),
                    exc,
                )
                attachment.ocr_status = AttachmentOcrStatus.ocr_failed
                attachment.ocr_amount_candidates = None
                await session.commit()
                return

            result = _pick_best_parse_result(text_candidates)
            if result is None:
                attachment.ocr_status = AttachmentOcrStatus.ocr_failed
                attachment.ocr_amount_candidates = None
                await session.commit()
                return

            _, parsed = result
            attachment.extracted_amount = (
                to_float_for_unconverted(parsed.amount) if parsed.amount is not None else None
            )
            attachment.extracted_date = parsed.date
            attachment.ocr_amount_candidates = _serialize_amount_debug_candidates(parsed)

            if attachment.transaction_id is not None:
                attachment.ocr_status = AttachmentOcrStatus.matched
                await session.commit()
                return

            match = await _find_auto_match_transaction(
                amount=parsed.amount,
                receipt_date=parsed.date,
                session=session,
                currency=parsed.currency,
            )

            if match is None:
                attachment.ocr_status = AttachmentOcrStatus.unmatched
            else:
                attachment.transaction_id = match.id
                attachment.ocr_status = AttachmentOcrStatus.matched

            await session.commit()
    except SQLAlchemyError as exc:
        logger.warning("Skipping OCR task for attachment %s due to DB error: %s", attachment_id, exc)
    except Exception as exc:  # noqa: BLE001
        logger.exception(
            "Unexpected OCR task failure for attachment %s (%s)",
            attachment_id,
            _classify_ocr_error(exc),
        )


async def backfill_unmatched_receipts_without_candidates(*, limit: int = 50) -> dict[str, int]:
    """Re-run OCR for unmatched/failed receipts missing ranked amount candidates.

    This is intended as a lightweight maintenance task after parser upgrades,
    so old attachments gain the same OCR diagnostics as newly uploaded files.
    """
    if _BACKFILL_LOCK.locked():
        logger.info("Receipt OCR backfill skipped: previous run is still active.")
        return {"queued": 0, "processed": 0, "failed": 0}

    async with _BACKFILL_LOCK:
        async with AsyncSessionLocal() as session:
            candidate_rows = (
                await session.execute(
                    select(TransactionAttachment)
                    .where(TransactionAttachment.transaction_id.is_(None))
                    .where(
                        TransactionAttachment.ocr_status.in_(
                            [AttachmentOcrStatus.unmatched, AttachmentOcrStatus.ocr_failed]
                        )
                    )
                    .order_by(
                        TransactionAttachment.created_at.desc(),
                        TransactionAttachment.id.desc(),
                    )
                    .limit(max(1, limit) * 5)
                )
            ).scalars().all()

            ids: list[int] = []
            for row in candidate_rows:
                if row.ocr_amount_candidates is None:
                    ids.append(int(row.id))
                if len(ids) >= max(1, limit):
                    break

        if not ids:
            return {"queued": 0, "processed": 0, "failed": 0}

        processed = 0
        failed = 0
        for attachment_id in ids:
            try:
                await process_attachment_ocr(int(attachment_id))
                processed += 1
            except SQLAlchemyError as exc:
                failed += 1
                logger.warning(
                    "Receipt OCR backfill DB error for attachment %s: %s",
                    attachment_id,
                    exc,
                )
            except (RuntimeError, ValueError, OSError) as exc:
                failed += 1
                logger.warning(
                    "Receipt OCR backfill runtime error for attachment %s (%s): %s",
                    attachment_id,
                    _classify_ocr_error(exc),
                    exc,
                )
            except Exception:  # noqa: BLE001
                failed += 1
                logger.exception("Receipt OCR backfill failed for attachment %s", attachment_id)

        logger.info(
            "Receipt OCR backfill complete: queued=%d processed=%d failed=%d",
            len(ids),
            processed,
            failed,
        )
        return {"queued": len(ids), "processed": processed, "failed": failed}
