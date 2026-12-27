"""Rule R7 of ``scripts/check_public_tree.py``: no account number that could be someone's (#1318).

The fixtures carried IBANs with a valid check that are no published example: numbers made up with a
computed check, and numbers that may have come from a statement. A reader of the public tree cannot
tell the two apart, so the rule allows a valid IBAN only when it is one of the published examples,
and leaves a number whose check fails (``NL00…``) alone: no valid IBAN as written. Whether its
account part was invented too, the check cannot see (the check digits follow from it), so the
finding says so to whoever writes the next one.

The planted numbers are assembled with their check computed here, never written out: this file is
scanned by the same checker, and a literal would be a finding.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_module(name: str, path: Path):
    """Import a repo-level script by path, registered in sys.modules before exec (as in
    test_public_tree_rules.py: @dataclass resolves its own module there)."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GUARD = _load_module("check_public_tree", REPO_ROOT / "scripts" / "check_public_tree.py")


def _with_check(country: str, bban: str) -> str:
    """An IBAN with the check digits that make it valid, as a bank would issue it."""
    digits = "".join(str(int(ch, 36)) for ch in bban + country + "00")
    return f"{country}{98 - int(digits) % 97:02d}{bban}"


INVENTED = _with_check("NL", "ABNA" + "9" + "0" * 8 + "7")  # a made-up number, valid check
NOBODYS = "NL00" + INVENTED[4:]  # the same account with a check that fails
# An account whose check digits would be 97: written with 00 it passes the arithmetic too, and is
# still nobody's, because 00 is never issued.
NEVER_ISSUED = "NL00ABNA9" + "0" * 7 + "60"


def _rules(line: str) -> list[str]:
    return [f.rule_id for f in GUARD._scan_line("backend/tests/test_example.py", 1, line)]


def test_the_planted_numbers_are_what_this_file_says_they_are() -> None:
    assert GUARD._iban_check_holds(INVENTED)
    assert not GUARD._iban_check_holds(NOBODYS)
    assert INVENTED not in GUARD.EXAMPLE_IBANS
    assert GUARD._iban_check_holds(NEVER_ISSUED)
    assert _with_check("NL", NEVER_ISSUED[4:])[2:4] == "97"


@pytest.mark.parametrize(
    "line",
    [
        f'    counterparty_iban="{INVENTED}",',
        f"IBAN: {' '.join(INVENTED[i:i + 4] for i in range(0, len(INVENTED), 4))} | BIC: ABNANL2A",
        f'"20230301","WERKGEVER BV","{INVENTED}","","OV","Bij","2.500,00"',
        f"    acc = _account('acc_x', \"{INVENTED[:4]} {INVENTED[4:8]} {INVENTED[8:12]} {INVENTED[12:16]} {INVENTED[16:]} EUR\")",
    ],
)
def test_a_valid_iban_that_is_not_an_example_is_red(line: str) -> None:
    assert _rules(line) == ["iban_not_an_example"]


@pytest.mark.parametrize(
    "line",
    [
        f'    counterparty_iban="{NOBODYS}",',  # its check fails: nobody's account
        f'    counterparty_iban="{NEVER_ISSUED}",',  # check digits 00 are never issued
        '    iban="NL91ABNA0417164300",',  # the registry's example
        "IBAN: NL44 RABO 0123 4567 89 | BIC: RABONL2U",  # a bank's example, in groups
        "    creditor_id = 'NL11ZZZ123456780000'",  # a creditor id is no account
        f'    counterparty_iban="{INVENTED}",  # {GUARD.ALLOW_MARKER}',
        "    session_id = 'AB12CDEFGHIJKLMNOPQRST'",  # IBAN-shaped, but no country it knows that long
    ],
)
def test_an_example_a_failing_check_and_other_shapes_stay_green(line: str) -> None:
    assert _rules(line) == []


def test_the_finding_never_prints_the_number_it_refuses() -> None:
    [finding] = GUARD._scan_line("backend/tests/test_example.py", 7, f'iban="{INVENTED}"')
    assert INVENTED[8:] not in finding.line
    assert INVENTED[8:] not in finding.message
    assert finding.line.startswith('iban="' + INVENTED[:8])


def test_the_finding_does_not_offer_zeroed_check_digits_as_the_way_out() -> None:
    """The check digits follow from the account part: told only to write 00 there, a contributor
    keeps a copied account and turns the check green. The way out the finding names must say the
    account part is invented too."""
    [finding] = GUARD._scan_line("backend/tests/test_example.py", 7, f'iban="{INVENTED}"')
    assert "account part you invent" in finding.message


def test_a_finding_of_another_rule_on_that_line_does_not_print_it_either() -> None:
    """Every finding prints its line, and a line can break two rules: the private path's finding
    would print the account part the IBAN's finding masks."""
    private_dir = "private" + "/"  # assembled, so this file's own line is no pointer for the checker
    findings = GUARD._scan_line("backend/tests/test_example.py", 7, f'iban="{INVENTED}"  # {private_dir}notes.md')
    assert sorted(f.rule_id for f in findings) == ["iban_not_an_example", "private_path"]
    assert [f.rule_id for f in findings if INVENTED[8:] in f.line] == []


@pytest.mark.parametrize("iban", sorted(GUARD.EXAMPLE_IBANS))
def test_every_example_is_a_valid_iban_of_its_countrys_length(iban: str) -> None:
    """An entry with a typo would allow a number nobody chose, and refuse the example it meant."""
    assert len(iban) == GUARD.IBAN_LENGTHS[iban[:2]]
    assert GUARD._iban_check_holds(iban)


def test_the_tracked_tree_carries_no_iban_that_is_not_an_example() -> None:
    """The tree as it is published: file and line of every unlisted valid IBAN, never the number."""
    tracked = subprocess.run(  # list-form, no shell
        ["git", "ls-files", "-z"],  # git from PATH
        cwd=REPO_ROOT, capture_output=True, check=True,
    ).stdout.split(b"\x00")
    found: list[str] = []
    for item in tracked:
        rel = item.decode("utf-8")
        path = REPO_ROOT / rel
        if not rel or path.name == GUARD.SELF_NAME or GUARD._is_probably_binary(path):
            continue
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        found += [
            f"{rel}:{n}" for n, line in enumerate(lines, start=1)
            if GUARD.ALLOW_MARKER not in line and GUARD._unlisted_ibans(line)
        ]
    assert found == []
