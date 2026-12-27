"""The header of a new installation names its release on a box without curl (#2261 item 5).

The header asks which release step 3 installs before step 2 installs curl, and release_published
asked only curl: on a box the one-liner reached through wget, NEWEST_RELEASE stayed empty, the header
named no version and step 5's advice to take the release's bundle went with it. It now asks wget
where there is no curl, within the same minute.

This runs install.sh's header lookup against a sandbox upstream with a PATH that holds no curl, and
a `wget` that answers from the test's release directory as GitHub would.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.test_install_asks_the_named_bundle_first import path_without
from tests.test_install_release_lookups import ARCH, _bash, _env, _fns, _publish, _released_upstream

WGET = r"""#!/bin/bash
echo "wget $*" >> "$CALLS_LOG"
url="${@: -1}"
[[ -f "$RELEASES/${url#*/releases/download/}" ]] || exit 8
"""

pytestmark = pytest.mark.skipif(ARCH is None, reason="the release bundles are built for x86_64 and aarch64 only")


def test_the_header_names_the_release_where_the_box_has_wget_and_no_curl(tmp_path: Path) -> None:
    """The issue's proof: v0.5.1 is tagged and not yet published, v0.5.0 is; without curl the header
    names v0.5.0, asked through wget, as it does with curl."""
    bare = _released_upstream(tmp_path, ["0.5.0", "0.5.1"])
    _publish(tmp_path, "0.5.0")
    env = _env(tmp_path, BALANCE_RELEASE_DOWNLOADS="https://mirror.example/releases/download")
    (tmp_path / "stubs" / "curl").unlink()
    (tmp_path / "stubs" / "wget").write_text(WGET, encoding="utf-8")
    (tmp_path / "stubs" / "wget").chmod(0o755)
    env["PATH"] = f"{tmp_path / 'stubs'}:{path_without(tmp_path, 'curl', 'wget')}"
    script = (
        f'REPO_URL="{bare}"\nREPO_URL_PERSISTED="{bare}"\nINSTALL_DIR="{tmp_path / "not-yet"}"\nNEWEST_RELEASE=""\n'
        + _fns("env_value", "follows_main", "repo_web_url", "release_published", "versions_for_install")
        + 'command -v curl && exit 9\nversions_for_install\necho "HEADER=$NEWEST_RELEASE"\n'
    )

    proc = _bash(script, env, tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "HEADER=0.5.0"
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8").splitlines()
    assert calls and all("--tries=" in call and "--connect-timeout=" in call for call in calls), calls
