"""The privacy statement covers the public site and the waitlist, and nothing else yet (#487).

The owner's decision of 6 October 2026: the public release goes out without founding payments and
before the Chamber of Commerce registration, so the privacy page that goes live with the waitlist
names no Balance Cloud processing, no Mollie and no KvK number (acceptance 3). Those parts come
back with Cloud. And the page stays out of the build while its text still holds a placeholder: the
lawyer writes it, and a detail nobody has supplied must not go live (acceptance 1).

Read from the source, because the page is built only while `PRIVACY_ENABLED` is on; the built page
is held to the same by `scripts/check_legal_pages.mjs` when it is.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

LANDING = Path(__file__).resolve().parents[2] / "landing"
LEGAL_SOURCE = LANDING / "src" / "legal.ts"
PLACEHOLDERS = LANDING / "scripts" / "legal-placeholders.mjs"
VITE_CONFIG = LANDING / "vite.config.ts"
PRIVACY_HEADS = [LANDING / "privacy" / "index.html", LANDING / "nl" / "privacy" / "index.html", LANDING / "de" / "privacy" / "index.html"]


def _privacy() -> str:
    """The source of the privacy document, from its declaration to the brace that closes it."""
    text = LEGAL_SOURCE.read_text(encoding="utf-8")
    start = text.index("\nconst PRIVACY: LegalDoc = {\n")
    return text[start : text.index("\n};\n", start)]


@pytest.mark.parametrize(
    "pattern",
    [r"\bMollie\b", r"\bKvK\b", r"\bKVK\b", r"Chamber of Commerce", r"\bcontribution\b", r"\bpayments?\b", r"\bIn Balance Cloud\b"],
)
def test_the_privacy_statement_leaves_out_what_comes_with_cloud(pattern: str) -> None:
    found = re.findall(rf"[^.'\"]*{pattern}[^.'\"]*", _privacy())
    assert found == [], f"the privacy statement still says {found}"


def test_balance_cloud_is_named_only_as_what_the_waitlist_waits_for() -> None:
    # The waitlist row says the list is for the note that Balance Cloud opens; any other mention is
    # a sentence about processing in Cloud.
    found = re.findall(r"[^.'\"]*Balance Cloud(?! (?:opens|is open|does not open))[^.'\"]*", _privacy())
    assert found == [], f"the privacy statement still describes Balance Cloud: {found}"


@pytest.mark.parametrize("head", PRIVACY_HEADS, ids=lambda p: str(p.relative_to(LANDING)))
def test_the_privacy_pages_head_does_not_promise_cloud(head: Path) -> None:
    assert "Cloud" not in head.read_text(encoding="utf-8"), f"{head} describes Balance Cloud in its head"


def _open_placeholders(source: str, doc: str) -> list[str]:
    node = shutil.which("node")
    assert node, "node builds the landing; it must be on PATH here too"
    script = (
        f"import {{ openPlaceholders }} from {json.dumps(PLACEHOLDERS.as_uri())};"
        "const [source, doc] = JSON.parse(process.argv[1]);"
        "console.log(JSON.stringify(openPlaceholders(source, doc)));"
    )
    out = subprocess.run(
        [node, "--input-type=module", "-e", script, json.dumps([source, doc])],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_build_reads_the_open_placeholders_of_one_document() -> None:
    source = (
        "const PRIVACY: LegalDoc = {\n  title: 'Privacy',\n  intro: 'Run by [FULL NAME], [FULL NAME].',\n};\n"
        "const TERMS: LegalDoc = {\n  title: 'Terms',\n  intro: 'In [PLACE OF THE COURT].',\n};\n"
    )
    assert _open_placeholders(source, "PRIVACY") == ["[FULL NAME]"]
    assert _open_placeholders(source.replace("[FULL NAME]", "Jan"), "PRIVACY") == []


def test_the_build_refuses_the_privacy_page_while_a_placeholder_is_open() -> None:
    config = VITE_CONFIG.read_text(encoding="utf-8")
    assert "openPlaceholders(" in config, "vite.config.ts does not read the privacy text's placeholders"
    assert re.search(r"PRIVACY_ENABLED[^;]*openPlaceholders\(", config, flags=re.S), config
    assert "throw new Error" in config, "vite.config.ts does not refuse the build"
    assert "LEGAL_DRAFT" in config, "CI's draft build has no way past the refusal"
