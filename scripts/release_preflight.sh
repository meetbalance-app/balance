#!/usr/bin/env bash
# Release preflight — the full local quality gate, now lane-parallel.
#
# MODES
#   --full (default)  Every stage, unconditionally — the release gate, and what CI mirrors on
#                     every push. It once gated the push hook too; the hook moved to the tier
#                     below on 11 September 2026, and this header said otherwise for a week
#                     (#1031). The hook is the authority on what it runs: scripts/hooks/pre-push.
#   --quick           THE PUSH GATE. Everything except the two stages that need a Next build, a
#                     browser or the BACKEND suite — measured, those two cost 144s and 48s against
#                     a 14s worst case for the rest, which run concurrently. What it does not run
#                     it LISTS by name in the NOT RUN ledger. This is what the pre-push hook
#                     invokes; the full gate is one command away and runs in CI on every push.
#
#                     THE FRONTEND SUITE MOVED INTO THIS TIER on 11 September 2026 and it is now
#                     by far the longest stage here: ~66s then, so a quick run cost ~70s where it
#                     used to cost ~8s (~45s in all, measured 14 September 2026). That is deliberate and PR #978 bought it — see the note at the
#                     vitest stage. Its COVERAGE FLOOR stays full-only and is named in NOT RUN.
#   --fast            LOCAL LOOP ONLY. Skips the backend/frontend toolchain legs (and the
#                     dependency audit) when their input closures are byte-identical to the
#                     last GREEN preflight run — recorded as content hashes under
#                     <git dir>/preflight-stamps/. Any dirty/untracked file in a closure, a
#                     missing stamp, or a hash mismatch fails CLOSED (the leg runs).
#                     Fast mode never writes to what it skips and never gates a push.
#   PREFLIGHT_FAST=1  Same as --fast, unless --full is also given (--full always wins).
#
# Stages that have NO server-side backstop (verified: absent from every workflow) run in BOTH
# modes, always: system-deps, gen_env_example --check, the live-DB alembic drift check, the four
# doc/workflow-filter checks, and check_ci_health.
#
# THE HEAVY SET — eight classes that used to run ONLY in GitHub Actions, so a week of local work
# covered none of them: Playwright E2E, the landing build + STRICT SEO prerender, the alembic
# downgrade/re-upgrade roundtrip, the SQLite backup/restore drill, gitleaks over full history,
# osv-scanner, the offline lychee link check, and the landing production-dep audit. They run in
# FULL mode only; CI mirrors every one of them on the push, and the pre-push hook's own tier
# leaves them to CI and says so in its ledger. Every tier that skips them REPORTS
# every one it skipped at the end — a skipped gate must never read as a green one. Two of them
# need a binary this repo does not vendor (osv-scanner, lychee); an absent binary is reported in
# that same "NOT RUN" block rather than downloaded, because fetching a scanner from GitHub
# releases would put the outage this set exists to survive back on the critical path.
#
# Parallel-lane layout (12-core dev box): network-bound stages start FIRST so their latency
# overlaps compute; backend, frontend and repo-check stages then fan out concurrently. The only
# hard ordering edge in the whole gate is type-check → build (the build reads the typegen'd
# types dir). Failures are collected at the end (wait-for-all, report every red stage).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
# No telemetry (#2121): `next build` reports usage to Vercel unless this is set.
export NEXT_TELEMETRY_DISABLED=1

# ── Mode resolution ────────────────────────────────────────────────────────
MODE="full"
FULL_FORCED=0
[[ "${PREFLIGHT_FAST:-}" == "1" ]] && MODE="fast"
for arg in "$@"; do
  case "$arg" in
    --fast) MODE="fast" ;;
    --quick) MODE="quick" ;;
    --full) FULL_FORCED=1 ;;
    *) echo "usage: $0 [--fast|--quick|--full]" >&2; exit 2 ;;
  esac
done
# --full is sticky: it beats --fast and PREFLIGHT_FAST in any combination, so CI and a release
# can never be talked into the fast path. The pre-push hook clears PREFLIGHT_FAST itself before
# it invokes its own tier. Fast mode is a local-loop convenience only — never inside CI.
[[ "$FULL_FORCED" == "1" || -n "${CI:-}" ]] && MODE="full"

# Git exports GIT_DIR (and may export the others) to a hook run from a worktree. Every git command the
# gate runs, its tests' throwaway repositories included, would then act on THIS repository: commits on
# the branch, core.bare in the shared config (#2603, review). Git's own list of them, a `git -c`
# setting (GIT_CONFIG_PARAMETERS) included, dropped before the gate's first own rev-parse (#2610).
mapfile -t GIT_LOCAL_VARS < <(git rev-parse --local-env-vars)
unset "${GIT_LOCAL_VARS[@]}"
# THIS CHECKOUT'S GIT DIRECTORY, asked of git (#2603): in a `git worktree` `.git` is a file, and
# `mkdir "$ROOT_DIR/.git/…"` stopped the gate at once. Per worktree (`--git-dir`): the stamps hash
# this tree's closures. A full clone: `.git`.
GIT_DIR_ABS="$(git rev-parse --absolute-git-dir)"
# THE CLONE'S COMMON DIRECTORY, for the lock below (#2610): two worktrees of one clone share the box's
# cores as two clones do, so one gate per clone, not one per worktree. A full clone: `.git` again.
GIT_COMMON_ABS="$(git rev-parse --path-format=absolute --git-common-dir)"
STAMP_DIR="$GIT_DIR_ABS/preflight-stamps"
mkdir -p "$STAMP_DIR"

# Input-closure hashes. The backend closure includes the two root scripts the test suite
# executes (test_mypy_overrides_ratchet.py / test_history_sweep.py reach outside backend/).
# Fails (empty output) unless EVERY path resolves — an empty-input sha256 is a valid-looking
# constant that two broken closures would "match" on, so never hash partial output.
closure_hash() {
  local out
  out="$(git rev-parse "$@" 2>/dev/null)" || return 1
  [[ -n "$out" ]] || return 1
  printf '%s' "$out" | sha256sum | cut -d' ' -f1
}
BACKEND_CLOSURE_PATHS=(backend/ scripts/check_mypy_overrides.py scripts/check_coverage_floor.py scripts/check_public_tree.py scripts/check_read_model_constraints.py)
FRONTEND_CLOSURE_PATHS=(frontend/)
DEPS_CLOSURE_PATHS=(backend/uv.lock backend/pyproject.toml frontend/package-lock.json)
backend_hash()  { closure_hash HEAD:backend HEAD:scripts/check_mypy_overrides.py HEAD:scripts/check_coverage_floor.py HEAD:scripts/check_public_tree.py HEAD:scripts/check_read_model_constraints.py; }
frontend_hash() { closure_hash HEAD:frontend; }
deps_hash()     { closure_hash HEAD:backend/uv.lock HEAD:backend/pyproject.toml HEAD:frontend/package-lock.json; }

# A leg may be skipped only when: fast mode AND its closure is clean in the working tree
# (no modified/untracked files — `git status --porcelain` output empty) AND the recorded
# green-run hash matches. Anything else → run (fail closed).
leg_unchanged() { # $1=stamp name  $2=current hash  $3..=closure pathspecs
  local stamp="$STAMP_DIR/$1" hash="$2"; shift 2
  [[ "$MODE" == "fast" ]] || return 1
  [[ -z "$(git status --porcelain -- "$@")" ]] || return 1
  [[ -f "$stamp" && "$(cat "$stamp")" == "$hash" && -n "$hash" ]] || return 1
}

BACKEND_HASH="$(backend_hash || true)"
FRONTEND_HASH="$(frontend_hash || true)"
DEPS_HASH="$(deps_hash || true)"
# A closure is stampable only when it is CLEAN right now: a green run on a dirty tree
# validated HEAD+edits, not HEAD — recording hash(HEAD) then would let a later revert-to-HEAD
# fast run skip a state that was never itself validated.
closure_clean() { [[ -z "$(git status --porcelain -- "$@")" ]]; }
CLEAN_BACKEND=0; CLEAN_FRONTEND=0; CLEAN_DEPS=0
closure_clean "${BACKEND_CLOSURE_PATHS[@]}"  && CLEAN_BACKEND=1
closure_clean "${FRONTEND_CLOSURE_PATHS[@]}" && CLEAN_FRONTEND=1
closure_clean "${DEPS_CLOSURE_PATHS[@]}"     && CLEAN_DEPS=1
RUN_BACKEND=1; RUN_FRONTEND=1; RUN_DEPS_AUDIT=1
if leg_unchanged backend "$BACKEND_HASH" "${BACKEND_CLOSURE_PATHS[@]}"; then RUN_BACKEND=0; fi
if leg_unchanged frontend "$FRONTEND_HASH" "${FRONTEND_CLOSURE_PATHS[@]}"; then RUN_FRONTEND=0; fi
if leg_unchanged deps "$DEPS_HASH" "${DEPS_CLOSURE_PATHS[@]}"; then RUN_DEPS_AUDIT=0; fi

# The heavy set (see header) runs in FULL only. Nothing else gates it: unlike the backend/frontend
# legs it is not closure-hashed, because what it verifies (a browser journey, a restore, a
# prerender) depends on more than the tree it reads.
RUN_HEAVY=0
[[ "$MODE" == "full" ]] && RUN_HEAVY=1

if [[ "$MODE" == "quick" ]]; then
  echo "[preflight] mode: QUICK (no build, no browser, no backend suite — the rest is listed as NOT RUN)"
elif [[ "$MODE" == "fast" ]]; then
  echo "[preflight] mode: FAST (local loop only — the pre-push hook runs its own tier once per commit, and CI the full gate)"
  [[ $RUN_BACKEND  -eq 0 ]] && echo "  · backend toolchain leg skipped (closure unchanged since last green run)"
  [[ $RUN_FRONTEND -eq 0 ]] && echo "  · frontend toolchain leg skipped (closure unchanged since last green run)"
  [[ $RUN_DEPS_AUDIT -eq 0 ]] && echo "  · dependency audit skipped (lockfiles unchanged since last green run)"
else
  echo "[preflight] mode: FULL (every stage, unconditional)"
fi

# ── While this gate runs, it says so ───────────────────────────────────────
# A file the Stop hook can read, so that one box never runs two suites of the same tests at once.
#
# THE COLLISION IT REMOVES, measured 8 September 2026. `.claude/hooks/fast_test_gate.py` runs vitest
# at the end of every turn and allows it 120 s. That suite takes 99 s on a quiet box and 205 s beside
# this gate's own vitest — so a turn that ended while a full gate was running reported
# `frontend vitest timed out (120s)` with nothing whatever broken, and paid for it twice, because
# the second suite is also what made the first one slow.
#
# A PID IS NOT PROOF, so the file carries one and every reader checks what it is. Pids are recycled,
# and a stale lock nobody can clear would turn one crashed gate into a gate that never runs again.
# `/proc/<pid>/cmdline` answers "is that still this gate" exactly — no timeout heuristic, nothing to
# tidy up by hand, and a lock left behind by a kill -9 is ignored the moment the pid is reused or
# gone. The reader in the Stop hook reads the same lock, but asks the third question more strictly:
# does that pid hold THIS checkout's release_preflight.sh open (#2530).
LOCK_FILE="$GIT_COMMON_ABS/preflight.lock"
gate_holder() { # prints the pid of a gate that is still running, or fails
  local pid
  [[ -f "$LOCK_FILE" ]] || return 1
  pid="$(sed -n 's/^pid=//p' "$LOCK_FILE")"
  [[ -n "$pid" ]] || return 1
  grep -qa release_preflight "/proc/$pid/cmdline" 2>/dev/null || return 1
  printf '%s' "$pid"
}
if HOLDER="$(gate_holder)"; then
  echo "[preflight] REFUSED — a gate is already running on this box (pid $HOLDER, started $(sed -n 's/^started=//p' "$LOCK_FILE"))."
  echo "[preflight] Two of these share twenty cores: both suites slow down, and whichever loses"
  echo "[preflight] reports a red that is not a defect. Wait for that one to finish, or kill it."
  exit 1
fi
printf 'pid=%s\nmode=%s\nstarted=%s\n' "$$" "$MODE" "$(date -Is)" > "$LOCK_FILE"

# ── Stage runner ───────────────────────────────────────────────────────────
STAGE_DIR="$(mktemp -d)"
trap 'kill 0 2>/dev/null; rm -rf "$STAGE_DIR"; rm -f "$LOCK_FILE"' INT TERM
trap 'rm -rf "$STAGE_DIR"; rm -f "$LOCK_FILE"' EXIT

# run_stage / join_stages / report_times live in their own file so that a test can run the REAL
# runner over two synthetic stages — one exiting 1, one killed — and assert that the two are not
# reported the same way. While they lived here, that claim could not be asserted at all: sourcing
# this script runs the whole gate. See scripts/test_preflight_stage_status.py (#511, #500).
# shellcheck source=lib/stage_runner.sh
source "$ROOT_DIR/scripts/lib/stage_runner.sh"

# ── The two tiers ──────────────────────────────────────────────────────────
# QUICK is what the pre-push hook runs, and its budget is "faster than reading the diff". FULL is
# everything, unchanged, and is what CI and a release run.
#
# THE LINE BETWEEN THEM WAS ONE QUESTION — does the stage need a Next build, a browser, or a whole
# test suite? — and three qualified, at 144s, 80s and 48s against a 14s worst case for everything
# else. It is now two: the FRONTEND suite came back into QUICK on 11 September 2026 because the
# question was the wrong one. Cost is what a tier should weigh only after reach; that stage is the
# only local reader of 1,882 assertions, and skipping it made a green push gate compatible with a
# red CI (#978). So the line reads: a stage stays out of QUICK when it needs a build, a browser or
# the BACKEND suite, or a production BUILD. The frontend type-check split off from that build for
# the same reason, at 5.2s. The heavy set stays FULL-only as it already was: two of its members are
# builds and the rest are external round-trips whose point is a release check.
#
# NOTHING IS DROPPED. Every stage is in exactly one tier, and a QUICK run records each VOL stage
# in the NOT_RUN ledger by name, so a skipped gate can never read as a green one — the same rule
# the heavy set already follows.
# ── WHICH STAGES DO NOT QUEUE ──────────────────────────────────────────────
# `run_stage` waits for one of a handful of slots before it runs anything; `run_stage_unqueued`
# starts at once. The why, and the measurements that asked for it, are in scripts/lib/stage_runner.sh.
#
# The exemption is not a tier and not a taste. It is every stage measured above half a minute in at
# least one of three full runs on one tree — because the queue is FIFO, and one four-minute stage
# declared halfway down a hundred-line file would serialise the gate behind ninety greps:
#
#     frontend: vitest + coverage floor          245 · 291 · 245 s
#     backend: pytest + coverage floor           172 · 185 · 178 s   (every slow_stage)
#     frontend: parked lint findings only shrink  86 · 159 · 151 s
#     frontend: production build                  22 · 138 ·  31 s   (every slow_stage)
#     frontend: prettier check                    12 ·  54 ·  40 s
#     backend: read-before-write                  32 ·  49 ·  34 s
#     secret-pattern scan                         28 ·  38 ·  28 s
#     operator scripts reachable                  21 ·  22 ·  18 s
#     the whole heavy set                                            (every heavy_stage)
#
# Those spreads are why the list is written down rather than felt: the production build ranged
# 22-138 s and prettier 12-54 s for identical work, which is what a stage looks like when the box
# is shared rather than when the check is slow. `report_times` prints this table on every run, so
# a stage that grows into this list says so itself. What the bound is and is NOT worth — it lowers
# the load, it does not shorten the gate — is measured in scripts/lib/stage_runner.sh.
slow_stage() { # $1=name  $2...=command — FULL only
  if [[ "$MODE" == "quick" ]]; then
    NOT_RUN+=("$1 — full gate only (needs a build, a browser or the backend suite); run: bash scripts/release_preflight.sh")
    return 0
  fi
  run_stage_unqueued "$@"
}

NOT_RUN=()

heavy_stage() { # $1=stage name  $2=required binary ("" if none)  $3...=command
  local name="$1" bin="$2"; shift 2
  if [[ $RUN_HEAVY -eq 0 ]]; then
    NOT_RUN+=("$name — not in this tier (the heavy set runs in --full: bash scripts/release_preflight.sh)")
    return
  fi
  if [[ -n "$bin" ]] && ! command -v "$bin" &>/dev/null; then
    NOT_RUN+=("$name — '$bin' is not installed on this box (see docs/rules/config-and-conventions.md §4)")
    return
  fi
  run_stage_unqueued "$name" "$@"
}

report_not_run() {
  [[ ${#NOT_RUN[@]} -gt 0 ]] || return 0
  echo ""
  echo "[preflight] NOT RUN — ${#NOT_RUN[@]} check(s) this run did not measure:"
  local item
  for item in "${NOT_RUN[@]}"; do
    echo "  · $item"
  done
}

# ── System-dependency check (always; host state, no CI backstop) ───────────
echo "[preflight] Checking system dependencies"
MISSING_DEPS=()
for cmd in tesseract pdftotext pdftoppm; do
  command -v "$cmd" &>/dev/null || MISSING_DEPS+=("$cmd")
done
if [[ ${#MISSING_DEPS[@]} -gt 0 ]]; then
  echo "ERROR: Missing system dependencies: ${MISSING_DEPS[*]}"
  echo "       Run: make setup-system-deps  (or backend/scripts/install_system_requirements.sh)"
  exit 1
fi

# A frontend lane without its packages cannot run, and a green without it would let the push through
# unmeasured: the lane also reads files outside frontend/ (the published-field contract against the
# backend's schema snapshot, the help and landing text), so "frontend/ is as main has it" does not make
# it safe to skip. The run ends here, red, with the one prerequisite named instead of a dozen stages
# failing on a missing module (#2993). No stamp is written, so a box that installs the packages
# measures the lane later.
FRONTEND_PREREQ=""
if [[ $RUN_FRONTEND -eq 1 ]]; then
  if ! command -v npm &>/dev/null; then
    FRONTEND_PREREQ="npm is not installed"
  elif [[ ! -d frontend/node_modules ]]; then
    FRONTEND_PREREQ="frontend/node_modules is not installed"
  fi
  if [[ -n "$FRONTEND_PREREQ" ]]; then
    echo "[preflight] FAILED — $FRONTEND_PREREQ, so the frontend lane cannot run and this run measures nothing there."
    echo "            run: (cd frontend && npm ci)"
    exit 1
  fi
fi

# ── Settle the backend env BEFORE any stage starts (#779) ──────────────────
# This used to sit inside the backend lane, 164 lines below the first stage that calls a venv
# binary (`repo: ruff outside backend/` runs `backend/.venv/bin/ruff` directly). Stages are
# backgrounded, so that one raced the sync — and lost exactly when the sync had work to do, which
# is the first run after a deploy, because `apply_update.sh` syncs without the `dev` extra and
# prunes ruff. Three sightings of `backend/.venv/bin/ruff: No such file or directory` with the
# file present on disk; the failing run's sync line read "Installed 30 packages", the passing
# run's read "Checked 110 packages in 2ms". Not flaky: deterministic on "did a deploy just prune
# the venv". Once, here, before anything launches; every later invocation uses --no-sync.
# `--extra dev` is load-bearing: a bare sync is what does the pruning. Root runs it as the user who
# owns the venv, never as itself over another user's (#1853; the script says why).
if [[ -d backend ]] && command -v uv &>/dev/null; then
  echo "[preflight] Syncing backend env (uv sync --frozen --extra dev)"
  bash scripts/lib/sync_backend_env.sh backend
fi

echo "[preflight] Launching stages (mode: $MODE)"

# ── Network lane — started first so latency overlaps compute ───────────────
# check_ci_health runs in BOTH modes, always; its server-side backstop is the daily
# ci-health.yml cron (CI_HEALTH_SERVER=1), which hard-fails on stale crons.
run_stage "ci-health (gh)" python3 scripts/check_ci_health.py
if [[ $RUN_DEPS_AUDIT -eq 1 ]]; then
  run_stage "dependency audit" bash scripts/audit_dependencies.sh
else
  # A skipped lane is a lane this run did not measure, and the ledger is where that is said (#1028):
  # the three echoes at the top scroll away, and the tally at the end used to count a --fast run
  # that skipped every toolchain lane as "N of N" — the exact reading the ledger exists to prevent.
  NOT_RUN+=("dependency audit — skipped in --fast: the lockfiles are byte-identical to the last green run; run: bash scripts/release_preflight.sh --quick")
fi
# Version pinned in lockstep with docs.yml (markdownlint-cli2-action v25.0.0 → cli2 0.24.0).
# prefer-offline: an exact-version npx cache hit is byte-identical to the registry copy, so
# skip the per-run registry metadata round-trip (and its flake exposure).
run_stage "markdownlint" env npm_config_prefer_offline=true npx --yes markdownlint-cli2@0.24.0

# ── Repo-wide checks (cheap, stdlib; always run — keeps the always-on set wide) ─
# The public one-liner `wget -qO- https://meetbalance.app/install.sh | bash` serves landing/public/install.sh;
# a drifted copy silently ships a stale installer (the mechanism that once broke prod PDF libs).
run_stage "served installer matches canonical" bash -c '
  if ! diff -q install.sh landing/public/install.sh; then
    echo "ERROR: landing/public/install.sh differs from (or does not resolve to) install.sh"
    echo "       Fix: ln -sf ../../install.sh landing/public/install.sh"
    exit 1
  fi'
# The Node major lived in six places that could not see each other — the installer's channel and
# floor, and five `node-version:` pins — and every arrangement of them was green. This holds the
# five to the one.
run_stage "CI runs the Node the installer demands" python3 scripts/check_node_floor.py
run_stage_unqueued "secret-pattern scan" python3 scripts/scan_secret_patterns.py
run_stage "no hardcoded hosts / private IPs" python3 scripts/check_no_hardcoded_hosts.py
# The hosting side of Balance Cloud moved to a private repository of its own on 10 October
# 2026, because this one becomes public. A stack, a dashboard route or a cluster script that
# came back here would be published with the rest of the tree.
run_stage "nothing of the hosting side in this tree" python3 scripts/check_no_cloud_files.py
# The core sentences (#1821): what Balance is, for whom, and its main benefit come from `about` in
# en.json (nl hand-written; German from the landing's own hero), and the landing, its heads, the
# README, the manifest, the package descriptions and the help say them word for word. The GitHub
# description is the one place it cannot read offline: `--github`, in public-smoke.yml.
run_stage "core sentences: every place says what the source says" python3 scripts/check_core_sentences.py
# The backend boots 1353 modules and 119.4 MB of them; seven third-party packages are 29.7 MB of
# that, reached redundantly from a handful of our own modules (measured 16 September 2026). This
# holds the set of importers so one new router cannot quietly put the weight back.
run_stage "boot import graph does not grow back" python3 scripts/check_boot_import_graph.py
run_stage "public-tree safety" python3 scripts/check_public_tree.py
# R6 in check_public_tree.py checks OUR licence; this checks everyone else's. Two packages we
# may not redistribute under AGPL-3.0 (react-leaflet, gsap) reached main before it existed.
# Without landing/node_modules the landing's licences are NOT RUN, as its knip and render checks are,
# but only while its manifest and lockfile are main's: a change to the landing's dependencies runs the
# whole form, which fails until the landing is installed (#2661). CI installs all three.
if [[ -d landing/node_modules ]] || ! git rev-parse -q --verify origin/main >/dev/null \
    || ! git diff --quiet origin/main -- landing/package.json landing/package-lock.json; then
  run_stage "dependency licences (AGPL-3.0 allowlist)" python3 scripts/check_dependency_licenses.py
else
  run_stage "dependency licences (AGPL-3.0 allowlist), backend and frontend" python3 scripts/check_dependency_licenses.py --skip-landing
  NOT_RUN+=("dependency licences of the landing — landing/node_modules is not installed, so no landing package was checked (its manifest and lockfile are main's); run: (cd landing && npm ci)")
fi
run_stage "systemd hardening" python3 scripts/check_systemd_hardening.py
run_stage "migrations expand-only" python3 scripts/check_migration_expand_only.py
run_stage "mypy override ratchet" python3 scripts/check_mypy_overrides.py
# A suppression says why, and the list of those that do not only shrinks, item by item (#1371, #1594).
run_stage "suppressions say why (ratchet)" python3 scripts/check_suppression_reasons.py
# The STOP-guard hooks live outside every other gate (.claude/ is not linted or tested by
# the backend/frontend legs), which is how a guard shipped allowing 17 real writes.
run_stage "claude STOP-guard hooks" python3 .claude/hooks/test_guard_protected_paths_bash.py
# install.sh sat at 1176 of the guard's 1200 script readings; the margin is printed (#2325).
run_stage "STOP guard reads install.sh within its bound" python3 scripts/check_guard_script_readings.py
run_stage "claude commit-guard hook" python3 .claude/hooks/test_guard_commit_message.py
# The secret scan read the index as it stood BEFORE the command's own `git add` or `commit -a`, so
# the files being committed were the ones never scanned (#1382). The test uses a gitleaks shim, so it
# measures what the hook hands the scanner on any machine, with or without the binary.
run_stage "claude secret scan reads what the commit will hold" python3 .claude/hooks/test_gitleaks_precommit.py
# NOTHING PUBLISHED CREDITS THE TOOL THAT HELPED WRITE IT. Forbidden three times by the maintainer
# and broken three times anyway — most recently through `gh pr create --body-file`, a shape the
# commit guard says in its own docstring it cannot see, and which no hook watched at all because
# `gh` sits in that guard's list of harmless readers. Two stages: the rules still fire, and nothing
# in the tree or in this branch's commits carries one.
run_stage "the attribution gate can fail" python3 scripts/check_no_ai_attribution.py --self-test
run_stage "nothing published credits a tool" python3 scripts/check_no_ai_attribution.py
run_stage "claude attribution-guard hook" python3 .claude/hooks/test_guard_ai_attribution.py
# CI's body check (`fast check`) read locally at `gh pr create --body-file` — eight reds in
# sixty runs, all for numbers that were on the machine before the push. The test builds its own
# repository and reads issue states from a file, so it never waits on GitHub.
run_stage "claude pr-closes-guard hook" python3 .claude/hooks/test_guard_pr_closes.py
# The push-approval gate had no behaviour lock at all, and it had a hole for as long as it existed:
# `_is_git_push` returned on the FIRST `git` in the command, so `git add . && git commit -m x &&
# git push` answered False at `add`. Four of seven realistic compound shapes went through a gate
# that is supposed to have no exceptions (5 September 2026).
run_stage "claude push-approval gate" python3 .claude/hooks/test_ask_before_push.py
# The push gate and the discard rule read a command through one shared reader (#1943); its own
# lock holds that it cuts and reads a line as bash does.
run_stage "claude guards read a command as bash does" python3 .claude/hooks/test_shell_words.py
# A HOOK'S TRIGGER CAN BE NARROWER THAN THE HOOK. The secret scan was gated on `Bash(git commit*)`,
# a PREFIX pattern, so it never fired on `git add -A && git commit -m x` — which is how the command
# is written when the staging belongs to the commit. Measured: a whole session's commits went
# through the compound form and the scan ran zero times. Nothing read settings.json until this.
run_stage "claude hook wiring sees compound commands" python3 .claude/hooks/test_hook_wiring.py
run_stage "claude fast-test gate stands down for the full gate" python3 .claude/hooks/test_fast_test_gate.py
run_stage "claude session-cost hook" python3 .claude/hooks/test_session_cost.py
run_stage "claude session-scope hook" python3 .claude/hooks/test_session_scope.py
# `make hooks` copies the pre-push hook into `.git/hooks/`, so there are two copies of one
# authority and only one of them runs on any given box. They disagreed for a day (#467): the
# preflight split edited the installed copy and left the versioned one passing `--full`.
run_stage "installed hooks match their versioned source" python3 scripts/check_installed_hooks_match.py
# `.pre-commit-config.yaml` is opt-in, so any id in it that preflight does not cover is a rule that
# binds the developers who ran `make hooks` and nobody else. A `ruff-format` hook sat there for weeks
# enforcing what this gate deliberately does not (#491).
run_stage "pre-commit hooks match preflight (counterpart + ruff version)" python3 scripts/check_precommit_parity.py
# The counterpart for `end-of-file-fixer` and `trailing-whitespace`, which the parity table used to
# record as deliberately uncovered on a reason that measured nothing (#598). It also carried EXE001
# alone, back when the ruff stage ran only inside `backend/` while the hook linted `scripts/` — the
# stage below closed that half (#615).
run_stage "tracked files match their own pre-commit hooks" python3 scripts/check_file_hygiene.py
# The other 44 tracked `.py` files. `backend: ruff` runs inside `backend/`, so until `/ruff.toml`
# existed `scripts/` had no rules above it and no gate below it: the opt-in pre-commit hook was the
# only thing linting it, under ruff's bare defaults, and its `--fix` twice deleted `# noqa`
# comments that carry reasons (#612, then the #598 commit itself). Deliberately NOT in the backend
# lane: that lane's closure is `backend/` plus four named scripts, so `--fast` would skip this
# stage for a change to any of the other forty — a gate that skips exactly its own subject.
# The venv binary directly, not `uv run`: a bare `uv run` re-solves the env and prunes the `dev`
# extra that ruff itself lives in. `.claude/hooks` joined it in #1860: the agent hooks sat outside
# every lint, and 79 findings had gathered there unread.
run_stage "repo: ruff outside backend/" backend/.venv/bin/ruff check scripts .claude/hooks
# THE AWK CI RUNS (#2189). This box has mawk and a runner gawk, and a program gawk refuses (a
# variable named `load`) passed here and stopped CI. Every awk program in a tracked shell file is
# parsed under gawk; where gawk is not installed the stage parses nothing and the ledger says so.
run_stage "awk programs parse under gawk" python3 scripts/check_awk_programs.py
command -v gawk &>/dev/null \
  || NOT_RUN+=("awk programs parse under gawk — 'gawk' is not installed on this box, so no program was parsed (apt install gawk)")
# And the gate above is itself gated, for the reason it exists: it replaced an entry that asserted
# something no run could check, so shipping it unproven would repeat that one level up.
run_stage "the file-hygiene gate can fail" python3 scripts/test_file_hygiene.py
# A query window bounded at one end only sums the future into a figure about the past, and the
# result looks exactly as confident as a correct one — a seeded November booking once made a
# category's year total 1,235,682.86 where the elapsed year held 1,114.97 (#904, #911). The sweep
# names what is standing with what each one IS; the self-test beside it is here because this gate
# was wrong twice before it was right, both times by naming correct code.
run_stage "the one-sided-window gate can fail" python3 scripts/test_unbounded_time_windows.py
run_stage "no window counts time that has not passed" python3 scripts/check_unbounded_time_windows.py
# The pre-push hook prunes the mirror of branches GitHub has merged and forgotten. A hook that
# deletes remote refs has to be able to say no; this proves the rule it deletes by — merged AND
# gone from GitHub AND not main AND not the branch in flight — on cases with no network behind them.
run_stage "mirror prune deletes only what GitHub merged" python3 scripts/test_prune_mirror_branches.py
# THE GATE MEASURING ITSELF. A stage that exits 1 and a stage the kernel killed printed the same
# red cross for as long as this harness existed, and three intermittent reds (#500, #511, the E2E
# stage) were diagnosed by guesswork because of it. The runner separates them now; this runs the
# real runner over two synthetic stages and asserts that it does.
run_stage "preflight: a killed stage is not a failed check" python3 scripts/test_preflight_stage_status.py
run_stage "preflight: cheap stages queue and expensive ones do not" python3 scripts/test_preflight_stage_slots.py
# AND THE SWEEP MEASURING ITSELF. `check_ci_health.py` reads its own last run like any other
# workflow's, so one red day reproduced itself for fifteen (#681). The exemption for that loop has
# to be exactly the loop; this pins that it is.
run_stage "ci-health: a verdict about its own verdict is not news" python3 scripts/test_ci_health_self_reference.py
# THE CHECK THAT OPENS THE PDF BYTES HAS ONE PATH TO THE PRODUCT. `report-pdf-artefact.test.ts` is
# excluded from `npm run test` on purpose (browser + built stylesheet), so its whole reach is the
# `Artefact check` step after `Build` in ci.yml's required `frontend` job. A commented-out line, a
# step moved above the build, or a job the ruleset does not wait on leaves the exported file
# unmeasured with every gate green. This reads that wiring; the stage before it proves it can say no.
run_stage "the artefact-reach gate can fail" python3 scripts/check_artefact_gate_wired.py --self-test
run_stage "the PDF artefact check is wired after Build, in a required job" python3 scripts/check_artefact_gate_wired.py
# EVERY SHARD THE WORKFLOW DEFINES IS ONE ITS MERGE COUNTS (14 September 2026). The three suites
# run as matrices whose merges took what was there: prune a matrix to three and shard 4 never
# runs, every required check is green and the floor is held over three quarters of the suite.
# In QUICK — the tier the push hook runs — because the hole is a ci.yml EDIT and an edit is what a
# push carries; CI cannot be the only reader of a workflow it is itself running from. Sub-second:
# one file read, plus the merge steps' own text against a scratch tree in the self-test.
run_stage "the shard-count gate can fail" python3 scripts/check_ci_shards.py --self-test
run_stage "every CI shard is one its merge counts" python3 scripts/check_ci_shards.py
# THE DATA DIRECTORY BELONGS TO THE SERVICE USER (14 September 2026). Found on this box: a root-owned
# copy in the .env backup ring from a test session, twenty root-owned PDFs in the report archive
# from the same sessions and the E2E harness, and the service's own log file owned by root after a
# review backend ran from this tree — the live service could no longer open it. Each was silent:
# the ring's prune warns, the archive rows sit in a test database, a logging handler that cannot
# open its file says so on stderr and nowhere else. Since #1953 the tracked files and what git writes
# in .git too: the update runs there as the service user. Not the index, this gate's lock or its
# stamps, which a gate run as root rewrites on every run and which stop no update. Both tiers,
# sub-second (the tracked files and .git of the development box's checkout: 3512 entries, 0.36 s).
run_stage "backend/data, the tracked files and what git writes in .git hold only the service user's files" python3 scripts/check_data_dir_owner.py
# The notice is the last line of defence — both guards match on a NORMALISED form of their input
# and are blind to every form that does not arrive that way, while this one asks git what changed.
# It shipped unregistered on 2026-08-21 and was rebuilt from memory after a reset with nothing
# watching, which is precisely the case the notice exists for.
run_stage "claude protected-path notice" python3 .claude/hooks/test_notice_protected_changed.py
# A rule did not stop this one: the pipe that hides a gate's exit code was written INTO
# working-practice.md on 30 aug and caught its author twice in the hour that followed, the second
# time two minutes later. The hook is the mechanical form; this stage keeps its allow-list honest,
# because a habit-catcher that blocks ordinary work is turned off within a day.
run_stage "a piped gate cannot hide its exit code" python3 .claude/hooks/test_no_piped_gate.py
# Its sibling, and the fifth coat of the same rule: the exit code can be handled perfectly and the
# REPORT still say nothing. A hand-over script summarised a red preflight with `tail -40` and
# returned forty stages that PASSED, because the log ends with its timing table.
run_stage "a gate log is summarised by content, not position" python3 .claude/hooks/test_gate_log_summary.py
# The git hook that catches the OTHER end of the same habit: work committed and never pushed.
# `main` takes no direct push, so an apply script's commit sits on the maintainer's machine
# until somebody measures it — three times in one day. A `.claude/` guard cannot reach that
# terminal; a versioned git hook can, and `check_installed_hooks_match.py` keeps the installed
# copy honest.
run_stage "a commit that never left the machine says so" python3 scripts/test_post_commit_hook.py
# #2603: in a `git worktree` `.git` is a file; the push gate and this preflight still run there.
run_stage "the push gate and the preflight run in a git worktree" python3 scripts/test_hooks_in_worktree.py
run_stage "a deployed main is tagged once, and only pushed when asked" python3 scripts/test_tag_deployed_main.py
# The guard's frontend-money list is GENERATED, so it ages the moment a sixteenth file starts
# computing on a money field. A stale guard is worse than none: it reads as coverage.
run_stage "frontend money guard list" python3 scripts/check_frontend_money_guard.py
# TWO FILES HOLDING ONE SET, and something that compares them. `transfers` was added server-side and
# the client's copy did not move (#594): fail-closed then rendered every transfer-topped savings
# account as an em-dash in six places, with the whole suite green. Declared pairs, never a
# similarity search — a sweep for lookalikes matched a restore-table list against query keys (#608).
run_stage "one set, two files, compared" python3 scripts/check_paired_sets.py
# One number in two languages. They were `< 14` and `<= 14`, one day apart, with each side
# internally consistent and nothing reading both.
run_stage "consent threshold agrees" python3 scripts/check_consent_threshold.py
run_stage "coverage-floor ratchet" python3 scripts/check_coverage_floor.py
# The same ratchet the other way round (#1560): the share of comment lines in backend/app and
# frontend/src only comes down, and a ceiling far above the meter is lowered to it.
run_stage "comment-share ceiling" python3 scripts/check_comment_share.py
# The two counts of the exact-money build (#1845, ADR-0045): the float left on the money paths and
# the places that assume the euro as the base. Report mode: each count only comes down, a rise is
# red, and a fall says how to write the lower count down. Sub-second, stdlib.
run_stage "no float on a money path (count only falls)" python3 scripts/check_money_float.py
run_stage "the base currency is read, not assumed (count only falls)" python3 scripts/check_base_currency_read.py
# Before anything imports `app`: if a second checkout stole this venv's editable install, every
# backend stage below would test a DIFFERENT copy of the app and still go green.
run_stage "venv points at this checkout" python3 scripts/check_venv_points_here.py
run_stage "doc commands resolve" python3 scripts/check_doc_commands.py
run_stage "doc paths tracked" python3 scripts/check_doc_paths.py
run_stage "manifest ships what it advertises" python3 scripts/check_manifest_assets.py
# The deploy scripts delete `backend/certs/` and `backend/storage/` once their contents have moved
# inside the service sandbox. `backend/certs/` held a TRACKED .gitkeep, so every install that had
# completed the move kept a permanent deletion in `git status` — and a dirty tree is what
# install.sh refuses to update over and what every apply script checks before it starts.
run_stage "deploy deletions hold no tracked file" python3 scripts/check_deploy_deletions_untracked.py
# The install one-liner on the landing and in every doc is ONE command; the landing's INSTALL_CMD
# is the source and the docs follow it (2026-09-04: the site said wget, five docs still said curl).
run_stage "docs: the install one-liner is one command" python3 scripts/check_install_oneliner.py
run_stage_unqueued "operator scripts reachable" python3 scripts/check_scripts_reachable.py
# Blanking a secret in the E2E harness is not neutral: to the backend an empty value reads as
# UNCONFIGURED, and an unconfigured install is one it tries to configure. On 7 Sep 2026 that
# rewrote the operator's live backend/.env with a fresh VAPID keypair. Every default-on feature
# must be switched off by name, and the list is derived from config.py rather than written down.
run_stage "e2e harness leaves no feature on with its secret blank" python3 scripts/check_e2e_isolation.py
run_stage "workflow path filters live" python3 scripts/check_workflow_path_filters.py
# A job that can write the repository runs no outside code, and uv has one pinned version (#1366).
# Both were put right once and undone by two merges within the hour. And no job downloads an
# artefact before it is uploaded: nothing runs release.yml before the first tag does.
run_stage "no write token beside outside code; uv pinned; no download before its upload" python3 scripts/check_workflow_hardening.py
# CI runs what this gate runs (#1367): a stage added here that no workflow runs, and that is not
# local-only for a stated reason, fails until it is in one.
run_stage "CI runs every script this gate runs (or it is local-only, with why)" python3 scripts/check_ci_parity.py
run_stage "doc claims hold" python3 scripts/check_docs_claims.py
# The three stages above test EXISTENCE — that a documented command resolves, that a path is
# tracked, that two named equalities hold. None of them tests whether a sentence is true, which is
# how five sentences went on promising the full gate for three days after the hook stopped running
# it. This one compares a claim to the hook itself, and prints what it cannot see on every run.
run_stage "docs name the tier the push hook runs" python3 scripts/check_push_gate_claims.py
# No CI backstop → always runs (pure text parsing, plain python3).
run_stage "env example + config docs in sync" bash -c 'cd backend && python3 scripts/gen_env_example.py --check'
# The in-app help renders from GENERATED modules, so "one source" is only true while they still
# match their markdown. Same shape as the line above, and for the same reason: without the check,
# a hand-edit to the generated JSON is a second source nobody sees.
#
# IT COVERS MORE THAN `docs/help/` and the name says so. `docs/self-hosting/configuration.md` is
# read into the corpus too, and that file is itself generated from `backend/app/core/config.py`
# by the stage above — so a default changed in the code, regenerated into the doc and not
# regenerated into the help would otherwise ship a configuration page that disagrees with the app.
# Both generated files are compared, not just one.
# Plain node, no build, no install — cheap enough for the always-on set.
run_stage "in-app help matches its markdown (docs/help + ingested)" bash -c 'cd frontend && node scripts/gen-help.mjs --check'
# The seven day-one pages in German (#496): each present, a translation rather than a copy or a
# stub. It cannot read whether the German is good; a second reader did that, once, by hand.
run_stage "the seven day-one help pages exist in German" python3 scripts/check_help_de_subset.py
# A reader can be handed a link straight from an error message, so an error code without a section
# to land on is a link that answers a question nobody asked. Checked in BOTH directions: a section
# documenting a code the backend no longer raises is a page about a ghost, which is the same
# failure pointing outward. EXISTENCE ONLY — it cannot see whether a section is correct, and its
# own output says so on every run.
run_stage "help documents every error code" python3 scripts/check_help_ids.py
# The other half of "the help still describes this app": every line the help quotes from a screen,
# and every settings path it names, must still exist. That is the class this project walked into
# three times while the corpus was being written — a section called "Activity log" written up as
# "Logs" is invisible to a reader and invisible to every other gate.
#
# It checks EXISTENCE, and its own output says so: a behaviour change that leaves the words alone
# is the larger half of going stale and nothing here can see it. Bold is deliberately not checked
# — in this corpus `**...**` is a citation as often as it is a lead-in, and a gate with 41% noise
# is one people learn to click past.
run_stage "help still quotes text the app has" python3 scripts/check_help_citations.py
# The bold that stage leaves alone, read only where the sentence says it is a button: press
# **Re-sort**, the **Categorize** button, **Remember this** is ticked. Such a name must be a string in
# `en.json`. The audit of 23 September 2026 found **Remember this** and **Connect bank** in the help
# after both had left the app, with every stage here green (#1315). Existence again, and it says so.
run_stage "a button the help tells you to press exists" python3 scripts/check_help_button_names.py
# The third direction, and the one the other two structurally cannot reach: a surface that exists
# in the APP with nothing in the help pointing at it, or a section pointing at a surface that has
# been removed. The other gates start from the help and look outward; this one starts from the two
# registries — the `CardId` union and the `settings.*.title` set — and looks in.
#
# Its allowlist is, today, every surface there is: the anchor convention arrives with the gate, so
# nothing carries one yet. That is not a green run pretending to be a measurement — a SIXTEENTH
# card is in neither list and fails. `--probe` runs that case on demand.
run_stage "every card and setting has somewhere in the help" python3 scripts/check_help_surfaces.py
# FROM THE APP INTO THE CORPUS, which none of the above walks: a `HelpLink` names a page and a
# section, and `HelpLink` itself asserts only the page, only in development. A section that names
# no heading lands the reader at the top of a long article and nothing says so. The owner asked on
# 19 September 2026 whether every help link still worked; this is the half a gate can answer.
run_stage "every link into the help lands on a page and a heading that exist" python3 scripts/check_help_links.py
# AND INTO THE SETTINGS. Twenty routed topics since #1218, and an old `/settings#anchor` the
# redirect does not know lands on the default topic and drops its query — measured on the 19th:
# "make a categorisation rule" from a transaction had been doing exactly that.
run_stage "every link into the settings names a topic that exists" python3 scripts/check_settings_links.py
# THE INSTALLATION'S CLOCK, NOT AMSTERDAM'S (#1799). The zone is a setting now, read through
# `local_tz()` and the browser's `installation-region.ts`; a new "Europe/Amsterdam" literal or a
# `ZoneInfo("…")` in the backend is how a fixed clock would come back.
run_stage "no fixed timezone in code but the setting's default" python3 scripts/check_fixed_zone.py
# THE FOURTH DIRECTION: a CHOICE the app offers. A screen has a page and an error code has a
# section, but a ninth target kind or a ninth way to auto-assign is neither a surface nor an error,
# so it could ship complete, translated and gated with no help naming it. Both those menus grew
# between 8 and 10 September 2026 — six kinds became eight, five strategies became eight — and the
# help was updated by hand each time. This is what keeps that true when nobody remembers to.
# The self-test runs first, and half its cases demand SILENCE: a hand-rolled version of this
# reading reported seven absent capabilities and all seven were false, because `docs/help` wraps
# prose and a label can straddle a line break inside markdown emphasis.
run_stage "the capability-in-help gate can fail" python3 scripts/test_help_capabilities.py
run_stage "every choice the app offers is named in the help" python3 scripts/check_help_capabilities.py
# The glossary's own contract. Every definition names the code that fixes its meaning, that code
# still exists, and a definition pinned to a traced figure's `spec_version` fails when the registry
# bumps it. That last check is the ONE place the "behaviour changed, the words did not" class is
# cheap to catch — for the nineteen figures in `traced_figures.py`, a `.v1` -> `.v2` bump makes the
# definition unbuildable rather than quietly wrong.
#
# It enforces that a claim is auditable, not that it is true. Measured before it was written: of
# 230 definitions self-reported as verified against the code, 53 held up under a second reader.
run_stage "glossary definitions are anchored to code" python3 scripts/check_glossary_sources.py
# The ONE behaviour check in this system. Everything above reads text and says so; this reads the
# figure registry. Each traced figure carries a `spec_version` — that suffix is a DEFINITION
# version — and a help section that EXPLAINS the figure pins itself to it, so a bump to `.v2` puts
# the paragraphs describing it in front of whoever changed what it counts.
#
# Both directions: no figure is explained nowhere, and no pin names a version the registry dropped.
# Pinning only where a figure is DEFINED protects a one-line glossary entry and leaves the four
# paragraphs a reader actually acts on unguarded, which is what it did until now.
run_stage "help pins the figures it explains to their definition version" python3 scripts/check_help_figures.py
# Some of what the help says is only true until somebody fixes it — three cards reading a different
# set of transactions from the gauges above them, a warning printing the wrong date. Describing that
# honestly is right while it is true, and a liability the moment it is not: the words stay, the
# behaviour goes, and the help now describes an app that no longer exists.
#
# So such a section names the issue (`<!-- until: #458 -->`) and CLOSING that issue fails this gate.
# Not because closing is wrong — because the reason the paragraph existed is gone and somebody has
# to re-read it. Degrades to a loud warning with no gh / no network, like check_ci_health.py.
run_stage "help sections that describe a defect expire with it, and get read when it moves" python3 scripts/check_help_provisional.py
# The backstop for the one thing the figure gate says it cannot see: a behaviour change that
# skipped the `spec_version` bump. If a branch touches one of the eight files that DEFINE a pinned
# figure and never opens the pages explaining it, say so.
#
# Deliberately eight files and not the eighty-two the glossary names. Measured over 200 commits on
# main: the broad map fires on 44% of them and had zero recall on the three sections that actually
# went stale; this one fires on 6%, about once a fortnight. `--probe` replays real history through
# it and flags the four commits that moved what counts as spendable.
#
# The escape is `Help-reviewed: <page>` in a commit message — a decision recorded in the history,
# not an environment variable that turns "I checked" into "I skipped".
run_stage "a changed figure means its pages were read" python3 scripts/check_help_figure_review.py
  run_stage "help meets its own standard: explained where it lives, and drawn" python3 scripts/check_help_standard.py
# The other half of the owner's rule of 24 September 2026: a page runs to about 2,000 words when its
# subject needs them. A page past that is refused; the pages already longer carry a cap they may not
# pass, and that list only shrinks (#1590).
run_stage "a help page stays under its word ceiling" python3 scripts/check_help_length.py

# What the help can COUNT it generates, so a table cannot be left one row short of the code. Three
# blocks — the copilot's intents and read tools, and the phone's settings tree — are written from
# the union types and dispatch tables that define them. `--check` fails when a checked-in block no longer matches its source, the same way
# `gen-help.mjs --check` does for the corpus itself.
run_stage "generated help tables match their sources" python3 scripts/gen_help_tables.py --check
# The keyboard table is deliberately NOT generated: it says where each key works, which no array
# holds. So the completeness half is taken as a gate instead — every advertised key is described,
# and a key whose event nothing listens for has to say it does nothing. That is how #466 was found
# by reading; this finds the next one.
run_stage "every advertised key is described, and a silent one says so" python3 scripts/check_help_shortcuts.py
# The English-only rule over the rest of the tree (#1560): tests, migrations, scripts, the design
# harness, the landing and the local hooks. Comments and docstrings only — Dutch in their CODE is
# data (a fixture, a bank field, a token list, the designer's copy a harness compares, the
# landing's locale text), not a missing message key. The app's own two roots run in full below.
run_stage "repo: English-only comments" bash -c 'cd backend && python3 scripts/check_api_docs.py --comments-only --source tests alembic scripts ../scripts ../frontend/scripts ../frontend/harness ../frontend/e2e ../landing ../.claude/hooks'

# ── Backend lane ───────────────────────────────────────────────────────────
# The live-DB drift check has NO CI backstop (host database state) → always runs.
# `alembic current` prints "<rev> (head)" when the DB is at head — one invocation replaces
# the old current+heads pair (each paid a full uv+app.models import).
# ITS ADVICE NEVER TARGETS THE LIVE DATABASE (#1596). It said `alembic upgrade head`, which in a
# checkout the live service runs from migrates the real ledger, and on a branch that adds a
# migration moves it to a revision main does not know. It upgrades a copy in a temporary
# directory now; the live database moves through the service's own start (`scripts.init_db`) or a
# deploy. `backend/tests/test_preflight_drift_advice.py` runs this stage against a stub `uv`.
# NO REVISION IS NO PASS (#1973): an `alembic current` that failed, or named no revision, printed
# "DB at <empty> (head ✓)". Its error output stays unprinted: a settings error can quote a value.
run_stage "alembic: live DB at head" bash -c '
  cd backend
  [[ -f data/balance.db ]] || { echo "no data/balance.db found — skipping drift check"; exit 0; }
  OUT="$(uv run --no-sync alembic current 2>/dev/null)" || OUT=""
  OUT="$(echo "$OUT" | head -1)"
  REV="$(echo "$OUT" | grep -oE "^[a-z0-9_]+" || true)"
  if [[ -z "$REV" ]]; then
    echo "ERROR: alembic current failed or named no revision, so the live schema is unknown."
    echo "       To see why: cd backend && uv run --no-sync alembic current"
    exit 1
  fi
  if [[ "$OUT" != *"(head)"* ]]; then
    echo "ERROR: Database migration drift — current=$REV is not head"
    echo "       The live database moves only through the service: its own start migrates it on"
    echo "       main (scripts.init_db), and so does the deploy of a merged release. Never upgrade"
    echo "       it from here. To try the migration of this branch, upgrade a copy in a temporary"
    echo "       directory:"
    echo "         cd backend && T=\"\$(mktemp -d)\" \\"
    echo "           && uv run --no-sync python -c \"import sqlite3, sys; sqlite3.connect(sys.argv[1]).backup(sqlite3.connect(sys.argv[2]))\" data/balance.db \"\$T/balance.db\" \\"
    echo "           && DATABASE_URL=\"sqlite+aiosqlite:///\$T/balance.db\" uv run --no-sync alembic upgrade head"
    exit 1
  fi
  echo "DB at $REV (head ✓)"
'

if [[ $RUN_BACKEND -eq 1 ]]; then
  # The uv env was settled ONCE, above, before any stage launched (#779); every invocation here
  # uses --no-sync so the lockfile isn't re-verified nine times.
  run_stage "backend: ruff" bash -c 'cd backend && uv run --no-sync ruff check .'
  run_stage "backend: mypy" bash -c 'cd backend && uv run --no-sync mypy app'
  # Code in backend/app nothing calls (#1560): vulture, pinned and run through uvx like markdownlint
  # through npx, so a reader of the code is not a dependency of the app.
  run_stage "backend: dead code (vulture)" python3 scripts/check_dead_code.py
  # HALF THE CORES HERE, not pyproject's `-n auto`: this stage shares the box with the frontend
  # suite under coverage, the build and the cheap stages. Measured 28 September 2026 on the 20-core
  # box: alone the suite takes 238 s at both 12 and 20 workers, but 20 workers beside a
  # 12-worker vitest put the load at 58 and six keystroke tests past their 20 s timeout — red
  # with nothing broken. Until then it was a fixed `-n 8`.
  # The coverage floor (fail_under, pyproject [tool.coverage.report]) is enforced on the
  # COMBINED per-worker data — same floor, same inputs as the serial run.
  PYTEST_GATE_WORKERS=$(( $(nproc 2>/dev/null || echo 4) / 2 ))
  (( PYTEST_GATE_WORKERS < 2 )) && PYTEST_GATE_WORKERS=2
  slow_stage "backend: pytest + coverage floor" bash -c \
    "cd backend && uv run --no-sync pytest -q -n $PYTEST_GATE_WORKERS --cov=app --cov-report=term-missing"
  # CI'S BRANCH OF THE RESTORE AND UPDATE TESTS (#2189): every stage here runs as root and a runner
  # does not, so their non-root branches never ran before CI. As uid 65534 in a user namespace
  # where the box allows one; the script says so where it does not.
  slow_stage "backend: restore and update tests as a non-root user" bash scripts/unprivileged_restore_update_tests.sh
  if [[ "$MODE" != "quick" && "$(id -u)" -eq 0 ]] && ! unshare --user --map-user=65534 true 2>/dev/null; then
    NOT_RUN+=("backend: restore and update tests as a non-root user — this box allows no user namespace, so only CI walks that branch")
  fi
  run_stage "backend: OpenAPI snapshot drift" bash -c '
    cd backend &&
    ENABLE_BANKING_APP_ID=ci-openapi-dummy \
    SECRET_KEY=ci-openapi-secret-key-0123456789abcdef \
    ENVIRONMENT=development \
    uv run --no-sync python scripts/export_openapi_snapshot.py --check'
  # A bound on a read model is validated against rows already stored, so one violating row
  # 500s a whole list endpoint. Needs the app's env to import the models.
  run_stage "backend: read-model constraints" bash -c '
    cd backend &&
    ENABLE_BANKING_APP_ID=ci-openapi-dummy \
    SECRET_KEY=ci-openapi-secret-key-0123456789abcdef \
    ENVIRONMENT=development \
    uv run --no-sync python ../scripts/check_read_model_constraints.py'
  # Both check_api_docs modes are stdlib-only on their import path (pydantic is deferred
  # behind --models) — plain python3, no uv startup.
  run_stage "backend: API docs completeness" bash -c 'cd backend && python3 scripts/check_api_docs.py'
  # A withheld amount must not be turned back into a number. `max(0.0, nan)` is `0.0`, and every
  # comparison against NaN is False, so the constructs this forbids each replace a refusal with a
  # confident zero. Stdlib-only (ast), so plain python3.
  run_stage "backend: NaN absorbers on money paths" bash -c 'cd backend && python3 scripts/check_nan_absorbers.py'
  # The demo seed is where screenshots, design rounds and bug reports are measured, and it once
  # wrote a tree the API refuses — top-level income carrying a budget. Two bug reports came out of
  # that instance and one had to be withdrawn (#906, #910). This RUNS the seeder and reads the rows
  # back, so it measures the tree rather than the comment describing it.
  run_stage "demo seed builds a tree the API would accept" bash -c 'cd backend && uv run --no-sync python scripts/check_demo_category_tree.py'
  run_stage "demo fills every screen a visitor can reach" bash -c '
    cd backend &&
    ENABLE_BANKING_APP_ID=ci-preflight-dummy \
    SECRET_KEY=ci-preflight-secret-key-0123456789abcdef \
    uv run --no-sync python scripts/check_demo_completeness.py'
  # A rollback expires EVERY instance in the session — `expire_on_commit=False` only governs the
  # commit — so an ORM attribute read after a skipped write is IO on an async session and 500s.
  # Bitten three times (#403 auth touch, #421 board + policy). Re-runs the covering tests with
  # every best-effort commit forced to skip; the defect then raises on its own, no heuristic.
  run_stage_unqueued "backend: read-before-write (best-effort commits)" bash -c '
    uv run --no-sync --project backend python scripts/check_read_before_write.py'
  run_stage "backend: English-only source" bash -c 'cd backend && python3 scripts/check_api_docs.py --source app'
  # Same rule on both sides of the wire: prose English, a quotation may stay Dutch. UI language
  # lives in frontend/src/lib/i18n/messages/, so Dutch in a component is a missing message key.
  run_stage "frontend: English-only source" bash -c 'cd backend && python3 scripts/check_api_docs.py --source ../frontend/src'
  run_stage "landing: claims have a mechanism" node scripts/check_landing_claims.mjs
  # The language lives in the URL path and nowhere else, so a literal href="/…" between landing
  # pages drops it (#818). Source half here (no build, no dist read — the heavy stage may be
  # rewriting dist right now); the built pages are checked behind the landing build below.
  run_stage "landing: links keep their locale (source)" node scripts/check_landing_links.mjs --src-only
  run_stage "alembic: migrations apply on a fresh DB" bash -c '
    cd backend
    MIGTEST_DB="/tmp/balance-migtest-$$.db"
    if DATABASE_URL="sqlite+aiosqlite:///${MIGTEST_DB}" \
       SECRET_KEY=ci-preflight-secret-key-0123456789abcdef \
       ENABLE_BANKING_APP_ID=ci-preflight-dummy ENVIRONMENT=development \
       uv run --no-sync alembic upgrade head >/dev/null 2>&1; then
      rm -f "${MIGTEST_DB}"*
      echo "migrations apply cleanly from scratch ✓"
    else
      rm -f "${MIGTEST_DB}"*
      echo "ERROR: migrations do not apply cleanly on a fresh database"
      echo "       Reproduce: cd backend && DATABASE_URL=sqlite+aiosqlite:////tmp/x.db uv run alembic upgrade head"
      exit 1
    fi
  '
else
  NOT_RUN+=("backend lane (ruff, mypy, OpenAPI drift, read models, API docs, NaN gate, demo checks, fresh-DB migrations, English-only source) — skipped in --fast: the backend closure is byte-identical to the last green run; run: bash scripts/release_preflight.sh --quick")
fi

# THE CATEGORISATION GATE (#1302, 22 September 2026). The engine is walked, read-only,
# over the rows the reader labelled by hand and over the corrections a pre-reset backup still
# carries, under three conditions (live, cold, known); the figures — accuracy, precision of what
# it answered without the fallback, the silent-wrong rate, and since #1319 the precision and coverage of what
# the cut actually files — must not fall below scripts/categorisation_floors.json,
# which only ratchets up. The truth lives OUTSIDE the tree (one person's transaction ids), so on a
# box without it this is NOT RUN, never a green stage that measured nothing. Full gate only: it
# fits a model ten times. THE FILES ARE THE ONES THE FLOORS NAME (#1319), not the newest by mtime:
# `--pinned` reads the truth and the backup the floors file names from these two directories, and a
# named file missing, a fingerprint that moved, zero rows measured, a floored figure left
# unmeasured or a measured figure with no floor yet (#1591) ends the stage in the runner's NOT RUN
# status — listed below, never a green stage.
CAT_TRUTH_DIR=private/onderzoek/ml/truth  # balance:allow-public — the truth is one reader's ids and lives outside the tree by design
run_stage "the categorisation gate can fail" python3 scripts/test_measure_categorisation.py
CAT_DB_PATH="$(bash scripts/database_path.sh 2>/dev/null || true)"
[[ -n "$CAT_DB_PATH" ]] || CAT_DB_PATH="backend/data/balance.db"
if [[ -d "$CAT_TRUTH_DIR" && -f "$CAT_DB_PATH" ]]; then
  slow_stage "categorisation: the engine against the reader's truth (floors ratchet up)" \
    backend/.venv/bin/python scripts/measure_categorisation.py --ledger "$CAT_DB_PATH" \
      --pinned "$CAT_TRUTH_DIR" backend/data/backups/manual --skip-ledger
else
  NOT_RUN+=("categorisation: the engine against the reader's truth — no truth directory on this box (the maintainer's, outside the tree) or no ledger; it measures the reader's ledger, not the tree")
fi

# THE RULESET ITSELF, not just the wiring. Every lock above and below this line is only as good as
# what gitleaks recognises, and on 2026-08-22 it did not recognise the one key shape actually
# present on this box — an Anthropic key, with OpenAI's caught beside it (#512). This stage stages a
# throwaway value of each shape the project handles and asserts both directions: caught, and — for
# an ordinary file, the committed `sk-ant` fixture and prose naming the prefix — left alone.
# In the QUICK tier because it is the only check that measures whether the commit-time hook can
# still see a secret, and 1.7s is not worth deferring to the full gate.
if command -v gitleaks &>/dev/null; then
  run_stage "gitleaks catches every secret shape, and nothing else" bash scripts/check_secret_shapes.sh
else
  NOT_RUN+=("gitleaks catches every secret shape, and nothing else — 'gitleaks' is not installed on this box (see docs/rules/config-and-conventions.md §4)")
fi

# ── Heavy lane (the eight CI-only classes; FULL mode only) ─────────────────
# Placed after the backend `uv sync` above so the two alembic/sqlite stages can use --no-sync
# like every other backend stage, and before the frontend lane so all of this overlaps the build
# — the longest pole in the gate.

# Full history, not just the staged diff the commit-time hook sees (that hook runs
# `gitleaks protect --staged`): a secret that was committed and then amended or rebased away is
# invisible to a staged-only scan but is still in the objects, and still published on a push.
heavy_stage "heavy: gitleaks (full history)" gitleaks bash -c '
  # `gitleaks git .` is the v8.19+ spelling that CI downloads; older builds — including the one on
  # this box — expose the same full-history scan as `detect`. Both auto-load .gitleaks.toml.
  if gitleaks git --help >/dev/null 2>&1; then
    gitleaks git . --redact --no-banner
  else
    gitleaks detect --source . --redact --no-banner
  fi'

# A different advisory source than pip-audit/npm audit (which is what `dependency audit` above
# runs, and which covers backend + frontend only — never the landing lockfile).
heavy_stage "heavy: osv-scanner (3 lockfiles)" osv-scanner \
  osv-scanner scan source --config=.osv-scanner.toml \
    --lockfile=backend/uv.lock \
    --lockfile=frontend/package-lock.json \
    --lockfile=landing/package-lock.json

# --offline mirrors what CI gates push/PR on: relative links only, so the check is deterministic
# and — the point of this whole set — works with the network down. External link rot stays a
# weekly CI concern; it is not a reason a local push should fail.
heavy_stage "heavy: lychee (relative links, offline)" lychee \
  lychee --offline README.md SECURITY.md CONTRIBUTING.md CODE_OF_CONDUCT.md docs .github

# PRERENDER_STRICT=1 turns a missing Chromium or a client-render-only page into a failure instead
# of a silent skip. No other stage builds landing, so without this a broken landing ships. The
# link check is chained onto the build, not a stage of its own: stages start at once, and it has
# to read the dist THIS build wrote (#818).
# THE SHARE-CARD CHECK IS LOCAL-ONLY ON PURPOSE, and the reason is a constraint rather than an
# oversight: `ci.yml`'"'"'s landing job deliberately installs no Playwright font packages, and carries a
# canary that FAILS the step the day that job starts producing pixels. This check screenshots, so it
# cannot join that job without either tripping the canary or comparing cards rasterised with the
# wrong fonts — false red on every run. The boundary it leaves: a card can be stale between a copy
# change and the next FULL preflight. That window closes before anything is published, because the
# full gate runs before a release and a card only reaches the public through one.
# THE LEGAL PAGES ARE HELD TO THEIR SWITCHES ON THE SAME DIST (#487): a page whose switch is off in
# landing/src/config.ts (PRIVACY_ENABLED, CLOUD_LEGAL_ENABLED) may have no page, link or text in it.
# The build with the privacy switch ON is CI's, in its own checkout (ci.yml, landing job); this gate
# never flips anything in the tree.
# EACH PAGE IN ITS LANGUAGE'S CURRENCY (#1857, after #1797): check_landing_currency.mjs drives Chromium
# over this same dist — / opens in $ for every browser language, the switch moves the prices and
# nothing else (#1877) and keeps nothing, a reload opens in $ again, Dutch and German are in €,
# nothing leaves the origin, and the price column holds still through the switch.
heavy_stage "heavy: landing build + STRICT SEO prerender + links keep their locale + no English left behind + legal pages follow their switch + each page in its currency + share cards match their copy" "" bash -c '
  cd landing && { [[ -d node_modules ]] || { echo "landing/node_modules is not installed: run (cd landing && npm ci)"; exit 1; }; } \
    && PRERENDER_STRICT=1 npm run build && cd .. \
    && node scripts/check_landing_links.mjs && node scripts/check_landing_untranslated.mjs \
    && node scripts/check_legal_pages.mjs && node scripts/check_landing_currency.mjs \
    && (cd landing && node scripts/gen-og-image.mjs --check)'

# One call, judged on the JSON count, shared with the workflow step — never a second `npm audit`
# run for its exit code (see the note in scripts/audit_dependencies.sh).
heavy_stage "heavy: landing prod-dep audit (high-blocking)" "" bash scripts/audit_dependencies.sh --only landing

# The sibling stage above proves migrations apply forward on a fresh DB; this one proves they come
# back DOWN and up again. Downgrade paths are otherwise never exercised outside CI.
heavy_stage "heavy: alembic downgrade → re-upgrade roundtrip" "" bash -c '
  cd backend
  RT_DIR="$(mktemp -d -t balance-rt-XXXXXX)"
  trap "rm -rf ${RT_DIR}" EXIT
  export DATABASE_URL="sqlite+aiosqlite:///${RT_DIR}/rt.db"
  export SECRET_KEY=ci-preflight-secret-key-0123456789abcdef
  export ENABLE_BANKING_APP_ID=ci-preflight-dummy ENVIRONMENT=development
  uv run --no-sync alembic upgrade head   >/dev/null
  uv run --no-sync alembic downgrade base >/dev/null
  uv run --no-sync alembic upgrade head   >/dev/null
  echo "upgrade → downgrade → upgrade clean ✓"'

# Proves a backup can actually be restored and is still usable by alembic afterwards — the one
# check whose absence you only discover when you need it.
heavy_stage "heavy: SQLite backup/restore drill" sqlite3 bash -c '
  cd backend
  DR_DIR="$(mktemp -d -t balance-drill-XXXXXX)"
  trap "rm -rf ${DR_DIR}" EXIT
  export DATABASE_URL="sqlite+aiosqlite:///${DR_DIR}/drill.db"
  export SECRET_KEY=ci-preflight-secret-key-0123456789abcdef
  export ENABLE_BANKING_APP_ID=ci-preflight-dummy ENVIRONMENT=development
  uv run --no-sync alembic upgrade head >/dev/null
  # Heredocs, not inline SQL: quoting a string literal for sqlite3 inside a bash -c would need
  # double quotes, and SQLite reads those as an IDENTIFIER first, only falling back to a string.
  # SQ is a literal single quote — this whole block is single-quoted, so it cannot contain one.
  SQ=$(printf "\047")
  sqlite3 "${DR_DIR}/drill.db" <<SQL
INSERT INTO categories (id, name, color, monthly_budget, icon, is_system, rollover_enabled,
                        is_excluded_from_cashflow, is_archived, parent_id)
VALUES (${SQ}cat_drill${SQ}, ${SQ}Drill${SQ}, ${SQ}#000000${SQ}, 0.0, ${SQ}dot${SQ}, 0, 0, 0, 0, NULL);
SQL
  sqlite3 "${DR_DIR}/drill.db" ".backup ${DR_DIR}/snapshot.db"
  test -s "${DR_DIR}/snapshot.db"
  rm -f "${DR_DIR}/drill.db" "${DR_DIR}/drill.db-wal" "${DR_DIR}/drill.db-shm"
  cp "${DR_DIR}/snapshot.db" "${DR_DIR}/drill.db"
  count="$(sqlite3 "${DR_DIR}/drill.db" <<SQL
SELECT COUNT(*) FROM categories WHERE id = ${SQ}cat_drill${SQ};
SQL
)"
  [[ "$count" == "1" ]] || { echo "ERROR: restore lost the seeded row (count=$count)"; exit 1; }
  uv run --no-sync alembic current >/dev/null
  echo "backup → wipe → restore → still at head ✓"'

# ── Frontend lane ──────────────────────────────────────────────────────────
# E2E USED TO BE CHAINED ONTO THE BUILD STAGE, and on 11 September 2026 it was taken off and
# moved BELOW the join. The old note said a separate stage "would either need a second Next build
# or a cross-stage ordering edge"; this is that ordering edge, and it is now paid for by a
# measurement rather than avoided on principle.
#
# WHAT THE MEASUREMENT WAS. `run_stage` backgrounds every stage at once — a full run launches all
# of them and `join_stages` waits — so the browser journey shared the box with
# `vitest --coverage --maxWorkers=4` and `pytest -n 8`, at a load average of 18.85. Three runs on
# one tree: green, then RED on four specs, then green. The same suite alone: **0 failed, 35 passed
# in 1.4 minutes**, against 4.2 minutes inside the gate. Every failure was at a WAIT for something
# to appear — 10, 15, 30, 45 seconds — never at an assertion about content or geometry, and the
# failing SET differed run to run (`passkey` and `new-surfaces` hard, `budgets-overflow` and `help`
# flaky; alone, only `settings` blinked). A defect fails the same test twice.
#
# WHAT IT COSTS, AND THE HONEST ANSWER IS "NOT MEASURABLY ANYTHING" — arrived at after two wrong
# claims, both of which are left here because the shape of the error is the useful part.
#
#   claim 1, predicted:  "longer by however long the suite takes"      — wrong
#   claim 2, from ONE run: "290s -> 248s, the gate got faster"          — wrong, one sample
#   what two runs support: E2E alone 74s and 118s, against 250s contended.
#                          Gate total 248s and 289s, against 290s before.
#
# So the suite is 2-3x faster with the box to itself, and the gate's own wall clock is inside its
# own noise: the parallel phase is bounded by `vitest --coverage` (169-173s) either way, and what
# the serial leg adds lands in the same range the gate already varied over. Do not quote a speedup
# from this; quote the green. Both runs of the new arrangement passed 111 of 111, where the
# contended arrangement failed four specs on one run in three.
#
# The build itself stays in the parallel set — it is CPU the browser does not need yet — and the
# join below is what guarantees it has finished before the browser starts.
# COUNTED, NOT WRITTEN DOWN. The number was 7 in three places and became wrong the first time a
# spec was added; a label that names a count is a claim, and this is the one form of it a shell
# line can keep true on its own.
E2E_SPECS=$(find frontend/e2e -maxdepth 1 -name '*.spec.ts' | wc -l | tr -d ' ')
if [[ $RUN_HEAVY -ne 1 ]]; then
  NOT_RUN+=("heavy: Playwright E2E ($E2E_SPECS specs) — not in this tier (the heavy set runs in --full: bash scripts/release_preflight.sh)")
fi
if [[ $RUN_FRONTEND -eq 1 ]]; then
  # One ESLint pass now owns all three lint policies (core config + native-element policy +
  # hardcoded-JSX-text policy) at --max-warnings=0 — see eslint.config.mjs.
  run_stage "frontend: lint (all policies)" bash -c 'cd frontend && npm run lint'
  run_stage_unqueued "frontend: prettier check" bash -c 'cd frontend && npm run format:check'
  # Fork caps bound RAM/CPU next to the concurrent pytest workers and build; the raised
  # per-test timeout only compensates for that deliberate oversubscription (same tests,
  # same assertions — CI keeps vitest's default timeout on its uncontended runner).
  #
  # THE SUITE RUNS IN BOTH TIERS; only the COVERAGE FLOOR is full-only. It used to be one
  # slow_stage, and PR #978 is what that cost: four source-reading assertions carried the
  # designer's superseded figures, every local run was green, and CI was the first thing to
  # open a test file. The push gate had skipped the stage whole.
  #
  # `vitest --changed` WAS MEASURED AGAINST THAT FAILURE AND WOULD HAVE MISSED IT. Those four
  # assertions read `header.tsx` as TEXT through `readFileSync`, so the file is not in their
  # module graph and the related-tests walk never reaches them. A partial suite here would be
  # green for the same reason the old tier was.
  #
  # WHAT IT COSTS, measured on this box (20 cores, idle): 66s with the default worker pool
  # against 102s under the --maxWorkers=4 cap. The cap is there for FULL, where pytest and a
  # Next build run beside it; a quick run has neither, so it goes uncapped. The push gate goes
  # from about 8s to about 70s, and that is the price of the tier being honest. The raised
  # per-test timeout stays either way — some sixty other stages still run concurrently.
  if [[ "$MODE" == "quick" ]]; then
    # THE BOX'S LOAD AROUND IT, PRINTED ON A RED (#2137): this is the push gate's one test suite,
    # each test held to 20 s. Half a second before the suite and half a second after it. The full
    # tier is left as it was: it runs the suite beside pytest and a build, a load of the gate's own.
    run_stage_unqueued "frontend: vitest (whole suite)" with_box_load "$STAGE_DIR/vitest-load" bash -c \
      'cd frontend && npm run test -- --testTimeout=20000'
    NOT_RUN+=("frontend: coverage floor (the ADR-0008 thresholds) — full gate only. The suite ABOVE ran and was green; what went unmeasured is its coverage: bash scripts/release_preflight.sh")
  else
    # vitest.config.mts's own worker count (three tenths of the cores), beside pytest on half of
    # them. Alone under coverage the suite scales further (28 September 2026: 157 s at 4 workers,
    # 92 s at 8, 77 s at 12), but twelve beside a wide pytest timed six keystroke tests out.
    # 40 s a test here, not 20: the same day, six workers beside pytest on ten still took three of
    # those tests to 25 s (duplicate-suspects paging, transaction-table filters, the phone list's
    # pages) while every one passes in a few seconds alone. The time is the box's, not the test's.
    run_stage_unqueued "frontend: vitest + coverage floor" bash -c \
      'cd frontend && npm run test:coverage -- --testTimeout=40000'
  fi
  run_stage "frontend: i18n completeness" bash -c 'cd frontend && npm run i18n:check'
# `i18n:check` tests key parity and script ranges; a value that is a fluent translation of a
# sentence nobody says any more is complete, well-formed and wrong. This reads the provenance trail
# #464 laid and reports the keys whose English moved after the translations were filled (#493).
run_stage "i18n: translations still match the English they were made from" python3 scripts/check_locale_source_drift.py
# THE OTHER 82%. The trail above can only grow when a value is FILLED, so a key that already
# had a value in every locale before it began is never measured by it — permanently, not as a
# backlog (#637). This measures the opposite direction and needs no claim about the past: what
# en.json SAID at the last reconciliation, so any English that has moved under a machine-filled
# translation since is named.
run_stage "i18n: no English sentence moved under its translations" python3 scripts/check_en_source_moved.py
# No stage compares a server-side copy of the locale files, because there is none: the generated
# `category_names_i18n.json` served the annual PDF and workbook, and left with them (#1053). The
# builder's PDF is drawn by the frontend's own print document (headless), and its workbook prints
# the words the client sends with the export (`labels`, #1782), so every translation stays in
# `frontend/src/lib/i18n/messages` and the gates here read only those.
# A fallback whose key exists nowhere renders its English in all twenty-two languages, and the
# gate above cannot see it: that one compares locales against the keys that ARE in en.json.
run_stage "i18n: every fallback has a key behind it" python3 scripts/check_i18n_fallback_keys.py
# And the plain `t("key")` beside it, which the fallback gate never read: a key no locale has
# renders the KEY on the screen — "common.back" on the counterparty page's one button, 21 September
# 2026, with every locale gate green. Reads t(), tr() and messageOf() literals, both branches of a
# one-level ternary, and counts what it cannot read rather than calling it clean.
run_stage "i18n: every t() literal has a key" python3 scripts/check_i18n_literal_keys.py
# NOR THAT ONE, and this is the third shape of the same blindness: a translation that exists, carries
# the right placeholders and is in the right script can still call the app something else. Two
# Bulgarian strings said `Балансът`. A ratchet, not a clean bill — see the header of the script.
run_stage "i18n: no translation renames the product" python3 scripts/check_brand_name.py
# The layer above drift: the English source disagreeing with ITSELF. A sentence repaired in the
# singular while its `_plural` keeps the old claim reaches the majority of readers, twice now.
run_stage "i18n: a plural still says what its singular says" python3 scripts/check_i18n_variant_siblings.py
# And the layer under all of them: a key nobody renders. Every gate above compares en.json against
# the locales; none of them asks whether the English is on a screen. A dead key is hand-written
# Dutch for a string no reader can reach, and it reads like a live one when you grep for a label.
run_stage "i18n: no new key that nothing renders" python3 scripts/check_i18n_key_usage.py
# One concept, one word: the designer's NL/DE word list (frontend/src/lib/i18n/terms.json, #826) holds in
# the app AND on the landing — a retired word coming back is red, with the standing word named.
run_stage "i18n: one concept, one word (the designer's list)" python3 scripts/check_i18n_terms.py
# The same layer for the API contract (#713): a response field that `frontend/src/lib/types.ts`
# does not name is a figure no typed code can read — `accounts_balance_savings` stood published
# for eight months while the phone counted for itself. An exact floor that only goes down.
run_stage "contract: no new published field the client never names" python3 scripts/check_published_fields_named.py
# The shape beside the name (#1702): a field the schema allows as null that types.ts calls a
# plain number, or a kind that differs, is a value the client reads as something it is not.
# Same-named types (and the MAPPING list) side by side, kind and null per field; an exact floor.
run_stage "contract: types.ts types each field as the schema does (kind and null)" python3 scripts/check_published_field_shapes.py
  # THE ONE THING THOSE THIRTY GATES CANNOT SEE: a font stack whose first entry is a face the app
  # never ships. `check-type-ladder.mjs` reads class names and asks about SIZE; a family lives in a
  # variable, a custom property, an @font-face and the stylesheet that serves it, and none of that is
  # where it looks. `tailwind.config.js` named JetBrains Mono for months while nothing loaded it,
  # and it rendered perfectly on every machine that happened to have the font installed.
  # The self-test runs first, and four of its nine cases demand SILENCE — including a comment in
  # globals.css that QUOTES a token, which this gate reported as a font stack on its first run.
  run_stage "the font-stack gate can fail" python3 scripts/test_font_stacks.py
  run_stage "every font stack asks first for a face the app ships, and every shipped face has its licence" python3 scripts/check_font_stacks.py
  # THE SAME CLASS ONE STEP OVER: two apps that each spell the brand lockup's three numbers
  # by hand. Measured 11 September 2026, seven lockups and no two alike — the chrome row had
  # a wordmark that went 20 to 30 while its gap stayed at 7, because the two sat on separate
  # lines and only one was changed. One component per app now derives both from a size; this
  # compares the two apps' copies of the ratio and refuses a lockup built by hand.
  run_stage "the brand lockup is one rule in both apps" python3 scripts/check_brand_lockup.py
  run_stage "frontend: design gates (design-check.mjs runs them all and prints its own PASS/FAIL table)" bash -c 'cd frontend && npm run design:check'
  # HER OWN TWO CHECKS, adopted on her request (v4.17). Both exist because of a failure this
  # project actually had, and both guard the SPEC rather than our code — which is why they are
  # skipped, loudly, when the handoff is not on this box: a designer's package is not a checkout.
  #
  #   controle-json  every .json in the package parses. `kaarten.json` was missing one comma and
  #                  was unreadable for weeks; our own gate reported "not measured" where it
  #                  meant "broken", which is the difference this check exists to remove.
  #   controle-hash  the ijkpunt hash is recomputed and every hash mentioned anywhere in the
  #                  package is held against hashes.json. The reference's hash trailed its prose
  #                  four times, the last because a search-and-replace missed its anchor and
  #                  silently did nothing.
  # These two checks read HER package, not our tree. On a box without it there is nothing to
  # check — and that is a NOT RUN, not a green stage: the old form printed SKIPPED and exited 0,
  # so `join_stages` counted a stage that did nothing as passed on every machine but this one
  # (#1028). The decision sits out here, where the ledger is. The path is the maintainer's copy of
  # her package, read on his box only, and spelled once (#1995).
  SPEC_DIR="/opt/balance/private/Financial dashboard Balance"  # balance:allow-public
  if [[ -d "$SPEC_DIR/SPEC/code" ]]; then
    run_stage "spec: her JSON + hash checks" bash -c 'cd "$1" && node SPEC/code/controle-json.mjs && node SPEC/code/controle-hash.mjs' _ "$SPEC_DIR"
  else
    NOT_RUN+=("spec: her JSON + hash checks — the design handoff is not on this box ($SPEC_DIR); they read HER package, not our tree")
  fi
  run_stage "frontend: knip dead-code" bash -c 'cd frontend && npm run knip'
  # THE SAME QUESTION WITH THE TESTS LEFT OUT (#1560). The stage above counts a test as a user, so
  # an export only a test imports passes it; this one fails on it. A deliberate seam is marked at
  # its export, and frontend/knip.production.jsonc says how and lists what cannot be marked.
  run_stage "frontend: knip production (nothing only a test keeps alive)" bash -c 'cd frontend && npm run knip:production'
  # The landing has no knip of its own; the frontend's reads it, with landing/knip.jsonc (#1560).
  # It loads the landing's vite config, so without the landing's packages it cannot run at all.
  if [[ -d landing/node_modules ]]; then
    run_stage "landing: knip dead-code" bash -c 'cd frontend && npm run knip:landing'
    # The landing's pages rendered in Node from the source, through vite like the build (#1822): the
    # five stories take their side from their place, and the English pages say no euro, no
    # -isation, no borrowed slogan and no decimal comma. No dist, no browser.
    run_stage "landing: the pages render what the designer's acceptance says" node scripts/check_landing_render.mjs
  else
    NOT_RUN+=("landing: knip dead-code — landing/node_modules is not installed, and knip loads the landing's vite config; run: (cd landing && npm ci)")
    NOT_RUN+=("landing: the pages render what the designer's acceptance says — it loads the landing's TSX through the landing's vite; run: (cd landing && npm ci)")
  fi
  # The React Compiler findings `eslint-config-next@16` switched on are PARKED per file, and this
  # is what stops the parking from going stale: it lints with the parking removed and holds the
  # list against the tree in both directions — a new one fails, and a repaired one fails too until
  # its line is deleted. Without the second direction a fixed file keeps its exemption for ever.
  run_stage_unqueued "frontend: parked lint findings only shrink" bash -c 'cd frontend && node scripts/check-eslint-deferrals.mjs'
  # A test that budgets more retrying than its own timeout allows passes when it does not need the
  # budget and is cut off mid-retry when it does — which reads as flake and is arithmetic. Found
  # after auth-2fa went red on code four earlier runs had passed; three other specs had it too.
  run_stage "e2e: no test asks for more waiting than it is allowed" bash -c 'cd frontend && npm run --silent e2e:budget'
  # A trace step that the map cannot name shows the backend's raw English under rows that ARE
  # translated; one that a prefix rule mis-catches shows a WRONG sentence, which is worse. The op
  # list is derived from the backend, because the unit test beside the map held a hand-written one
  # and therefore agreed with the map about all five shapes that were wrong.
  run_stage "figures: every backend step resolves to a sentence" bash -c 'cd frontend && npm run --silent figures:steps'
  # Thirty-nine sites rendered a category's DATABASE name — English on every install, because that
  # is what the seeded categories are called — under chrome that was translated (#912). They
  # accumulated because nothing refused the next one. The list only ever shrinks, and it prints the
  # three things it cannot see: any other field, the backend export sites, and whether a resolved
  # name is right.
  run_stage "categories: no new site prints a raw category name" bash -c 'cd frontend && npm run --silent categories:names'
  # THE TYPE-CHECK ALONE RUNS IN QUICK TOO, and it costs 5.2s measured on this box — the 144s
  # in the tier note is the BUILD. It is the other half of the hole the vitest stage above
  # closed: `--quick` could not fail on a type error either, so a compile break reached CI the
  # same way #978's four assertions did.
  #
  # NO WORK IS DUPLICATED AND NO ORDERING EDGE IS ADDED. This branch runs only when the chained
  # stage below does NOT, so `next typegen` still runs exactly once per gate run, and the one
  # hard edge in this script (type-check → build, which reuses the typegen'd route types)
  # stays expressed the only way a background-and-join runner can express it: as one stage.
  if [[ "$MODE" == "quick" ]]; then
    run_stage "frontend: type-check" bash -c 'cd frontend && npm run type-check'
  fi
  # The ONE ordering edge: type-check runs `next typegen` first (fresh route types), then the
  # production build reuses them. The gate build is ISOLATED (.next-preflight) with pinned
  # build ids so it never clobbers the .next a live service serves and the webpack cache
  # stays warm. A pinned build is never deployed — deploys (install.sh/apply_update.sh) use
  # the default dist dir and fresh ids.
  # The boot check rides in THIS stage rather than its own for the same reason the type-check
  # does: it has to run against the build the two lines above just made, and a background-and-join
  # runner can only express that as one stage. It starts `<dist>/standalone/server.js`, asks it for
  # `/` and for the files that page names, and kills it — the deployment bundle was broken for
  # seventeen days because no gate ever opened it (frontend/scripts/check-standalone-boots.mjs).
  slow_stage "frontend: production build, after its own type-check, and the bundle boots" bash -c '
    cd frontend &&
    npm run type-check &&
    NEXT_DIST_DIR=.next-preflight NEXT_BUILD_ID=preflight-gate BALANCE_BUILD_ID=preflight-gate \
      NEXT_BUILD_CPUS=4 BALANCE_BUILD_CACHE=1 npm run build &&
    NEXT_DIST_DIR=.next-preflight npm run --silent standalone:check'
else
  NOT_RUN+=("frontend lane (lint, prettier, vitest, i18n gates, design gates, knip, type-check) — skipped in --fast: the frontend closure is byte-identical to the last green run; run: bash scripts/release_preflight.sh --quick")
fi

# ── Join ───────────────────────────────────────────────────────────────────
echo "[preflight] Waiting for ${#PIDS[@]} stages…"
if ! join_stages; then
  ELAPSED_TOTAL=$SECONDS
  report_times
  report_not_run
  report_box_load "frontend: vitest (whole suite)" "$STAGE_DIR/vitest-load"
  echo ""
  echo "[preflight] FAILED — fix the stages above. (No stamps written.)"
  exit 1
fi
# ── The browser, with the box to itself ────────────────────────────────────
# BELOW THE JOIN ON PURPOSE — see the note beside E2E_SPECS for the three runs that put it here.
# It is not a `run_stage`: those all start at once, which is the thing this is avoiding. It is
# reported in the same shape as one so a reader cannot tell the difference, and it appends to
# NAMES and TIMES so the tally and the wall-clock table stay true.
if [[ $RUN_HEAVY -eq 1 ]]; then
  E2E_NAME="heavy: Playwright E2E ($E2E_SPECS specs, isolated stack, alone)"
  echo "[preflight] Stages green — running $E2E_SPECS E2E spec(s) with the box to itself."
  E2E_LOG="$STAGE_DIR/e2e-serial.log"
  E2E_T0=$SECONDS
  # `cd` in a subshell and NEXT_DIST_DIR pointed at the build the stage above just produced:
  # e2e_local.sh serves it rather than building a second time.
  if ( cd frontend && NEXT_DIST_DIR=.next-preflight bash ../scripts/e2e_local.sh ) > "$E2E_LOG" 2>&1; then
    E2E_SECS=$((SECONDS - E2E_T0))
    echo "  ✓ $E2E_NAME (${E2E_SECS}s)"
    NAMES+=("$E2E_NAME")
    TIMES+=("${E2E_SECS}|$E2E_NAME")
  else
    E2E_SECS=$((SECONDS - E2E_T0))
    NAMES+=("$E2E_NAME")
    TIMES+=("${E2E_SECS}|$E2E_NAME")
    echo ""
    echo "══════ ✗ $E2E_NAME FAILED — output: ══════"
    cat "$E2E_LOG"
    echo "══════ end of $E2E_NAME ══════"
    ELAPSED_TOTAL=$SECONDS
    report_times
    report_not_run
    echo ""
    echo "[preflight] FAILED — fix the stages above. (No stamps written.)"
    exit 1
  fi
fi

ELAPSED_TOTAL=$SECONDS
report_times
report_not_run

# Record green-run closures so a --fast run can prove "unchanged since last green".
# Written only when the ENTIRE gate is green, only for legs that actually ran, and only if
# the leg's closure was clean at launch (see closure_clean above).
if [[ $RUN_BACKEND -eq 1 && $CLEAN_BACKEND -eq 1 && -n "$BACKEND_HASH" ]]; then printf '%s' "$BACKEND_HASH" > "$STAMP_DIR/backend"; fi
if [[ $RUN_FRONTEND -eq 1 && $CLEAN_FRONTEND -eq 1 && -n "$FRONTEND_HASH" ]]; then printf '%s' "$FRONTEND_HASH" > "$STAMP_DIR/frontend"; fi
if [[ $RUN_DEPS_AUDIT -eq 1 && $CLEAN_DEPS -eq 1 && -n "$DEPS_HASH" ]]; then printf '%s' "$DEPS_HASH" > "$STAMP_DIR/deps"; fi

# THE RUN IS THE ONLY THING THAT KNOWS ITS OWN SIZE, so it says so. Counting `run_stage` lines in
# this file gives 69 while a quick run measures 57 of 68 and a full one 67 of 67 — several stages
# sit behind a condition (a binary that may be absent, a tier), so no static count reproduces a run.
# That number was written into CLAUDE.md from memory four times and was wrong three of them. Printed
# here it is obtainable instead of remembered, which is why the docs now point at this line.
# A stage that started and then said NOT RUN (the reserved status in scripts/lib/stage_runner.sh,
# #1319) is in NAMES and in NOT_RUN both; it is counted once, as not measured.
STAGES_RAN=$(( ${#NAMES[@]} - STAGES_NOT_RUN ))
STAGE_TOTAL=$(( STAGES_RAN + ${#NOT_RUN[@]} ))
if [[ ${#NOT_RUN[@]} -gt 0 ]]; then
  echo "[preflight] Passed everything it ran (mode: $MODE) — $STAGES_RAN of $STAGE_TOTAL stage(s); ${#NOT_RUN[@]} NOT measured, listed above."
else
  echo "[preflight] All checks passed (mode: $MODE) — $STAGES_RAN of $STAGE_TOTAL stage(s)."
fi
