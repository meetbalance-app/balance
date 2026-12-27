"""Whether the database stands at the code's migration head, read without loading Alembic (#2291).

The start runs `alembic upgrade head` so that a pull and a restart land on the latest schema. Through
the unit and the cloud image `scripts.init_db` has already run it in a process of its own, so in the
backend's process the run changed nothing and left Alembic, its script directory and every migration
module loaded: about 10.6 MiB for the life of the process. `at_head` reads the head from the migration
files' text, and the database's revision and the newest contraction `alembic/env.py` writes at the
end of every run (#1953), and answers the head only when they all agree. Whatever it cannot read for
certain answers None, and the start migrates as before.
"""
from __future__ import annotations

import ast
import configparser
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.models.app_setting import NEWEST_CONTRACTION_KEY

_READ = ("revision", "down_revision", "upgrade_floor", "depends_on", "branch_labels")


@dataclass(frozen=True, slots=True)
class ScriptHead:
    revision: str
    #: The newest revision with an `upgrade_floor` on the head's chain, as `env.py` finds it.
    newest_contraction: str | None


def _literals(path: Path) -> dict[str, object] | None:
    """The module-level literal values of `_READ` in one migration file; None for one not a literal."""
    found: dict[str, object] = {}
    try:
        module = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    except (OSError, SyntaxError, ValueError):  # unreadable, undecodable or not Python
        return None
    for node in module.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, value = node.targets[0], node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            target, value = node.target, node.value
        else:
            continue
        if isinstance(target, ast.Name) and target.id in _READ:
            try:
                found[target.id] = ast.literal_eval(value)
            except ValueError:
                return None
    return found


def script_head(backend_dir: Path) -> ScriptHead | None:
    """The one head of the migration files in `alembic/versions` and the newest contraction on its
    chain; None when there is not exactly one head or anything is not plainly read."""
    ini = configparser.ConfigParser()
    ini.read(backend_dir / "alembic.ini", encoding="utf-8")
    # Files elsewhere, in subfolders or as bytecode only would be read by Alembic and not here.
    if any(ini.has_option("alembic", o) for o in ("version_locations", "recursive_version_locations", "sourceless")):
        return None
    parents: dict[str, tuple[str, ...]] = {}
    contractions: set[str] = set()
    for path in sorted((backend_dir / "alembic" / "versions").glob("*.py")):
        if path.name.startswith(("__init__", ".#")):  # the files Alembic itself passes over
            continue
        found = _literals(path)
        if found is None or found.get("depends_on") is not None or found.get("branch_labels") is not None:
            return None
        revision, down = found.get("revision"), found.get("down_revision", "")
        if not isinstance(revision, str) or revision in parents:
            return None
        if down is None:
            parents[revision] = ()
        elif isinstance(down, str) and down:
            parents[revision] = (down,)
        elif isinstance(down, tuple) and down and all(isinstance(d, str) for d in down):
            parents[revision] = down
        else:
            return None
        if found.get("upgrade_floor") is not None:
            contractions.add(revision)
    named = {parent for downs in parents.values() for parent in downs}
    heads = parents.keys() - named
    if not named <= parents.keys() or len(heads) != 1:
        return None
    (head,) = heads
    revision, seen = head, set()
    while revision not in seen:
        seen.add(revision)
        if revision in contractions:
            return ScriptHead(head, revision)
        downs = parents[revision]
        if not downs:
            return ScriptHead(head, None)
        if len(downs) > 1:  # a merge before any contraction: which is newer is Alembic's to say
            return None
        revision = downs[0]
    return None


async def at_head(engine: AsyncEngine, backend_dir: Path) -> str | None:
    """The head revision when the database stands at it and holds the newest contraction `env.py`
    would write there; None otherwise, and None for anything that could not be read."""
    try:
        head = script_head(backend_dir)
        if head is None:
            return None
        async with engine.connect() as conn:
            stamped = [row[0] for row in await conn.execute(text("SELECT version_num FROM alembic_version"))]
            recorded = await conn.scalar(
                text("SELECT value FROM app_settings WHERE key = :key"), {"key": NEWEST_CONTRACTION_KEY}
            )
    except Exception:  # noqa: BLE001 — anything not read for certain is "not at the head": the start migrates
        return None
    if stamped != [head.revision] or recorded != head.newest_contraction:
        return None
    return head.revision
