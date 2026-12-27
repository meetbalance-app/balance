"""The board under the landing's hero is captured by a script, per currency on the English page (#1857).

`landing/scripts/capture-board.mjs` opens a live demo, crops its dashboard to the five cards the
board opens with and writes the WebP the landing shows. A demo cannot be reached from a test, so
this holds what can be held without one: the file each page and currency gets, the crop found from
the cards' positions, the refusal of a board whose amounts are in another currency, and the
address it opens. The module is imported through node, the way `test_landing_build_id.py` drives
`build-id.mjs`; importing it must not start a capture.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CAPTURE = REPO_ROOT / "landing" / "scripts" / "capture-board.mjs"
SCREENSHOTS = REPO_ROOT / "landing" / "public" / "screenshots"

# Each call is [function, *arguments]; a card list travels as JSON, a date as an ISO string.
PROBE = """
const mod = await import(process.env.MODULE_URL);
const out = [];
for (const [fn, ...args] of JSON.parse(process.env.CALLS)) {
  const real = fn === "lastWholeMonth" ? [new Date(args[0])] : fn === "isWebp" ? [Buffer.from(args[0], "base64")] : args;
  try { out.push({ ok: mod[fn](...real) }); } catch (err) { out.push({ error: err.message }); }
}
console.log(JSON.stringify(out));
"""


def _call(*calls: list[Any]) -> list[dict[str, Any]]:
    node = shutil.which("node")
    assert node, "node builds the landing in CI and in the preflight; it must be on PATH here too"
    done = subprocess.run(
        [node, "--input-type=module", "-e", PROBE],
        env={**os.environ, "MODULE_URL": CAPTURE.as_uri(), "CALLS": json.dumps(list(calls))},
        capture_output=True, text=True, check=True, timeout=60,
    )
    return json.loads(done.stdout)


def _one(*call: Any) -> Any:
    [result] = _call(list(call))
    assert "error" not in result, result["error"]
    return result["ok"]


def _refused(*call: Any) -> str:
    [result] = _call(list(call))
    assert "error" in result, f"{call[0]} gave {result.get('ok')!r} where it should refuse"
    return str(result["error"])


def _card(x: float, y: float, width: float, height: float) -> dict[str, float]:
    return {"x": x, "y": y, "width": width, "height": height}


# The demo's board at 1440 as the app lays it out: two notices about the demo's own box, then net
# worth beside safe to spend, the stat row, money flow beside spending pulse, and the table below.
NOTICE_1 = _card(96, 100, 1248, 44)
NOTICE_2 = _card(96, 156, 1248, 44)
NET_WORTH = _card(96, 240, 670, 129)
SAFE = _card(777, 240, 567, 129)
STATS = _card(96, 380, 1248, 76)
FLOW = _card(96, 467, 631, 196)
PULSE = _card(738, 467, 606, 196)
TABLE = _card(96, 700, 1248, 600)
BOARD = [NOTICE_1, NOTICE_2, NET_WORTH, SAFE, STATS, FLOW, PULSE, TABLE]


def test_importing_the_script_starts_no_capture() -> None:
    # A capture would need --demo and exit 2 with its usage line; the probe gets its answer instead.
    assert _one("boardFile", "en", "USD") == "board-en-usd.webp"


def test_each_page_and_currency_gets_its_file() -> None:
    assert [_one("boardFile", "en", c) for c in ("EUR", "USD", "GBP")] == [
        "board-en-eur.webp", "board-en-usd.webp", "board-en-gbp.webp",
    ]
    assert _one("boardFile", "nl", "EUR") == "board-nl.webp"
    assert _one("boardFile", "de", "EUR") == "board-de.webp"
    # Dutch and German keep their board in euros, and there is no other page or currency.
    assert "euros" in _refused("boardFile", "nl", "USD")
    assert "euros" in _refused("boardFile", "de", "GBP")
    assert "no landing page" in _refused("boardFile", "fr", "EUR")
    assert "no currency" in _refused("boardFile", "en", "JPY")


def test_every_board_on_the_landing_carries_a_name_the_script_writes() -> None:
    # The page asks for these names (`boardImage`, landing/src/prices.ts); a hand-named file, or
    # the old one-per-language `board-en.webp`, would be one the script can never replace.
    shots = sorted(p.name for p in SCREENSHOTS.glob("board-*.webp"))
    writable = {_one("boardFile", "en", c) for c in ("EUR", "USD", "GBP")} | {"board-nl.webp", "board-de.webp"}
    assert shots and set(shots) <= writable, f"{sorted(set(shots) - writable)} is no name capture-board.mjs writes"
    assert {"board-en-eur.webp", "board-nl.webp", "board-de.webp"} <= set(shots)
    prices = (REPO_ROOT / "landing" / "src" / "prices.ts").read_text(encoding="utf-8")
    assert "`/screenshots/board-en-${" in prices and "`/screenshots/board-${locale}.webp`" in prices


def test_the_crop_is_the_five_cards_under_the_notices() -> None:
    got = _one("boardClip", BOARD)
    assert got == {"clip": {"x": 96, "y": 240, "width": 1248, "height": 423}, "cards": [2, 3, 4, 5, 6]}


def test_the_crop_covers_a_card_that_ends_on_a_fraction_of_a_pixel() -> None:
    cards = [dict(c) for c in BOARD]
    cards[2]["y"] = cards[3]["y"] = 240.4  # net worth and safe to spend
    cards[6]["height"] = 196.3  # spending pulse ends at 663.3
    assert _one("boardClip", cards)["clip"] == {"x": 96, "y": 240, "width": 1248, "height": 424}


def test_cards_whose_tops_differ_by_less_than_a_pixel_are_one_row() -> None:
    cards = [dict(c) for c in BOARD]
    cards[3]["y"] = 240.8
    assert _one("boardClip", cards)["cards"] == [2, 3, 4, 5, 6]


def test_a_page_without_the_board_is_refused() -> None:
    # A login screen, or a board with net worth or safe to spend switched off: no two-card row.
    assert "no board" in _refused("boardClip", [NOTICE_1, STATS, TABLE])
    # Spending pulse switched off: the third row holds one card.
    assert "no board" in _refused("boardClip", [NET_WORTH, SAFE, STATS, _card(96, 467, 1248, 196), TABLE])


def test_a_board_that_is_not_the_landing_width_is_refused() -> None:
    # The same board in a window 100 px narrower: every row ends at 1244.
    narrow = [
        NOTICE_1, _card(96, 240, 600, 129), _card(707, 240, 537, 129), _card(96, 380, 1148, 76),
        _card(96, 467, 560, 196), _card(667, 467, 577, 196), TABLE,
    ]
    assert re.search(r"1148 CSS px wide, not 1248", _refused("boardClip", narrow))


def test_a_board_in_another_currency_is_refused() -> None:
    euro_board = "NET WORTH €76,080 SAFE TO SPEND €38,083.37 INCOME €3,840 total €3,696"
    assert _one("foreignSigns", euro_board, "USD") == ["€"]
    assert _one("foreignSigns", euro_board, "EUR") == []
    assert _one("foreignSigns", "NET WORTH $76,080 INCOME US$3,840 (USD)", "USD") == []
    assert _one("foreignSigns", "INCOME £3,840 · EUR 12", "USD") == ["£", "EUR"]
    # A word that holds a code is no amount.
    assert _one("foreignSigns", "EUROPE and the UK", "USD") == []


def test_the_address_names_the_household_and_a_whole_month() -> None:
    assert _one("boardUrl", "https://demo.meetbalance.app", "us", "2026-08") == (
        "https://demo.meetbalance.app/?household=us&month=2026-08"
    )
    assert "YYYY-MM" in _refused("boardUrl", "https://demo.meetbalance.app", "us", "August")
    assert _one("lastWholeMonth", "2026-09-30T12:00:00") == "2026-08"
    assert _one("lastWholeMonth", "2026-01-15T12:00:00") == "2025-12"


@pytest.mark.parametrize(
    ("name", "expected"), [("board-en-eur.webp", True), ("../og-image.png", False)]
)
def test_only_webp_bytes_count_as_webp(name: str, expected: bool) -> None:
    data = base64.b64encode((SCREENSHOTS / name).read_bytes()[:64]).decode()
    assert _one("isWebp", data) is expected
