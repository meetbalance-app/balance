"""A GitHub API outage must not block a local push; a misconfiguration still must.

``scripts/check_ci_health.py`` resolves the repo through ``gh repo view`` before it can judge any
workflow, and it treats a failure there as a CONFIG error — it aborts loudly so a silently-skipped
guard cannot pass as green. That is right for an auth-scope or repo-pin mistake, which no amount of
retrying fixes.

It was wrong for a transient server-side failure. On 2026-08-17 api.github.com answered
``HTTP 503`` for several minutes; ``gh auth status`` still succeeded (it does not need the GraphQL
endpoint), so control reached the resolution step and the checker returned 1 — and because the
pre-push hook runs the preflight, every push on the box was blocked by GitHub being down. That
is the exact scenario the local gate exists to survive, and the module docstring already promised
never to block "for the wrong reason".

These tests pin the split: a 5xx / timeout / rate-limit / connection failure warns and passes, while
an auth-scope or not-found answer still aborts.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"

GOOD_ORIGIN = "https://github.com/meetbalance-app/balance.git"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


def _run_main_with_repo_view_failure(monkeypatch, *, code: int, err: str) -> int:
    """Drive main() to the `gh repo view` step and fail exactly that call.

    gh is present and authenticated, and origin fetches from GitHub, so nothing earlier can
    short-circuit. main() returns from the resolution step in both outcomes under test, so no
    network call is ever reached.
    """
    module = _load()
    monkeypatch.delenv("CI_HEALTH_SKIP", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(module, "_origin_fetch_url", lambda: GOOD_ORIGIN)

    def fake_gh(args: list[str], timeout: int = module.GH_TIMEOUT) -> tuple[int, str, str]:
        if args[:1] == ["--version"]:
            return (0, "gh version 2.40.0", "")
        if args[:2] == ["auth", "status"]:
            return (0, "Logged in to github.com", "")
        return (code, "", err)

    monkeypatch.setattr(module, "_gh", fake_gh)
    return module.main()


# ── Transient: GitHub is down / slow / throttled → warn, never block ───────────


def test_http_503_does_not_block_the_push(monkeypatch) -> None:
    assert _run_main_with_repo_view_failure(
        monkeypatch,
        code=1,
        err=("HTTP 503: No server is currently available to service your request. "
             "(https://api.github.com/graphql)"),
    ) == 0


def test_http_502_and_504_do_not_block_the_push(monkeypatch) -> None:
    for err in ("HTTP 502: Bad Gateway", "HTTP 504: Gateway Timeout"):
        assert _run_main_with_repo_view_failure(monkeypatch, code=1, err=err) == 0, err


def test_our_own_timeout_does_not_block_the_push(monkeypatch) -> None:
    """_gh returns 124 on subprocess timeout — GitHub being slow is not a misconfiguration."""
    assert _run_main_with_repo_view_failure(
        monkeypatch, code=124, err="gh timed out after 15s"
    ) == 0


def test_rate_limit_does_not_block_the_push(monkeypatch) -> None:
    assert _run_main_with_repo_view_failure(
        monkeypatch, code=1, err="API rate limit exceeded for user ID 1234"
    ) == 0


def test_connection_failure_does_not_block_the_push(monkeypatch) -> None:
    assert _run_main_with_repo_view_failure(
        monkeypatch, code=1, err="dial tcp: connection refused"
    ) == 0


# ── Config errors: still abort loudly (a skipped guard must not read as green) ──


def test_auth_scope_error_still_blocks(monkeypatch) -> None:
    """A 403 is a token-scope problem: retrying never fixes it, so it must not degrade to a warn."""
    assert _run_main_with_repo_view_failure(
        monkeypatch,
        code=1,
        err="HTTP 403: Resource not accessible by personal access token",
    ) == 1


def test_repo_not_found_still_blocks(monkeypatch) -> None:
    """A 404 means the pinned repo is wrong (renamed/deleted) — a real configuration break."""
    assert _run_main_with_repo_view_failure(
        monkeypatch, code=1, err="HTTP 404: Not Found"
    ) == 1


def test_unauthenticated_still_blocks(monkeypatch) -> None:
    assert _run_main_with_repo_view_failure(
        monkeypatch, code=1, err="HTTP 401: Bad credentials"
    ) == 1


def test_server_mode_still_fails_on_a_transient_error(monkeypatch) -> None:
    """The daily cron is the only thing watching, so "could not look" must not read as green.

    Locally a 503 degrades to a warn because the operator is right there and a push must not be
    held hostage to an outage. In server mode the opposite duty applies: the sweep exists to
    notice, so a sweep that could not measure has to fail and be re-run.
    """
    module = _load()
    monkeypatch.delenv("CI_HEALTH_SKIP", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(module, "_SERVER", True)
    monkeypatch.setattr(module, "_origin_fetch_url", lambda: GOOD_ORIGIN)

    def fake_gh(args: list[str], timeout: int = module.GH_TIMEOUT) -> tuple[int, str, str]:
        if args[:1] == ["--version"]:
            return (0, "gh version 2.40.0", "")
        if args[:2] == ["auth", "status"]:
            return (0, "Logged in to github.com", "")
        return (1, "", "HTTP 503: No server is currently available to service your request.")

    monkeypatch.setattr(module, "_gh", fake_gh)
    assert module.main() == 1


def test_is_transient_classifies_each_case() -> None:
    """The unit-level split, so a future edit to the regex cannot quietly widen it."""
    module = _load()
    for code, msg in ((124, "gh timed out after 15s"), (1, "HTTP 503: unavailable"),
                      (1, "HTTP 502: Bad Gateway"), (1, "API rate limit exceeded"),
                      (1, "HTTP 429: Too Many Requests"), (1, "connection refused")):
        assert module._is_transient(code, msg) is True, msg
    for code, msg in ((1, "HTTP 401: Bad credentials"), (1, "HTTP 403: Resource not accessible"),
                      (1, "HTTP 404: Not Found"), (1, "no output")):
        assert module._is_transient(code, msg) is False, msg
