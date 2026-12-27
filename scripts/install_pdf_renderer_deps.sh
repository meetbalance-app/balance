#!/usr/bin/env bash
# install_pdf_renderer_deps.sh — ensure the headless Playwright Chromium browser AND its OS
# libraries are present for the frontend /render/report-pdf route (PDF report export).
#
# Two distinct failure modes this guards against:
#   - browser binary missing  → "browserType.launch: Executable doesn't exist at …".
#   - browser present but its OS libraries (libatk, libgbm, libasound, …) missing → the
#     binary starts and immediately dies → "Target page, context or browser has been closed".
#
# Safe to run repeatedly AND on every service start (it is wired into install.sh and the
# balance-frontend.service ExecStartPre): the browser install is a fast no-op once present,
# and the apt `install-deps` step ONLY runs when the browser actually reports missing
# libraries — so a healthy host pays nothing, and a host that missed the dependency step
# (e.g. an out-of-date installer) self-heals on the next restart.
#
# The browser is installed into PLAYWRIGHT_BROWSERS_PATH (default: the service-owned
# frontend/.playwright-browsers) — a location the non-root `balance` service user can read
# and write under systemd sandboxing (ProtectHome=yes). The browser install therefore runs
# WITHOUT sudo (the service user owns the target directory, and a blocking sudo would hang
# the non-interactive ExecStartPre). Only the apt library step needs root, via `sudo -n`.
#
# Best-effort: never exits non-zero (PDF export is non-critical to core app startup; a
# failure here is surfaced separately by scripts/smoke_check.sh).
set -uo pipefail

FRONTEND_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)/frontend"

# WHERE PLAYWRIGHT LIVES DEPENDS ON HOW THIS INSTALL WAS DEPLOYED. Built from source it sits in
# `frontend/node_modules`; deployed from a release artefact there is no `node_modules` at all — the
# deployment bundle carries its own, and the PDF route runs from inside that bundle. Without this,
# the prebuilt route would start, serve every page, and fail only when somebody exported a report.
PLAYWRIGHT_DIR=""
for candidate in "$FRONTEND_DIR" "$FRONTEND_DIR/.next/standalone"; do
  if [[ -d "$candidate/node_modules/playwright" ]]; then
    PLAYWRIGHT_DIR="$candidate"
    break
  fi
done

if [[ -z "$PLAYWRIGHT_DIR" ]]; then
  echo "[pdf-deps] Playwright is in neither $FRONTEND_DIR/node_modules nor the deployment" >&2
  echo "[pdf-deps]   bundle (run 'npm ci', or deploy a release artefact); skipping." >&2
  exit 0
fi

# Browser directory — default to the service-owned in-tree path so the non-root service user
# can read/write it under sandboxing; overridable via PLAYWRIGHT_BROWSERS_PATH.
export PLAYWRIGHT_BROWSERS_PATH="${PLAYWRIGHT_BROWSERS_PATH:-$FRONTEND_DIR/.playwright-browsers}"
mkdir -p "$PLAYWRIGHT_BROWSERS_PATH" 2>/dev/null || true

# THE CLI IS INVOKED BY PATH, NOT THROUGH npx. A source tree has `node_modules/.bin/playwright`
# for npx to find; the deployment bundle carries the package without a `.bin` directory, and
# `npx playwright` there does not fail — it quietly fetches whatever version the registry calls
# latest, whose browser revision need not be the one this bundle's playwright-core will look for.
# The CLI shipped beside the library installs the browser that library expects. Measured 16
# September 2026: from the bundle, `npx --no-install playwright` exits 127.
PLAYWRIGHT_CLI="$PLAYWRIGHT_DIR/node_modules/playwright/cli.js"
if [[ ! -f "$PLAYWRIGHT_CLI" ]]; then
  echo "[pdf-deps] Playwright at $PLAYWRIGHT_DIR ships no CLI — cannot install a browser from" >&2
  echo "[pdf-deps]   here. PDF export and the landing prerender will not work; skipping." >&2
  exit 0
fi

# 1. Ensure the browser binary (idempotent; fast no-op once present). No sudo — installs as
#    the current user into PLAYWRIGHT_BROWSERS_PATH. Only where that user may write: the frontend
#    service runs as a user of its own (#1765) and READS the directory the installer and the
#    update fill as `balance`; from there the install would only fail on its lock file, so it is
#    skipped and the checks below still say whether the browser can run.
if [[ -w "$PLAYWRIGHT_BROWSERS_PATH" ]]; then
  ( cd "$PLAYWRIGHT_DIR" && node "$PLAYWRIGHT_CLI" install chromium )
else
  echo "[pdf-deps] $PLAYWRIGHT_BROWSERS_PATH is not writable by $(id -un); checking the browser there."
fi

# 2. Ensure the OS libraries — needs root; use non-interactive sudo so a service start can
#    never hang, and tolerate failure. Only call apt when the browser actually has missing
#    libs, so this is cheap on a healthy host but repairs one that missed the dependency step.
SUDO=""
if [[ ${EUID:-$(id -u)} -ne 0 ]] && command -v sudo >/dev/null 2>&1; then
  SUDO="sudo -n"
fi

# BOTH layouts, not just the headless shell: the full browser links more libraries than the
# shell does, so checking only the shell can report "healthy" while `page.pdf()` cannot start.
shopt -s nullglob
browsers=(
  "$PLAYWRIGHT_BROWSERS_PATH"/chromium_headless_shell-*/chrome-headless-shell-linux*/chrome-headless-shell
  "$PLAYWRIGHT_BROWSERS_PATH"/chromium-*/chrome-linux*/chrome
)
shopt -u nullglob

if [[ ${#browsers[@]} -eq 0 ]]; then
  # AN EMPTY GLOB IS NOT A CLEAN BILL OF HEALTH. This branch used to fall through to the `else`
  # below, so the script's answer to "I could not find the browser at all" was "Chromium system
  # libraries already present" — printed at every service start, on the one path whose whole job
  # is to notice that the renderer cannot run. Not knowing and being fine are different states
  # and must read differently.
  echo "[pdf-deps] ⚠ no Chromium binary found under $PLAYWRIGHT_BROWSERS_PATH — cannot check its" >&2
  echo "[pdf-deps]   system libraries. PDF export will fail until" >&2
  echo "[pdf-deps]   'node $PLAYWRIGHT_CLI install chromium' succeeds here." >&2
  exit 0
fi

missing=""
for browser_bin in "${browsers[@]}"; do
  missing+="$(ldd "$browser_bin" 2>/dev/null | grep "not found" || true)"
done

if [[ -n "$missing" ]]; then
  echo "[pdf-deps] Chromium is missing system libraries — installing them via apt…"
  # APT ASKS NOTHING, as in install.sh's apt_get: the installer runs this script in its build step
  # with the output in its log and the terminal on stdin, where a question would wait unseen.
  # Playwright's apt run inherits the two variables (`env` carries them past sudo) and /dev/null;
  # a dpkg question about an edited config file, which no variable answers, then fails into the
  # warning below instead of waiting.
  if ! ( cd "$PLAYWRIGHT_DIR" && ${SUDO} env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=l \
      node "$PLAYWRIGHT_CLI" install-deps chromium </dev/null ); then
    echo "[pdf-deps] ⚠ could not install system libraries (need root); PDF export may be degraded." >&2
  fi
else
  echo "[pdf-deps] Chromium system libraries already present (${#browsers[@]} binary/binaries checked)."
fi

echo "[pdf-deps] ✓ Playwright Chromium ready (PDF report export enabled)."
