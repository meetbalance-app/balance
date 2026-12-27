from __future__ import annotations

import os
import re
import uuid
from datetime import date
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import REJECTED_PATH_VALUES, get_settings
from app.core.timezone import now_utc
from app.models.report_template import ReportArchive

_FILENAME_RE = re.compile(r"[^a-z0-9]+")
# The hyphen survives, so a date in the name still reads as a date: `2026-08-01` rather than
# `2026_08_01`. Both are safe in a filename and in a latin-1 header; only one is legible, and
# the period is the part of the name a reader is meant to compare two files by.
_DOWNLOAD_TOKEN_RE = re.compile(r"[^A-Za-z0-9-]+")


def _safe_filename_base(value: str) -> str:
    base = (value or "").strip().lower()
    base = _FILENAME_RE.sub("-", base).strip("-")
    return base[:80] or "balance-report"


def _write_archive_file(target_path: Path, pdf_bytes: bytes) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = target_path.with_name(f"{target_path.name}.tmp")
    with temp_path.open("wb") as file_handle:
        file_handle.write(pdf_bytes)
    os.replace(temp_path, target_path)


def slug_download_name(value: str, *, fallback: str, limit: int = 48) -> str:
    """Slug a value for a `Content-Disposition`, keeping hyphens.

    THE LIMIT IS THE CALLER'S. A report called "Balance — Huishoudelijke cashflow
    — 2026-08-01–2026-08-28" slugs to 52 characters, so a fixed 48 cut it at `2026-` and threw away
    the end date — the exact half that tells two runs of one report apart, on the file whose whole
    job is to be told apart.
    """
    token = _DOWNLOAD_TOKEN_RE.sub("_", (value or "").strip())
    token = token.strip("_")
    return token[:limit] or fallback


def _resolve_storage_path(storage_path: str) -> Path:
    """Resolve an archive's stored path, accepting the root a rejected `.env` value once named.

    TWO ROOTS, FOR THE SAME REASON THE ATTACHMENT ROUTES TAKE TWO (#858). `storage_path` is
    absolute, written when the row was created, and this containment test is what keeps a crafted
    path from reaching outside the archive directory. So the moment the configured root MOVES —
    which is exactly what refusing an unevaluated `.env` value does — every row written under the
    old one falls outside its own root and answers as though the file were gone.
    """
    settings = get_settings()
    archive_root = settings.REPORT_ARCHIVE_DIR.resolve()
    roots = [archive_root]
    rejected = REJECTED_PATH_VALUES.get("REPORT_ARCHIVE_DIR")
    if rejected is not None:
        roots.append(rejected.resolve())

    candidate = Path(storage_path).expanduser()
    if not candidate.is_absolute():
        candidate = archive_root / candidate
    resolved = candidate.resolve()

    for root in roots:
        try:
            resolved.relative_to(root)
        except ValueError:
            continue
        return resolved

    raise ValueError("Archive storage path is outside report archive directory")


_PAGES_COUNT_RE = re.compile(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)", re.S)


def pdf_page_count(pdf_bytes: bytes) -> int | None:
    """How many pages a PDF holds, read off its bytes — or None when the bytes do not say.

    Every PDF this app archives is Chromium's (the on-demand export and the headless renderer
    both finish in `page.pdf`), and measured on six of them (12 September 2026): no object streams,
    the page tree written plainly, `/Type /Pages … /Count N` on the root node and the plain
    `/Type /Page` objects agreeing with it. The root's count is the largest, since a nested page
    tree node counts its own subtree. A parser would be a dependency for one integer; a PDF from
    elsewhere that packs its tree into object streams simply reads as unknown, never as wrong.
    """
    counts = [int(match) for match in _PAGES_COUNT_RE.findall(pdf_bytes)]
    return max(counts) if counts else None


async def archive_report_pdf(
    *,
    db: AsyncSession,
    user_id: int,
    requested_file_name: str,
    pdf_bytes: bytes,
    period_from: date | None = None,
    period_to: date | None = None,
    template_id: str | None = None,
    title: str | None = None,
) -> ReportArchive:
    """Persist generated PDF bytes and create a report_archives row.

    The window, the page count and the report it came from are her register's columns (section
    16); callers that know the window and the report pass them, and the page count is read off
    the bytes here so no caller has to know it."""
    settings = get_settings()
    archive_dir = settings.REPORT_ARCHIVE_DIR

    safe_base = _safe_filename_base(requested_file_name)
    timestamp = now_utc().strftime("%Y%m%d-%H%M%S")
    suffix = uuid.uuid4().hex[:8]
    final_filename = f"{safe_base}-{timestamp}-{suffix}.pdf"

    absolute_path = archive_dir / final_filename
    _write_archive_file(absolute_path, pdf_bytes)

    archive = ReportArchive(
        id=f"rpt_arc_{uuid.uuid4().hex[:16]}",
        user_id=user_id,
        filename=final_filename,
        # Beside the slug, not instead of it: the two want opposite things. The filename has to
        # stay safe on every filesystem and inside a Content-Disposition header; the label has to
        # stay verbatim.
        # THE REPORT'S NAME WHEN THE CALLER KNOWS IT; the file name otherwise. The register (her
        # section 16) lists reports by name with the window in its own column, so a row filed
        # under "Balance - Household cashflow - 2026-09-01-2026-09-12" says everything twice.
        title=(title or requested_file_name or "").strip()[:255] or None,
        storage_path=str(absolute_path),
        period_from=period_from,
        period_to=period_to,
        pages=pdf_page_count(pdf_bytes),
        template_id=template_id,
    )
    db.add(archive)
    await db.flush()
    return archive


def load_archive_pdf_bytes(*, archive: ReportArchive) -> bytes:
    """Read an archived PDF file from storage."""
    try:
        path = _resolve_storage_path(archive.storage_path)
    except ValueError as exc:
        raise FileNotFoundError("Archived file path is invalid") from exc

    if not path.exists() or not path.is_file():
        raise FileNotFoundError("Archived file does not exist")
    return path.read_bytes()


def delete_archive_file(*, archive: ReportArchive) -> None:
    """Delete the archived file if present; silently continue when already absent."""
    try:
        path = _resolve_storage_path(archive.storage_path)
    except ValueError:
        return
    if path.exists() and path.is_file():
        path.unlink(missing_ok=True)


def build_archive_download_filename(*, archive: ReportArchive) -> str:
    """Build a clear user-facing filename for archive downloads.

    THE NAME THE EXPORT WAS GIVEN, not the day it happened to be filed. This returned
    ``Balance_Report_<date>.pdf`` for every report, so seven exports of one template on one day
    were seven identical filenames under seven identical rows — and the only thing that told them
    apart was a timestamp the reader has to translate back into "which period was that about".

    ``title`` holds the canonical name the client sent as ``file_name``, period included, and it is
    the same string the ``Content-Disposition`` of the original download was built from. Slugged
    here rather than passed through: a header value is latin-1, and this name carries an em dash.

    The date remains the answer for a row that has no title — anything archived before the client
    sent one, and any title that slugs away to nothing.
    """
    date_label = archive.created_at.strftime("%Y-%m-%d")
    # 120: a report name plus two ISO dates, with room for a name a reader chose themselves. The
    # value still has to survive a latin-1 header and a filesystem, which the slug guarantees.
    base = slug_download_name((archive.title or "").strip(), fallback="", limit=120)
    stem = base or f"Balance_Report_{date_label}"
    return f"{stem}.pdf"
