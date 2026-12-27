"""What the frontend service gets (#1765): a user of its own, and a recorded allowlist of settings.

`balance-frontend.service` serves the LAN and runs the PDF renderer. It runs as its own system user,
which cannot open `backend/.env` or `backend/data`, and its environment comes from
`backend/.env.frontend`: the few `.env` lines it reads (`app/core/frontend_env.FRONTEND_ENV_KEYS`),
copied by the backend at every start and after every save in Settings -> System.

These tests hold the shipped units, the file the backend writes, and the hardening step that sets the
owners and modes. The running system is asserted in `.github/workflows/install-test.yml`.
"""

from __future__ import annotations

import grp
import importlib.util
import os
import pwd
import stat
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _no_frontend_key_in_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backend unit sets none of these; the conftest sets two, and the copy reads them first."""
    for key in (
        "API_TOKEN",
        "DEMO_INSTANCE",
        "EXPOSE_HOST",
        "TRUSTED_PROXY_IPS",
        "TLS_CERT_FILE",
        "TLS_KEY_FILE",
        "TLS_CA_FILE",
    ):
        monkeypatch.delenv(key, raising=False)


REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
BACKEND_UNIT = BACKEND_DIR / "balance.service"
FRONTEND_UNIT = REPO_ROOT / "frontend" / "balance-frontend.service"
GATE = REPO_ROOT / "scripts" / "check_systemd_hardening.py"
HARDENING = REPO_ROOT / "scripts" / "migrate_to_hardened_service.sh"

#: Values no process but the backend may hold. Each is a line a real `.env` carries.
BACKEND_ONLY = {
    "SECRET_KEY": "0123456789abcdef-backend-only-secret",
    "VAPID_PRIVATE_PEM_B64": "LS0tLS1CRUdJTi1wcml2YXRl",
    "ASSISTANT_API_KEY_ANTHROPIC": "sk-backend-only-anthropic",
    "ASSISTANT_API_KEY_OPENAI": "sk-backend-only-openai",
    "SMTP_PASS": "backend-only-mail-password",
    "ENABLE_BANKING_APP_ID": "backend-only-app-id",
    "ETHERSCAN_API_KEY": "backend-only-etherscan",
}
FRONTEND_VALUES = {
    "API_TOKEN": "a" * 64,
    "EXPOSE_HOST": "0.0.0.0",  # noqa: S104 - a value written to a file, not a bind
    "TRUSTED_PROXY_IPS": "127.0.0.1,::1,192.0.2.7",
    "DEMO_INSTANCE": "false",
}


def _full_env_text() -> str:
    lines = ["# Balance backend configuration", "ENVIRONMENT=production"]
    lines += [f"{k}={v}" for k, v in BACKEND_ONLY.items()]
    lines += [f"{k}={v}" for k, v in FRONTEND_VALUES.items()]
    return "\n".join(lines) + "\n"


def _directives(unit: Path, key: str) -> list[str]:
    return [
        line.split("=", 1)[1].strip()
        for line in (ln.strip() for ln in unit.read_text(encoding="utf-8").splitlines())
        if line.startswith(f"{key}=")
    ]


def _gate():
    spec = importlib.util.spec_from_file_location("check_systemd_hardening", GATE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ── The units ────────────────────────────────────────────────────────────────────────────────


def test_the_frontend_runs_as_a_user_of_its_own() -> None:
    backend_user = _directives(BACKEND_UNIT, "User")
    frontend_user = _directives(FRONTEND_UNIT, "User")
    assert backend_user == ["balance"]
    assert frontend_user == ["balance-frontend"], "the frontend shares the backend's user"
    assert _directives(FRONTEND_UNIT, "Group") == ["balance-frontend"]


def test_the_frontend_unit_loads_its_own_file_and_not_backend_env() -> None:
    files = [token.lstrip("-") for token in _directives(FRONTEND_UNIT, "EnvironmentFile")]
    assert "/opt/balance/backend/.env" not in files, "the frontend unit loads backend/.env whole"
    assert files == ["/opt/balance/backend/.env.frontend"]


def test_the_frontend_cannot_open_the_backend_secrets() -> None:
    tokens = {
        token.lstrip("-")
        for line in _directives(FRONTEND_UNIT, "InaccessiblePaths")
        for token in line.split()
    }
    for path in ("/opt/balance/backend/.env", "/opt/balance/backend/.env-backups", "/opt/balance/backend/data"):
        assert path in tokens, f"{path} is reachable from the frontend's mount namespace"
    assert _directives(FRONTEND_UNIT, "ProtectProc") == ["invisible"]


def test_the_frontend_unit_sets_only_recorded_names() -> None:
    gate = _gate()
    names = {value.strip('"').split("=", 1)[0] for value in _directives(FRONTEND_UNIT, "Environment")}
    assert names, "the unit sets no Environment= at all"
    assert names <= set(gate.FRONTEND_UNIT_ENVIRONMENT), sorted(names - set(gate.FRONTEND_UNIT_ENVIRONMENT))


def test_the_backend_writes_the_frontend_file_before_the_frontend_starts() -> None:
    pre = _directives(BACKEND_UNIT, "ExecStartPre")
    assert any("scripts.write_frontend_env" in line for line in pre), "no step writes .env.frontend"
    rw = " ".join(_directives(BACKEND_UNIT, "ReadWritePaths")).split()
    assert "-/opt/balance/backend/.env.frontend" in rw
    after = " ".join(_directives(FRONTEND_UNIT, "After")).split()
    assert "balance.service" in after, "the frontend may read the file before the backend wrote it"


def test_the_gate_refuses_a_frontend_unit_that_loads_backend_env(tmp_path: Path) -> None:
    gate = _gate()
    unit = tmp_path / "balance-frontend.service"
    unit.write_text(
        FRONTEND_UNIT.read_text(encoding="utf-8")
        + "\nEnvironmentFile=-/opt/balance/backend/.env\nEnvironment=SECRET_KEY=x\n",
        encoding="utf-8",
    )
    problems = gate.check_unit(unit, is_backend=False)
    assert any("EnvironmentFile" in p for p in problems), problems
    assert any("SECRET_KEY" in p for p in problems), problems


def test_the_gate_holds_the_file_allowlist_to_the_backend_module() -> None:
    from app.core import frontend_env

    assert tuple(_gate().FRONTEND_ENV_FILE_KEYS) == tuple(frontend_env.FRONTEND_ENV_KEYS)


# ── The file the backend writes ──────────────────────────────────────────────────────────────


def test_the_frontend_file_holds_the_allowlist_and_no_backend_secret(tmp_path: Path) -> None:
    from app.core import frontend_env

    rendered = frontend_env.render_frontend_env(_full_env_text())
    keys = {line.split("=", 1)[0] for line in rendered.splitlines() if line and not line.startswith("#")}
    assert keys == set(FRONTEND_VALUES), keys
    for value in BACKEND_ONLY.values():
        assert value not in rendered
    assert set(frontend_env.FRONTEND_ENV_KEYS).isdisjoint(BACKEND_ONLY)


def test_the_dashboards_certificate_settings_reach_the_frontend() -> None:
    """Local TLS (#1764): the three file paths are the frontend's to read, and nothing else is."""
    from app.core import frontend_env

    rendered = frontend_env.render_frontend_env(
        _full_env_text()
        + "TLS_CERT_FILE=/etc/balance/tls/server.crt\n"
        + "TLS_KEY_FILE=/etc/balance/tls/server.key\n"
        + "TLS_CA_FILE=/etc/balance/tls/ca.crt\n"
    )
    assert "TLS_CERT_FILE=/etc/balance/tls/server.crt\n" in rendered
    assert "TLS_KEY_FILE=/etc/balance/tls/server.key\n" in rendered
    assert "TLS_CA_FILE=/etc/balance/tls/ca.crt\n" in rendered
    assert BACKEND_ONLY["SECRET_KEY"] not in rendered


def test_the_last_line_for_a_key_wins_as_the_readers_read_it() -> None:
    from app.core import frontend_env

    rendered = frontend_env.render_frontend_env("EXPOSE_HOST=0.0.0.0\nEXPOSE_HOST=127.0.0.1\n")
    assert "EXPOSE_HOST=127.0.0.1\n" in rendered
    assert "0.0.0.0" not in rendered


def test_a_settings_save_reaches_the_frontend_file_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1.endpoints import system as system_endpoint

    env = tmp_path / ".env"
    env.write_text(_full_env_text(), encoding="utf-8")
    frontend = tmp_path / ".env.frontend"
    frontend.write_text("", encoding="utf-8")
    os.chmod(frontend, 0o640)
    inode = frontend.stat().st_ino
    monkeypatch.setattr(system_endpoint, "ENV_FILE", env)
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / ".env-backups")

    system_endpoint._upsert_env({"TRUSTED_PROXY_IPS": "127.0.0.1,::1,198.51.100.4"})

    text = frontend.read_text(encoding="utf-8")
    assert "TRUSTED_PROXY_IPS=127.0.0.1,::1,198.51.100.4\n" in text
    assert "API_TOKEN=" + FRONTEND_VALUES["API_TOKEN"] in text
    assert BACKEND_ONLY["SECRET_KEY"] not in text
    assert frontend.stat().st_ino == inode, "rewritten through a new inode — a file bind cannot take that"
    assert stat.S_IMODE(frontend.stat().st_mode) == 0o640, "the frontend's read access was dropped"


def test_a_save_never_creates_the_frontend_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api.v1.endpoints import system as system_endpoint

    env = tmp_path / ".env"
    env.write_text(_full_env_text(), encoding="utf-8")
    monkeypatch.setattr(system_endpoint, "ENV_FILE", env)
    monkeypatch.setattr(system_endpoint, "ENV_BACKUP_DIR", tmp_path / ".env-backups")

    system_endpoint._upsert_env({"TRUSTED_PROXY_IPS": "127.0.0.1,::1"})

    assert not (tmp_path / ".env.frontend").exists()


def test_the_start_step_writes_the_frontend_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(_full_env_text(), encoding="utf-8")
    frontend = tmp_path / ".env.frontend"
    frontend.write_text("STALE=1\n", encoding="utf-8")
    proc = subprocess.run(
        [sys.executable, "-m", "scripts.write_frontend_env"],
        cwd=BACKEND_DIR,
        env={**os.environ, "BALANCE_ENV_FILE": str(env)},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = frontend.read_text(encoding="utf-8")
    assert "STALE" not in text
    assert "EXPOSE_HOST=0.0.0.0" in text
    assert BACKEND_ONLY["SECRET_KEY"] not in text


# ── The hardening step ───────────────────────────────────────────────────────────────────────


def _function(name: str) -> str:
    """One function of the hardening script, verbatim: from `name() {` to the next `}` at column 0."""
    lines = HARDENING.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"{name}() {{")
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "}")
    return "\n".join(lines[start : end + 1]) + "\n"


def test_the_hardening_step_makes_the_secrets_private_and_the_frontend_file_readable(tmp_path: Path) -> None:
    app = tmp_path / "balance"
    (app / "backend" / "data").mkdir(parents=True)
    (app / "backend" / ".env-backups").mkdir()
    (app / "backend" / ".env").write_text(_full_env_text(), encoding="utf-8")
    (app / "backend" / ".env-backups" / ".env.bak.20260928T000000Z").write_text("SECRET_KEY=x\n")
    os.chmod(app / "backend" / ".env", 0o644)
    os.chmod(app / "backend" / ".env-backups", 0o755)
    log = tmp_path / "owners.log"
    # Ownership is recorded rather than applied: the test host has neither service user. For the same
    # reason what the step runs as the service user (#2162) runs as the test's own user, and the
    # settings file, which root changes through the file it opened (#2190), goes to that user too.
    user, group = pwd.getpwuid(os.geteuid()).pw_name, grp.getgrgid(os.getegid()).gr_name
    script = (
        "set -euo pipefail\n"
        f'APP_DIR="{app}"\nSERVICE_USER={user}\nSERVICE_GROUP={group}\n'
        "PROTECTED_HARDLINKS=/proc/sys/fs/protected_hardlinks\n"  # the box's own (#2190)
        f"FRONTEND_USER=balance-frontend\nFRONTEND_GROUP={group}\n"
        'FRONTEND_ENV_FILE="$APP_DIR/backend/.env.frontend"\n'
        'log() { :; }\nas_service() { "$@"; }\n'
        f'runroot() {{ case "$1" in chown|chgrp) echo "$*" >> "{log}" ;; install) shift; '
        'args=(); while [[ $# -gt 0 ]]; do case "$1" in -o|-g) shift 2 ;; *) args+=("$1"); shift ;; esac; done; '
        'install "${args[@]}" ;; *) "$@" ;; esac; }\n'
        + _function("do_chown")
        + _function("ensure_frontend_env")
        + "do_chown\nensure_frontend_env\n"
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr

    def mode(path: Path) -> int:
        return stat.S_IMODE(path.stat().st_mode)

    assert mode(app / "backend" / ".env") == 0o600
    assert mode(app / "backend" / ".env-backups") == 0o700
    assert mode(app / "backend" / ".env-backups" / ".env.bak.20260928T000000Z") == 0o600
    frontend = app / "backend" / ".env.frontend"
    assert frontend.exists() and mode(frontend) == 0o640
    assert (frontend.stat().st_uid, frontend.stat().st_gid) == (os.geteuid(), os.getegid())


def test_the_hardening_step_creates_the_frontend_user() -> None:
    body = _function("ensure_user")
    assert '"$FRONTEND_USER"' in body and "useradd --system" in body
    # An install without it is not fully hardened, so the installer (as root) applies the rest.
    assert 'id -u "$FRONTEND_USER"' in _function("frontend_separated")
    assert "frontend_separated" in _function("fully_hardened")
    # Yet still hardened for its backend: an update run as `balance` takes the "new units need
    # root" path, not the "never hardened" one.
    assert "FRONTEND" not in _function("user_and_units_hardened")
