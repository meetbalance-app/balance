"""What an uploaded file is, read from its first bytes, not from its name or type (#2030, ASVS V5.2.2).

No library: the signatures below are the ones `file(1)` and WHATWG sniffing use.
"""

from __future__ import annotations

import codecs
import re
from typing import Any

from fastapi import HTTPException, status

_PDF = b"%PDF-"
_PDF_WINDOW = 1024  # how far in poppler, which reads statements and receipts, looks for that header
_SIGNATURES = ((b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg"))
# A HEIF file's `ftyp` box names its major brand: the HEVC ones are HEIC.
_HEIC_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"hevm", b"hevs"})
_HEIF_BRANDS = frozenset({b"mif1", b"msf1"})
_TEXT_WINDOW = 8000  # text has no NUL byte this far in, as git and grep decide
# Tags a browser reads as a web page (WHATWG), behind any comment, `<?...>` or doctype (#2113).
_PAGE_TAGS = (
    b"<!doctype html", b"<html", b"<head", b"<script", b"<iframe", b"<h1", b"<div", b"<font",
    b"<table", b"<a", b"<style", b"<title", b"<b", b"<body", b"<br", b"<p",
    b"<svg", b"<meta", b"<img", b"<link",
)
_SUBSET_ITEM = (  # a comment or `<?...?>` in a doctype's subset ends where XML ends it, past a `]`
    rb"(?><!--.*?-->)|(?><\?.*?\?>)|<(?!!--|\?)|[^\]\"'<]|\"[^\"]*\"|'[^']*'"  # or quote (#2165); atomic:
)  # a longer reading of either is no XML reading, and trying them doubled the time per comment
_PROLOGUES = tuple(  # each end an HTML or an XML reader gives a comment, `<?...>` or doctype (#2153),
    (re.compile(pattern + rb"[\t\n\x0c\r ]*", re.DOTALL), xml)  # with what an XML reading opens on
    for pattern, xml in (
        (rb"<!---?>", None),
        (rb"<!--.*?-->", b"<!--"),
        (rb"<!--.*?--!>", None),
        (rb"<(?:\?|!(?!--))[^>]*>", None),
        (rb"<\?.*?\?>", b"<?"),
        (rb"<!doctype(?:[^>\[\"']|\"[^\"]*\"|'[^']*'|\[(?:" + _SUBSET_ITEM + rb")*\])*>", b"<!doctype"),
    )
)
_TAG_ENDS = (b" ", b">", b"/", b"\t", b"\n", b"\r", b"\x0c")

NAMED_PDF = "The file is named or sent as a PDF, but its content is not a PDF."
NOT_A_RECEIPT = "The file's content is not an image (png/jpeg/webp/heic/heif) or a pdf."
NOT_A_STATEMENT = "The file's content is neither a PDF nor text such as CSV, CAMT.053 XML, MT940 or OFX."
NOT_TEXT = "The file's content is not text, and this import reads text files only."
A_WEB_PAGE = "The file's content is a web page, not a statement."
STATEMENT_UPLOAD_RESPONSES: dict[int | str, dict[str, Any]] = {
    413: {"description": "File too large"},
    415: {"description": "The file's content is not a statement this route reads"},
}


def sniffed_type(raw: bytes) -> str | None:
    """The media type the first bytes prove: a PDF, or a PNG, JPEG, WebP, HEIC or HEIF image."""
    for signature, media_type in _SIGNATURES:
        if raw.startswith(signature):
            return media_type
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[4:8] == b"ftyp" and raw[8:12] in _HEIC_BRANDS:
        return "image/heic"
    if raw[4:8] == b"ftyp" and raw[8:12] in _HEIF_BRANDS:
        return "image/heif"
    return "application/pdf" if _PDF in raw[:_PDF_WINDOW] else None


def _named_pdf(filename: str | None, content_type: str | None) -> bool:
    return (content_type or "").lower() == "application/pdf" or (filename or "").lower().endswith(".pdf")


def _web_page(raw: bytes) -> bool:
    head = raw[:_TEXT_WINDOW].removeprefix(b"\xef\xbb\xbf").lower().lstrip(b"\t\n\x0c\r ")
    todo, seen = [0], {0}
    while todo:
        at = todo.pop()
        if any(head.startswith(tag, at) and head[at + len(tag) : at + len(tag) + 1] in _TAG_ENDS for tag in _PAGE_TAGS):
            return True
        ends = set()
        for pattern, xml in _PROLOGUES:
            if prologue := pattern.match(head, at):
                ends.add(prologue.end())
            elif xml and head.startswith(xml, at):
                return True  # an XML reading the window does not hold the end of may hide a page (#2165)
        if not ends and head.startswith((b"<!", b"<?"), at):
            return True  # so may an HTML one
        todo += ends - seen
        seen |= ends
    return False


def statement_refusal(raw: bytes, filename: str | None, content_type: str | None, *, pdf: bool) -> str | None:
    """Why `raw` is no statement a route reads, None when it is: a PDF by its bytes where `pdf`
    (the reader picks its PDF path by name or type too), else text that is not a web page."""
    proved = sniffed_type(raw)
    if proved == "application/pdf":
        return None if pdf else NOT_TEXT
    if _named_pdf(filename, content_type):
        return NAMED_PDF
    head = raw[:_TEXT_WINDOW]
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:  # judged as the text it is (#2119), and as binary where a unit is no character (#2153)
            head = codecs.getincrementaldecoder("utf-16")().decode(head).encode()
        except UnicodeDecodeError:
            return NOT_A_STATEMENT if pdf else NOT_TEXT
    if proved is not None or b"\x00" in head:
        return NOT_A_STATEMENT if pdf else NOT_TEXT
    return A_WEB_PAGE if _web_page(head) else None


def refuse_unless_statement(raw: bytes, filename: str | None, content_type: str | None) -> None:
    if (reason := statement_refusal(raw, filename, content_type, pdf=True)) is not None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, reason)


def refuse_unless_text(raw: bytes, filename: str | None, content_type: str | None) -> None:
    if (reason := statement_refusal(raw, filename, content_type, pdf=False)) is not None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, reason)


def receipt_type(raw: bytes, filename: str | None, content_type: str | None) -> str:
    """The type a receipt's bytes prove, for its row; 415 for none, or for not the PDF it says."""
    proved = sniffed_type(raw)
    if proved != "application/pdf" and _named_pdf(filename, content_type):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, NAMED_PDF)
    if proved is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, NOT_A_RECEIPT)
    return proved
