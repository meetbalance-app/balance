#!/usr/bin/env python3
"""Write the landing's content security policy into its built pages (GitHub Pages sends no header of ours).

The policy is the one `backend/app/landing_static.py` sends when it serves the same pages: each inline
script by its sha256, everything else from the page's own origin. A `<meta>` cannot carry
`frame-ancestors` (browsers ignore it there), so that one is left out. A page keeps one policy:
a second run replaces the first. A page with no `<meta charset>` to stand behind is an error.

    python3 scripts/landing_page_csp.py landing/dist
"""

from __future__ import annotations

import base64
import hashlib
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

CHARSET = re.compile(r"<meta\s+charset=[^>]*>", re.I)
OURS = re.compile(r'<meta http-equiv="Content-Security-Policy" content="[^"]*">')


class _InlineScripts(HTMLParser):
    """The bodies of the scripts a browser runs from the page itself: no `src`, and a script's type."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.bodies: list[str] = []
        self._body: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        kind = (dict(attrs).get("type") or "text/javascript").lower()
        if tag == "script" and "src" not in dict(attrs) and kind in {"text/javascript", "module"}:
            self._body = []

    def handle_data(self, data: str) -> None:
        if self._body is not None:
            self._body.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self._body is not None:
            self.bodies.append("".join(self._body))
            self._body = None


def policy(html: str) -> str:
    """The policy of one page, with a hash for each script written in it."""
    parser = _InlineScripts()
    parser.feed(html)
    parser.close()
    hashes = sorted(
        {"'sha256-" + base64.b64encode(hashlib.sha256(b.encode()).digest()).decode() + "'" for b in parser.bodies}
    )
    return "; ".join(
        [
            "base-uri 'none'",
            "object-src 'none'",
            " ".join(["script-src 'self'", *hashes]),
            "connect-src 'self'",
            "worker-src 'self'",
            "form-action 'self'",
        ]
    )


def with_policy(html: str) -> str:
    """The page with its policy right behind the charset, before anything a policy judges."""
    html = OURS.sub("", html)
    if not CHARSET.search(html):
        raise ValueError("no <meta charset> to put the policy behind")
    tag = f'<meta http-equiv="Content-Security-Policy" content="{policy(html)}">'
    return CHARSET.sub(lambda m: m.group(0) + tag, html, count=1)


def main(argv: list[str]) -> int:
    pages = sorted(Path(argv[0]).rglob("*.html")) if len(argv) == 1 else []
    if not pages:
        print("[landing-csp] FAIL — name the built landing (landing/dist); no page found.")
        return 1
    for page in pages:
        page.write_text(with_policy(page.read_text(encoding="utf-8")), encoding="utf-8")
    print(f"[landing-csp] OK — {len(pages)} page(s) carry their policy.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
