# Stage runner for the release preflight — the parallel lane machinery, in its own file.
#
# WHY IT LIVES HERE. Two intermittent reds (#500, #511) rested on the same weak evidence: a stage
# was red, then it was green, and nobody knew what it had measured. The number that settles it —
# `wait`'s exit status, where 1 is a check saying no and 128+ is a process that was killed — is
# printed by `join_stages` below. But a report is a claim like any other, and the claim "these two
# are reported differently" could not be asserted while the code lived in the middle of a 700-line
# script that runs the whole gate on load. Sourcing this file lets scripts/test_preflight_stage_status.py
# run the REAL runner over two synthetic stages instead of a copy of it.
#
# CONTRACT: the caller sets STAGE_DIR to a writable directory and owns its cleanup.

: "${STAGE_DIR:?stage_runner.sh needs STAGE_DIR set to a writable directory}"

PIDS=(); NAMES=(); LOGS=()

# ── How many CHEAP stages may hold a core at once ──────────────────────────
# Until 12 September 2026 every stage was backgrounded the moment it was declared, so a full gate
# put about a hundred processes on a twenty-core box in the same second.
#
# WHAT A BOUND BUYS, MEASURED. Two full runs per arm on one tree, alternating, with /proc/loadavg
# sampled every two seconds:
#
#                                  unbounded        five slots
#       wall clock                 271s · 281s      255s · 269s
#       frontend: vitest           181s · 173s      174s · 187s
#       peak 1-minute load         29.8             22.2
#       load in the first 20s      19 → 27          5 → 15
#
# IT DOES NOT MAKE THE GATE FASTER, and the first draft of this comment claimed it would. The wall
# clock moves less between the two arms than it moves between two runs of the SAME arm; on those
# numbers there is no speed-up to report and reporting one would be a lie of the kind this file
# exists to prevent. What the bound does is stop the gate from taking the whole box. The stampede
# in the first twenty seconds is gone and the sustained load with it — which matters because the
# box is also serving the app and the review instance, and because contention is what turned
# `frontend vitest timed out (120s)` into a red with nothing broken.
#
# THE OLDER NUMBERS THIS WAS ARGUED FROM STAY ON THE PAGE, because they are not comparable and it
# would be easy to present them as though they were: vitest at 245s, 291s and 245s was measured
# while other work shared the box, and today's unbounded runs on a quiet one are 173-181s. The
# first set is what the gate costs under company; only the second is a fair before and after.
#
# THE BOUND DOES NOT APPLY TO THE EXPENSIVE STAGES. They are declared with `run_stage_unqueued`
# and start immediately, because a queue is FIFO and the twenty-fifth stage in a hundred-line file
# may well be the one that takes four minutes — making it wait behind a hundred greps would trade
# one contention problem for a worse serialisation problem. The list of which stages are exempt is
# kept at the call site rather than here, so that whoever reads `report_times` below and sees a
# stage climb past half a minute can move it in one line, in the place where its reason lives.
#
# Zero means no bound at all — the behaviour of every run before this — and is what the before/after
# measurement of this change was run with.
STAGE_SLOTS="${PREFLIGHT_STAGE_SLOTS:-}"
if [[ -z "$STAGE_SLOTS" ]]; then
  _stage_cores="$(nproc 2>/dev/null || echo 4)"
  STAGE_SLOTS=$(( _stage_cores / 4 ))
  (( STAGE_SLOTS < 2 )) && STAGE_SLOTS=2
fi

# THE TOKEN POOL IS A FIFO, AND THE WAITING HAPPENS IN THE CHILD. That is the whole design decision
# in this block. The parent could have held back its launches instead — but the parent is also the
# ledger: `join_stages` calls `wait` on every PID it recorded, and anything that makes the parent
# reap a job early (`wait -n`, `jobs -r`) turns a later `wait "$pid"` into exit 127 and the timing
# table into a list of stages that "failed". So every stage is still backgrounded the instant it is
# declared; a queued one simply blocks on a one-byte read before it runs anything. The parent's job
# table, its PID array and its exit statuses are untouched by this file's change.
SEM_FD=""
if (( STAGE_SLOTS > 0 )) && mkfifo "$STAGE_DIR/.slots" 2>/dev/null; then
  exec {SEM_FD}<>"$STAGE_DIR/.slots"
  for ((_slot = 0; _slot < STAGE_SLOTS; _slot++)); do printf '.' >&"$SEM_FD"; done
fi

# Put the token back. Called from the subshell's EXIT trap, so it runs on a green stage, a red one,
# and a trapped signal alike. The one case it cannot cover is SIGKILL, which loses that token for
# the rest of the run — the gate then has one slot fewer, which is a slower gate and not a wedged
# one. `return 0` because this runs on the way out of a stage and must never change its status.
release_slot() {
  [[ "${held_slot:-0}" == "1" ]] && printf '.' >&"$SEM_FD"
  return 0
}

_start_stage() { # $1=name  $2=1 if it must wait for a slot  $3...=command
  local name="$1" queued="$2"; shift 2
  local log="$STAGE_DIR/${#PIDS[@]}.log"
  (
    held_slot=0
    waited=0
    if [[ "$queued" == "1" && -n "$SEM_FD" ]]; then
      w0=$SECONDS
      # A read that fails — a closed pool, a fifo that could not be made — leaves held_slot at 0
      # and the stage runs unqueued. A semaphore that cannot hand out tokens must slow the gate
      # down by nothing; it must never be able to stop it.
      read -r -N 1 -u "$SEM_FD" && held_slot=1
      waited=$((SECONDS - w0))
    fi
    trap release_slot EXIT
    echo "$waited" > "$log.wait"
    # AFTER the token, deliberately: the table this feeds says how long a stage HELD a core, which
    # is the question you ask of it. Time spent queued is real and is reported too — as one line
    # under that table, where it cannot be mistaken for the cost of the check itself.
    t0=$SECONDS
    # `|| rc=$?` and not a bare call: `set -e` is inherited here, so a failing stage used to
    # abort the subshell before the timing line ran — and the stage that fails is exactly the
    # one whose cost you want to know.
    rc=0
    "$@" || rc=$?
    echo $((SECONDS - t0)) > "$log.time"
    exit $rc
  ) > "$log" 2>&1 &
  PIDS+=("$!"); NAMES+=("$name"); LOGS+=("$log")
}

run_stage() { # $1=name  $2...=command — waits for a free slot first
  _start_stage "$1" 1 "${@:2}"
}

run_stage_unqueued() { # $1=name  $2...=command — starts at once, bound by nothing
  _start_stage "$1" 0 "${@:2}"
}

# EVERY STAGE IS DECLARED AT ONCE, so the table this fills is not a sum — it is a list of how long
# each one held a core. Declared before join_stages because join_stages appends to it on both paths.
TIMES=()
QUEUED_SECS=0

# A STAGE THAT HAD NOTHING TO MEASURE (#1319). Until then a stage could only pass or fail, so the
# categorisation gate — on a moved truth, a missing truth file, zero rows of it in the ledger —
# exited 0 and was shown as a green check that had checked nothing. Exit status 66 (sysexits'
# EX_NOINPUT, which no stage here uses for a verdict) is the third answer: `join_stages` lists the
# stage in NOT_RUN with its last output line that starts "NOT RUN" as the reason, leaves the join
# green, and counts it in STAGES_NOT_RUN so the tally does not call it run. By prefix and not by
# position, because an interpreter may still write a warning on its way out. A 66 with no such
# line is read as a failure.
STAGE_NOT_RUN_EXIT=66
STAGES_NOT_RUN=0

join_stages() {
  local rc=0 i t w
  for i in "${!PIDS[@]}"; do
    if wait "${PIDS[$i]}"; then
      t="$(cat "${LOGS[$i]}.time" 2>/dev/null || echo '?')"
      echo "  ✓ ${NAMES[$i]} (${t}s)"
    else
      # THE EXIT STATUS, PRINTED — the one number that separates a check that FAILED from a
      # process that DIED. `wait` has always had it and this loop threw it away, so every
      # intermittent red in this harness has been diagnosed by guesswork: an assertion that
      # failed and a worker that was killed both printed ✗ and nothing else. A status of 128 or
      # more is a signal (137 = SIGKILL, 143 = SIGTERM); 1 is a check saying no.
      #
      # Recorded rather than acted on, deliberately. #500 (a stage that failed with zero output
      # and passed on rerun) and #511 (the vitest worker that exited mid-run) both rest on the
      # same weak evidence — it was red, then it was green — and neither can move until the next
      # instance carries this number. Capture before it expires; the decision comes after.
      local status=$? why="" line
      if [ "$status" -eq "$STAGE_NOT_RUN_EXIT" ]; then
        while IFS= read -r line; do
          [[ "$line" == "NOT RUN"* ]] && why="$line"
        done < "${LOGS[$i]}"
      fi
      # 66 WITHOUT ITS SENTENCE IS A FAILURE: a wrapped tool may exit 66 on its own, and a green
      # NOT RUN for a real error is the fail-open this status exists to prevent.
      if [ -n "$why" ]; then
        why="${why#NOT RUN — }"
        NOT_RUN+=("${NAMES[$i]} — ${why}")
        STAGES_NOT_RUN=$((STAGES_NOT_RUN + 1))
        echo "  · ${NAMES[$i]} — NOT RUN (exit $status), listed below"
      else
        rc=1
        echo ""
        if [ "$status" -ge 128 ]; then
          echo "══════ ✗ ${NAMES[$i]} DIED (signal, exit $status) — output: ══════"
        else
          echo "══════ ✗ ${NAMES[$i]} FAILED (exit $status) — output: ══════"
        fi
        cat "${LOGS[$i]}"
        echo "══════ end of ${NAMES[$i]} ══════"
      fi
    fi
    # KEPT FOR THE LEDGER, and kept on the red path too: the stage that fails is often the slow
    # one, and a timing table that silently drops it measures the wrong gate.
    TIMES+=("$(cat "${LOGS[$i]}.time" 2>/dev/null || echo 0)|${NAMES[$i]}")
    w="$(cat "${LOGS[$i]}.wait" 2>/dev/null || echo 0)"
    QUEUED_SECS=$((QUEUED_SECS + w))
  done
  return "$rc"
}

# ── Where the wall clock went ──────────────────────────────────────────────
# Printed on both paths, because "which stage costs me the wait" is a question you ask after a red
# run at least as often.
report_times() {
  [[ ${#TIMES[@]} -eq 0 ]] && return 0
  echo ""
  echo "[preflight] wall clock per stage (slowest first) — ${ELAPSED_TOTAL:-?} s total:"
  printf '%s\n' "${TIMES[@]}" | sort -t'|' -k1,1nr | while IFS='|' read -r secs name; do
    printf '  %5ss  %s\n' "$secs" "$name"
  done
  # THE COST OF THE BOUND, NEXT TO WHAT IT BOUGHT. Without this line a queue that made the gate
  # slower would be invisible: every stage in the table above would read exactly as fast as before
  # while the total crept up, because the table measures work and the queue is waiting.
  if (( STAGE_SLOTS > 0 )); then
    echo "  (cheap stages ran ${STAGE_SLOTS} at a time; ${QUEUED_SECS}s spent queued in total, across all of them)"
  fi
}

# ── How starved the box was, beside a red (#2137) ──────────────────────────
# A test that runs out of its time on a box held by something else reads exactly like a broken
# one. The push gate went red three times on 6 October 2026 on two vitest files, a 20-second
# time-out each, at a load of 43 on 20 cores with a third of the CPU time waiting on I/O: figures
# that were looked up by hand afterwards. `with_box_load` takes them before and after a stage, and
# `report_box_load` prints them on the gate's red path.
box_load_line() { # $1=1-minute load  $2=cores  $3, $4=the "cpu" line of /proc/stat before and after
  # Fields 2-9 are user, nice, system, idle, iowait, irq, softirq and steal: all the CPU time there
  # is. The guest fields after them are counted in user already. An empty window is not 0 %.
  # Not `load`: gawk reserves it (`@load`) and stops with a fatal error; mawk does not.
  awk -v avg="$1" -v cores="$2" -v a="$3" -v b="$4" 'BEGIN {
    split(a, x); split(b, y)
    for (i = 2; i <= 9; i++) total += y[i] - x[i]
    wait = total > 0 ? sprintf("%.0f %%", 100 * (y[6] - x[6]) / total) : "not measured"
    printf "load %s on %s cores, I/O wait %s\n", avg, cores, wait
  }'
}

box_load() { # that line for this box, its I/O wait over the next half second
  local load="" rest="" before="" after=""
  { read -r load rest < /proc/loadavg && before="$(head -n 1 /proc/stat)"; } 2>/dev/null || true
  if [[ -z "$load" || "$before" != cpu* ]]; then
    echo "not measured (this system has no /proc/loadavg or /proc/stat)"
    return 0
  fi
  sleep 0.5
  after="$(head -n 1 /proc/stat)"
  box_load_line "$load" "$(nproc 2>/dev/null || echo '?')" "$before" "$after"
}

with_box_load() { # $1=the path to write to, without its suffix  $2...=command — keeps its status
  local at="$1" rc=0
  shift
  box_load > "$at.start" 2>/dev/null || true
  "$@" || rc=$?
  box_load > "$at.end" 2>/dev/null || true
  return "$rc"
}

report_box_load() { # $1=stage name  $2=the path with_box_load wrote to; silent for a stage it never ran
  [[ -f "$2.start" ]] || return 0
  echo ""
  echo "[preflight] the box around \"$1\":"
  echo "  at its start: $(cat "$2.start")"
  if [[ -f "$2.end" ]]; then
    echo "  at its end:   $(cat "$2.end")"
  else
    echo "  at its end:   not measured (the stage did not finish)"
  fi
  echo "  A time-out under a load past the core count, or with much of the CPU time waiting on I/O,"
  echo "  points at the box rather than at the test."
}
