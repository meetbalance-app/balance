"""The licence gate must actually refuse the two licences it was built to refuse.

A gate that has never gone red is a claim, not a check. This one was written after two packages
walked into an AGPL-3.0 project unnoticed — ``react-leaflet`` under the Hippocratic Licence 2.1 and
``gsap`` under GreenSock's proprietary "standard no charge" terms — so the first thing to pin is
that both of those, presented exactly as their own metadata presents them, come back refused.

The second thing to pin is the direction of the rule, because it is the part that is easy to get
backwards: permissive code may be taken INTO an AGPL work, so Apache-2.0 passes; an unknown or
absent licence is a refusal rather than a shrug; and a compound expression is only as acceptable as
its least acceptable term.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

from check_dependency_licenses import classify  # noqa: E402


@pytest.mark.parametrize(
    "name,licence",
    [
        # The two that got in. Both strings are what the packages' own package.json carries.
        ("react-leaflet", "Hippocratic-2.1"),
        ("@react-leaflet/core", "Hippocratic-2.1"),
        ("gsap", "Standard 'no charge' license: https://gsap.com/standard-license."),
        # The rest of the class.
        ("something", "UNLICENSED"),
        ("something", "SEE LICENSE IN LICENSE.md"),
        ("something", "CC-BY-NC-4.0"),
        ("something", "CC-BY-ND-4.0"),
        ("something", "GPL-3.0-only"),
        # Silence is not a pass.
        ("something", ""),
        ("something", "   "),
    ],
)
def test_refuses_what_we_cannot_pass_on(name: str, licence: str) -> None:
    ok, explanation = classify(name, licence)
    assert not ok, f"{licence!r} was accepted; explanation was {explanation!r}"


@pytest.mark.parametrize(
    "licence",
    [
        "MIT",
        "Apache-2.0",  # one-way compatible INTO AGPL — this is the direction that is allowed
        "BSD-3-Clause",
        "ISC",
        "MPL-2.0",
        "LGPL-3.0-or-later",
        "CC-BY-4.0",
        "Apache-2.0 AND MIT",
        "Apache-2.0 OR BSD-3-Clause",
        "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0",
        # Spellings the ecosystem actually uses instead of the SPDX identifier.
        "Apache License 2.0",
        "Apache License, Version 2.0",
        "MIT License",
        "PSFL",
    ],
)
def test_accepts_what_agpl_can_absorb(licence: str) -> None:
    ok, explanation = classify("some-package", licence)
    assert ok, f"{licence!r} was refused: {explanation}"


def test_a_compound_is_only_as_good_as_its_worst_term() -> None:
    """'Apache-2.0 AND Hippocratic-2.1' binds us to both, so the Hippocratic half decides."""
    ok, explanation = classify("some-package", "Apache-2.0 AND Hippocratic-2.1")
    assert not ok
    assert "Hippocratic-2.1" in explanation


def test_a_manual_entry_is_used_instead_of_the_unparseable_field() -> None:
    """The prose-licence packages resolve through MANUAL, not through a guess at the text."""
    ok, explanation = classify("scipy", "Copyright (c) 2001-2002 Enthought, Inc. ... (whole text)")
    assert ok
    assert "BSD-3-Clause" in explanation


def test_manual_lookup_ignores_name_punctuation() -> None:
    """PyPI writes ``pyasn1_modules`` in METADATA and ``pyasn1-modules`` on the index."""
    ok, _ = classify("pyasn1_modules", "BSD")
    assert ok


def test_a_part_with_nothing_installed_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1365: CI ran this with no venv and no node_modules and printed "0 installed packages
    checked … OK" on every run. Nothing counted is a failure, not a pass."""
    import check_dependency_licenses as gate

    monkeypatch.setattr(gate, "REPO", tmp_path)
    (tmp_path / "THIRD-PARTY-NOTICES.md").write_text("\n".join(gate.NOTICE_REQUIRED), encoding="utf-8")
    assert gate.main([]) == 1
    out = capsys.readouterr().out
    assert "0 installed packages checked" in out
    assert "backend (Python): no installed package found" in out
    assert "landing (JavaScript): no installed package found" in out


def test_skip_landing_leaves_out_the_landing_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#2661: the gate on a box without landing/node_modules checks backend and frontend, says the
    landing was left out, and lists it as NOT RUN; an empty backend still fails, and so does a
    flag it does not know."""
    import check_dependency_licenses as gate

    monkeypatch.setattr(gate, "REPO", tmp_path)
    (tmp_path / "THIRD-PARTY-NOTICES.md").write_text("\n".join(gate.NOTICE_REQUIRED), encoding="utf-8")
    package = tmp_path / "frontend" / "node_modules" / "left-pad"
    package.mkdir(parents=True)
    (package / "package.json").write_text('{"name": "left-pad", "license": "MIT"}', encoding="utf-8")
    assert gate.main(["--skip-landing"]) == 1  # the backend has nothing installed
    out = capsys.readouterr().out
    assert "backend (Python): no installed package found" in out
    assert "landing (JavaScript): no installed package found" not in out
    meta = tmp_path / "backend" / ".venv" / "lib" / "python3.13" / "site-packages" / "six-1.0.dist-info"
    meta.mkdir(parents=True)
    (meta / "METADATA").write_text("Name: six\nLicense-Expression: MIT\n", encoding="utf-8")
    assert gate.main(["--skip-landing"]) == 0
    out = capsys.readouterr().out
    assert "2 installed packages checked" in out
    assert "landing (JavaScript): left out by --skip-landing" in out
    assert gate.main([]) == 1
    assert "landing (JavaScript): no installed package found" in capsys.readouterr().out
    assert gate.main(["--skip-frontend"]) == 2
