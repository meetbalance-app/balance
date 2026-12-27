"""The release body stays under GitHub's limit on a release text, and holds all its notes (#1366, #1990).

WHY THIS EXISTS. GitHub refuses a release whose text is over 125,000 characters. git-cliff writes
the commits since the previous tag, and the first tag has none before it, so its notes hold the
whole history: over 1 MB. The release would have failed at its very last step, after every build
and check had passed.

WHAT IT DOES. It writes the notes to the body file whole, under a `## What's changed` heading, when
they fit. Otherwise it keeps whole lines from the top, where the in-app updater reads (it shows the
first 1000 characters), and ends with a line saying the list stops there. Nothing is attached
beside it since #1990: the full notes file was the whole history. The budget is counted in UTF-8
bytes: a byte count is never below the character count, however GitHub counts one, and the room
left under 125,000 holds the supply-chain paragraph release.yml puts below the notes.

HAND-WRITTEN NOTES GO FIRST (#1791). The third argument names `docs/releases/v<version>.md` for the
tag being released. Its text opens the body, above the heading and the list, and counts against
the same budget. A pre-release tag (`v0.3.0-rc.1`) without a file of its own reads the one of the
release it rehearses (`v0.3.0.md`), so the dry run shows the text the release will carry.

AND THEY ARE REQUIRED (#2161). v0.4.0 went out as the list alone, because nothing asked for the
file. A tag whose notes are missing or empty is refused: `--check` does it in the release's first
step, before anything is built, and the third argument does it again where the body is written.

Usage: python3 scripts/cap_release_notes.py <full notes> <body notes> [<hand-written notes>]
       python3 scripts/cap_release_notes.py --check <hand-written notes>
"""

from __future__ import annotations

import sys
from pathlib import Path

# GitHub's 125,000 less room for the frame release.yml writes around the notes.
LIMIT_BYTES = 120_000
HEADING = "## What's changed\n\n"
TAIL = (
    "\n_The list stops here to fit GitHub's limit on a release text; the commits after it are in "
    "the repository's history since the previous release._\n"
)


def cap(notes: str, limit: int = LIMIT_BYTES) -> str:
    """The notes when they fit in `limit` UTF-8 bytes; else whole lines from the top, then TAIL."""
    if len(notes.encode("utf-8")) <= limit:
        return notes
    budget = limit - len(TAIL.encode("utf-8"))
    kept: list[str] = []
    for line in notes.splitlines(keepends=True):
        budget -= len(line.encode("utf-8"))
        if budget < 0:
            break
        kept.append(line)
    return "".join(kept) + TAIL


def assemble(notes: str, intro: str = "", limit: int = LIMIT_BYTES) -> str:
    """`intro` when it has text, then HEADING, then as much of `notes` as `cap` fits in what is left."""
    head = f"{intro.strip()}\n\n{HEADING}" if intro.strip() else HEADING
    return head + cap(notes, limit - len(head.encode("utf-8")))


def _hand_written(path: Path) -> Path | None:
    """The notes file for the tag, else the release's own for a pre-release tag, else None. A file
    with no text in it is none (#2161)."""
    for candidate in (path, path.with_name(path.stem.split("-", 1)[0] + path.suffix)):
        if candidate.is_file():
            return candidate if candidate.read_text(encoding="utf-8").strip() else None
    return None


def _refused(path: str) -> int:
    print(f"[release-notes] REFUSED — no hand-written notes at {path} (nor, for a pre-release, in the "
          "file of the release it rehearses). Write docs/releases/<tag>.md as docs/releases/README.md "
          "says, before the tag (#2161).", file=sys.stderr)
    return 1


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "--check":
        source = _hand_written(Path(argv[1]))
        if source is None:
            return _refused(argv[1])
        print(f"[release-notes] the hand-written notes in {source} will open the body")
        return 0
    if len(argv) not in (2, 3):
        print("usage: cap_release_notes.py <full notes> <body notes> [<hand-written notes>]\n"
              "       cap_release_notes.py --check <hand-written notes>", file=sys.stderr)
        return 2
    source = _hand_written(Path(argv[2])) if len(argv) == 3 else None
    if len(argv) == 3 and source is None:
        return _refused(argv[2])
    full = Path(argv[0]).read_text(encoding="utf-8")
    intro = source.read_text(encoding="utf-8") if source else ""
    body = assemble(full, intro)
    Path(argv[1]).write_text(body, encoding="utf-8")
    if source:
        print(f"[release-notes] the hand-written notes in {source} open the body")
    size = len(full.encode("utf-8"))
    if body.endswith(full):
        print(f"[release-notes] the body holds the notes whole ({size:,} bytes)")
    else:
        print(f"[release-notes] {size:,} bytes of notes; the body keeps "
              f"{len(body.encode('utf-8')):,} and says where the list stops")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
