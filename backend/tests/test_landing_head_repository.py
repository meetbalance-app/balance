"""While the repository is private, no landing page's head names it (#2874).

The JSON-LD in each page's head linked the repository on GitHub (`sameAs`, `softwareLicense`),
which answers 404 while it is private. `REPO_PUBLIC` in landing/src/config.ts is the switch the
page's own links follow, and `scripts/check_landing_claims.mjs` holds every head to it: off, no
github.com address in a `<head>`, source or built; on, nothing is held. These tests drive the gate's
function through node, as test_landing_security_contact.py does, and hold the real tree to it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / "scripts" / "check_landing_claims.mjs"
PAGES = [
    "landing/index.html",
    "landing/nl/index.html",
    "landing/de/index.html",
    "landing/founding/index.html",
    "landing/founding/nl/index.html",
    "landing/founding/de/index.html",
]

PROBE = """
const { repositoryHeadFindings } = await import(process.env.GATE_URL);
const found = repositoryHeadFindings(JSON.parse(process.env.FILES));
console.log(JSON.stringify(found.map((f) => [f.file, f.line])));
"""

HEAD_WITH_REPO = (
    "<!doctype html>\n<html>\n<head>\n"
    '<script type="application/ld+json">{"sameAs": ["https://github.com/meetbalance-app/balance"]}</script>\n'
    "</head>\n<body></body>\n</html>\n"
)
BODY_WITH_REPO = (
    "<!doctype html>\n<html>\n<head>\n<title>Balance</title>\n</head>\n"
    '<body><a href="https://github.com/meetbalance-app/balance">GitHub</a></body>\n</html>\n'
)


def _node() -> str:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    return node


def _config(public: bool) -> str:
    return f"export const REPO_PUBLIC: boolean = {'true' if public else 'false'};\n"


def _findings(config: str, **pages: str) -> list[list[object]]:
    env = {**os.environ, "GATE_URL": GATE.as_uri(), "FILES": json.dumps({"config": config, "pages": pages})}
    out = subprocess.run(
        [_node(), "--input-type=module", "-e", PROBE],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def test_the_tree_agrees_with_its_repository_public_switch() -> None:
    config = (REPO / "landing" / "src" / "config.ts").read_text(encoding="utf-8")
    assert len(re.findall(r"^export const REPO_PUBLIC: boolean = (?:true|false);$", config, re.M)) == 1
    pages = {page: (REPO / page).read_text(encoding="utf-8") for page in PAGES}
    assert _findings(config, **pages) == []


def test_a_head_that_names_the_repository_is_refused_while_the_switch_is_off() -> None:
    assert _findings(_config(False), page=HEAD_WITH_REPO) == [["page", 4]]


def test_nothing_is_held_while_the_switch_is_on() -> None:
    assert _findings(_config(True), page=HEAD_WITH_REPO) == []


def test_the_body_is_not_this_check() -> None:
    # The page's links follow the switch in the components, and check_landing_render.mjs holds them.
    assert _findings(_config(False), page=BODY_WITH_REPO) == []


def test_a_switch_it_cannot_read_is_a_finding() -> None:
    assert _findings("export const REPO_PUBLIC = false;\n", page=HEAD_WITH_REPO) == [["landing/src/config.ts", 0]]
