"""The frontend service's settings file, `backend/.env.frontend` (#1765).

`balance-frontend.service` runs as a system user of its own and cannot open `backend/.env`, which
holds `SECRET_KEY`, the VAPID private key and the assistant and mail keys. The few lines of `.env`
the frontend does read live in a file beside it: the names in `FRONTEND_ENV_KEYS`, each with the
value the app reads (#2226), written so that every reader of the copy reads that value; a value no
line can carry is refused with a warning that names the key (#2260, `frontend_env_copy`). The unit
loads that file with `EnvironmentFile=`, and `server.mjs` re-reads `TRUSTED_PROXY_IPS` from it per
request.

The backend keeps it current: its unit rewrites it at every start (`scripts.write_frontend_env`,
before the frontend starts), and `PUT /system/config` rewrites it after every save. Both write IN
PLACE and never create it — the hardening step creates it once, owned by the backend's user with
the frontend's group at 0640, and the backend unit may write that one file and nothing beside it.

`scripts/check_systemd_hardening.py` holds its own copy of this list equal to the one here, so a
new name reaches the frontend only as a recorded change to both.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from app.core.config import env_file_path
from app.core.frontend_env_copy import frontend_copy

logger = logging.getLogger(__name__)

#: The `.env` lines the frontend service reads: the machine token its render routes check, where the
#: dashboard binds, whose forwarded headers its proxy believes, whether it starts the demo, and
#: where the dashboard's certificate, its key and the local authority are (#1764) — paths only.
FRONTEND_ENV_KEYS: tuple[str, ...] = (
    "API_TOKEN",
    "EXPOSE_HOST",
    "TRUSTED_PROXY_IPS",
    "DEMO_INSTANCE",
    "TLS_CERT_FILE",
    "TLS_KEY_FILE",
    "TLS_CA_FILE",
)

_HEADER = (
    "# Written by the Balance backend from backend/.env (#1765): the lines the frontend service\n"
    "# reads, and no others. Edit backend/.env, not this file; it is rewritten at every start of\n"
    "# balance.service and after every save in Settings -> System.\n"
)


def frontend_env_path(env_file: Path | None = None) -> Path:
    """`.env.frontend` beside the `.env` it is copied from."""
    return (env_file or env_file_path()).with_name(".env.frontend")


def frontend_env_values(env_text: str) -> dict[str, str]:
    """The allowlisted names, each with the value the frontend's copy gives it (#2226, #2260).

    Settings -> System reads `TLS_CERT_FILE` through this too (#1814): the same values the
    frontend's copy is made of, so the screen and the frontend cannot read the line differently.
    """
    return frontend_copy(env_text, FRONTEND_ENV_KEYS).values


def render_frontend_env(env_text: str) -> str:
    """The frontend file for an `.env`'s text: the allowlisted names with the app's values (#2260)."""
    copy = frontend_copy(env_text, FRONTEND_ENV_KEYS)
    for key in copy.refused:  # the name only: the value may be a secret (`API_TOKEN`)
        logger.warning(
            "%s in backend/.env is refused for .env.frontend: no line carries its value to the "
            "frontend as the backend reads it (a control character, a BOM or a noncharacter; for "
            "TRUSTED_PROXY_IPS anything but printable ASCII without a quote, a backslash or a '$'). "
            "The frontend trusts no proxy, or fails to start on that line, until it is fixed",
            key,
        )
    return _HEADER + "".join(f"{line}\n" for line in copy.lines)


def write_frontend_env(env_file: Path | None = None) -> bool:
    """Rewrite `.env.frontend` from `.env`, in place. False when there is no such file to rewrite.

    `O_TRUNC` on the existing inode keeps its owner, group and mode, which is what gives the
    frontend its read access; a new file would be the backend's alone. Raises `OSError` when the
    file exists and cannot be written.
    """
    source = env_file or env_file_path()
    target = frontend_env_path(source)
    if not target.is_file():
        return False
    content = render_frontend_env(source.read_text(encoding="utf-8"))
    fd = os.open(target, os.O_WRONLY | os.O_TRUNC)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    return True
