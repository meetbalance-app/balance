"""The legacy upgrade's rollback runs as the tree's owner, and says why (#2238 item 1, #2262 item 6).

`docs/self-hosting/backup-and-recovery.md`, "Upgrading a legacy root install", step 5, resets the
code and puts the snapshot back after a failed migration. The migration that fails is install.sh's
step 4; step 3 gave the tree to the user who ran the installer (INSTALL_OWNER), and only step 6
hands it to `balance`, on a box that never had one creating that user first
(scripts/migrate_to_hardened_service.sh). So neither `sudo runuser -u balance -- git` nor root's
own git and `cp` is right there: the block runs git and every write in the tree as that owner, and
root only reads its own files under /root. These read the block against the installer's order.
"""

from __future__ import annotations

import re
import sqlite3
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
GUIDE = REPO / "docs" / "self-hosting" / "backup-and-recovery.md"
INSTALL_SH = REPO / "install.sh"
HARDENING = REPO / "scripts" / "migrate_to_hardened_service.sh"
STEP_5 = "### 5. Rollback if the migration fails halfway"
#: As the tree's owner, off root's terminal (#2738): `sudo -u` alone shares it where sudo has no `use_pty`.
AS_OWNER = 'sudo setsid -w runuser -u "$OWNER" --'


def _step_5() -> tuple[str, list[str]]:
    """The prose of step 5 and the command lines of its block."""
    text = GUIDE.read_text(encoding="utf-8")
    section = text[text.index(STEP_5) :]
    section = section[: section.index("\n## ")]
    start = section.index("```bash\n")
    block = section[start + len("```bash\n") : section.index("```", start + 3)]
    lines = [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    return " ".join(section[:start].split()), lines


def _function_body(text: str, name: str) -> str:
    start = text.index(f"\n{name}() {{\n")
    return text[start : text.index("\n}\n", start)]


def test_the_installer_hands_the_tree_to_the_service_user_only_after_the_migration() -> None:
    """What the rollback relies on: step 4 migrates, step 6 makes the user and hands it the tree."""
    script = INSTALL_SH.read_text(encoding="utf-8")
    order = re.findall(r"^  run_step (\d) (step_\w+)$", script, flags=re.MULTILINE)
    assert ("4", "step_database") in order and ("6", "step_start") in order, order
    assert order.index(("4", "step_database")) < order.index(("6", "step_start")), order
    assert "uv run alembic upgrade head" in _function_body(script, "step_database")
    start = _function_body(script, "step_start")
    assert 'bash "$ROOT_DIR/scripts/migrate_to_hardened_service.sh"' in start
    assert "useradd" in HARDENING.read_text(encoding="utf-8")
    assert "useradd" not in script, "install.sh itself makes the user before step 6"


def test_step_3_gives_the_tree_to_the_user_who_ran_the_installer() -> None:
    """#2262 item 6: the tree is not root's at step 4; step 3 chowns it to INSTALL_OWNER."""
    script = INSTALL_SH.read_text(encoding="utf-8")
    assert 'INSTALL_OWNER="${SUDO_USER:-${USER:-root}}"' in script
    assert '${SUDO} chown -R "$INSTALL_OWNER":"$INSTALL_GROUP" "$INSTALL_DIR"' in _function_body(script, "step_download")


def test_step_5_resets_and_writes_as_the_tree_s_owner_and_says_why() -> None:
    prose, lines = _step_5()
    assert 'OWNER="$(stat -c %U /opt/balance)"' in lines, lines
    resets = [line for line in lines if "reset --hard" in line]
    assert resets == [f"{AS_OWNER} git -C /opt/balance reset --hard <the-commit-recorded-in-step-1>"], lines
    # Root reads only its own files under /root; every write into the tree is the owner's.
    for line in lines:
        if "/opt/balance" in line and "stat -c" not in line:
            assert AS_OWNER in line.split("|")[-1], line
    assert not any(line.startswith("cp ") or line.startswith("rm ") for line in lines), lines
    # The tree's owner, never `balance` by name: step 6 has not handed it the tree yet.
    assert not any("runuser -u balance" in line for line in lines), lines
    assert "before step 6 hands the tree to the `balance` user" in prose, prose
    assert "the user who ran the installer" in prose, prose
    assert "still root's" not in prose, prose


def test_step_5_never_joins_snapshots_nor_writes_onto_a_live_file() -> None:
    """#2262 item 6 review: a glob joined dated snapshots, and `tee` cut balance.db or .env to
    nothing when the copy was missing. One named copy, staged, then moved over."""
    _, lines = _step_5()
    assert not any("preupgrade-*" in line or "*.db" in line for line in lines), lines
    assert not any("tee " in line for line in lines), lines
    for live in ("/opt/balance/backend/data/balance.db", "/opt/balance/backend/.env"):
        writes = [line for line in lines if f"> {live}'" in line or line.endswith(f" {live}")]
        assert writes == [f"{AS_OWNER} mv {live}.restore {live}"], (live, writes)


SQLITE_STAND_IN = """#!/usr/bin/env python3
import sqlite3, sys
for row in sqlite3.connect(sys.argv[1]).execute(sys.argv[2]):
    print("|".join(str(v) for v in row))
"""


def _restore(tmp: Path, snapshots: dict[str, bytes], env: bytes | None, date: str = "2026-10-01") -> int:
    """Runs step 5's restore script, as written, on a stand-in /opt/balance and /root."""
    text = GUIDE.read_text(encoding="utf-8")
    section = text[text.index(STEP_5) :]
    body = section[section.index("<<'RESTORE'\n") + len("<<'RESTORE'\n") : section.index("\nRESTORE\n")]
    root, tree = tmp / "root", tmp / "opt" / "balance"
    body = body.replace("/opt/balance", str(tree)).replace("/root/", f"{root}/")
    (tree / "backend" / "data").mkdir(parents=True)
    root.mkdir()
    for name, data in snapshots.items():
        (root / name).write_bytes(data)
    if env is not None:
        (root / "env.preupgrade").write_bytes(env)
    (tree / "backend" / "data" / "balance.db").write_bytes(b"LIVE-DB")
    (tree / "backend" / ".env").write_bytes(b"LIVE-ENV")
    stubs = tmp / "stubs"
    stubs.mkdir()
    (stubs / "sudo").write_text('#!/bin/bash\nexec "$@"\n', encoding="utf-8")
    (stubs / "runuser").write_text('#!/bin/bash\n[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nshift 3\nexec "$@"\n', encoding="utf-8")
    (stubs / "sqlite3").write_text(SQLITE_STAND_IN, encoding="utf-8")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    done = subprocess.run(
        ["bash", "-euo", "pipefail", "-s", "someone", date], input=body, text=True, capture_output=True,
        env={"PATH": f"{stubs}:/usr/bin:/bin"}, timeout=30, check=False,
    )
    return done.returncode


def _snapshot(tmp: Path, name: str) -> bytes:
    path = tmp / name
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE transactions (id INTEGER)")
    return path.read_bytes()


@pytest.mark.parametrize("case", ["missing", "empty", "no-env", "unedited-date"])
def test_step_5_leaves_the_live_files_alone_when_a_copy_is_missing_or_empty(tmp_path: Path, case: str) -> None:
    good = _snapshot(tmp_path, "made.db")
    snapshots = {"missing": {}, "empty": {"balance-preupgrade-2026-10-01.db": b""}}.get(
        case, {"balance-preupgrade-2026-10-01.db": good}
    )
    env = None if case == "no-env" else b"SECRET_KEY=x\n"
    date = "YYYY-MM-DD" if case == "unedited-date" else "2026-10-01"

    assert _restore(tmp_path, snapshots, env, date) != 0
    data = tmp_path / "opt" / "balance" / "backend"
    assert (data / "data" / "balance.db").read_bytes() == b"LIVE-DB"
    assert (data / ".env").read_bytes() == b"LIVE-ENV"


def test_step_5_restores_the_named_copy_readable_by_its_owner_alone(tmp_path: Path) -> None:
    good = _snapshot(tmp_path, "made.db")
    other = _snapshot(tmp_path, "other.db") + b""
    snapshots = {"balance-preupgrade-2026-10-01.db": good, "balance-preupgrade-2026-10-02.db": other + b"x"}

    assert _restore(tmp_path, snapshots, b"SECRET_KEY=x\n") == 0
    data = tmp_path / "opt" / "balance" / "backend"
    assert (data / "data" / "balance.db").read_bytes() == good
    assert (data / ".env").read_bytes() == b"SECRET_KEY=x\n"
    for live in (data / "data" / "balance.db", data / ".env"):
        assert stat.S_IMODE(live.stat().st_mode) == 0o600, live
