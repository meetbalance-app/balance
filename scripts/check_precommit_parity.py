#!/usr/bin/env python3
"""Preflight is the authority; `.pre-commit-config.yaml` may only fire the same checks earlier.

`.pre-commit-config.yaml` is opt-in — it runs for a developer who has run `make hooks` and for
nobody else. So any hook id in it that preflight does not independently cover is a rule that binds
some contributors and not others, with nothing detecting the divergence. That is not hypothetical:
a `ruff-format` hook sat in that file for weeks enforcing a formatting rule preflight deliberately
does not, on the machines that happened to have installed it (removed 2026-08-21, #491).

WHAT PARITY MEANS HERE. Not that the two run the same command — they cannot; pre-commit runs on
staged files and preflight on the tree. It means every id has a named counterpart in
`scripts/release_preflight.sh` that covers the same ground, and that a NEW id fails this check until
somebody says which stage covers it. The mapping is written down rather than inferred, because
`gitleaks` → "gitleaks (full history)" is a judgement and a fuzzy name match would either miss it or
match anything.

THE TWO WHITESPACE HOOKS NOW HAVE A STAGE, and the story of how they got one is the warning this
file carries. They sat in UNCOVERED for months on the sentence *"prettier and ruff impose this on
the paths that matter"* — which measured nothing and was false in both halves, while 22 tracked
files carried the shape the hook rewrites (#598). `check_file_hygiene.py` covers them now.
`check-merge-conflict` is still uncovered and honestly so.

The lesson is about THIS dict rather than about whitespace: an UNCOVERED entry is the only place in
the parity check where prose stands in for a measurement, so it is the only place the check can be
wrong while passing. An entry must name something a later run can verify.

Run: python3 scripts/check_precommit_parity.py   (wired as a preflight stage)
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".pre-commit-config.yaml"
PREFLIGHT = ROOT / "scripts" / "release_preflight.sh"
LOCK = ROOT / "backend" / "uv.lock"

# id -> the string that must appear in a preflight run_stage line, or None with a reason.
COUNTERPART: dict[str, str | None] = {
    "gitleaks": "gitleaks",
    "ruff": "ruff check",
    "gen-env-example": "gen_env_example.py",
    "openapi-snapshot-check": "export_openapi_snapshot.py",
    # #598: these two were in UNCOVERED, on a reason that measured nothing. See the note below.
    "end-of-file-fixer": "check_file_hygiene.py",
    "trailing-whitespace": "check_file_hygiene.py",
}

# Deliberately uncovered, with the reason recorded so the absence is a decision and not a gap.
#
# THE LIST WAS THREE AND IS NOW ONE, and what went wrong with the other two is the reason this
# dict needs reading with suspicion rather than trust. `end-of-file-fixer` carried:
#
#     "prettier and ruff impose this on the paths that matter; no repo-wide stage"
#
# Measured, both halves were false: prettier runs on `**/*.{ts,tsx,js,mjs,css}` and never sees a
# `.py`, and `ruff check` runs without `ruff format` over the groups `E, F, I, B, SIM, S, UP, C4`
# — while `W391` lives in `W`. So "the paths that matter" were exactly the paths nobody covered,
# and the tree proved it: 22 tracked text files with a bad final newline, one with trailing
# whitespace, and the full gate green over all of them.
#
# The entry looked like the others: a real hook id, a plausible sentence, a stage-shaped
# justification. What it lacked is anything a later run can check. **An entry here must name
# something mechanical — a rule code, a path glob, a tool's own scope — or it is an opinion with a
# green tick on it.** The one below does: a conflict marker is a syntax error in every language
# this repo compiles, so it cannot reach a commit that builds.
UNCOVERED: dict[str, str] = {
    "check-merge-conflict": "a conflict marker cannot survive a commit that compiles; nothing gates it repo-wide",
}


def hook_ids(text: str) -> list[str]:
    return re.findall(r"^\s*-\s*id:\s*([A-Za-z0-9._-]+)\s*$", text, flags=re.M)


def hook_ruff_rev(text: str) -> str | None:
    """The version tag on the ruff-pre-commit repo block, without its leading `v`."""
    match = re.search(
        r"-\s*repo:\s*https://github\.com/astral-sh/ruff-pre-commit\s*\n\s*rev:\s*v?([0-9][^\s]*)",
        text,
    )
    return match.group(1) if match else None


def locked_ruff(text: str) -> str | None:
    """The ruff the gate actually runs: the version `uv.lock` resolves, not the `>=` floor."""
    match = re.search(r'^name = "ruff"\nversion = "([^"]+)"', text, flags=re.M)
    return match.group(1) if match else None


def main() -> int:
    if not CONFIG.exists():
        print("[precommit-parity] no .pre-commit-config.yaml — nothing to check.")
        return 0

    ids = hook_ids(CONFIG.read_text())
    if not ids:
        print("[precommit-parity] FAIL: no hook ids found — the parser or the file changed shape.")
        return 1

    # EVERY NON-COMMENT LINE, not only the `run_stage` ones. A stage's command runs to several
    # lines — `run_stage "backend: OpenAPI snapshot drift" bash -c '…'` carries the script name three
    # lines down — so matching the stage line alone reported a stage that plainly exists as missing.
    # Comments are stripped so a counterpart cannot be satisfied by prose ABOUT a stage.
    preflight = "\n".join(
        line for line in PREFLIGHT.read_text().splitlines() if not line.lstrip().startswith("#")
    )

    problems: list[str] = []
    for hook_id in ids:
        if hook_id in UNCOVERED:
            continue
        needle = COUNTERPART.get(hook_id)
        if needle is None:
            problems.append(
                f"{hook_id}: no preflight counterpart recorded. Either add the stage that covers it "
                f"and map it in COUNTERPART, or record it in UNCOVERED with the reason. An opt-in "
                f"hook that preflight does not cover is a rule for some contributors only."
            )
            continue
        if needle not in preflight:
            problems.append(
                f"{hook_id}: mapped to a preflight stage containing {needle!r}, and no run_stage line "
                f"has it. The stage was renamed or removed; the hook now enforces something the gate "
                f"does not."
            )

    stale = [k for k in {**COUNTERPART, **UNCOVERED} if k not in ids]
    for hook_id in stale:
        problems.append(f"{hook_id}: mapped here but no longer in .pre-commit-config.yaml — drop the entry.")

    # AND THE RUFF HOOK RUNS THE RUFF THE GATE RUNS. Mapping the id to a stage says the two cover
    # the same ground; it says nothing about them agreeing on the rules, and a ruff version IS its
    # rule set. The file's own comment records what that costs: the rev sat on v0.7.4 while the
    # project ran 0.16.3 and the hook blocked a commit over UP038, a rule newer ruff has dropped —
    # a lint hook that disagrees with the gate trains people to reach for --no-verify.
    #
    # AGAINST THE LOCK, NOT THE `>=` FLOOR. The floor is `ruff>=0.16.2` and has not moved since
    # February; what preflight executes is whatever `uv.lock` resolves. Dependabot bumps the lock
    # and cannot know this YAML file exists, so the drift reopens on its own every few weeks —
    # measured 4 September 2026, one patch wide within the hour of a green bump.
    rev, locked = hook_ruff_rev(CONFIG.read_text()), locked_ruff(LOCK.read_text()) if LOCK.exists() else None
    if rev is None or locked is None:
        problems.append(
            "ruff version parity: could not read "
            f"{'the hook rev' if rev is None else 'the locked ruff'} — the file changed shape, so "
            "this check is measuring nothing and says so instead of passing."
        )
    elif rev != locked:
        problems.append(
            f"ruff version parity: the hook pins v{rev} and backend/uv.lock resolves {locked}. "
            f"Set `rev: v{locked}` on the ruff-pre-commit block, so the hook enforces the rules the "
            f"gate enforces."
        )

    if problems:
        print(f"[precommit-parity] {len(problems)} problem(s):")
        for problem in problems:
            print(f"  - {problem}")
        return 1

    covered = len(ids) - len([i for i in ids if i in UNCOVERED])
    print(
        f"[precommit-parity] OK — {len(ids)} hook id(s): {covered} with a preflight counterpart, "
        f"{len(ids) - covered} recorded as deliberately uncovered; ruff hook and lock both on "
        f"{locked}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
