"""While the repository is private, the security contact names the mail address first (#1991).

GitHub's private vulnerability reporting form and the SECURITY.md on GitHub both answer 404 until
the repository is public and the owner switches the form on, so a reporter who took the first route
`security.txt` named found nothing. `REPO_PUBLIC` in landing/src/config.ts is the switch, and
`scripts/check_landing_claims.mjs` holds the contact to it: off, no GitHub address in security.txt
(source or built) and no SECURITY.md that names the form before the mail address. These tests drive
the gate's own function through node, the way test_check_landing_claims.py drives its patterns, run
it as a script over a throwaway tree, and hold the real tree to it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GATE = REPO / "scripts" / "check_landing_claims.mjs"
SOURCE_TXT = "landing/public/.well-known/security.txt"
BUILT_TXT = "landing/dist/.well-known/security.txt"
ADVISORY = "https://github.com/meetbalance-app/balance/security/advisories/new"
POLICY = "https://github.com/meetbalance-app/balance/blob/main/SECURITY.md"
MAIL = "support@meetbalance.app"

PROBE = """
const { securityContactFindings } = await import(process.env.GATE_URL);
const found = securityContactFindings(JSON.parse(process.env.FILES));
console.log(JSON.stringify(found.map((f) => [f.file, f.line])));
"""


def _node() -> str:
    node = shutil.which("node")
    assert node, "node runs this gate in CI and in the preflight; it must be on PATH here too"
    return node


def _config(public: bool) -> str:
    return f"export const REPO_PUBLIC: boolean = {'true' if public else 'false'};\n"


def _txt(*fields: str) -> str:
    return "# Balance: how to report a security problem privately (RFC 9116).\n" + "".join(f"{f}\n" for f in fields)


def _md(*routes: str) -> str:
    return "# Security Policy\n\n## Reporting a vulnerability\n\n" + "".join(f"- {r}\n" for r in routes)


MAIL_ONLY = _txt(f"Contact: mailto:{MAIL}", "Expires: 2027-09-28T00:00:00.000Z", "Preferred-Languages: en, nl")
MD_MAIL_FIRST = _md(f"**Email** (preferred): {MAIL}", f"GitHub, once the repository is public: <{ADVISORY}>")


def _findings(config: str, security_md: str, **security_txt: str) -> list[list[object]]:
    files = {"config": config, "securityMd": security_md, "securityTxt": security_txt or {SOURCE_TXT: MAIL_ONLY}}
    env = {**os.environ, "GATE_URL": GATE.as_uri(), "FILES": json.dumps(files)}
    out = subprocess.run(
        [_node(), "--input-type=module", "-e", PROBE],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return json.loads(out.stdout)


def test_the_tree_agrees_with_its_repository_public_switch() -> None:
    # One switch, whichever way it stands: the day of the flip changes it and the files, not this test.
    config = (REPO / "landing" / "src" / "config.ts").read_text(encoding="utf-8")
    security_txt = (REPO / SOURCE_TXT).read_text(encoding="utf-8")

    assert len(re.findall(r"^export const REPO_PUBLIC: boolean = (?:true|false);$", config, re.M)) == 1
    assert _findings(config, (REPO / "SECURITY.md").read_text(encoding="utf-8"), **{SOURCE_TXT: security_txt}) == []


def test_a_github_contact_is_refused_while_the_switch_is_off_even_second() -> None:
    txt = _txt(f"Contact: mailto:{MAIL}", f"Contact: {ADVISORY}", "Expires: 2027-09-28T00:00:00.000Z")
    assert _findings(_config(False), MD_MAIL_FIRST, **{SOURCE_TXT: txt}) == [[SOURCE_TXT, 3]]


def test_the_github_policy_is_refused_while_the_switch_is_off() -> None:
    txt = _txt(f"Contact: mailto:{MAIL}", "Expires: 2027-09-28T00:00:00.000Z", f"Policy: {POLICY}")
    assert _findings(_config(False), MD_MAIL_FIRST, **{SOURCE_TXT: txt}) == [[SOURCE_TXT, 4]]


def test_the_built_copy_is_held_to_the_switch_too() -> None:
    # The source can be right while the dist a box serves was built from the old file (#735).
    stale = _txt(f"Contact: {ADVISORY}", f"Contact: mailto:{MAIL}")
    assert _findings(_config(False), MD_MAIL_FIRST, **{SOURCE_TXT: MAIL_ONLY, BUILT_TXT: stale}) == [[BUILT_TXT, 2]]


def test_a_security_txt_without_the_mail_address_is_refused_while_the_switch_is_off() -> None:
    txt = _txt("Expires: 2027-09-28T00:00:00.000Z", "Preferred-Languages: en, nl")
    assert _findings(_config(False), MD_MAIL_FIRST, **{SOURCE_TXT: txt}) == [[SOURCE_TXT, 0]]


def test_security_md_naming_the_form_before_the_mail_address_is_refused_while_the_switch_is_off() -> None:
    form_first = _md(f"GitHub private vulnerability reporting (preferred): <{ADVISORY}>", f"Email: {MAIL}")
    assert _findings(_config(False), form_first) == [["SECURITY.md", 5]]
    assert _findings(_config(False), MD_MAIL_FIRST) == []


def test_switched_on_the_github_route_goes_first_again() -> None:
    txt = _txt(f"Contact: {ADVISORY}", f"Contact: mailto:{MAIL}", f"Policy: {POLICY}")
    form_first = _md(f"GitHub private vulnerability reporting (preferred): <{ADVISORY}>", f"Email: {MAIL}")
    assert _findings(_config(True), form_first, **{SOURCE_TXT: txt}) == []


def test_a_switch_it_cannot_read_is_a_finding_not_a_pass() -> None:
    config = "export const REPO_PUBLIC = import.meta.env.X === '1';\n"
    assert _findings(config, MD_MAIL_FIRST) == [["landing/src/config.ts", 0]]


def test_run_as_a_script_it_refuses_a_github_contact(tmp_path: Path) -> None:
    # A throwaway tree with the gate in its own scripts/: main() must read the switch, the source and
    # the built security.txt and SECURITY.md, not only export a function that would.
    (tmp_path / "scripts").mkdir()
    shutil.copy(GATE, tmp_path / "scripts" / GATE.name)
    for rel, text in {
        "landing/src/config.ts": _config(False),
        SOURCE_TXT: MAIL_ONLY,
        BUILT_TXT: _txt(f"Contact: {ADVISORY}", f"Contact: mailto:{MAIL}"),
        "SECURITY.md": MD_MAIL_FIRST,
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")

    out = subprocess.run(
        [_node(), f"scripts/{GATE.name}"], capture_output=True, text=True, timeout=120, cwd=tmp_path
    )

    assert out.returncode == 1, out.stdout + out.stderr
    assert f"{BUILT_TXT}:2" in out.stderr
    assert SOURCE_TXT not in out.stderr
