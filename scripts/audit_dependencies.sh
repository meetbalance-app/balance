#!/usr/bin/env bash
# Dependency vulnerability audit — self-hosted, no GitHub/Dependabot needed.
#
# Backend (pip-audit): any known vulnerability fails the check (the tree is kept
# clean by bumping to fix versions). Frontend and landing (npm audit): a HIGH or
# CRITICAL advisory in the production dependencies fails (#1379). It was CRITICAL
# only while known high advisories sat in the Next.js tree; both trees audited at
# zero on 25 September 2026, so a high is news now. If the backend scan cannot RUN
# (crash/offline), that is a hard failure in CI (a security scan that silently
# no-ops is worse than none) but stays non-blocking on a LOCAL run so a flaky
# connection doesn't block a push.
#
# Usage: bash scripts/audit_dependencies.sh            # backend + frontend (the quick tier)
#        bash scripts/audit_dependencies.sh --only landing   # the landing site's production deps
#
# The landing audit is the same npm block as the frontend's, on the other tree, selected with
# `--only landing` so its callers (the dependency-audit workflow, the preflight heavy set) stay on
# their own tier without carrying a copy. It used to be a copy — TWO `npm audit` calls, the second
# run only for its exit code — and on 4 September 2026 that second call took thirteen minutes and
# came back non-zero on a registry that had just answered "found 0 vulnerabilities" to the first
# one: "CRITICAL vulnerabilities" printed over a clean tree, every merge blocked. A gate reading a
# proxy (an exit code) for the thing (a count). One call, in JSON, judged on the count; an audit
# that produced no JSON is reported as exactly that, and fails. So is npm's own error answer, which
# is JSON too but carries no count (#1379).
set -uo pipefail

only="${1:-}"
if [ -n "$only" ] && [ "$only" != "--only" ]; then
  echo "usage: bash scripts/audit_dependencies.sh [--only landing]" >&2
  exit 2
fi
if [ "$only" = "--only" ]; then
  case "${2:-}" in
    landing) ;;
    *) echo "usage: bash scripts/audit_dependencies.sh [--only landing]" >&2; exit 2 ;;
  esac
fi

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
fail=0

if [ -z "$only" ]; then
echo "[audit] backend dependencies (pip-audit)"
backend_out="$(cd "$ROOT_DIR/backend" && uv run --with pip-audit pip-audit 2>&1 | grep -v "VIRTUAL_ENV")"
echo "$backend_out" | sed 's/^/    /'
if echo "$backend_out" | grep -qiE "Found [0-9]+ known vulnerabilit"; then
  echo "  ✗ backend dependencies have known vulnerabilities"
  echo "    Fix: cd backend && uv lock --upgrade-package <pkg> [...] && uv sync --extra dev"
  echo "    If no fix exists yet, ignore one advisory: pip-audit --ignore-vuln <ID> (and note why)"
  fail=1
elif echo "$backend_out" | grep -qiE "No known vulnerabilities"; then
  echo "  ✓ no known backend vulnerabilities"
else
  # pip-audit produced neither a clean nor a vulnerabilities verdict — it did not actually run
  # (crash, changed output, or offline). Never let a security scan that didn't run pass as clean:
  # hard-fail in CI; stay tolerant locally so a flaky connection doesn't block a push.
  if [ -n "${CI:-}" ]; then
    echo "  ✗ backend audit could not complete (pip-audit did not run) — hard failure in CI"
    fail=1
  else
    echo "  ⚠ backend audit could not complete (offline?) — not blocking this LOCAL run"
  fi
fi

fi

# Audit PRODUCTION dependencies (--omit=dev): those are what actually ship and
# run. Dev/build tooling advisories are far lower risk and are reported by a plain
# `npm audit` but do not block a release.
#
# ONE registry round-trip serves both the printed summary and the high-level
# verdict (this used to be two full `npm audit` calls). Fail-closed like before:
# an audit that produced no parseable JSON (offline, registry error, crash) is a
# FAILURE, never a silent pass — same posture as the old
# `npm audit --audit-level=critical` exit-code gate, which also failed on errors,
# but named for what it is: "could not run", never "critical".
audit_npm_prod() {
  local dir="$1" label="$2" verdict blocking
  echo "[audit] $label production dependencies (npm audit --omit=dev)"
  verdict="$(
    (cd "$ROOT_DIR/$dir" && npm audit --omit=dev --json 2>/dev/null || true) | python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    counts = (data.get("metadata") or {}).get("vulnerabilities")
except Exception:
    print("AUDIT_ERROR")
    raise SystemExit(0)
# A registry failure is JSON as well: npm answers {"error": {...}} with no counts in it, and read
# as zero that printed a pass for an audit that never ran (#1379). No counts, no verdict. Nor from
# a count that is not a number: {"vulnerabilities": {}} read every severity as zero, a pass too.
if "error" in data or not isinstance(counts, dict) or not all(
    isinstance(counts.get(sev), int) for sev in ("critical", "high")
):
    print("AUDIT_ERROR")
    raise SystemExit(0)
total = counts.get("total", 0)
blocking = counts["critical"] + counts["high"]
by_sev = ", ".join(f"{sev}: {counts.get(sev, 0)}" for sev in ("critical", "high", "moderate", "low"))
print(f"{total} vulnerabilities ({by_sev})")
print(f"BLOCKING={blocking}")
'
  )"
  echo "$verdict" | grep -v "^BLOCKING=" | sed 's/^/    /'
  blocking="$(echo "$verdict" | grep '^BLOCKING=' | cut -d= -f2)"
  if [[ "$blocking" == "0" ]]; then
    echo "  ✓ no high or critical vulnerabilities in $label production deps"
    echo "    (run 'npm audit' in $dir/ for the full list incl. dev/build tooling)"
  elif [[ -z "$blocking" ]]; then
    echo "  ✗ the $label audit did not run (no counts from npm audit: offline, registry error or rate limit) — not a verdict about the tree, and not a pass"
    fail=1
  else
    echo "  ✗ $label production deps have HIGH or CRITICAL vulnerabilities — address before release"
    fail=1
  fi
}

if [ -z "$only" ]; then
  audit_npm_prod frontend frontend
else
  audit_npm_prod landing landing
fi

if [ "$fail" -eq 0 ]; then
  echo "[audit] OK"
else
  echo "[audit] FAILED — fix the vulnerabilities above"
fi
exit "$fail"
