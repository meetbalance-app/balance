from __future__ import annotations

"""Export or validate a canonical OpenAPI snapshot.

Usage:
  uv run python scripts/export_openapi_snapshot.py
  uv run python scripts/export_openapi_snapshot.py --check
"""

import argparse
import difflib
import json
from pathlib import Path
from typing import Any


def _canonicalize_openapi(schema: dict[str, Any]) -> dict[str, Any]:
    """Normalize volatile fields so snapshots stay stable across commits."""
    normalized = dict(schema)
    info = normalized.get("info")
    if isinstance(info, dict):
        info_copy = dict(info)
        # App version contains git-commit metadata and changes every commit.
        info_copy.pop("version", None)
        normalized["info"] = info_copy
    return normalized


def _render_snapshot(schema: dict[str, Any]) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _build_schema() -> dict[str, Any]:
    from app.main import app

    return _canonicalize_openapi(app.openapi())


def _write_snapshot(output_path: Path, rendered: str) -> None:
    output_path.write_text(rendered, encoding="utf-8")
    print(f"OpenAPI snapshot written: {output_path}")


def _check_snapshot(output_path: Path, rendered: str) -> int:
    if not output_path.exists():
        print(f"Snapshot file missing: {output_path}")
        print("Run without --check to create it.")
        return 1

    existing = output_path.read_text(encoding="utf-8")
    if existing == rendered:
        print("OpenAPI snapshot matches.")
        return 0

    print("OpenAPI snapshot drift detected.")
    print("Run `uv run python scripts/export_openapi_snapshot.py` to refresh the snapshot.")

    diff = difflib.unified_diff(
        existing.splitlines(),
        rendered.splitlines(),
        fromfile=str(output_path),
        tofile="generated/openapi",
        lineterm="",
    )
    for line in diff:
        print(line)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Export or validate OpenAPI snapshot")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "openapi.snapshot.json",
        help="Path to snapshot file",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail when generated snapshot differs from committed snapshot",
    )
    args = parser.parse_args()

    rendered = _render_snapshot(_build_schema())
    if args.check:
        return _check_snapshot(args.output, rendered)

    _write_snapshot(args.output, rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
