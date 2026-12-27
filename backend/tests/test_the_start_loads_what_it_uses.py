"""A start loads what a start uses, not the passkey and OCR libraries (#2291).

Every hosted tenant runs its own backend, so what it imports at start is paid once per awake
tenant. Measured on 12 October 2026: webauthn with its bindings about 5 MiB, numpy about 10 MiB,
the OCR stack (PIL, pytesseract, pdf2image) about 2.6 MiB more, all loaded at every start and used
only by a passkey ceremony, a scan or a model. Each is now imported where it is used:

* importing the app loads none of them;
* the receipt OCR backfill the start runs once loads none of them when no receipt waits for it.

Both in a process of their own, since any earlier test in this one may have loaded them.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
_UNUSED_AT_START = ("webauthn", "numpy", "PIL", "pytesseract", "pdf2image")


def _loaded_after(code: str, env: dict[str, str] | None = None) -> list[str]:
    probe = (
        f"{code}\nimport json, sys\n"
        f"print(json.dumps(sorted(m for m in {_UNUSED_AT_START!r} if m in sys.modules)))"
    )
    out = subprocess.run(  # noqa: S603 — subprocess: list-form, no shell, this interpreter
        [sys.executable, "-c", probe],
        cwd=_BACKEND, env=env or dict(os.environ), capture_output=True, text=True, timeout=120,
        check=True,
    )
    loaded: list[str] = json.loads(out.stdout.strip().splitlines()[-1])
    return loaded


def test_importing_the_app_loads_no_passkey_ocr_or_numpy_library() -> None:
    assert _loaded_after("import app.main") == []


def test_the_start_backfill_with_no_receipt_waiting_loads_no_ocr_library(tmp_path: Path) -> None:
    env = dict(os.environ, DATABASE_URL=f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")
    code = """
import asyncio
import app.models
from app.core.database import engine
from app.models.base import Base
from app.main import _scheduled_receipt_ocr_backfill

async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await _scheduled_receipt_ocr_backfill()
    await engine.dispose()

asyncio.run(main())
"""
    assert _loaded_after(code, env) == []
