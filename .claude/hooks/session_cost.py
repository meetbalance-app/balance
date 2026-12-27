#!/usr/bin/env python3
"""Stop hook — what this session has cost, and when to end it.

WHY. Measured on 10 October 2026, on a session that did four deliverables in one go: 1.74M tokens
at full rate, and 68.6M cache reads on top — the equivalent of another 6.9M tokens at the cached
rate. Four fifths of the bill was the conversation re-reading itself, because the cost of a turn is
the size of the context, and that context is read again on every turn. The same work in three
sessions would have cost roughly a third of the re-reading.

Nothing in the harness notices this, so a session grows until someone looks at the invoice. This
hook makes it visible at the end of every turn and, at a ceiling, blocks Stop ONCE to write the
handover before the session ends — so the next session starts from a file instead of from 300k of
context.

Thresholds (context, as the model sees it: fresh input + cache write + cache read of the last call):
  under WARN_CONTEXT   silent, no noise on a short session
  WARN_CONTEXT         one line: the numbers and a nudge to finish the current piece
  CEILING_CONTEXT      blocks Stop once: write the handover, then the session ends

Fails OPEN on anything: a missing transcript, a half-written line, an unreadable file. A hook that
costs a turn is worse than a hook that stays quiet.
"""
import json
import sys
from pathlib import Path

WARN_CONTEXT = 120_000
CEILING_CONTEXT = 200_000

# The cached rate is a tenth of the full one, so cache reads are counted at a tenth here. It is the
# only way to compare "the conversation read itself again" with "the model wrote something".
CACHE_READ_WEIGHT = 0.1


def _usage_rows(transcript: Path) -> list[dict]:
    rows: list[dict] = []
    with transcript.open(encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            # Cheap filter first: a transcript is mostly lines without usage, and parsing every one
            # of a 10 MB file on every turn is the kind of cost this hook exists to avoid.
            if '"usage"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            usage = (row.get("message") or {}).get("usage")
            if isinstance(usage, dict):
                rows.append(usage)
    return rows


def _totals(rows: list[dict]) -> tuple[int, int, int]:
    """Context of the last call, tokens at full rate, and tokens read from cache."""
    full = 0
    cached = 0
    for usage in rows:
        full += usage.get("input_tokens", 0)
        full += usage.get("cache_creation_input_tokens", 0)
        full += usage.get("output_tokens", 0)
        cached += usage.get("cache_read_input_tokens", 0)
    last = rows[-1]
    context = (
        last.get("input_tokens", 0)
        + last.get("cache_creation_input_tokens", 0)
        + last.get("cache_read_input_tokens", 0)
    )
    return context, full, cached


def _line(context: int, full: int, cached: int) -> str:
    equivalent = full + int(cached * CACHE_READ_WEIGHT)
    return (
        f"[session-cost] context {context / 1000:.0f}k · full rate {full / 1000:.0f}k · "
        f"cache read {cached / 1_000_000:.1f}M · {equivalent / 1_000_000:.2f}M tokens equivalent"
    )


def main() -> None:
    try:
        payload = json.load(sys.stdin)
    except (ValueError, OSError):
        sys.exit(0)

    transcript = Path(payload.get("transcript_path") or "")
    if not transcript.is_file():
        sys.exit(0)

    try:
        rows = _usage_rows(transcript)
    except OSError:
        sys.exit(0)
    if not rows:
        sys.exit(0)

    context, full, cached = _totals(rows)
    measured = _line(context, full, cached)

    if context >= CEILING_CONTEXT and not payload.get("stop_hook_active"):
        reason = (
            f"{measured}\n\n"
            "This session is past its ceiling, and every further turn pays for the whole context "
            "again. Before it ends: write what a successor needs into the handover file of the "
            "current work (the stand, the open questions, the clone paths, the commands last run "
            "and their output), then tell the owner in one line that the rest belongs in a fresh "
            "session. Do not start new work here."
        )
        print(json.dumps({"decision": "block", "reason": reason}))
        sys.exit(0)

    if context >= WARN_CONTEXT:
        print(f"{measured} — finish the piece in hand; the next one is cheaper in a new session.")
        sys.exit(0)

    sys.exit(0)


if __name__ == "__main__":
    main()
