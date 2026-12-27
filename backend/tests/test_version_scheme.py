"""The version string, and the update check that depends on it — launch item C.

THE DEFECT THIS PINS. ``resolve_app_version`` used to write the patch field from
``git rev-list --count HEAD``, so a box with 152 commits reported ``0.2.152`` while ``APP_VERSION``
said ``0.2.0``. ``check_for_update`` compares the latest GitHub tag against that string, and a tag
can never outrank a number that grows with every commit: ``v0.2.1`` is *older* than ``0.2.152``.
The updater was therefore inert by construction — permanently "up to date", including when it was
not. On a self-hosted product that is the mechanism by which an operator who never reads the
repository learns a security fix exists.

These tests drive REAL git repositories rather than mocking ``git``: the whole defect lived in what
git actually returns, so a mock would have pinned the belief instead of the behaviour. The last
test is the end-to-end one the owner asked to see proved rather than assumed — tag a release above
the running version, and the updater must say so.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from app.api.v1.endpoints import system as system_endpoint
from app.core import config as config_module
from app.core import version as version_module


def _forget() -> None:
    """A fresh process as far as the resolver knows: no tag form and no fallback kept."""
    version_module._TAG_FORMS.clear()
    version_module._fallback.cache_clear()


def _run(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A real git repository with one commit, pointed at by the version resolver."""
    # The developer's own git config stays out (#2411): a global tag.gpgsign or commit.gpgsign
    # would make every tag and commit here need a signing key.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    path = tmp_path / "repo"
    path.mkdir()
    _run(path, "init", "-q")
    _run(path, "config", "user.email", "test@example.invalid")
    _run(path, "config", "user.name", "Test")
    (path / "README.md").write_text("one\n")
    _run(path, "add", "README.md")
    _run(path, "commit", "-qm", "first")
    _run(path, "remote", "add", "origin", "https://github.com/meetbalance-app/balance.git")

    monkeypatch.setattr(version_module, "_REPO_ROOT", path)
    _forget()
    return path


def _commit(repo: Path, name: str) -> None:
    (repo / name).write_text(name)
    _run(repo, "add", name)
    _run(repo, "commit", "-qm", name)


def _resolve(base: str = "0.2.0") -> str:
    _forget()
    return version_module.resolve_app_version(base)


# ── The three shapes ──────────────────────────────────────────────────────────


def test_on_an_exact_tag_the_version_is_the_tag(repo: Path) -> None:
    _run(repo, "tag", "v0.2.0")
    assert _resolve() == "0.2.0"


def test_ahead_of_a_tag_the_drift_goes_in_build_metadata(repo: Path) -> None:
    _run(repo, "tag", "v0.2.0")
    _commit(repo, "a.txt")
    _commit(repo, "b.txt")

    resolved = _resolve()

    # The version proper is still the tag; how far past it we are sits after `+`, which semver
    # ignores when comparing. That is what stops a dev build out-ranking the next release.
    assert resolved.startswith("0.2.0+2.g")
    assert system_endpoint._parse_semver(resolved) == (0, 2, 0)


def test_with_no_tag_at_all_nothing_changes(repo: Path) -> None:
    _commit(repo, "a.txt")

    resolved = _resolve()

    # Two commits, no tag: the pre-tag shape, so nothing breaks before the first tag is cut.
    assert resolved.startswith("0.2.2+")


def test_a_dirty_tree_is_marked_without_breaking_the_version(repo: Path) -> None:
    _run(repo, "tag", "v0.2.0")
    (repo / "README.md").write_text("edited\n")

    resolved = _resolve()

    assert "dirty" in resolved
    # `.dirty` used to be appended after the metadata, giving `0.2.0.dirty` on an exact tag — a
    # fourth dot-part that is not a version. It belongs after `+`.
    assert system_endpoint._parse_semver(resolved) == (0, 2, 0)


def test_an_unrelated_tag_cannot_become_the_version(repo: Path) -> None:
    _run(repo, "tag", "some-codename")

    resolved = _resolve()

    # `--match v[0-9]*`: a marker tag is not a release, and must not be read as one.
    assert resolved.startswith("0.2.1+")


def test_without_git_it_falls_back_to_the_static_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(version_module, "_REPO_ROOT", tmp_path / "not-a-repo")
    _forget()

    assert version_module.resolve_app_version("0.2.0") == "0.2.0"


@pytest.fixture
def clean_settings_cache():
    """`get_settings` is an lru_cache, so a test that changes the environment must not leave the
    object it built behind for the next one."""
    config_module.get_settings.cache_clear()
    yield
    config_module.get_settings.cache_clear()


def test_a_base_pinned_on_install_day_cannot_freeze_what_the_box_reports(
    repo: Path, monkeypatch: pytest.MonkeyPatch, clean_settings_cache: None
) -> None:
    """THE SECOND DEFECT IN THIS MODULE'S STORY, and it hid behind the first one's repair.

    ``APP_VERSION`` was a ``Settings`` field, so it was read from ``backend/.env`` — and ``.env``
    is written once, on install day, and no update ever rewrites it, because it holds the secrets.
    The release that bumped the shipped base to ``0.3.0`` therefore reached ``config.py`` and
    ``.env.example`` and nothing else: every install created before it kept reporting the base it
    was born with, and the documented remedy ("bump ``APP_VERSION``") could not reach one.

    Measured on a production install, 5 September 2026: ``0.1.640+596186cb.dirty``. The commit
    count and the hash were exactly right; only the base was stale, by two releases.

    The consequence is the one this module exists to prevent. ``check_for_update`` compares the
    latest release tag against the running string, so against a frozen ``0.1.<count>`` a
    ``v0.3.0`` release stays "newer" however often the operator updates — the prompt never clears.

    The environment is set here to the value a real ``.env`` carried.
    """
    monkeypatch.setenv("APP_VERSION", "0.1.0")
    _forget()

    reported = version_module.current_version()

    assert reported.startswith(version_module.APP_VERSION.rsplit(".", 1)[0] + "."), reported


def test_an_install_whose_env_still_carries_the_old_pin_keeps_booting(
    monkeypatch: pytest.MonkeyPatch, clean_settings_cache: None
) -> None:
    """The repair heals silently or it does not heal at all — every existing `.env` keeps the line.

    ``Settings`` is built with ``extra="ignore"``, which is what lets the field be removed without
    asking an operator to edit anything: the stale line stops being read instead of becoming a
    startup error. Pinned because a later switch to ``extra="forbid"`` would take down every
    install that has ever run.
    """
    monkeypatch.setenv("APP_VERSION", "0.1.0")

    settings = config_module.get_settings()

    assert settings.APP_NAME


# ── The comparison ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "value",
    [
        "build-1785136920077",  # .next/BUILD_ID — a cache-buster, not a version
        "dev-1785136920077",
        "main",
        "",
        "   ",
        "vNext",
        "0.x.1",
    ],
)
def test_a_string_that_is_not_a_version_is_refused(value: str) -> None:
    """It used to coerce every unparseable part to 0.

    ``(0, 0, 0)`` is the LOWEST possible version, so feeding one of these in as the RUNNING version
    made every release look newer and the app would announce an update on every check. Refusing to
    guess is the safe direction — a comparison that cannot be made is not one that says yes.
    """
    assert system_endpoint._parse_semver(value) is None


def test_build_metadata_is_ignored_when_comparing() -> None:
    running = system_endpoint._parse_semver("0.2.0+7.gade5093")
    released = system_endpoint._parse_semver("v0.2.1")
    assert running is not None and released is not None
    assert released > running


# ── End to end ────────────────────────────────────────────────────────────────


class _FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def read(self) -> bytes:
        return self._payload

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _github_returns(monkeypatch: pytest.MonkeyPatch, tag: str) -> None:
    import json
    import urllib.request

    payload = json.dumps(
        {"tag_name": tag, "html_url": f"https://example.invalid/{tag}", "body": "notes"}
    ).encode()
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda *a, **k: _FakeResponse(payload), raising=True
    )


async def test_a_newer_release_is_reported_as_an_update(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """THE PROOF. Running on v0.2.0, GitHub publishes v0.2.1 — the updater must say so.

    This is the case that could not happen before: with the commit count in the patch field the
    running box called itself 0.2.<many>, and no realistic tag ever climbed above it.
    """
    _run(repo, "tag", "v0.2.0")
    _forget()
    _github_returns(monkeypatch, "v0.2.1")

    result = await system_endpoint.check_for_update()

    assert result.current_version == "0.2.0"
    assert result.latest_version == "0.2.1"
    assert result.update_available is True


async def test_the_same_release_is_not_an_update(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _run(repo, "tag", "v0.2.0")
    _forget()
    _github_returns(monkeypatch, "v0.2.0")

    result = await system_endpoint.check_for_update()

    assert result.update_available is False


async def test_a_dev_build_past_the_tag_still_sees_the_next_release(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Seven commits past v0.2.0 is still 0.2.0 for comparison purposes, so v0.2.1 wins."""
    _run(repo, "tag", "v0.2.0")
    for i in range(7):
        _commit(repo, f"f{i}.txt")
    _forget()
    _github_returns(monkeypatch, "v0.2.1")

    result = await system_endpoint.check_for_update()

    assert result.current_version.startswith("0.2.0+7.g")
    assert result.update_available is True


async def test_the_old_commit_count_shape_could_never_report_an_update() -> None:
    """The defect itself, kept as a test so it cannot come back quietly.

    A box 152 commits past the base reported ``0.2.152``. Every plausible release tag is below
    that, so the comparison said "no update" forever. Nothing here calls the new code — it states
    what the old string did to the comparison.
    """
    running = system_endpoint._parse_semver("0.2.152+1a92fc7d")
    for released_tag in ("v0.2.1", "v0.2.9", "v0.3.0", "v0.2.151"):
        released = system_endpoint._parse_semver(released_tag)
        assert released is not None and running is not None
        if released_tag == "v0.3.0":
            # The one that would have worked — a MINOR bump. Every patch release was invisible.
            assert released > running
        else:
            assert released < running


DESCRIBE = ("describe", "--tags", "--long", "--dirty=.dirty", "--match", "v[0-9]*")


def _a_git_whose_first_describe_times_out(calls: list[tuple[str, ...]]):
    """A `_git` as a busy start meets it (#2192): the first `describe` runs out of its two seconds,
    which `_git` turns into None, and every later one answers. The commands of the fallback answer
    as they did on production that morning."""
    answers = {"rev-list": "1244", "rev-parse": "cf041584", "status": "?? stray.txt"}

    def git(*args: str) -> str | None:
        calls.append(args)
        if args == DESCRIBE:
            return None if sum(1 for c in calls if c == DESCRIBE) == 1 else "v0.4.0-6-gcf0415840"
        return answers.get(args[0])

    return git


def test_a_describe_that_timed_out_is_asked_again_and_the_tag_form_comes_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(version_module, "_git", _a_git_whose_first_describe_times_out(calls))
    _forget()

    assert version_module.resolve_app_version("0.4.0") == "0.4.1244+cf041584.dirty"
    assert version_module.resolve_app_version("0.4.0") == "0.4.0+6.gcf0415840"


def test_a_tag_form_once_found_runs_git_no_more(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(version_module, "_git", _a_git_whose_first_describe_times_out(calls))
    _forget()
    version_module.resolve_app_version("0.4.0")
    assert version_module.resolve_app_version("0.4.0") == "0.4.0+6.gcf0415840"
    asked = len(calls)

    assert version_module.resolve_app_version("0.4.0") == "0.4.0+6.gcf0415840"
    assert len(calls) == asked, f"git ran again after the tag form was found: {calls[asked:]}"


# ── The repository the check asks (#2224 item 3) ──────────────────────────────


def _asked_github(monkeypatch: pytest.MonkeyPatch, tag: str = "v9.9.9") -> list[str]:
    """Every URL the update check asks for, answered with release `tag`."""
    import json
    import urllib.request

    asked: list[str] = []
    payload = json.dumps({"tag_name": tag, "html_url": "https://example.invalid/r", "body": ""}).encode()

    def _urlopen(req: urllib.request.Request, *_a: object, **_k: object) -> _FakeResponse:
        asked.append(req.full_url)
        return _FakeResponse(payload)

    monkeypatch.setattr(urllib.request, "urlopen", _urlopen, raising=True)
    return asked


@pytest.mark.parametrize(
    "origin",
    [
        "https://github.com/someone/balance-fork.git",
        "https://github.com/someone/balance-fork",
        "git@github.com:someone/balance-fork.git",
        "ssh://git@github.com/someone/balance-fork.git",
    ],
    ids=["https", "https-bare", "scp-ssh", "ssh-url"],
)
async def test_the_update_check_asks_the_repository_origin_names(
    repo: Path, monkeypatch: pytest.MonkeyPatch, origin: str
) -> None:
    """The button's updater takes the newest release tag of origin (`release_slug` in
    apply_update.sh), so on a fork the card must offer that fork's release, not the upstream one."""
    _run(repo, "tag", "v0.2.0")
    _run(repo, "remote", "set-url", "origin", origin)
    _forget()
    asked = _asked_github(monkeypatch)

    result = await system_endpoint.check_for_update()

    assert asked == ["https://api.github.com/repos/someone/balance-fork/releases/latest"]
    assert result.latest_version == "9.9.9" and result.update_available is True


@pytest.mark.parametrize(
    "origin",
    [None, "https://git.example.invalid/someone/balance.git", "/srv/mirror/balance.git",
     "https://github.com/someone/balance/extra"],
    ids=["no-origin", "another-host", "a-local-mirror", "not-owner-and-name"],
)
async def test_an_origin_without_github_releases_offers_nothing(
    repo: Path, monkeypatch: pytest.MonkeyPatch, origin: str | None
) -> None:
    """No GitHub repository to ask is no release the updater could take: nothing is asked or offered."""
    _run(repo, "tag", "v0.2.0")
    if origin is None:
        _run(repo, "remote", "remove", "origin")
    else:
        _run(repo, "remote", "set-url", "origin", origin)
    _forget()
    asked = _asked_github(monkeypatch)

    result = await system_endpoint.check_for_update()

    assert asked == []
    assert result.current_version == "0.2.0"
    assert result.latest_version is None and result.update_available is False
