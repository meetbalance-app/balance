"""The origin-fetch-URL guard must trust GitHub by host, not by substring.

``scripts/check_ci_health.py`` blocks a push when ``origin`` fetches from anywhere but GitHub
(so ``origin/main`` can't silently lag the source of truth). The original test was
``"github.com" in url`` — a substring match that also accepts look-alike hosts such as
``github.com.attacker.tld`` or ``evil-github.com``. On such a remote the blocking guard at
``main()`` would wave the push through against a host the operator does not control, and the
off-by-default secondary-remote check would compare the wrong URL. These tests pin host
*equality* (CodeQL py/incomplete-url-substring-sanitization, alert #6 + its unflagged sibling).
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_ci_health.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_ci_health", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    sys.modules["check_ci_health"] = module
    spec.loader.exec_module(module)
    return module


def test_is_github_accepts_real_github_remote_urls() -> None:
    module = _load()
    for url in (
        "https://github.com/meetbalance-app/balance.git",
        "https://user@github.com/meetbalance-app/balance.git",
        "git@github.com:meetbalance-app/balance.git",
        "ssh://git@github.com/meetbalance-app/balance.git",
        "https://github.com:443/meetbalance-app/balance.git",
    ):
        assert module._is_github(url) is True, url


def test_is_github_rejects_lookalike_hosts() -> None:
    module = _load()
    for url in (
        "https://github.com.attacker.tld/meetbalance-app/balance.git",
        "https://evil-github.com/meetbalance-app/balance.git",
        "https://notgithub.com/x.git",
        "https://github.com.evil.io/x.git",
        "git@github.com.attacker.tld:x/balance.git",
        "https://gitlab.com/x.git",
    ):
        assert module._is_github(url) is False, url


def test_main_blocks_a_lookalike_origin_fetch_url(monkeypatch) -> None:
    """The BLOCKING guard must FAIL (return 1) when origin fetches from a look-alike host."""
    module = _load()
    monkeypatch.delenv("CI_HEALTH_SKIP", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        module, "_origin_fetch_url", lambda: "https://github.com.attacker.tld/x/balance.git"
    )
    # If control ever reaches gh, make it a no-op skip so the test stays deterministic/offline.
    monkeypatch.setattr(module, "_gh", lambda *a, **k: (127, "", ""))
    assert module.main() == 1


def test_main_does_not_block_a_real_github_origin(monkeypatch) -> None:
    """A genuine github.com fetch URL passes the fetch-url guard (later gh step is skipped here)."""
    module = _load()
    monkeypatch.delenv("CI_HEALTH_SKIP", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(
        module, "_origin_fetch_url", lambda: "https://github.com/meetbalance-app/balance.git"
    )
    monkeypatch.setattr(module, "_gh", lambda *a, **k: (127, "", ""))
    # gh reported as not installed → the check skips with return 0, proving the fetch-url
    # guard did not block a legitimate GitHub remote.
    assert module.main() == 0
