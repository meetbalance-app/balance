"""`frontend/scripts/check-amount-sign.mjs` takes a sign glyph as the sign, never an operator (#1995).

The gate let an amount formatted through `Math.abs()` pass when any `+`, `-` or dash stood within
seven lines: the arithmetic `figure.applies + 0.005` cleared the auto-assign menu, which showed money
handed back in the income ink with no sign, and a call prettier split over lines, a `current -
previous` above it and the money core's `formatMinor` went unseen. The gate is a node script that
reads the tree it sits in, so each case copies it into a planted frontend.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
FRONTEND = REPO / "frontend"
GATE = FRONTEND / "scripts" / "check-amount-sign.mjs"


def _node() -> str:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    return node


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([_node(), str(root / "scripts" / GATE.name)], capture_output=True, text=True, timeout=60)


def _plant(tmp_path: Path, component: str) -> Path:
    root = tmp_path / "frontend"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(GATE, root / "scripts" / GATE.name)
    (root / "src" / "lib").mkdir(parents=True)
    shutil.copy(FRONTEND / "src" / "lib" / "utils.ts", root / "src" / "lib" / "utils.ts")
    (root / "src" / "components" / "reports").mkdir(parents=True)
    (root / "src" / "components" / "dashboard").mkdir(parents=True)
    (root / "src" / "components" / "dashboard" / "cashflow-waterfall.tsx").write_text(
        '{formatEur(Math.abs(st.bar.value), "row")}\n', encoding="utf-8"
    )
    (root / "src" / "components" / "card.tsx").write_text(component, encoding="utf-8")
    return root


AUTO_ASSIGN = """\
<span className={cn("num", figure.applies < 0 ? "text-income-text" : "text-text-muted")}>
  {formatEur(Math.abs(figure.applies), "row")}
</span>
{figure && figure.wanted > figure.applies + 0.005 && (
  <div>{t("budgets.auto.short")}</div>
)}
"""


@pytest.mark.parametrize(
    "component",
    [
        pytest.param(AUTO_ASSIGN, id="arithmetic plus beside a colour-only amount"),
        pytest.param("const delta = current - previous;\nreturn <b>{formatEur(Math.abs(delta))}</b>;\n", id="minus above"),
        pytest.param("return (\n  <b>\n    {formatEur(\n      Math.abs(d),\n    )}\n  </b>\n);\n", id="split over lines"),
        pytest.param("return <b>{formatMinor(minorOf(Math.abs(d), base))}</b>;\n", id="money core formatter"),
        pytest.param("// a dash — in a comment\nreturn <b>{formatEur(Math.abs(d))}</b>;\n", id="dash in a comment"),
        pytest.param('return <b>{empty ? "—" : formatEur(Math.abs(d))}</b>;\n', id="em dash placeholder"),
    ],
)
def test_an_amount_without_a_sign_glyph_is_red(tmp_path: Path, component: str) -> None:
    done = _run(_plant(tmp_path, component))

    assert done.returncode == 1, done.stdout
    assert "src/components/card.tsx" in done.stderr and "[AMOUNT-SIGN]" in done.stderr


@pytest.mark.parametrize(
    "component",
    [
        pytest.param('return <b>{d < 0 ? "−" : "+"}{formatEur(Math.abs(d))}</b>;\n', id="ternary glyph"),
        pytest.param('return <b>{d < 0 && "+"}\n{formatEur(Math.abs(d), "row")}</b>;\n', id="plus string"),
        pytest.param("return <b>&minus;{formatEur(Math.abs(d))}</b>;\n", id="entity"),
        pytest.param(
            'return t(diff >= 0 ? "kpi.more" : "kpi.less", { amount: formatEur(Math.abs(diff), "sum") });\n',
            id="the sign picks the sentence",
        ),
    ],
)
def test_an_amount_with_its_sign_passes(tmp_path: Path, component: str) -> None:
    done = _run(_plant(tmp_path, component))

    assert done.returncode == 0, done.stderr


def test_a_magnitude_allowance_whose_line_is_gone_is_red(tmp_path: Path) -> None:
    root = _plant(tmp_path, "export const x = 1;\n")
    (root / "src" / "components" / "dashboard" / "cashflow-waterfall.tsx").write_text("export {};\n", encoding="utf-8")

    done = _run(root)

    assert done.returncode == 1
    assert "[MAGNITUDE-STALE]" in done.stderr


def test_the_real_frontend_is_green() -> None:
    done = subprocess.run([_node(), str(GATE)], capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stderr
