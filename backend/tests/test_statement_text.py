"""The bytes of a statement are read strictly, then as Windows-1252, then with replacement (#1026)."""

from __future__ import annotations

from app.services.statement_text import decode_statement


def test_utf8_with_or_without_bom_reads_strictly() -> None:
    assert decode_statement("Café Zürich".encode()) == "Café Zürich"
    assert decode_statement(b"\xef\xbb\xbf" + "Café Zürich".encode()) == "Café Zürich"


def test_a_windows_1252_file_reads_as_what_the_portal_wrote() -> None:
    assert decode_statement("Café Zürich — €12,50".encode("cp1252")) == "Café Zürich — €12,50"
    assert decode_statement("Café Zürich".encode("latin-1")) == "Café Zürich"


def test_bytes_that_are_neither_fall_back_to_replacement_not_to_an_error() -> None:
    # 0x81 is undefined in Windows-1252 and not a UTF-8 lead byte: the floor is the old behaviour.
    text = decode_statement(b"Caf\x81 Z\xfcrich")
    assert "�" in text and text.startswith("Caf")
