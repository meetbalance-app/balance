"""The preflight reads the database path its own way."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
PREFLIGHT = REPO_ROOT / "scripts" / "release_preflight.sh"
RUNNER = REPO_ROOT / "scripts" / "lib" / "stage_runner.sh"


def test_preflight_uses_database_path_sh(tmp_path: Path) -> None:
    # We want to run the categorisation gate logic from release_preflight.sh
    # in a minimal environment to prove it uses DATABASE_URL.

    db_path = tmp_path / "other.db"
    db_path.touch()
    truth_dir = tmp_path / "truth"
    truth_dir.mkdir()

    script = tmp_path / "script.sh"

    lines = PREFLIGHT.read_text(encoding="utf-8").splitlines()
    start = lines.index("CAT_TRUTH_DIR=private/onderzoek/ml/truth  # balance:allow-public — the truth is one reader's ids and lives outside the tree by design")
    end = start
    while lines[end] != "fi":
        end += 1

    snippet = "\n".join(lines[start:end+1])
    snippet = snippet.replace("private/onderzoek/ml/truth", str(truth_dir))  # balance:allow-public

    # mock measure_categorisation.py to just print the ledger argument
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    mock_python = bin_dir / "python"
    mock_python.write_text("#!/usr/bin/env bash\necho $* > ledger_args.txt\n", encoding="utf-8")
    mock_python.chmod(0o755)

    # mock test_measure_categorisation.py so it doesn't fail
    mock_python3 = bin_dir / "python3"
    mock_python3.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    mock_python3.chmod(0o755)

    # mock backend/.venv/bin/python to just print arguments
    venv_bin = tmp_path / "backend" / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    mock_venv_python = venv_bin / "python"
    mock_venv_python.write_text("#!/usr/bin/env bash\necho $* > ledger_args.txt\n", encoding="utf-8")
    mock_venv_python.chmod(0o755)

    # We copy database_path.sh because release_preflight.sh calls bash scripts/database_path.sh
    (tmp_path / "scripts").mkdir()
    import shutil
    shutil.copy(REPO_ROOT / "scripts" / "database_path.sh", tmp_path / "scripts" / "database_path.sh")

    test_sh = f"""set -euo pipefail
STAGE_DIR="{tmp_path}"
source "{RUNNER}"
cd "{tmp_path}"
slow_stage() {{ run_stage "$@"; }}
{snippet}
join_stages || true
"""
    script.write_text(test_sh, encoding="utf-8")

    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    env["BALANCE_DATA_DIR"] = str(tmp_path)

    proc = subprocess.run(["bash", str(script)], env=env, capture_output=True, text=True)

    assert proc.returncode == 0, proc.stderr

    args = (tmp_path / "ledger_args.txt").read_text(encoding="utf-8")
    assert f"--ledger {db_path}" in args, "The database path should come from scripts/database_path.sh via DATABASE_URL"
