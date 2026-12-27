"""The policy GitHub Pages cannot send is in the page (scripts/landing_page_csp.py): the one
`landing_static.py` sends with the same pages, but for `frame-ancestors`, which a `<meta>` cannot carry."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.landing_static import _content_security_policy

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import landing_page_csp as gate  # noqa: E402 — scripts/ is on sys.path only from the line above

PAGE = (
    '<!doctype html><html><head><meta charset="UTF-8" /><script>location.replace("/nl/")</script>'
    '<script type="application/ld+json">{"a": 1}</script></head>'
    '<body><script type="module" src="/a.js"></script></body></html>'
)


def test_the_policy_is_the_servers_without_frame_ancestors(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text(PAGE, encoding="utf-8")
    server = _content_security_policy(tmp_path).split("; ")
    assert "frame-ancestors 'none'" in server
    assert gate.policy(PAGE).split("; ") == [d for d in server if not d.startswith("frame-ancestors")]
    assert "'sha256-" in gate.policy(PAGE)


def test_it_stands_before_every_script_and_only_once(tmp_path: Path) -> None:
    page = tmp_path / "nl" / "index.html"
    page.parent.mkdir()
    page.write_text(PAGE, encoding="utf-8")
    assert gate.main([str(tmp_path)]) == 0
    once = page.read_text(encoding="utf-8")
    assert gate.main([str(tmp_path)]) == 0
    assert page.read_text(encoding="utf-8") == once
    assert once.count("Content-Security-Policy") == 1
    assert once.index("Content-Security-Policy") < once.index("<script")


def test_a_page_it_cannot_judge_and_an_empty_build_are_red(tmp_path: Path) -> None:
    assert gate.main([str(tmp_path)]) == 1
    with pytest.raises(ValueError, match="charset"):
        gate.with_policy("<html><head></head></html>")
