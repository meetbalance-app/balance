"""`frontend/scripts/check-figure-steps-coverage.mjs` reads a step op passed as a constant (#1995).

The four withheld ops are built as `op=OP_AMOUNT_UNREADABLE` and its siblings, and the gate read
only `op="literal"`: `amount_unreadable` reached the explain panel with no sentence, in English in
every locale, while the gate said OK. These tests drive the node script over a planted backend and
map, and over the real tree.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / "frontend" / "scripts" / "check-figure-steps-coverage.mjs"

MAP = """const EXACT: Record<string, string> = {
  "buffer.v1|buffer_total": "bufferTotal",
};
const ANY_FIGURE: Record<string, string> = {
  fx_rate_missing: "fxRateMissing",
};
"""


def _run(backend: Path, map_file: Path) -> subprocess.CompletedProcess[str]:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    return subprocess.run(
        [node, str(GATE), "--backend", str(backend), "--map", str(map_file)],
        cwd=REPO / "frontend",
        capture_output=True,
        text=True,
        timeout=60,
    )


def _plant(tmp_path: Path, source: str) -> tuple[Path, Path]:
    backend = tmp_path / "app"
    backend.mkdir()
    (backend / "trace.py").write_text(source, encoding="utf-8")
    map_file = tmp_path / "figure-steps.ts"
    map_file.write_text(MAP, encoding="utf-8")
    return backend, map_file


def test_an_op_passed_as_a_constant_the_map_lacks_is_red(tmp_path: Path) -> None:
    backend, map_file = _plant(
        tmp_path,
        'OP_ZZ_UNREADABLE = "zz_unreadable"\n\n\ndef build():\n    return CalcStep(op=OP_ZZ_UNREADABLE, label="x")\n',
    )

    done = _run(backend, map_file)

    assert done.returncode == 1, done.stdout
    assert "zz_unreadable" in done.stderr


def test_a_constant_imported_from_another_file_is_resolved(tmp_path: Path) -> None:
    backend, map_file = _plant(tmp_path, 'def build():\n    return CalcStep(op=figure_trace.OP_FX, label="x")\n')
    (backend / "figure_trace.py").write_text('OP_FX = "fx_rate_missing"\n', encoding="utf-8")

    done = _run(backend, map_file)

    assert done.returncode == 0, done.stderr
    assert "OK" in done.stdout


def test_a_constant_no_name_defines_is_red_not_silent(tmp_path: Path) -> None:
    backend, map_file = _plant(tmp_path, 'def build():\n    return CalcStep(op=OP_NOWHERE, label="x")\n')

    done = _run(backend, map_file)

    assert done.returncode == 1, done.stdout
    assert "OP_NOWHERE" in done.stderr


def test_the_real_backend_resolves_every_step_including_amount_unreadable() -> None:
    done = _run(REPO / "backend" / "app", REPO / "frontend" / "src" / "lib" / "figure-steps.ts")

    assert done.returncode == 0, done.stderr
