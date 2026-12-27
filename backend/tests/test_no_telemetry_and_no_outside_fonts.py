"""The build reports to nobody and fetches no font; the API page loads no font from outside (#1961).

README and the landing say "no telemetry". Measured on the tree as it was: `next build` reports
anonymous usage to Vercel unless `NEXT_TELEMETRY_DISABLED` is set, and the installer, the update
script and the release build all ran it without; `next/font/google` downloaded the app's four faces
from Google on every build, so a build without the internet failed and every build told Google it
ran; and the Scalar API page loads Inter and JetBrains Mono from fonts.scalar.com unless told not
to (`withDefaultFonts`).

THE FACES ARE THE SAME BYTES. The files under `frontend/public/fonts/` are the ones next/font
fetched on 4 October 2026 with its own user agent, compared byte for byte with the live build's
`.next/static/media`: the unhinted builds without a `prep` table, whose advances the design
comparisons were measured on. The hashes below pin them; a new file is a new measurement.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from httpx import AsyncClient

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
FONTS_CSS = FRONTEND / "src" / "app" / "fonts.css"

#: The 21 files next/font fetched for the four faces on 4 October 2026, by sha256.
_FACES = {
    "instrument-sans-v4-latin-ext.woff2": "21fac8da552a915e7a9fb84c5afaeb85d35507b2616346d592e78128c1cfe3e0",
    "instrument-sans-v4-latin.woff2": "6219bc4bfdfc5d9b2201dcdf046218b122a758f932e25ed5f168f929b7ca2311",
    "jetbrains-mono-v24-cyrillic-ext.woff2": "d2c25018631e008514b0cc05121554b51038987a10744515553d312de5cd2047",
    "jetbrains-mono-v24-cyrillic.woff2": "4188276a58108d04eb0c6f5b8c9e4b5ac2d9e31e81b2b4fa7da263b92f1b35c3",
    "jetbrains-mono-v24-greek.woff2": "0164d0c055dced93435b1d6c2986db2fb7d068ce21950c85b776695f56238b8a",
    "jetbrains-mono-v24-latin-ext.woff2": "d5f407e28185790518c49ec8738fa89916ddc99f793010d249165d0e2c2452cc",
    "jetbrains-mono-v24-latin.woff2": "d3dcdccdaba31643defe2317942155d4af3ee03951d058adbe8bc02b13e61b0a",
    "jetbrains-mono-v24-vietnamese.woff2": "61f80dfe8d21d3f79252bafe3805c49de2ea80391c8e707bbf4a454026ae3ee4",
    "lora-v37-cyrillic-ext.woff2": "2b5b8bd2a06fa5c3bf64ea5b32dbeb4281ec0ce6b1a36177f508a49a4b2b9267",
    "lora-v37-cyrillic.woff2": "73acb435eedf5fba501df7d943d6e67bd0e5be73f86b8d25780899773a429734",
    "lora-v37-latin-ext.woff2": "88c7f0ca330dfa9ac2115d91e43536f67c467df39ac29bb09da34e38623b4616",
    "lora-v37-latin.woff2": "b136a75b9f6d1513eaba6fe3525b31121f0de35c7c52c42c97d0dbe19633cc60",
    "lora-v37-math.woff2": "cab6e8d8c85b042f600a433b2698e1ae251817d55960b4fb852de11235ca624a",
    "lora-v37-symbols.woff2": "c17632f30b1e02c7045feecc02189da8d8f65038bcaec0a4d6f470ee47e12900",
    "lora-v37-vietnamese.woff2": "aa7b3d60d7373089f7129e2035df389bc931c71546cacbcffc9bd666949d8726",
    "newsreader-v26-latin-ext-italic.woff2": "750e9629f56ae71980f1dde315f5bdb6c81b49b13a8fec3246a4392853aa7ccd",
    "newsreader-v26-latin-ext.woff2": "cbca001188852d514d8654be7ddc97868f039bdf986b926ec5c985c117853cfd",
    "newsreader-v26-latin-italic.woff2": "a99fb127682b9af538780d21420037452197b0d37dfd273eb108f8a3665d5501",
    "newsreader-v26-latin.woff2": "01817351be3edfc1714fe6d60ddea6a22a169a5ebd033b50c7f9495e5d9c386a",
    "newsreader-v26-vietnamese-italic.woff2": "d5a170a88bdb4e21bcc743e8cf1a64835c8351f8e1d32dadd9cac77f2e718fbb",
    "newsreader-v26-vietnamese.woff2": "68ef9a14f1462e2218ecd03c39d26236402ff6a9e78da39ba5591a430a229824",
}


@pytest.mark.parametrize("script", ["install.sh", "scripts/apply_update.sh"])
def test_every_frontend_build_on_the_box_runs_with_telemetry_off(script: str) -> None:
    lines = (REPO / script).read_text(encoding="utf-8").splitlines()
    builds = [
        line for line in lines
        if "npm run build" in line and ("FRONTEND_DIR" in line or "cd frontend" in line)
    ]
    assert builds, f"{script}: no frontend build found"
    assert all("NEXT_TELEMETRY_DISABLED=1" in line for line in builds), builds


def test_the_release_build_runs_with_telemetry_off() -> None:
    workflow = (REPO / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    step = re.search(r"run: cd frontend && npm ci && npm run build\n", workflow)
    assert step, "the release build step moved"
    before = workflow[: step.start()].rsplit("- name:", 1)[-1]
    assert re.search(r'NEXT_TELEMETRY_DISABLED: "1"', before), before


@pytest.mark.asyncio
async def test_the_api_page_asks_scalar_for_no_fonts_of_its_own(client: AsyncClient) -> None:
    page = await client.get("/api/scalar")
    assert page.status_code == 200
    match = re.search(r"data-configuration='([^']+)'", page.text)
    assert match
    assert json.loads(match.group(1))["withDefaultFonts"] is False


def test_the_app_serves_its_four_faces_itself_from_the_bytes_next_font_fetched() -> None:
    layout = (FRONTEND / "src" / "app" / "layout.tsx").read_text(encoding="utf-8")
    assert "next/font" not in layout
    assert 'import "./fonts.css";' in layout
    css = FONTS_CSS.read_text(encoding="utf-8")
    named = re.findall(r'url\("\.\./\.\./public/fonts/([^"]+)"\)', css)
    assert sorted(set(named)) == sorted(_FACES)
    fonts = FRONTEND / "public" / "fonts"
    held = {name: hashlib.sha256((fonts / name).read_bytes()).hexdigest() for name in _FACES}
    assert held == _FACES
    # Every face keeps the family name the app has always rendered: help figures and the design
    # harness name "Instrument Sans" in so many words.
    families = set(re.findall(r'font-family: "([^"]+)";', css))
    assert {"Instrument Sans", "Newsreader", "Lora", "JetBrains Mono"} <= families
    for variable, family in {
        "--font-instrument": "Instrument Sans", "--font-newsreader": "Newsreader",
        "--font-lora": "Lora", "--font-mono": "JetBrains Mono",
    }.items():
        assert f'{variable}: "{family}", "{family} Fallback";' in css


def test_no_frontend_source_names_a_font_host() -> None:
    hosts = re.compile(r"fonts\.(googleapis|gstatic)\.com")
    named = [
        path.relative_to(REPO).as_posix()
        for path in (FRONTEND / "src").rglob("*")
        if path.suffix in {".ts", ".tsx", ".css", ".mjs"} and hosts.search(path.read_text(encoding="utf-8"))
    ]
    assert named == []
