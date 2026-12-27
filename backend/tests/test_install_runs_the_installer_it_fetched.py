"""An installer change takes one run: after step 3 the run hands over to the install.sh it fetched (#2286).

bash runs the installer it started from, and step 3 fetches a tree with another one. On 18 October
2026 an update stopped in step 6 on a script the fetched tree no longer had, because the old
installer's steps ran on the new tree, and Balance stayed down until a second run. Now a run whose
tree holds an install.sh other than the file it started from runs that one after step 3, with the
same arguments, once.

These run install.sh's real `main` through installer_screen_harness.py, with stand-in steps: the
running installer's step 3 puts a fetched installer (the same script with other stand-ins) into the
installation.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests import installer_screen_harness as h


@pytest.fixture
def tmp() -> Iterator[Path]:
    with tempfile.TemporaryDirectory(prefix="b", dir="/tmp") as d:
        os.chmod(d, 0o755)
        yield Path(d)


def _steps(tag: str, download: str) -> str:
    return f"""
step_check() {{
  echo "{tag}-CHECK from=${{FROM_VERSION:-none}} timers=${{ALERT_TIMERS[*]+${{ALERT_TIMERS[*]}}}} verbose=${{VERBOSE:-}} token=${{GH_TOKEN:-none}}"
  [[ -n "$FROM_VERSION" ]] || FROM_VERSION=0.2.9
  HOST_IP=192.0.2.35 FRONTEND_HOST=192.0.2.35 usable_mb=8000
}}
step_tools() {{ echo "{tag}-TOOLS"; }}
step_download() {{
  echo "{tag}-DOWNLOAD"
  mkdir -p "$INSTALL_DIR"
  {download}
  ROOT_DIR="$INSTALL_DIR"
}}
step_database() {{ echo "{tag}-DATABASE"; }}
step_build() {{ echo "{tag}-BUILD"; }}
step_start() {{ echo "{tag}-START"; RESTARTED=1; }}
"""


def _prepare(tmp: Path, fetched_download: str, running_download: str, **kw: object) -> tuple[Path, dict[str, str]]:
    """The fetched installer at tmp/fetched.sh, the running one as the harness's script."""
    script, _ = h.prepare(tmp, _steps("NEW", fetched_download), **kw)
    (tmp / "fetched.sh").write_text(script.read_text(encoding="utf-8"), encoding="utf-8")
    return h.prepare(tmp, _steps("OLD", running_download), **kw)


FETCH = 'cp "{tmp}/fetched.sh" "$INSTALL_DIR/install.sh"'


def test_the_run_goes_on_with_the_installer_step_3_fetched(tmp: Path) -> None:
    script, env = _prepare(tmp, "true", FETCH.format(tmp=tmp))

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    assert out.count("OLD-DOWNLOAD") == 1, out
    assert "OLD-DATABASE" not in out and "OLD-START" not in out, "the old installer's steps ran on the new tree"
    for step in ("CHECK", "TOOLS", "DOWNLOAD", "DATABASE", "BUILD", "START"):
        assert out.count(f"NEW-{step}") == 1, out
    assert "verbose=1" in out.split("NEW-CHECK", 1)[1], "the fetched installer lost the arguments"
    assert "newer installer" in out


def test_it_hands_over_once_even_when_the_fetched_installer_changes_again(tmp: Path) -> None:
    script, env = _prepare(
        tmp, "echo '# changed again' >> \"$INSTALL_DIR/install.sh\"", FETCH.format(tmp=tmp)
    )

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    assert out.count("NEW-DOWNLOAD") == 1, "the fetched installer handed over again: a loop"
    assert out.count("NEW-START") == 1, out


def test_the_same_installer_goes_on_without_a_hand_over(tmp: Path) -> None:
    script, env = _prepare(tmp, "true", f'cp "{tmp}/installer-under-test.sh" "$INSTALL_DIR/install.sh"')

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    assert out.count("OLD-CHECK") == 1 and out.count("OLD-START") == 1, out
    assert "NEW-" not in out and "newer installer" not in out


def _log_systemctl(tmp: Path) -> Path:
    """systemctl as a stand-in that writes each call to a file, which it returns."""
    calls = tmp / "systemctl.calls"
    stub = tmp / "stubs" / "systemctl"
    stub.write_text(f'#!/bin/bash\necho "$*" >> "{calls}"\nexit 0\n', encoding="utf-8")
    stub.chmod(0o755)
    return calls


def test_what_the_run_stopped_starts_only_at_the_end_of_the_run_handed_over_to(tmp: Path) -> None:
    """Started before the hand-over, the health check would fire on a Balance still stopped (#2190)."""
    script, env = _prepare(
        tmp,
        "true",
        FETCH.format(tmp=tmp) + "; ALERT_TIMERS+=(balance-health.timer); USER_MANAGER=user@999.service",
        update=True,
    )
    calls = _log_systemctl(tmp)
    (tmp / "fetched.sh").write_text(
        (tmp / "fetched.sh").read_text(encoding="utf-8").replace(
            'step_database() { echo "NEW-DATABASE"; }',
            f'step_database() {{ echo "NEW-DATABASE"; cp "{calls}" "{calls}.mid" 2>/dev/null || : > "{calls}.mid"; }}',
        ),
        encoding="utf-8",
    )

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    new = out.split("NEW-CHECK", 1)[1]
    assert new.startswith(" from=0.2.9 timers=balance-health.timer "), new[:200]
    assert not any(c.startswith("start ") for c in Path(f"{calls}.mid").read_text(encoding="utf-8").splitlines())
    started = calls.read_text(encoding="utf-8").splitlines()
    assert "start balance-health.timer" in started and "start user@999.service" in started, started


def test_a_run_handed_over_to_that_fails_says_balance_is_stopped(tmp: Path) -> None:
    """The first run stopped Balance's services in step 3; the error box must not say it still runs."""
    script, env = _prepare(tmp, "exit 1", FETCH.format(tmp=tmp) + "; SERVICES_STOPPED=1", update=True)

    code, out = h.run_pipe(script, env, "--verbose")

    assert code != 0, out
    assert "NEW-DOWNLOAD" in out, out
    assert "Stopped for the update" in out, out
    assert "Still running the version from before" not in out, out


def test_an_installer_that_does_not_know_the_hand_over_is_not_run(tmp: Path) -> None:
    """Every release before #2286: run as root it would lose the token and leave the timers stopped."""
    script, env = _prepare(tmp, "true", FETCH.format(tmp=tmp) + "; ALERT_TIMERS+=(balance-health.timer)")
    fetched = tmp / "fetched.sh"
    text = fetched.read_text(encoding="utf-8")
    assert "\nTAKES_OVER_AFTER_STEP_3=" in text
    fetched.write_text(text.replace("\nTAKES_OVER_AFTER_STEP_3=", "\nOLD_INSTALLER=", 1), encoding="utf-8")
    calls = _log_systemctl(tmp)

    code, out = h.run_pipe(script, env, "--verbose")

    assert code == 0, out
    assert "NEW-" not in out and "newer installer" not in out, out
    for step in ("CHECK", "DOWNLOAD", "DATABASE", "BUILD", "START"):
        assert out.count(f"OLD-{step}") == 1, out
    assert "start balance-health.timer" in calls.read_text(encoding="utf-8").splitlines()


def test_the_token_reaches_the_installer_handed_over_to(tmp: Path) -> None:
    script, env = _prepare(tmp, "true", FETCH.format(tmp=tmp))

    code, out = h.run_pipe(script, env, "--verbose", "ghp_" + "x" * 36)

    assert code == 0, out
    assert f"token=ghp_{'x' * 36}" in out.split("NEW-CHECK", 1)[1], out
