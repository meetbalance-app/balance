"""The installer keeps the API reference's script only when it is the pinned file (#2113, item 2).

`backend/scripts/install_scalar_assets.sh` saved whatever jsDelivr answered, and skipped any file
already present, so a changed bundle was saved and served by `/api/scalar.js` unnoticed. It now
records the file's SHA-256 beside its version, and a download or a kept copy that differs is
removed: the route then falls back to the CDN, as it does when the download fails.

The script is run from a copy in a temporary tree, with a `curl` on the PATH that writes the bytes
the test chooses; the real pin is swapped for the hash of the test's own bundle where a case needs
the right bytes, since the test does not carry the 3.6 MB file.

The page then names that pin as the script's integrity (#2097), so the browser runs neither a copy
changed after the install nor a changed one from the CDN the route falls back to.
"""
from __future__ import annotations

import base64
import hashlib
import re
import subprocess
from pathlib import Path

import pytest
from httpx import AsyncClient

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install_scalar_assets.sh"
RIGHT = b"/* the pinned bundle */\n"
WRONG = b"/* a changed bundle */\n"

_FAKE_CURL = """#!/usr/bin/env bash
out=""
while [ $# -gt 0 ]; do
  case "$1" in -o) out="$2"; shift 2 ;; *) shift ;; esac
done
echo called >> "$FAKE_CURL_CALLS"
cat "$FAKE_CURL_BODY" > "$out"
"""


def _install(tmp_path: Path, body: bytes, *, present: bytes | None = None):
    """Run a copy of the script pinned to RIGHT, with `body` as what the download writes."""
    text = re.sub(r"(?m)^SHA256=.*$", f'SHA256="{hashlib.sha256(RIGHT).hexdigest()}"', SCRIPT.read_text())
    script = tmp_path / "backend" / "scripts" / "install_scalar_assets.sh"
    script.parent.mkdir(parents=True)
    script.write_text(text)
    dest = tmp_path / "backend" / "app" / "static" / "scalar.standalone.js"
    if present is not None:
        dest.parent.mkdir(parents=True)
        dest.write_bytes(present)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text(_FAKE_CURL)
    (bin_dir / "curl").chmod(0o755)
    (tmp_path / "body").write_bytes(body)
    calls = tmp_path / "calls"
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "HOME": str(tmp_path),
        "FAKE_CURL_BODY": str(tmp_path / "body"),
        "FAKE_CURL_CALLS": str(calls),
    }
    done = subprocess.run(
        ["bash", str(script)], env=env, capture_output=True, text=True, timeout=30, check=False
    )
    downloads = len(calls.read_text().splitlines()) if calls.exists() else 0
    return done, dest, downloads


def test_a_download_that_is_not_the_pinned_bundle_is_not_kept(tmp_path: Path) -> None:
    done, dest, downloads = _install(tmp_path, WRONG)
    assert done.returncode == 0, done.stderr
    assert downloads == 1
    assert not dest.exists(), "a bundle that is not the pinned one was saved"
    assert not dest.with_name(dest.name + ".tmp").exists()
    assert "checksum failed" in done.stdout, done.stdout


def test_the_pinned_bundle_is_saved(tmp_path: Path) -> None:
    done, dest, downloads = _install(tmp_path, RIGHT)
    assert done.returncode == 0, done.stderr
    assert downloads == 1
    assert dest.read_bytes() == RIGHT, done.stdout


def test_a_kept_copy_that_is_not_the_pinned_bundle_is_replaced(tmp_path: Path) -> None:
    done, dest, downloads = _install(tmp_path, RIGHT, present=WRONG)
    assert done.returncode == 0, done.stderr
    assert downloads == 1, "a kept copy that differs from the pin was taken as present"
    assert dest.read_bytes() == RIGHT, done.stdout


def test_a_kept_copy_that_is_not_the_pinned_bundle_is_removed_when_the_download_fails(
    tmp_path: Path,
) -> None:
    done, dest, _ = _install(tmp_path, WRONG, present=WRONG)
    assert done.returncode == 0, done.stderr
    assert not dest.exists(), "a kept copy that differs from the pin is still served"


def test_a_kept_pinned_copy_is_not_downloaded_again(tmp_path: Path) -> None:
    done, dest, downloads = _install(tmp_path, WRONG, present=RIGHT)
    assert done.returncode == 0, done.stderr
    assert downloads == 0
    assert dest.read_bytes() == RIGHT


def test_the_shipped_script_pins_a_file_whose_bytes_do_not_change() -> None:
    """The pin is a SHA-256, and the URL names npm's own file: the package's bare URL is a file
    jsDelivr minifies on the fly, whose bytes change with their minifier."""
    text = SCRIPT.read_text()
    pins = re.findall(r'(?m)^SHA256="([0-9a-f]{64})"$', text)
    assert len(pins) == 1, "the script records one SHA-256 beside its version"
    url = re.search(r'(?m)^URL="([^"]+)"$', text)
    assert url and url.group(1).endswith("/dist/browser/standalone.js"), url


def _pin() -> tuple[str, str]:
    """The installer's SHA-256 and its URL with the version filled in."""
    text = SCRIPT.read_text()
    version = re.search(r'(?m)^VERSION="([^"]+)"$', text)
    sha = re.search(r'(?m)^SHA256="([0-9a-f]{64})"$', text)
    url = re.search(r'(?m)^URL="([^"]+)"$', text)
    assert version and sha and url
    return sha.group(1), url.group(1).replace("${VERSION}", version.group(1))


async def _script_tag(client: AsyncClient) -> tuple[str, str]:
    """The page's tag that loads the bundle, and the address it loads it from."""
    page = await client.get("/api/scalar")
    assert page.status_code == 200
    tags = re.findall(r'<script\b[^>]*\bsrc="(/api/scalar\.js(?:\?[^"]*)?)"[^>]*>', page.text)
    assert len(tags) == 1, page.text
    tag = re.search(r'<script\b[^>]*\bsrc="/api/scalar\.js[^>]*>', page.text)
    assert tag
    return tag.group(0), tags[0]


async def test_the_page_lets_the_browser_run_only_the_pinned_bundle(client: AsyncClient) -> None:
    """The installer's pin is the script's integrity: a copy changed after the install is refused,
    and so is the CDN's, which the browser reads across origins only with CORS."""
    sha, _ = _pin()
    tag, _ = await _script_tag(client)
    integrity = re.search(r'\bintegrity="([^"]+)"', tag)
    assert integrity, f"no integrity: any bytes run ({tag})"
    assert integrity.group(1) == "sha256-" + base64.b64encode(bytes.fromhex(sha)).decode()
    assert re.search(r'\bcrossorigin="anonymous"', tag), tag


async def test_a_new_pin_is_a_new_address_for_the_browser_cache(client: AsyncClient) -> None:
    """The script is cached for a day: under one address for every pin, a browser would hold the
    bytes of the last pin, and the integrity of the new one would refuse them."""
    sha, _ = _pin()
    _, src = await _script_tag(client)
    assert src.startswith("/api/scalar.js?") and sha[:16] in src, src


async def test_without_a_copy_the_browser_is_sent_to_the_pinned_file(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The fallback is npm's own file at the pinned version, the bytes the integrity names; the
    package's bare URL is minified by jsDelivr on the fly and would be refused."""
    from app import main

    _, url = _pin()
    _, src = await _script_tag(client)
    monkeypatch.setattr(main, "_SCALAR_BUNDLE", tmp_path / "scalar.standalone.js")
    answer = await client.get(src, follow_redirects=False)
    assert answer.status_code == 307, answer.status_code
    assert answer.headers["location"] == url
