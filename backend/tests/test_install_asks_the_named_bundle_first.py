"""A bundle BALANCE_PREBUILT_FRONTEND names that step 5 would refuse stops the run in step 1 (#2261 item 6).

A release's bundle goes in only where the GitHub CLI, logged in, checks who built it (#2221). The
updater asks the helper's `--verifiable` before anything moves (#2237); install.sh did not, and a
box without a logged-in gh met the refusal in step 5, after the clone. Step 1 now asks
named_bundle_unverifiable, the helper's rule carried in install.sh (the helper in an installation is
the service user's file, and a new box has none yet), and these hold the two to one answer.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, REPO_ROOT, _block

HELPER = REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh"
SLUG = "meetbalance-app/balance"
GH = {
    "logged-in": '#!/bin/sh\ncase "$1 ${2:-}" in "attestation --help" | "auth status") exit 0 ;; esac\nexit 1\n',
    "logged-out": '#!/bin/sh\n[ "$1 ${2:-}" = "attestation --help" ] && exit 0\nexit 1\n',
}


def path_without(tmp: Path, *names: str) -> str:
    """A PATH of links to every command this PATH finds, but `names`."""
    bin_dir = tmp / f"path-without-{'-'.join(names)}"
    bin_dir.mkdir()
    for folder in os.environ["PATH"].split(os.pathsep):
        if not os.path.isdir(folder):
            continue
        for entry in os.listdir(folder):
            full = os.path.join(folder, entry)
            if entry not in names and not (bin_dir / entry).exists() and os.access(full, os.X_OK) and os.path.isfile(full):
                (bin_dir / entry).symlink_to(full)
    return str(bin_dir)


def _env(tmp: Path, gh: str, extra: dict[str, str]) -> dict[str, str]:
    path = path_without(tmp, "gh")
    if gh != "absent":
        stubs = tmp / "stubs"
        stubs.mkdir()
        (stubs / "gh").write_text(GH[gh], encoding="utf-8")
        (stubs / "gh").chmod(0o755)
        path = f"{stubs}:{path}"
    env = {k: v for k, v in os.environ.items() if not k.startswith("BALANCE_")}
    return {**env, "PATH": path, "HOME": str(tmp), **extra}


SOURCES = {
    "a-version": {"BALANCE_PREBUILT_FRONTEND": "0.3.9"},
    "a-v-version": {"BALANCE_PREBUILT_FRONTEND": "v0.3.9"},
    "a-release-url": {"BALANCE_PREBUILT_FRONTEND": f"https://github.com/{SLUG}/releases/download/v0.3.9/x.tar.gz"},
    "another-url": {"BALANCE_PREBUILT_FRONTEND": "https://mirror.example/balance-frontend-0.3.9-linux-x64.tar.gz"},
    "a-tarball": {"BALANCE_PREBUILT_FRONTEND": "/srv/balance-frontend-0.3.9-linux-x64.tar.gz"},
    "a-version-from-a-mirror": {"BALANCE_PREBUILT_FRONTEND": "0.3.9", "BALANCE_RELEASE_DOWNLOADS": "file:///srv/releases"},
    "a-fork": {"BALANCE_PREBUILT_FRONTEND": "0.3.9", "BALANCE_REPO_SLUG": "a-fork/balance"},
}


@pytest.mark.skipif(os.uname().machine not in ("x86_64", "aarch64"), reason="no release builds a bundle for this machine")
@pytest.mark.parametrize("gh", ["absent", "logged-out", "logged-in"])
@pytest.mark.parametrize("source", SOURCES.values(), ids=SOURCES.keys())
def test_step_1_refuses_what_the_helper_calls_unverifiable(tmp_path: Path, source: dict[str, str], gh: str) -> None:
    env = _env(tmp_path, gh, source)
    helper = subprocess.run(["bash", str(HELPER), "--verifiable", "--source", source["BALANCE_PREBUILT_FRONTEND"]],
                            env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert helper.returncode in (0, 3), helper.stderr
    ours = subprocess.run(["bash", "-c", _block("named_bundle_unverifiable() {", "}") + "named_bundle_unverifiable\n"],
                          env=env, cwd=tmp_path, capture_output=True, text=True, timeout=60)

    assert (ours.returncode == 0) == (helper.returncode == 3), (ours.stderr, helper.stdout)


def test_the_check_comes_first_in_step_1_and_step_1_before_the_clone() -> None:
    """The issue's proof, where it is decided: step 1 stops on it before anything else it does, and
    main runs step 1 before step 3 clones or fetches."""
    step_1 = _block("step_check() {", "}")
    asked = step_1.index("if named_bundle_unverifiable; then")
    assert "exit 1" in step_1[asked : step_1.index("fi\n", asked)]
    assert asked < step_1.index("HARD LINKS STAY THEIR OWNER'S")
    main = INSTALL_SH.read_text(encoding="utf-8").split("\nmain() {\n", 1)[1].split("\n}\n", 1)[0]
    assert main.index("run_step 1 step_check") < main.index("run_step 3 step_download")
