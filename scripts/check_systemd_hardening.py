#!/usr/bin/env python3
"""Assert the shipped systemd units stay hardened so the fix can never silently regress.

Verifies both `backend/balance.service` and `frontend/balance-frontend.service` against the
hardening described in docs/rules/security.md:

- the backend runs as the dedicated non-root `balance` user/group, and the frontend as a user of
  its own, `balance-frontend` (#1765);
- the frontend's environment is a recorded allowlist: it loads `backend/.env.frontend` (the lines
  `backend/app/core/frontend_env.py` names, held equal to FRONTEND_ENV_FILE_KEYS here) and never
  `backend/.env`, sets only the names in FRONTEND_UNIT_ENVIRONMENT, and cannot see the backend's
  `.env`, its ring of copies or `data/` (`InaccessiblePaths`, `ProtectProc=invisible`);
- the backend API binds `127.0.0.1` only (never `0.0.0.0`), and neither unit hardcodes a
  `0.0.0.0` bind in its ExecStart (the frontend's LAN exposure is an EXPOSE_HOST *env default*,
  not a hardcoded bind — see docs/rules/security.md);
- the core sandbox directives are present;
- `ReadWritePaths` is scoped under `/opt/balance/...` (never the whole filesystem);
- the placeholder `your-org` Documentation URL is gone;
- no unit that runs as root runs a file under the install tree (#1930), the service user's to
  rewrite: every unit in `deploy/systemd/` and the two above, failing closed on any word of an
  `Exec…=` line that names a path under the tree once `//`, `.` and `..` are resolved, a relative
  word (not an option or a number) from the unit's working directory, `/` when it sets none.

Exits non-zero with an actionable list on any violation. Stdlib only, so it runs both in the
release preflight and in the backend pytest suite (tests/test_systemd_hardening.py).
"""

from __future__ import annotations

import ast
import posixpath
import re
import shlex
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

BACKEND_UNIT = REPO_ROOT / "backend" / "balance.service"
FRONTEND_UNIT = REPO_ROOT / "frontend" / "balance-frontend.service"
DEPLOY_UNITS = REPO_ROOT / "deploy" / "systemd"

# ── A root job runs no file the service user can rewrite (#1930) ───────────────────────────────
#: The install tree: `balance` owns it, so a file in it is theirs to rewrite.
INSTALL_TREE = "/opt/balance/"
EXEC_KEYS = ("ExecCondition", "ExecStartPre", "ExecStart", "ExecStartPost", "ExecReload", "ExecStop", "ExecStopPost")

# Directives every unit must carry (exact `key=value` lines, comments/whitespace ignored).
REQUIRED_COMMON: tuple[str, ...] = (
    "NoNewPrivileges=yes",
    "ProtectSystem=strict",
    "ProtectHome=yes",
    "PrivateTmp=yes",
    "CapabilityBoundingSet=",  # empty value → drop all capabilities
    "RestrictSUIDSGID=yes",
    "LockPersonality=yes",
    # New files are the service's alone (#1352); the data directory held a 0644 ledger.
    "UMask=0077",
)

# Directives that must be present as a key (any value).
REQUIRED_KEYS_COMMON: tuple[str, ...] = (
    "RestrictAddressFamilies",
    "ReadWritePaths",
)

# Backend-only requirements (the high-value target holding bank data).
REQUIRED_BACKEND_LINES: tuple[str, ...] = (
    "User=balance",
    "Group=balance",
    "SystemCallFilter=@system-service",
)
REQUIRED_BACKEND_RWPATHS: tuple[str, ...] = (
    "/opt/balance/backend/data",
    "/opt/balance/backend/.env",
    # Rewritten in place at every start and after every save (#1765).
    "/opt/balance/backend/.env.frontend",
)

# ── What the frontend service gets (#1765) ─────────────────────────────────────────────────────
# A user of its own, which cannot open the backend's `.env` or `data/`.
REQUIRED_FRONTEND_LINES: tuple[str, ...] = (
    "User=balance-frontend",
    "Group=balance-frontend",
    "ProtectProc=invisible",
)
#: The one file the frontend unit loads with `EnvironmentFile=`.
FRONTEND_ENV_FILE = "/opt/balance/backend/.env.frontend"
#: The `.env` lines that file carries: held equal to `FRONTEND_ENV_KEYS` in the module below, so a
#: new name reaches the frontend only as a recorded change to both.
FRONTEND_ENV_FILE_KEYS: tuple[str, ...] = (
    "API_TOKEN",
    "EXPOSE_HOST",
    "TRUSTED_PROXY_IPS",
    "DEMO_INSTANCE",
    # Local TLS (#1764): where the dashboard's certificate, its key and the local authority are.
    "TLS_CERT_FILE",
    "TLS_KEY_FILE",
    "TLS_CA_FILE",
)
FRONTEND_ENV_MODULE = REPO_ROOT / "backend" / "app" / "core" / "frontend_env.py"
#: Every name the frontend unit may set with `Environment=`: how Node and Next run, where the
#: backend is, where the dashboard binds, where Playwright's browser is, and the file above.
FRONTEND_UNIT_ENVIRONMENT: frozenset[str] = frozenset(
    {
        "NODE_ENV",
        "NODE_OPTIONS",
        "PATH",
        "MALLOC_ARENA_MAX",
        "NEXT_PUBLIC_API_URL",
        "BACKEND_URL",
        "DASHBOARD_PORT",
        "EXPOSE_HOST",
        "PLAYWRIGHT_BROWSERS_PATH",
        "BALANCE_FRONTEND_ENV_FILE",
    }
)
#: Paths that are not in the frontend's view at all: the backend's keys and data, and the key of the
#: installation's own certificate authority (#1764).
FRONTEND_INACCESSIBLE: tuple[str, ...] = (
    "/opt/balance/backend/.env",
    "/opt/balance/backend/.env-backups",
    "/opt/balance/backend/data",
    "/etc/balance/tls/ca.key",
)


def _lines(path: Path) -> list[str]:
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines()]


def _exec_start_lines(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.startswith("ExecStart=") or ln.startswith("ExecStart =")]


def _readwrite_tokens(lines: list[str]) -> list[str]:
    tokens: list[str] = []
    for ln in lines:
        if ln.startswith("ReadWritePaths="):
            tokens.extend(ln.split("=", 1)[1].split())
    return tokens


def _values(lines: list[str], key: str) -> list[str]:
    return [ln.split("=", 1)[1].strip() for ln in lines if ln.startswith(f"{key}=")]


def _environment_names(lines: list[str]) -> list[str]:
    """The names an `Environment=` line assigns: `A=1`, `"A=x y"`, several on one line."""
    return [token.split("=", 1)[0] for value in _values(lines, "Environment") for token in shlex.split(value)]


def module_env_keys(path: Path = FRONTEND_ENV_MODULE) -> tuple[str, ...] | None:
    """`FRONTEND_ENV_KEYS` as the backend module states it, read as text (nothing is imported)."""
    if not path.exists():
        return None
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        target = node.target if isinstance(node, ast.AnnAssign) else None
        if isinstance(target, ast.Name) and target.id == "FRONTEND_ENV_KEYS" and node.value is not None:
            return tuple(ast.literal_eval(node.value))
    return None


def check_frontend_environment(path: Path, lines: list[str]) -> list[str]:
    """The frontend unit's environment is the recorded allowlist, and the backend is out of view."""
    problems: list[str] = []
    for token in (t for value in _values(lines, "EnvironmentFile") for t in value.split()):
        if token.lstrip("-") != FRONTEND_ENV_FILE:
            problems.append(
                f"{path.name}: EnvironmentFile `{token}` — the frontend loads only {FRONTEND_ENV_FILE}"
            )
    if not _values(lines, "EnvironmentFile"):
        problems.append(f"{path.name}: missing `EnvironmentFile=-{FRONTEND_ENV_FILE}`")
    for name in _environment_names(lines):
        if name not in FRONTEND_UNIT_ENVIRONMENT:
            problems.append(
                f"{path.name}: Environment sets `{name}`, which is not in FRONTEND_UNIT_ENVIRONMENT"
            )
    hidden = {t.lstrip("-") for value in _values(lines, "InaccessiblePaths") for t in value.split()}
    for required in FRONTEND_INACCESSIBLE:
        if required not in hidden:
            problems.append(f"{path.name}: InaccessiblePaths must include `{required}`")
    return problems


def check_unit(path: Path, *, is_backend: bool) -> list[str]:
    if not path.exists():
        return [f"{path}: unit file is missing"]

    problems: list[str] = []
    lines = _lines(path)
    lineset = set(lines)

    for directive in REQUIRED_COMMON:
        if directive not in lineset:
            problems.append(f"{path.name}: missing required directive `{directive}`")

    for key in REQUIRED_KEYS_COMMON:
        if not any(ln.startswith(f"{key}=") for ln in lines):
            problems.append(f"{path.name}: missing required directive `{key}=`")

    # No hardcoded 0.0.0.0 bind in ExecStart (backend must be loopback; frontend uses EXPOSE_HOST).
    for exec_line in _exec_start_lines(lines):
        # The literal below is what this gate FORBIDS, not what anything binds — S104 reads a
        # bind address wherever it sees the string, and here the string is the finding.
        if "0.0.0.0" in exec_line:  # noqa: S104
            problems.append(f"{path.name}: ExecStart binds 0.0.0.0 — must not hardcode a public bind")

    # ReadWritePaths must stay scoped to the app tree, never the whole filesystem.
    for token in _readwrite_tokens(lines):
        cleaned = token.lstrip("-+!")  # systemd path prefixes
        if not cleaned.startswith("/opt/balance/"):
            problems.append(
                f"{path.name}: ReadWritePaths `{token}` escapes /opt/balance/ — too broad"
            )

    # Placeholder Documentation URL must be gone.
    if any("your-org" in ln for ln in lines):
        problems.append(f"{path.name}: contains placeholder `your-org` (fix Documentation=)")

    if is_backend:
        if not any("--host 127.0.0.1" in ln for ln in _exec_start_lines(lines)):
            problems.append(f"{path.name}: backend ExecStart must bind `--host 127.0.0.1`")
        for directive in REQUIRED_BACKEND_LINES:
            if directive not in lineset:
                problems.append(f"{path.name}: missing required directive `{directive}`")
        rw = " ".join(_readwrite_tokens(lines))
        for required_path in REQUIRED_BACKEND_RWPATHS:
            if required_path not in rw:
                problems.append(
                    f"{path.name}: ReadWritePaths must include `{required_path}`"
                )
    else:
        for directive in REQUIRED_FRONTEND_LINES:
            if directive not in lineset:
                problems.append(f"{path.name}: missing required directive `{directive}`")
        problems += check_frontend_environment(path, lines)

    return problems


def _resolved(path: str) -> str:
    return posixpath.normpath(re.sub("/+", "/", path))


def tree_paths(value: str, workdir: str = "/") -> list[str]:
    """The words of an `Exec…=` value that name a path under the install tree once `//`, `.` and
    `..` are resolved, failing closed (#1930, the review): a word anywhere on the line, not only the
    file an interpreter is handed (the parse stopped at an option's argument, `nice -n 10`, or at a
    wrapper it did not know, `flock <lock>`), and a relative word from `workdir`, unless it is the
    command (systemd looks that up on its own PATH), an option or a bare number."""
    reached = []
    for i, word in enumerate(shlex.split(value)):
        word = _resolved(word if i else word.lstrip("-@:+!"))
        if INSTALL_TREE not in word and i and not word.startswith(("/", "-")) and not word.isdigit():
            word = _resolved(f"{workdir}/{word}")
        if INSTALL_TREE in word:
            reached.append(word)
    return reached


def check_root_runs(path: Path) -> list[str]:
    """A unit that runs as root (no `User=`, or `User=root`) runs no file under the install tree."""
    lines = _lines(path)
    if _values(lines, "User") not in ([], ["root"], ["0"]):
        return []
    # systemd starts a system unit in / when it names no working directory.
    workdir = next(iter(_values(lines, "WorkingDirectory")), "").lstrip("-") or "/"
    problems: list[str] = []
    for key in EXEC_KEYS:
        for value in _values(lines, key):
            for program in tree_paths(value, workdir):
                problems.append(
                    f"{path.name}: runs as root and its {key} runs `{program}`, a file the service "
                    "user can rewrite — run a root-owned copy outside the tree (as balance-tls-renew "
                    "does from /usr/local/sbin), or run the unit as `balance`"
                )
    return problems


def main() -> int:
    problems: list[str] = []
    problems += check_unit(BACKEND_UNIT, is_backend=True)
    problems += check_unit(FRONTEND_UNIT, is_backend=False)
    for unit in (BACKEND_UNIT, FRONTEND_UNIT, *sorted(DEPLOY_UNITS.glob("*.service"))):
        problems += check_root_runs(unit)
    if module_env_keys() != FRONTEND_ENV_FILE_KEYS:
        problems.append(
            f"FRONTEND_ENV_FILE_KEYS {FRONTEND_ENV_FILE_KEYS} differs from FRONTEND_ENV_KEYS in "
            f"{FRONTEND_ENV_MODULE.relative_to(REPO_ROOT)} ({module_env_keys()}) — record the change in both"
        )

    if problems:
        print("systemd hardening check FAILED:")
        for problem in problems:
            print(f"  ✗ {problem}")
        print(
            "\nSee docs/rules/security.md."
        )
        return 1

    print(
        "systemd hardening check passed (the backend runs as `balance`, the frontend as "
        "`balance-frontend` on its allowlist; both sandboxed)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
