"""The E2E suite draws its random tags and IBANs from node:crypto, never from Math.random (#2189).

CodeQL reads a value that reaches an IBAN or a name as a security context (js/insecure-randomness)
and flagged the three places that still drew from Math.random after stop 16, when the other specs
moved to node:crypto. The suite reads the same either way; the scanner does not.
"""

from __future__ import annotations

from pathlib import Path

E2E = Path(__file__).resolve().parents[2] / "frontend" / "e2e"


def test_no_e2e_file_names_math_random() -> None:
    found = [
        f"{path.relative_to(E2E)}:{number}"
        for path in sorted(E2E.rglob("*.ts"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if "Math.random" in line
    ]
    assert len(list(E2E.rglob("*.spec.ts"))) > 20, "the suite is where this test looks for it"
    assert found == []
