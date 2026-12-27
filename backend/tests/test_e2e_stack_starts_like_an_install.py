"""The E2E stack's backend starts on a database `scripts.init_db` made, in both harnesses (#2138).

An installation runs `scripts.init_db` before the backend (`install.sh`, the unit): the migrations,
then the places list and the curated list. The E2E harnesses ran a bare `alembic upgrade head`, so
the backend loaded both lists itself, 30 and 45 s after its start, while the suite ran: on 6 October
2026 the load took 09:08:41-09:12:11, `/auth/me` answered in 10-20 s in that window, and all nine
attempts that started in it failed. Both harnesses are read here: `init_db` runs to its end before
any backend starts, and nothing migrates on its own beside it.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LOCAL = REPO / "scripts" / "e2e_local.sh"
CI = REPO / ".github" / "workflows" / "ci.yml"
INIT_DB = "python -m scripts.init_db"


def _commands(text: str) -> list[str]:
    """The script's lines without comments and blank lines, in order."""
    return [line for line in (raw.split(" #", 1)[0].strip() for raw in text.splitlines()) if line and not line.startswith("#")]


def _e2e_shard_steps() -> list[str]:
    """The `e2e-shard` job's steps, each as its text, in order."""
    text = CI.read_text(encoding="utf-8")
    job = re.search(r"^  e2e-shard:\n(.*?)(?=^  [a-z][\w-]*:\n)", text, re.S | re.M)
    assert job, "ci.yml has no e2e-shard job"
    return re.split(r"^      - name: ", job.group(1), flags=re.M)[1:]


def test_the_local_harness_runs_init_db_to_its_end_before_any_backend_starts() -> None:
    lines = _commands(LOCAL.read_text(encoding="utf-8"))
    init = [i for i, line in enumerate(lines) if INIT_DB in line]
    starts = [i for i, line in enumerate(lines) if re.match(r'start_backend "', line)]
    assert init, "scripts/e2e_local.sh does not run scripts.init_db"
    assert starts, "scripts/e2e_local.sh starts no backend through start_backend"
    assert init[0] < starts[0], "a backend starts before scripts.init_db has run"
    assert not lines[init[0]].endswith("&"), "scripts.init_db must end before the backend starts"
    assert not [line for line in lines if "alembic upgrade head" in line], "init_db migrates; nothing else does"


def test_ci_starts_its_backend_only_once_init_db_ended_and_passed() -> None:
    steps = _e2e_shard_steps()
    init = [i for i, step in enumerate(steps) if INIT_DB in step]
    backend = [i for i, step in enumerate(steps) if "uvicorn app.main:app" in step]
    assert init and backend, "the e2e-shard job must run scripts.init_db and start uvicorn"
    assert init[0] < backend[0], "the backend's step comes before the step that starts scripts.init_db"
    # Started in the background so it runs under `npm ci` and the build: its exit code is a file,
    # and the backend's step reads that file, and refuses anything but 0, before uvicorn starts.
    # The file is the job's own ($RUNNER_TEMP): one a slot of the self-hosted runner left in /tmp
    # could not pass the wait below.
    assert '> "$E2E_TMP/init-db.exit"' in steps[init[0]]
    run = steps[backend[0]]
    waits = run.find('"$E2E_TMP/init-db.exit"')
    refuses = run.find('if [ "$code" != "0" ]')
    starts = run.find("uvicorn app.main:app")
    assert 0 <= waits < refuses < starts, "uvicorn starts before init_db's exit code was read and checked"
    assert not [step for step in steps if "alembic upgrade head" in step], "init_db migrates; nothing else does"
