#!/usr/bin/env python3
"""Fail the build on a dependency licence we cannot pass on under AGPL-3.0.

WHY THIS EXISTS. Balance is AGPL-3.0. Nothing checked that its dependencies could be
redistributed under it: ``audit_dependencies.sh`` reads advisories, ``check_public_tree.py``'s R6
checks that OUR OWN ``LICENSE`` exists and carries the AGPL text, and the release SBOM is an
artefact of a tag rather than a gate. So the whole class was unguarded, and two packages walked in
through it — ``react-leaflet`` and ``@react-leaflet/core`` under the Hippocratic Licence 2.1, which
restricts what the software may be USED for, and ``gsap``, whose "standard no charge" licence is
proprietary and ships no licence text at all. Both were removed on 2026-08-16; this is the gate
that stops the next one.

WHAT "COMPATIBLE" MEANS HERE, because the direction matters and is easy to get backwards. AGPL-3.0
is the licence of OUR work. Permissive code (MIT, BSD, ISC, Apache-2.0) may be taken INTO an AGPL
work — the reverse is not true, and nothing here claims it is. Weak copyleft (MPL-2.0, LGPL) is
compatible with conditions that bite on distribution, not on use. What we cannot accept is anything
that adds restrictions we may not pass on (AGPL-3.0 §7), anything proprietary, and anything whose
licence cannot be determined at all — an unknown licence is a failure, never a pass.

WHAT IT READS. Installed metadata, not manifests: a manifest states an intent and the installed
tree states the fact.
  - Python: ``backend/.venv/lib/python3.*/site-packages/*.dist-info/METADATA``
  - JavaScript: ``license`` in ``node_modules/**/package.json`` under ``frontend`` and ``landing``

WHAT IT DOES NOT COVER is printed on every run rather than left to be assumed. A gate that reports
"clean" without saying what it looked at is worth nothing.

``--skip-landing`` leaves the landing out, for ``release_preflight.sh`` on a box where
``landing/node_modules`` is not installed: the gate then lists the landing's licences as NOT RUN, as it
does the landing's other checks (#2661). Without it a part with nothing installed fails, which is
what CI runs.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------------------------------
# The allowlist. An SPDX identifier here may be redistributed inside an AGPL-3.0 work.
#
# Weak copyleft is listed WITH its condition, because "allowed" is not "free of obligation":
# MPL-2.0 and LGPL oblige us to pass on the licence text and, for LGPL, to keep relinking possible.
# Those obligations are met in THIRD-PARTY-NOTICES.md, not here.
# ---------------------------------------------------------------------------------------------
ALLOWED = {
    "0BSD",
    "Apache-2.0",
    "BlueOak-1.0.0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "CC0-1.0",
    "CC-BY-4.0",  # attribution only — no NonCommercial, no NoDerivatives
    "ISC",
    "LGPL-3.0-or-later",  # weak copyleft: licence text + relinking (THIRD-PARTY-NOTICES.md)
    "MIT",
    "MIT-0",
    "MIT-CMU",
    "MPL-2.0",  # weak copyleft, file-level; §3.3 makes it explicitly (A)GPL-compatible
    "OFL-1.1",
    "PSF-2.0",
    "Python-2.0",
    "Unlicense",
    "Zlib",
    # Our own packages.
    "AGPL-3.0-only",
    "AGPL-3.0-or-later",
}

# ---------------------------------------------------------------------------------------------
# Packages whose metadata cannot be classified by machine, with the licence established by hand.
#
# This list is the discipline, not a convenience: without it every unparseable licence lands in the
# same bucket as a genuinely unknown one, and a new unclassifiable package would pass unnoticed
# because six others already do. Every entry names what was read and where. Same rule as
# `.osv-scanner.toml`: an entry is a claim, and a claim that stops being true has to go.
# ---------------------------------------------------------------------------------------------
MANUAL: dict[str, tuple[str, str]] = {  # keys are canonical(name)
    # --- Python: prose in the `License:` field instead of an SPDX identifier ---
    "scipy": ("BSD-3-Clause", "METADATA carries the full BSD-3 copyright text instead of an id"),
    "reportlab": ("BSD-3-Clause", "'BSD license (see license.txt for details)'"),
    "mt-940": ("BSD-3-Clause", "declares bare 'BSD'; LICENSE in the dist-info is 3-clause"),
    "pyasn1-modules": ("BSD-2-Clause", "declares bare 'BSD'; LICENSE in the dist-info is 2-clause"),
    "libcst": ("MIT", "'All contributions towards LibCST are MIT licensed.' (dev-only)"),
    "requests-oauthlib": ("BSD-3-Clause", "License: ISC vs a BSD classifier; the shipped LICENSE is BSD-3"),
    "prometheus-fastapi-instrumentator": ("ISC", "License: ISC; classifier says only 'OSI Approved'"),
    "uvloop": ("MIT", "License: MIT with both Apache and MIT classifiers; LICENSE-MIT governs"),
    "atheris": ("Apache-2.0", "no License field; the LICENSE in the dist-info is Apache 2.0 (dev-only, #1754)"),
    "graphql-core": ("MIT", "'MIT license'; the classifier and the LICENSE in the dist-info are MIT (dev-only, via schemathesis, #1752)"),
}

# Package name -> reason, for packages whose licence file must travel with a distribution.
# Recorded here so the notice file and the gate cannot drift apart silently.
NOTICE_REQUIRED = {
    "playwright": "Apache-2.0 §4(d): the package ships a NOTICE and it is a RUNTIME dependency "
    "(report PDF rendering dynamic-imports it — frontend/src/lib/report-pdf-finish.ts)",
    "playwright-core": "Apache-2.0 §4(d): ships a NOTICE",
    "requests": "Apache-2.0 §4(d): ships a NOTICE",
    "prometheus_client": "Apache-2.0 §4(d): ships a NOTICE",
}

SPDX_SPLIT = re.compile(r"\s+(?:AND|OR|and|or)\s+|[()]")


def normalise(raw: str) -> list[str]:
    """Split a licence expression into the identifiers it is made of.

    A compound expression is acceptable only if EVERY term is — 'Apache-2.0 AND LGPL-3.0-or-later'
    binds us to both, and an OR still has to be satisfiable by something we allow.
    """
    cleaned = raw.strip().strip('"').replace("Licence", "License")
    # Common spellings that are the same licence.
    aliases = {
        "Apache 2.0": "Apache-2.0",
        "Apache License 2.0": "Apache-2.0",
        "Apache License, Version 2.0": "Apache-2.0",
        "Apache Software License": "Apache-2.0",
        "BSD License": "BSD-3-Clause",
        "ISC License": "ISC",
        "MIT License": "MIT",
        "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
        "PSFL": "PSF-2.0",
        "Python Software Foundation License": "PSF-2.0",
        "The MIT License": "MIT",
    }
    cleaned = aliases.get(cleaned, cleaned)
    parts = [p.strip() for p in SPDX_SPLIT.split(cleaned) if p.strip()]
    return parts or [cleaned]


def python_packages() -> tuple[list[tuple[str, str, str]], list[str]]:
    """(name, licence, source) for every installed backend package, plus what could not be read."""
    found: list[tuple[str, str, str]] = []
    blind: list[str] = []
    roots = sorted((REPO / "backend" / ".venv" / "lib").glob("python3.*/site-packages"))
    if not roots:
        return found, ["backend/.venv is not installed — no Python package was checked"]

    for dist in sorted(roots[0].glob("*.dist-info")):
        meta = dist / "METADATA"
        if not meta.exists():
            blind.append(f"{dist.name}: no METADATA")
            continue
        name = ""
        expression = ""
        classifiers: list[str] = []
        for line in meta.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                break  # headers end at the first blank line; the body is the long description
            if line.startswith("Name: "):
                name = line[6:].strip()
            elif line.startswith("License-Expression: "):
                expression = line[20:].strip()
            elif line.startswith("License: ") and not expression:
                value = line[9:].strip()
                # Prose, not an identifier — leave it to MANUAL rather than guess.
                if len(value) < 60 and "\n" not in value:
                    expression = value
            elif line.startswith("Classifier: License ::"):
                classifiers.append(line.split("::")[-1].strip())
        if not name:
            blind.append(f"{dist.name}: no Name in METADATA")
            continue
        if not expression and classifiers:
            expression = classifiers[-1]
        found.append((name, expression, f"backend/.venv/…/{dist.name}/METADATA"))
    return found, blind


def node_packages(project: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """(name, licence, source) for every installed package under a node project."""
    found: list[tuple[str, str, str]] = []
    blind: list[str] = []
    modules = REPO / project / "node_modules"
    if not modules.is_dir():
        return found, [f"{project}/node_modules is not installed — no JS package was checked"]

    candidates = list(modules.glob("*/package.json")) + list(modules.glob("@*/*/package.json"))
    for manifest in sorted(candidates):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
        except (json.JSONDecodeError, OSError):
            blind.append(f"{manifest.relative_to(REPO)}: unreadable")
            continue
        name = data.get("name") or manifest.parent.name
        licence = data.get("license") or data.get("licenses") or ""
        if isinstance(licence, list):  # the deprecated array form
            licence = " OR ".join(
                item.get("type", "") for item in licence if isinstance(item, dict)
            )
        elif isinstance(licence, dict):
            licence = licence.get("type", "")
        found.append((name, str(licence), str(manifest.relative_to(REPO))))
    return found, blind


def canonical(name: str) -> str:
    """PyPI and npm disagree with themselves about case and separators; the list should not."""
    return name.strip().lower().replace("_", "-")


def classify(name: str, licence: str) -> tuple[bool, str]:
    """(ok, explanation). Anything not positively allowed fails — silence is never a pass."""
    key = canonical(name)
    if key in MANUAL:
        established, why = MANUAL[key]
        if established in ALLOWED:
            return True, f"manual: {established} — {why}"
        return False, f"manual: {established} is not on the allowlist — {why}"
    if not licence.strip():
        return False, "no licence declared"
    if licence.strip().upper() in {"UNLICENSED", "SEE LICENSE IN LICENSE", "PROPRIETARY"}:
        return False, f"not redistributable: {licence!r}"
    if licence.strip().upper().startswith("SEE LICENSE IN"):
        return False, f"licence not declared, only referenced: {licence!r}"
    terms = normalise(licence)
    unknown = [t for t in terms if t not in ALLOWED]
    if unknown:
        return False, f"{licence!r} — not on the allowlist: {', '.join(unknown)}"
    return True, licence


def main(argv: list[str]) -> int:
    if argv not in ([], ["--skip-landing"]):
        print("usage: check_dependency_licenses.py [--skip-landing]", file=sys.stderr)
        return 2
    sections: list[tuple[str, list[tuple[str, str, str]], list[str]]] = []
    py, py_blind = python_packages()
    sections.append(("backend (Python)", py, py_blind))
    for project in ("frontend",) if argv else ("frontend", "landing"):
        js, js_blind = node_packages(project)
        sections.append((f"{project} (JavaScript)", js, js_blind))

    failures: list[str] = []
    blind_spots: list[str] = ["landing (JavaScript): left out by --skip-landing, so nothing of it was checked"] if argv else []
    counted = 0
    per_licence: dict[str, int] = {}

    for label, packages, blind in sections:
        blind_spots.extend(f"{label}: {item}" for item in blind)
        # NOTHING COUNTED IS A FAILURE, NOT A PASS (#1365). CI ran this in a job with no venv and
        # no node_modules and printed "0 installed packages checked … OK" on every run; Dependabot's
        # auto-merge leans on that job. A part with nothing installed was measured by no one.
        if not packages:
            failures.append(f"  {label}: no installed package found — install it first "
                            "(`uv sync` in backend, `npm ci` in frontend and landing)")
        for name, licence, source in packages:
            counted += 1
            ok, explanation = classify(name, licence)
            key = licence.strip() or "(none)"
            per_licence[key] = per_licence.get(key, 0) + 1
            if not ok:
                failures.append(f"  {label}: {name} — {explanation}\n      read from {source}")

    print(f"[licences] {counted} installed packages checked against the AGPL-3.0 allowlist")
    for licence, count in sorted(per_licence.items(), key=lambda kv: (-kv[1], kv[0]))[:12]:
        print(f"           {count:>4}  {licence}")

    notices = REPO / "THIRD-PARTY-NOTICES.md"
    if not notices.exists():
        failures.append(
            "  THIRD-PARTY-NOTICES.md is missing — Apache-2.0 §4(d), LGPL and CC-BY all "
            "require a notice that travels with the work"
        )
    else:
        # Case-insensitive: a notice file writes "Requests" as a heading and the package is
        # "requests". The check is that the component is NAMED, not how it is capitalised.
        text = notices.read_text(encoding="utf-8", errors="replace").lower()
        for package, reason in NOTICE_REQUIRED.items():
            if package.lower() not in text:
                failures.append(f"  THIRD-PARTY-NOTICES.md does not mention {package} — {reason}")

    print("\n[licences] NOT covered by this check:")
    print("           · packages that are declared but not installed (platform-conditional wheels,")
    print("             optional npm deps for other operating systems) — the tree is the source")
    print("           · what a licence REQUIRES of us; only whether we may redistribute it at all")
    print("           · vendored files that came in outside a package manager (fonts, data")
    print("             extracts): their notices are in THIRD-PARTY-NOTICES.md; here only the")
    print("             four entries in NOTICE_REQUIRED are verified to be present. The fonts")
    print("             are checked by scripts/check_font_stacks.py; the data extracts by nothing")
    print("           · the landing's and frontend's own bundled OUTPUT, only their inputs")
    for item in blind_spots:
        print(f"           · {item}")

    if failures:
        print(f"\n[licences] FAIL — {len(failures)} problem(s): a package we cannot pass on under "
              "AGPL-3.0, or a part with nothing installed to check:")
        for failure in failures:
            print(failure)
        print(
            "\n           Fix by removing the dependency, replacing it, or — if the licence really "
            "is\n           acceptable — adding it to ALLOWED or MANUAL in this file WITH the "
            "reason and\n           what you read to establish it."
        )
        return 1

    print("\n[licences] OK — every installed dependency may be redistributed under AGPL-3.0")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
