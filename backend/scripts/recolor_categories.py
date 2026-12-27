"""
Rewrite every category's stored ``color`` to the Papier palette (ADR-0017).

The seeded category colours were Tailwind defaults — indigo, rose, violet, cyan,
sky, emerald — and ~30 UI sites read ``category.color`` directly rather than going
through the token system, so those hues rendered straight into charts. That is the
"colours that don't match the theme" the palette work could not fix from the token
side: the data itself was off-system.

ALL rows are rewritten, including any edited by hand. Consistency wins: those
choices were made inside a palette that no longer exists. There is no per-row
exemption logic by design.

The mapping is deterministic (``app.services.category_palette``) and reproduces the
frontend's ``getCategoryColor`` exactly, so a category always lands on the same tone
and the stored value agrees with what the UI computes. Re-running is a no-op.

No backup is taken: colour is derived data, the mapping is deterministic and
re-runnable, and ``reset_categorisation`` rebuilds categorisation state anyway.

Usage:
  cd /opt/balance/backend
  uv run python -m scripts.recolor_categories           # dry-run (default): preview only
  uv run python -m scripts.recolor_categories --apply   # write the colours
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.models.category import Category
from app.services.category_palette import ASSIGNMENT, color_for, texture_for


async def recolor_categories(
    session: AsyncSession,
    *,
    apply: bool,
    log: Callable[[str], None] = print,
) -> dict[str, object]:
    """Core logic (session injected for testing).

    Returns a summary dict. Never commits on a dry-run.
    """
    rows = (await session.execute(select(Category).order_by(Category.id))).scalars().all()

    changed: list[tuple[str, str, str, str, str]] = []
    unchanged = 0
    unmapped: list[str] = []

    for cat in rows:
        target = color_for(cat.id)
        texture = texture_for(cat.id)
        current = (cat.color or "").strip()
        if cat.id not in ASSIGNMENT:
            unmapped.append(cat.id)
        if current.lower() == target.lower():
            unchanged += 1
            continue
        changed.append((cat.id, cat.name or "", current or "(none)", target, texture))

    width = max((len(c[0]) for c in changed), default=10)
    name_w = max((len(c[1]) for c in changed), default=10)
    log(f"\n{len(rows)} categories · {len(changed)} to change · {unchanged} already correct\n")
    if changed:
        log(f"  {'category'.ljust(width)}  {'name'.ljust(name_w)}  {'old':<9}  ->  {'new':<9}  texture")
        log(f"  {'-' * width}  {'-' * name_w}  {'-' * 9}      {'-' * 9}  -------")
        for cid, name, old, new, tex in changed:
            log(f"  {cid.ljust(width)}  {name.ljust(name_w)}  {old:<9}  ->  {new:<9}  {tex}")

    if unmapped:
        log(
            f"\n  note: {len(unmapped)} category id(s) are not in the assignment map and were "
            f"hashed across the four tones (stable per id): {', '.join(sorted(unmapped))}"
        )

    if not changed:
        log("\nNothing to do — every category already carries its canonical tone.")
        return {"total": len(rows), "changed": 0, "unchanged": unchanged}

    if apply:
        for cat in rows:
            target = color_for(cat.id)
            if (cat.color or "").strip().lower() != target.lower():
                cat.color = target
        await session.commit()
        log(f"\nWrote {len(changed)} category colours.")
    else:
        log("\nDRY-RUN: nothing written. Re-run with --apply to write the colours above.")

    return {
        "total": len(rows),
        "changed": len(changed),
        "unchanged": unchanged,
        "unmapped": unmapped,
    }


async def _run(apply: bool) -> int:
    async with AsyncSessionLocal() as session:
        await recolor_categories(session, apply=apply)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write the canonical colours (default: dry-run preview only).",
    )
    args = parser.parse_args()
    return asyncio.run(_run(args.apply))


if __name__ == "__main__":
    raise SystemExit(main())
