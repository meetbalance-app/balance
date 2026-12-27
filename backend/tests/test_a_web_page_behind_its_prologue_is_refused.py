"""A web page is known behind a doctype, a comment or an `<?…?>`, and by more of its tags (#2113, item 9).

`_web_page` looked at the first tag only, after a byte-order mark and white space, and knew sixteen
tags. An SVG behind its doctype, an HTML file that opens with `<meta charset>`, `<img>` or `<link>`,
and any page behind a comment or an XML declaration passed as text, so a statement route read it.
The check now steps over leading comments, processing instructions and doctypes before it looks,
and knows `<svg`, `<meta`, `<img` and `<link`. The statement formats that open the same way, CAMT
and OFX 2 under their `<?xml?>`, still pass, as do CSV, MT940 and OFX 1.
"""
from __future__ import annotations

import pytest

from app.api.upload_content import A_WEB_PAGE, NOT_TEXT, statement_refusal
from tests.test_import_format_contract import _MINIMAL_CAMT053, _MINIMAL_MT940
from tests.test_ofx_statement_through_the_dialog import OFX1_BANK, OFX2_CARD

_SVG_DTD = b'<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">'

PAGES = {
    "an SVG behind its doctype": _SVG_DTD + b'\n<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    "a bare doctype then svg": b"<!DOCTYPE svg><svg>",
    "an HTML file opening with meta": b'<meta charset="utf-8"><script>alert(1)</script>',
    "an HTML file opening with img": b"<img src=x onerror=alert(1)>",
    "an HTML file opening with link": b'<link rel="stylesheet" href="x.css"><p>hi</p>',
    "an SVG behind an XML declaration": b'<?xml version="1.0"?>\n<svg xmlns="http://www.w3.org/2000/svg"/>',
    "a page behind a comment": b"<!-- saved from the portal -->\n<script>location.href='/'</script>",
    "a page behind a doctype with an internal subset": b'<!DOCTYPE x [<!ENTITY a "b">]><svg>',
    "a page behind a BOM, a declaration and a comment": (
        b'\xef\xbb\xbf  <?xml version="1.0"?><!-- x --> <meta http-equiv="refresh" content="0">'
    ),
    "an HTML page behind a long comment": b"<!--" + b"x" * 2000 + b"-->\n<html><body></body></html>",
}

STATEMENTS = {
    "a CSV": b"Datum;Omschrijving;Bedrag\n2026-01-02;Albert Heijn;-12,50\n",
    "a CSV whose text holds a tag": b"Datum,Omschrijving,Bedrag\n2026-01-02,<img> shop,-1.00\n",
    "a CAMT.053": _MINIMAL_CAMT053,
    "a CAMT.053 behind a comment": b'<?xml version="1.0"?>\n<!-- bank export -->\n'
    + _MINIMAL_CAMT053.split(b"\n", 1)[1],
    "an MT940": _MINIMAL_MT940,
    "an OFX 1": OFX1_BANK.encode() if isinstance(OFX1_BANK, str) else OFX1_BANK,
    "an OFX 2": OFX2_CARD.encode() if isinstance(OFX2_CARD, str) else OFX2_CARD,
}


@pytest.mark.parametrize("pdf", [True, False], ids=["statement-route", "text-route"])
@pytest.mark.parametrize("raw", list(PAGES.values()), ids=list(PAGES))
def test_the_page_is_refused(raw: bytes, pdf: bool) -> None:
    assert statement_refusal(raw, "statement.csv", "text/csv", pdf=pdf) == A_WEB_PAGE


@pytest.mark.parametrize("pdf", [True, False], ids=["statement-route", "text-route"])
@pytest.mark.parametrize("raw", list(STATEMENTS.values()), ids=list(STATEMENTS))
def test_the_statement_still_passes(raw: bytes, pdf: bool) -> None:
    assert statement_refusal(raw, "statement.txt", "text/plain", pdf=pdf) is None


def test_a_pdf_is_still_a_pdf_first() -> None:
    assert statement_refusal(b"%PDF-1.4\n<svg>", "s.pdf", "application/pdf", pdf=True) is None
    assert statement_refusal(b"%PDF-1.4\n<svg>", "s.csv", "text/csv", pdf=False) == NOT_TEXT
