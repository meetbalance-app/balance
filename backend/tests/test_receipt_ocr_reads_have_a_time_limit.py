"""Every Tesseract read of a receipt or a statement page has a time limit (#2113, item 3).

`pytesseract.image_to_string` was called with no timeout, up to twelve times per image, while the
pdftotext call beside it stops after thirty seconds: an image Tesseract cannot finish held its
worker for ever. Each read now passes a timeout, and a read that runs out (pytesseract kills the
process and raises `RuntimeError("Tesseract process timeout")`) counts as no text for that
variant, so the other variants still decide. Any other error is raised as before.
"""
from __future__ import annotations

from typing import Any

import pytesseract
import pytest
from PIL import Image

from app.services import receipt_ocr


def _fake_tesseract(timeouts: list[Any], slow_config: str):
    def image_to_string(_image: Image.Image, *args: Any, **kwargs: Any) -> str:
        timeouts.append(kwargs.get("timeout"))
        if kwargs.get("config") == slow_config:
            raise RuntimeError("Tesseract process timeout")
        return f"TOTAL 12,50 read with {kwargs.get('config')}"

    return image_to_string


def test_a_receipt_read_that_runs_out_leaves_the_other_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    timeouts: list[Any] = []
    monkeypatch.setattr(pytesseract, "image_to_string", _fake_tesseract(timeouts, "--psm 11"))
    texts = receipt_ocr._extract_text_candidates_from_pil(Image.new("L", (64, 64), 255))
    assert sorted(texts) == ["TOTAL 12,50 read with --psm 4", "TOTAL 12,50 read with --psm 6"]
    assert timeouts and all(isinstance(t, int | float) and t > 0 for t in timeouts), timeouts


def test_a_statement_page_read_that_runs_out_leaves_the_other_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timeouts: list[Any] = []
    calls = iter(["slow", "fast"])

    def image_to_string(_image: Image.Image, *args: Any, **kwargs: Any) -> str:
        timeouts.append(kwargs.get("timeout"))
        if next(calls) == "slow":
            raise RuntimeError("Tesseract process timeout")
        return "01-08 SALARIS 2.500,00"

    monkeypatch.setattr(pytesseract, "image_to_string", image_to_string)
    texts = receipt_ocr._extract_statement_page_candidates(Image.new("L", (64, 64), 255))
    assert texts == ["01-08 SALARIS 2.500,00"]
    assert len(timeouts) == 2 and all(isinstance(t, int | float) and t > 0 for t in timeouts)


def test_another_runtime_error_is_not_taken_for_a_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def image_to_string(_image: Image.Image, *args: Any, **kwargs: Any) -> str:
        raise RuntimeError("something else broke")

    monkeypatch.setattr(pytesseract, "image_to_string", image_to_string)
    with pytest.raises(RuntimeError, match="something else broke"):
        receipt_ocr._extract_text_candidates_from_pil(Image.new("L", (64, 64), 255))
