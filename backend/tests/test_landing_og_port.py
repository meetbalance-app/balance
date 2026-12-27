"""The share-card check shoots its own tree, never a server another clone left running (#2111, item 6).

`landing/scripts/gen-og-image.mjs --check` used the fixed port 41741 and reused whatever answered
there, so a second clone's check compared its cards against the first clone's landing. Without PORT
it now asks the OS for a free port and starts its own server; a running server is reused only when
PORT names it. The module is imported through node, the way `test_landing_board_capture.py` drives
`capture-board.mjs`; importing it must not start a render.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GEN = REPO_ROOT / "landing" / "scripts" / "gen-og-image.mjs"

# A server stands on the old fixed port while the port is chosen. When something else already holds
# that port the scenario is the same one, so a refused bind is not an error.
PROBE = """
import { createServer } from "node:http";
const squatter = createServer((_req, res) => res.end("another clone's landing"));
await new Promise((done) => squatter.once("error", done).listen(41741, done));
const mod = await import(process.env.MODULE_URL);
const env = JSON.parse(process.env.PROBE_ENV);
console.log(JSON.stringify(await mod.choosePort(env)));
squatter.close();
"""


def _choose(env: dict[str, str]) -> dict[str, Any]:
    node = shutil.which("node")
    assert node, "node builds the landing in CI and in the preflight; it must be on PATH here too"
    done = subprocess.run(
        [node, "--input-type=module", "-e", PROBE],
        env={**os.environ, "MODULE_URL": GEN.as_uri(), "PROBE_ENV": json.dumps(env)},
        capture_output=True, text=True, check=True, timeout=60,
    )
    assert "Using the Vite server already serving" not in done.stdout
    assert "Starting a throwaway Vite" not in done.stdout, "importing the module started a render"
    return json.loads(done.stdout.strip().splitlines()[-1])


def test_without_port_a_free_port_of_its_own_is_chosen_and_nothing_is_reused() -> None:
    chosen = _choose({})
    assert chosen["reuse"] is False
    assert isinstance(chosen["port"], int) and chosen["port"] > 0
    assert chosen["port"] != 41741


def test_a_port_named_in_the_environment_is_reused() -> None:
    assert _choose({"PORT": "3100"}) == {"port": 3100, "reuse": True}
