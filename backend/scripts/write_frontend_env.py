"""Rewrite `backend/.env.frontend` from `backend/.env` (#1765).

`balance.service` runs this before it starts, so the frontend service (ordered after it) reads the
lines of `.env` it needs — and only those — whether they were saved in Settings or edited in the
file. The file is created by the hardening step, never here: without it there is nothing to do.

Usage:
  cd /opt/balance/backend && .venv/bin/python -m scripts.write_frontend_env
"""

from __future__ import annotations

import sys

from app.core.frontend_env import frontend_env_path, write_frontend_env


def main() -> int:
    try:
        written = write_frontend_env()
    except OSError as exc:
        print(f"Could not write {frontend_env_path()}: {exc.strerror}", file=sys.stderr)
        return 1
    if not written:
        print(f"{frontend_env_path()} does not exist; nothing to write (the installer creates it).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
