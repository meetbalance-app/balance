#!/usr/bin/env bash
# gate_report — say WHICH stage failed, not what happened to be at the end of the log.
#
# WHY THIS EXISTS. On 30 August 2026 a hand-over script reported a red gate with `tail -40`, and
# forty lines of the preflight's per-stage TIMING TABLE came back: every one of them a stage that
# passed, none of them the one that failed. The exit code was handled correctly — the gate's output
# went to a file and the status was read from the command, not a pipe — so the earlier defect had
# been fixed. This is its sibling: the STATUS was right and the REPORT said nothing.
#
# The two share a shape and it is worth naming, because the fix differs. `| tail` replaces the
# answer; `tail <log>` keeps the answer and then summarises by POSITION — and a gate's log ends
# with whatever it prints last, which here is a table of everything that went well. Summarise by
# CONTENT: the lines the gate marks as failures, and the verdict it writes about itself.
#
#   source scripts/lib/gate_summary.sh
#   bash scripts/release_preflight.sh > run.log 2>&1 || { gate_report run.log; exit 1; }

# Print what a preflight log says about itself: the failed stages, the verdict, and what it skipped.
# Always returns 0 — it reports, it does not decide.
gate_report() {
  local log="${1:?gate_report needs a log file}"
  if [ ! -s "$log" ]; then
    echo "  (the gate wrote no output to ${log} — it may not have started)"
    return 0
  fi

  # The gate's own verdict about itself, which is the line worth quoting rather than paraphrasing.
  # Green reads "Passed everything it ran" since the tally (#1880; "All checks passed" before it).
  # `|| true`: a log with neither line is a grep that finds nothing, and under `set -euo pipefail`
  # that failed the assignment and ended the calling script without a word (#1880).
  local verdict
  verdict="$(grep -E '^\[preflight\] (All checks passed|Passed everything it ran|FAILED)' "$log" | tail -1 || true)"

  # Handed a GREEN log — say that, rather than "no ✗ line", which reads like something went wrong
  # with the reporting. A summary that cannot tell green from broken is the defect it exists for.
  if [ -n "$verdict" ] && [[ "$verdict" != *FAILED* ]]; then
    echo "$verdict"
  else
    echo "Failed stage(s):"
    if ! grep -E '✗' "$log"; then
      echo "  (no ✗ line — the gate may have died before a stage ran; read ${log})"
    fi
    [ -n "$verdict" ] && { echo; echo "$verdict"; }
  fi

  # A green run that skipped half its stages is not the same as a green run. The preflight prints
  # this block itself; surfacing it here means a summary never hides it.
  # The preflight prints the block as "[preflight] NOT RUN — N check(s) …"; a pattern anchored on
  # a bare "NOT RUN" at line start matched nothing and this section never appeared (#1028).
  if grep -qE '^\s*(\[preflight\] )?NOT RUN' "$log"; then
    echo
    echo "Not measured by this run:"
    sed -n '/^\s*\(\[preflight\] \)\?NOT RUN/,/^\s*$/p' "$log" | head -30 || true
  fi

  echo
  echo "Full log: ${log}"
  return 0
}
