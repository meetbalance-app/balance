"""Automatic application version derived from git, with git-describe semantics.

A TAG IS THE SOURCE OF TRUTH. If one exists, the version IS that tag; the commit count only
describes how far a dev build has drifted past it, and lives in build metadata where semver
ignores it. Three cases:

    on an exact tag      0.2.0
    ahead of a tag       0.2.0+7.gade5093
    no tag at all        0.2.152+1a92fc7d      (the pre-tag behaviour, unchanged)

NOT A COMMIT COUNT. The in-app updater compares the latest GitHub tag against the running
version, and a tag can never outrank a count that grows with every commit (``v0.2.1`` against
``0.2.152`` is *older*), so the update check would say "up to date" for ever. On a self-hosted
product that check is how an operator who never reads the repository learns that a security fix
exists.

Falls back to the static ``APP_VERSION`` below when git is not available (a release tarball with
no ``.git``), which is also what a packaged install gets.
"""

from __future__ import annotations

import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

# THE SHIPPED BASE, AND IT IS NOT A SETTING. A setting is read from `backend/.env`, which is written
# once, on install day, and never rewritten by an update, so a bump there reaches no running
# install. It is a build fact: there is nothing a box could usefully set it to that the code it is
# running does not already know. A `.env` that still carries the old line is not read (`Settings`
# uses `extra="ignore"`).
APP_VERSION = "0.5.3"

# .../backend/app/core/version.py → parents[3] == repo root (where .git lives).
_REPO_ROOT = Path(__file__).resolve().parents[3]

# `git describe --long` always ends in -<commits>-g<sha>, with `.dirty` appended when asked for.
# The tag itself may contain dashes (`v1.0.0-rc1`), so the tail is matched rather than split on.
_DESCRIBE_RE = re.compile(
    r"^(?P<tag>.+)-(?P<ahead>\d+)-g(?P<sha>[0-9a-f]+)(?P<dirty>\.dirty)?$",
)


def _git(*args: str) -> str | None:
    """Run a git command in the repo root; ``None`` on error/empty result."""
    try:
        result = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, controlled PATH
            ["git", "-C", str(_REPO_ROOT), *args],  # noqa: S607 — subprocess: list-form, no shell, controlled PATH
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    value = result.stdout.strip()
    return value or None


_GITHUB_ORIGIN_RE = re.compile(
    r"^(?:https://(?:[^/]*@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"(?P<slug>[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?$"
)


def origin_slug() -> str | None:
    """``owner/name`` of the GitHub repository origin names (past a credential, #2237), whose release tags the
    updater takes, read as apply_update.sh's ``release_slug`` reads it (#2224); ``None`` for another host."""
    url = _git("remote", "get-url", "origin")
    match = _GITHUB_ORIGIN_RE.match(url) if url else None
    return match["slug"] if match else None


def _from_tag(describe: str) -> str | None:
    """``v0.2.0-7-gade5093`` → ``0.2.0+7.gade5093``; ``v0.2.0-0-gade5093`` → ``0.2.0``."""
    match = _DESCRIBE_RE.match(describe)
    if match is None:
        return None

    version = match["tag"].lstrip("v")
    ahead = int(match["ahead"])
    dirty = bool(match["dirty"])

    # Exactly on the tag and nothing edited: the version IS the tag, with no metadata to add.
    if ahead == 0 and not dirty:
        return version

    # Everything else goes after `+`. Semver ignores build metadata when comparing, which is the
    # whole point: a dev build seven commits past v0.2.0 must not out-rank the v0.2.1 release.
    metadata = []
    if ahead:
        metadata.append(f"{ahead}.g{match['sha']}")
    else:
        metadata.append(f"g{match['sha']}")
    if dirty:
        metadata.append("dirty")
    return f"{version}+{'.'.join(metadata)}"


def _from_commit_count(base: str) -> str | None:
    """The pre-tag shape, kept so nothing changes before the first tag is cut."""
    commit_count = _git("rev-list", "--count", "HEAD")
    if commit_count is None:
        return None

    major_minor = ".".join(base.split(".")[:2]) or base
    version = f"{major_minor}.{commit_count}"

    short_sha = _git("rev-parse", "--short", "HEAD")
    if short_sha:
        version = f"{version}+{short_sha}"

    if _git("status", "--porcelain"):
        version = f"{version}.dirty"

    return version


# The tag form per base, once `git describe` has given one: it holds for the life of the process.
_TAG_FORMS: dict[str, str] = {}


@lru_cache(maxsize=8)
def _fallback(base: str) -> str:
    return _from_commit_count(base) or base


def resolve_app_version(base: str) -> str:
    """Build the effective version string from the nearest tag, or from ``base`` + commit count.

    A TAG FORM IS KEPT FOR THE LIFE OF THE PROCESS; A FAILED ``describe`` IS NOT (#2192). Each git
    command gets two seconds, and on a busy start after an update the first ``describe`` ran out of
    them: the fallback was cached, and production reported ``0.4.1244+cf041584.dirty`` until the next
    restart. Now a call that finds no tag form asks ``describe`` again, once per call, and keeps the
    tag form the first time one comes back. The fallback itself is computed once, so a checkout with
    no tag or no ``.git`` costs one git call per call, not four.
    """
    if base in _TAG_FORMS:
        return _TAG_FORMS[base]
    # `--match v[0-9]*` so an unrelated tag (a codename, a moved marker) cannot become the version.
    describe = _git("describe", "--tags", "--long", "--dirty=.dirty", "--match", "v[0-9]*")
    from_tag = _from_tag(describe) if describe else None
    if from_tag:
        _TAG_FORMS[base] = from_tag
        return from_tag
    return _fallback(base)


def current_version() -> str:
    """The version this install reports: the shipped base, resolved against this checkout.

    ONE ANSWER IN ONE PLACE: the FastAPI `version=`, `/health`, the system screen, the update
    check and the data export all ask here, so none of them can read the base from another source.
    """
    return resolve_app_version(APP_VERSION)


# THE BUILD'S OWN IDENTITY (#3037), NOT THE VERSION ABOVE. `current_version()` is resolved from git
# at runtime, so a build without `.git` reports only the base. These two are set by whoever builds
# the image (`ENV` from a build `ARG`) and are only read here, never computed. A value that is not
# a commit or a date is not echoed: the open route that serves them shows nothing else.
UNKNOWN = "unknown"
_BUILD_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
_BUILD_DATE_RE = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?$"
)


def build_identity() -> dict[str, str]:
    """``{"commit": <short sha>, "built_at": <ISO date>}`` from ``BALANCE_BUILD_COMMIT`` and
    ``BALANCE_BUILD_DATE``; ``"unknown"`` for one that is absent or not of its shape."""
    commit = os.environ.get("BALANCE_BUILD_COMMIT", "").strip().lower()
    built_at = os.environ.get("BALANCE_BUILD_DATE", "").strip()
    return {
        "commit": commit[:12] if _BUILD_COMMIT_RE.fullmatch(commit) else UNKNOWN,
        "built_at": built_at if _BUILD_DATE_RE.fullmatch(built_at) else UNKNOWN,
    }
