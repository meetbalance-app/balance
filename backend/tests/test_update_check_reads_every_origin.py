"""#2237 item 7 — an origin with a credential in its URL is still read, and one off GitHub says it cannot be checked.

`core/version.origin_slug` and apply_update.sh's `release_slug` matched only a plain github.com URL,
so a box whose origin carries a token (`https://user:token@github.com/owner/name.git`, a private
fork pulled by URL) was asked about no release: the updater still moved it to its origin's newest
tag, but the card never offered one, security releases included. And an origin off GitHub came back
from the check as `update_available: false`, which reads as up to date; it now says `can_check: false`.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from email.message import Message
from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint
from app.core import version as version_module
from tests.test_update_follows_the_newest_release import _fn

TOKEN_ORIGINS = [
    "https://someone:a-token@github.com/someone/balance-fork.git",
    "https://a-token@github.com/someone/balance-fork",
    "https://x-access-token:another-token@github.com/someone/balance-fork.git",
]


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real git repository on v0.2.0, pointed at by the version resolver."""
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "one")
    _git(path, "tag", "v0.2.0")
    monkeypatch.setattr(version_module, "_REPO_ROOT", path)
    version_module._TAG_FORMS.clear()
    version_module._fallback.cache_clear()
    return path


class _Answer:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _Answer:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    asked: list[str] = []
    body = json.dumps({"tag_name": "v9.9.9", "html_url": "https://example.invalid/r", "body": ""}).encode()

    def _urlopen(req: urllib.request.Request, *_a: object, **_k: object) -> _Answer:
        asked.append(req.full_url)
        return _Answer(body)

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)
    return asked


@pytest.mark.parametrize("origin", TOKEN_ORIGINS, ids=["user-and-token", "token-only", "app-token"])
def test_origin_slug_reads_an_origin_with_a_credential(repo: Path, origin: str) -> None:
    _git(repo, "remote", "add", "origin", origin)
    assert version_module.origin_slug() == "someone/balance-fork"


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [401, 404])
async def test_a_404_or_401_from_github_reads_as_cannot_check(
    repo: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    """#2263 item 1: GitHub answers a private repository asked without its credential with 404 (or 401),
    which used to read as up to date. It now reads as "cannot check"."""
    _git(repo, "remote", "add", "origin", "https://github.com/someone/balance-fork.git")

    def _urlopen(req: urllib.request.Request, *_a: object, **_k: object) -> _Answer:
        raise urllib.error.HTTPError(req.full_url, code, "refused", Message(), None)

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen)

    result = await system_endpoint.check_for_update()

    assert result.can_check is False
    assert result.update_available is False


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", TOKEN_ORIGINS, ids=["user-and-token", "token-only", "app-token"])
async def test_the_update_check_offers_the_release_of_an_origin_with_a_credential(
    repo: Path, monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    _git(repo, "remote", "add", "origin", origin)
    asked = _asked(monkeypatch)

    result = await system_endpoint.check_for_update()

    assert asked == ["https://api.github.com/repos/someone/balance-fork/releases/latest"], "and no token in it"
    assert result.update_available is True and result.can_check is True


@pytest.mark.asyncio
@pytest.mark.parametrize("origin", [None, "https://git.example.invalid/someone/balance.git", "/srv/mirror/balance.git"],
                         ids=["no-origin", "another-host", "a-local-mirror"])
async def test_an_origin_off_github_says_it_cannot_be_checked_not_up_to_date(
    repo: Path, monkeypatch: pytest.MonkeyPatch, origin: str | None
) -> None:
    if origin is not None:
        _git(repo, "remote", "add", "origin", origin)
    asked = _asked(monkeypatch)

    result = await system_endpoint.check_for_update()

    assert asked == []
    assert result.can_check is False
    assert result.update_available is False and result.latest_version is None


@pytest.mark.parametrize(("origin", "slug"), [
    *[(origin, "someone/balance-fork") for origin in TOKEN_ORIGINS],
    ("https://github.com/someone/balance-fork.git", "someone/balance-fork"),
    ("https://user@git.example.invalid/someone/balance.git", ""),
    ("https://x-access-token:tok@github.com", ""),
    ("https://github.com", ""),
], ids=["user-and-token", "token-only", "app-token", "plain", "another-host-with-a-user",
        "a-token-and-no-repository", "github-and-no-repository"])
def test_the_updaters_release_slug_reads_an_origin_with_a_credential(tmp_path: Path, origin: str, slug: str) -> None:
    tree = tmp_path / "tree"
    tree.mkdir()
    _git(tree, "init", "-q")
    _git(tree, "remote", "add", "origin", origin)
    script = "set -Eeuo pipefail\n" + _fn("release_slug") + "release_slug\n"
    proc = subprocess.run(["bash", "-c", script], cwd=tree, env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"},
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == slug
