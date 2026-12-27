#!/usr/bin/env python3
"""No write token beside outside code or at the top, pip pinned by hash, one uv, and no download
before its upload (#1366, #1771, #1772).

WHY THIS EXISTS. #1432 split `release.yml` and `help-wiki.yml` so that every job running `npm ci`,
a build, `npx` or a `pip install` holds a token that can only read, and pinned every
`pip install uv`. Two pull requests merged minutes later, and each brought a bare `pip install uv`
back. Both rules were a comment and a convention, and nothing read them.

WHAT IT READS. Every `.github/workflows/*.yml` and `*.yaml` (GitHub runs both, and until #1594
this gate read only the first), and `install.sh`, line by line, as its sibling
`check_workflow_path_filters.py` does (stdlib only, no YAML parser):

  * every `pip install` installs from a requirements file with `--require-hashes` (#1772): a
    version alone pins a name, not the file behind it. uv's
    version lives in `.github/requirements/uv.txt`; a `pip install` that names uv itself still says
    `uv==<version>`, and every place that states a uv version states one;
  * no workflow grants a write scope at its top level (#1771): every job would inherit it, and a
    job that needs to write says so itself;
  * `install.sh` names that same version once, as `UV_VERSION=<version>`, and fetches Astral's
    release archive for `${UV_VERSION}` and no other. It used to fetch the unversioned installer,
    so a self-hoster ran whatever uv was latest while CI tested the pin (#1366). It states the
    archive's sha256 once per architecture (`UV_SHA256_X86_64=`, `UV_SHA256_AARCH64=`), and
    neither it nor `scripts/apply_update.sh`, which reads those lines, fetches Astral's installer
    script at all: that script was piped into sh, so what ran was whatever the URL served on the
    day (#1756);
  * a job whose token can write anything — any scope set to `write`, the signing identity
    (`id-token: write`) included, or `write-all` — runs no package manager: any `npm <command>`,
    `npx`, `pip install`, `pipx`, `uv sync|run|pip|tool`, `uvx`, `yarn`, `pnpm`. Until #1594 only
    four scopes counted, and `issues: write` beside an `npm ci` passed. The token is the job's own
    `permissions:`, else the workflow's. A workflow with neither gets the repository default,
    which can be write, so it counts as write;
  * an artefact a step downloads by name was uploaded earlier in the same job, or by a job this one
    needs, directly or through another. `release.yml` downloaded the frontend bundle in the job
    that builds it, before the step that uploads it, and nothing runs that workflow before the
    first `v*` tag does: the tag would have been the test. An upload named after a value of its
    job's matrix (`frontend-bundle-${{ matrix.arch }}`) counts once for each value that matrix
    lists (#2085), and as written, for a download in a matrix job of its own.

WHAT IT CANNOT SEE. A build that is not a package manager (`make`, `docker build`, `python -m
build`), and a script that calls one: it reads the `run:` line, not what the line runs. A download
by `pattern:` names no one artefact and one from another run (`run-id:`) names none of this run's,
so neither is read. An artefact uploaded by any other action or by a called workflow is not seen,
so a download of it reads as early. In `install.sh` it reads the version line and the installer's
URL, not the condition around them: `backend/tests/test_install_pins_uv.py` runs that block,
and `backend/tests/test_update_pins_uv.py` the updater's. It cannot tell a pinned hash from a
wrong one: the release's `.sha256` files are the source, and the install-test workflow downloads
the archive for real.

Whole-line comments are skipped, so a comment may name what a job must not run. Of the actions a
job `uses:`, only the two artefact actions are read.

Runs standalone (stdlib only): python3 scripts/check_workflow_hardening.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
UV_REQUIREMENTS = Path(__file__).resolve().parents[1] / ".github" / "requirements" / "uv.txt"
INSTALLER = Path(__file__).resolve().parents[1] / "install.sh"
UPDATER = Path(__file__).resolve().parents[1] / "scripts" / "apply_update.sh"

_PIP_INSTALL = re.compile(r"\bpip3?\s+install\s+(.*)$")
# `uv` as its own argument, and whatever version spec is glued to it (`==0.11.17`, `>=0.11`, none).
_UV_ARG = re.compile(r"""(?:^|\s)["']?uv(?![\w-])([^\s"']*)""")
_PINNED = re.compile(r"==[\w.+-]+")
# install.sh states its uv once, and names it in the URL of Astral's installer (#1366).
_INSTALLER_UV = re.compile(r"UV_VERSION=([\w.+-]+)\s*$")
_REQUIREMENTS_UV = re.compile(r"uv==([\w.+-]+)")
# Astral's installer SCRIPT, piped into sh until #1756: a finding wherever it appears.
_ASTRAL = re.compile(r"""astral\.sh/uv/(?:([^/\s"']+)/)?install\.sh""")
# The release archive that replaced it, and the sha256 it is checked against per architecture.
_UV_ARCHIVE = re.compile(r"""github\.com/astral-sh/uv/releases/download/([^/\s"']+)/uv-""")
_UV_SHA256 = re.compile(r"(UV_SHA256_(?:X86_64|AARCH64))=([0-9a-f]{64})\s*$")
_OUTSIDE_CODE = re.compile(
    r"\bnpm\s+[a-z]|\bnpx\b|\bpip3?\s+install\b|\bpipx\b"
    r"|\buv\s+(?:sync|run|pip|tool)\b|\buvx\b|\byarn\b|\bpnpm\b"
)
# A step that uploads or downloads an artefact; its `with:` block names which (#1366).
_ARTEFACT = re.compile(r"\buses:\s*actions/(upload|download)-artifact@")
# A value of the job's matrix in an artefact's name (#2085).
_MATRIX_REF = re.compile(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}")
# `write-all`, or any scope set to `write` (#1594): the scope's name is what the finding reports.
_WRITES = re.compile(r"\b(write-all)\b|\b([a-z][a-z-]*):\s*write\b(?!-)")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _block(lines: list[str], start: int, indent: int) -> list[str]:
    """The lines after `start`, up to the next non-blank line indented `indent` or less."""
    out: list[str] = []
    for line in lines[start + 1 :]:
        if line.strip() and _indent(line) <= indent:
            break
        out.append(line)
    return out


def _permissions(lines: list[str], indent: int) -> str | None:
    """The `permissions:` key at `indent`, its inline value and its block, or None without one."""
    for i, line in enumerate(lines):
        if _indent(line) == indent and line.strip().startswith("permissions:"):
            return "\n".join([line, *_block(lines, i, indent)])
    return None


def _jobs(lines: list[str]) -> dict[str, list[str]]:
    """Each job under `jobs:`, with the non-blank lines beneath its key."""
    start = next((i for i, line in enumerate(lines) if line.rstrip() == "jobs:"), None)
    if start is None:
        return {}
    body = [line for line in _block(lines, start, 0) if line.strip()]
    if not body:
        return {}
    job_indent = _indent(body[0])
    jobs: dict[str, list[str]] = {}
    name = ""
    for line in body:
        if _indent(line) == job_indent:
            name = line.strip().split(":", 1)[0]
            jobs[name] = []
        else:
            jobs[name].append(line)
    return jobs


def _needs(body: list[str]) -> set[str]:
    """The jobs a job lists under `needs:`, inline (`a`, `[a, b]`) or one `- a` per line."""
    key = _indent(body[0])
    for i, line in enumerate(body):
        if _indent(line) != key or not line.strip().startswith("needs:"):
            continue
        # A trailing comment is not a job name.
        items = line.split(":", 1)[1].split(" #", 1)[0].strip().strip("[]").split(",")
        for later in body[i + 1 :]:
            if _indent(later) < key or not later.strip().startswith("- "):
                break
            items.append(later.strip()[2:].split(" #", 1)[0])
        return {item.strip().strip("'\"") for item in items if item.strip()}
    return set()


def _upstream(job: str, needs: dict[str, set[str]]) -> set[str]:
    """Every job `job` waits for, directly or through another."""
    seen: set[str] = set()
    todo = list(needs.get(job, ()))
    while todo:
        other = todo.pop()
        if other not in seen:
            seen.add(other)
            todo.extend(needs.get(other, ()))
    return seen


def _artefacts(body: list[str]) -> list[tuple[int, str, str]]:
    """(line, `upload` or `download`, name) for each artefact step that names its artefact."""
    found: list[tuple[int, str, str]] = []
    for i, line in enumerate(body):
        step = _ARTEFACT.search(line)
        if step is None:
            continue
        key = step.start()  # `with:` sits in the column of `uses:`
        rest: list[str] = []
        for later in body[i + 1 :]:
            if _indent(later) < key:
                break
            rest.append(later)
        at = next((j for j, later in enumerate(rest)
                   if _indent(later) == key and later.strip().startswith("with:")), None)
        block = _block(rest, at, key) if at is not None else []
        inputs = {
            k.strip(): v.split(" #", 1)[0].strip().strip("'\"")
            for k, _, v in (entry.strip().partition(":") for entry in block
                            if _indent(entry) == _indent(block[0]))
        }
        if inputs.get("name") and "run-id" not in inputs:
            found.append((i, step.group(1), inputs["name"]))
    return found


def _matrix(body: list[str]) -> dict[str, set[str]]:
    """The values each key of a job's matrix takes: `key: [a, b]`, `key: a`, and `- key: a` under `include:`."""
    start = next((i for i, line in enumerate(body) if line.strip() == "matrix:"), None)
    values: dict[str, set[str]] = {}
    for line in _block(body, start, _indent(body[start])) if start is not None else []:
        key, sep, value = line.strip().removeprefix("- ").partition(":")
        value = value.split(" #", 1)[0].strip()
        if sep and value:
            items = value.strip("[]").split(",") if value.startswith("[") else [value]
            values.setdefault(key.strip(), set()).update(item.strip().strip("'\"") for item in items if item.strip())
    return values


def _names(name: str, matrix: dict[str, set[str]]) -> set[str]:
    """`name` as written, and with each `${{ matrix.<key> }}` in it replaced by every value of that key."""
    ref = _MATRIX_REF.search(name)
    if ref is None or ref.group(1) not in matrix:
        return {name}
    rest = {name[: ref.start()] + value + name[ref.end():] for value in matrix[ref.group(1)]}
    return {name} | {expanded for one in rest for expanded in _names(one, matrix)}


def main() -> int:
    problems: list[str] = []
    versions: dict[str, list[str]] = {}
    jobs_read = 0
    for wf in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        lines = [
            line for line in wf.read_text(encoding="utf-8").splitlines()
            if not line.lstrip().startswith("#")
        ]

        for line in lines:
            install = _PIP_INSTALL.search(line)
            if install and "--require-hashes" not in install.group(1).split():
                problems.append(f"{wf.name}: `{line.strip()}` installs without `--require-hashes` - "
                                "install from a requirements file pinned by hash (#1772)")
            uv = _UV_ARG.search(install.group(1)) if install else None
            if uv is None:
                continue
            if _PINNED.fullmatch(uv.group(1)):
                versions.setdefault(uv.group(1)[2:], []).append(wf.name)
            else:
                problems.append(f"{wf.name}: `{line.strip()}` installs uv without `==<version>`")

        default = _permissions(lines, 0)
        top_write = _WRITES.search(default) if default is not None else None
        if top_write is not None:
            problems.append(f"{wf.name}: the workflow's own `permissions:` grant "
                            f"`{top_write.group(0).strip()}` to every job - read at the top, and the "
                            "write on the one job that needs it (#1771)")
        jobs = _jobs(lines)
        for job, body in jobs.items():
            jobs_read += 1
            own = _permissions(body, _indent(body[0])) if body else None
            granted = own if own is not None else default
            # No block anywhere leaves the repository default, which can be write: count it as write.
            writes = _WRITES.search(granted) if granted is not None else None
            if granted is not None and writes is None:
                continue
            scope = "contents" if writes is None else "everything" if writes.group(1) else writes.group(2)
            for line in body:
                run = _OUTSIDE_CODE.search(line)
                if run:
                    problems.append(
                        f"{wf.name}: job `{job}` can write {scope} and runs `{run.group(0)}` - give it "
                        "`contents: read` and leave the write to a job that runs none (#1366)"
                    )
                    break

        # Downloaded only once uploaded (#1366): earlier in the same job, or by a job it waits for.
        needs = {job: _needs(body) for job, body in jobs.items() if body}
        steps = {job: _artefacts(body) for job, body in jobs.items()}
        matrices = {job: _matrix(body) for job, body in jobs.items()}
        for job, found in steps.items():
            for at, verb, name in found:
                uploaded = {expanded for i, v, n in found if v == "upload" and i < at
                            for expanded in _names(n, matrices[job])}
                uploaded |= {expanded for other in _upstream(job, needs)
                             for _, v, n in steps.get(other, []) if v == "upload"
                             for expanded in _names(n, matrices.get(other, {}))}
                if verb == "download" and name not in uploaded:
                    problems.append(
                        f"{wf.name}: job `{job}` downloads `{name}` before it is uploaded - upload it "
                        "earlier in this job or in a job this one `needs:` (#1366)"
                    )

    # The workflows' uv is the one in the hashed requirements file (#1772).
    pinned = _REQUIREMENTS_UV.findall(UV_REQUIREMENTS.read_text(encoding="utf-8")) \
        if UV_REQUIREMENTS.exists() else []
    if len(pinned) == 1:
        versions.setdefault(pinned[0], []).append(UV_REQUIREMENTS.name)
    else:
        problems.append(f"{UV_REQUIREMENTS.name} pins uv {len(pinned)} times - pin it once (#1772)")

    # install.sh gives a self-hoster the uv CI tested (#1366): its one version counts with the
    # workflows' pins, and the Astral installer it fetches is the one for that version.
    text = INSTALLER.read_text(encoding="utf-8") if INSTALLER.exists() else ""
    installer = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    declared = [m.group(1) for m in map(_INSTALLER_UV.match, installer) if m]
    if len(declared) == 1:
        versions.setdefault(declared[0], []).append("install.sh")
    else:
        problems.append(f"install.sh states `UV_VERSION=` {len(declared)} times - state the uv it "
                        "installs once, the version the workflows pin (#1366)")
    hashes = [m.group(1) for m in map(_UV_SHA256.match, installer) if m]
    for name in ("UV_SHA256_X86_64", "UV_SHA256_AARCH64"):
        if hashes.count(name) != 1:
            problems.append(f"install.sh states `{name}=` with a sha256 {hashes.count(name)} times - "
                            "state the archive's hash once per architecture (#1756)")
    updater_text = UPDATER.read_text(encoding="utf-8") if UPDATER.exists() else ""
    updater = [line for line in updater_text.splitlines() if not line.lstrip().startswith("#")]
    for name, lines in (("install.sh", installer), ("apply_update.sh", updater)):
        if any(_ASTRAL.search(line) for line in lines):
            problems.append(f"{name} fetches Astral's installer script - unpack the release archive of "
                            "`${UV_VERSION}` and check its sha256 instead; nothing downloaded is run (#1756)")
        fetched = [m.group(1) for line in lines for m in _UV_ARCHIVE.finditer(line)]
        if not fetched:
            problems.append(f"{name} fetches no uv release archive this check can read (#1366, #1756)")
        for version in fetched:
            if version != "${UV_VERSION}":
                problems.append(f"{name} fetches the uv archive of `{version}` - "
                                "name `${UV_VERSION}` in its URL (#1366)")

    if len(versions) > 1:
        named = ", ".join(f"{v} ({', '.join(sorted(set(f)))})" for v, f in sorted(versions.items()))
        problems.append(f"uv is pinned to more than one version: {named}")

    if not jobs_read:
        print("[workflow-hardening] FAIL - no job was read; the parser no longer fits the workflows")
        return 1
    if problems:
        print("[workflow-hardening] FAIL")
        for p in problems:
            print(f"  {p}")
        return 1
    print(f"[workflow-hardening] OK - {jobs_read} job(s): none that can write runs outside code, "
          "no workflow writes at its top, every pip install is pinned by hash, "
          "none downloads an artefact before its upload; "
          f"uv pinned to {', '.join(sorted(versions)) or 'nothing'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
