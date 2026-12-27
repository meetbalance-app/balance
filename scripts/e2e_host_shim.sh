#!/usr/bin/env bash
# e2e_host_shim.sh — the isolated E2E stack may not act on the machine it runs on.
#
# WHY. The E2E harness starts a REAL backend (`uvicorn app.main:app`) with the default settings,
# as whoever runs the gate — on the development box, root beside the live services. Seven
# /system routes reach the host through the handler's fixed unit names: `POST /restart` runs
# `sudo -n /bin/systemctl restart balance.service`, `POST /update/apply` launches
# `systemd-run … apply_update.sh`, `POST /restore` schedules the same restart. A spec that clicks
# **Restart backend** in Settings therefore restarts the LIVE service, not the throwaway one, and
# nobody writing that spec would know. Measured on 14 September 2026 one layer down — a pytest
# test did exactly this: restarted balance.service and launched a real apply_update.sh as root,
# which stopped at `git pull` only because the repository was private.
#
# WHAT. `install` writes a directory of executables named `sudo`, `doas`, `systemd-run`,
# `shutdown`, `reboot`, `poweroff`, `halt`, `pkill`, `killall` and `systemctl`; the caller puts it
# FIRST in the PATH of the backend it starts. Every shim but `systemctl` refuses: one line to the
# refusals log, one line to stderr, exit 1. `systemctl` passes a reader's verb (`show`, `status`,
# `is-active`, …) through to the real binary — the logpack reads service status that way — and
# refuses the rest. `check` reads the refusals log after the suite and FAILS THE RUN with the
# lines in a banner, so whoever's spec reached the host sees it in the test output, with the
# command it tried. The refusal is loud there and nowhere else: the handlers themselves swallow a
# failed restart into a log line (`except Exception: logger.exception(...)`), which is what made
# the pytest case silent.
#
# WHAT IT CLOSES BEYOND THE THREE HANDLERS. `_run_update` has an inline branch — `bash
# apply_update.sh` in-process, taken when `shutil.which("systemd-run")` finds nothing. With the
# shim first in PATH `systemd-run` is ALWAYS found, so that branch is unreachable from a backend
# this harness started; the shim refuses the launch and the handler logs "Failed to launch
# detached update unit (exit=1)". The inline branch stays reachable only from a backend started
# WITHOUT the shim, which is not this harness.
#
# WHAT IT DOES NOT COVER, said out loud: a process started under another name that acts on the
# host (nothing in the app does); `os.kill`, which needs no executable (the app signals only the
# demo child it started itself, and the harness runs with DEMO_INSTANCE=false); and a backend
# the harness did not start.
#
# PROVED IN FRONT OF EVERY PROCESS OF THE BACKEND (#2165). `in-front` reads, from /proc, the PATH of
# each process whose command line names the backend on <port>: `uv run`, the wrapper, and the python
# under it that runs the handlers, which `uv run` gives its venv in front of everything (#2138). No
# directory ahead of the shim may hold a name the shim holds, and none may be relative. The harnesses
# read only the lowest pid, the wrapper, whose PATH starts with the shim, and passed whatever the
# python had ahead of it.
#
#   scripts/e2e_host_shim.sh install <shim-dir> <refusals-log>
#   scripts/e2e_host_shim.sh check <refusals-log>            # exit 1 with a banner if non-empty
#   scripts/e2e_host_shim.sh in-front <shim-dir> <port>      # exit 1 naming the process it refuses
set -euo pipefail

usage() { echo "usage: $0 install <shim-dir> <refusals-log> | check <refusals-log> | in-front <shim-dir> <port>" >&2; exit 2; }

write_refuser() {  # $1 dir, $2 name, $3 refusals log
  cat > "$1/$2" <<EOF
#!/usr/bin/env bash
# e2e host shim — the isolated E2E stack may not act on the machine it runs on (scripts/e2e_host_shim.sh).
printf 'REFUSED %s %s\\n' "\$(basename "\$0")" "\$*" >> '$3'
echo "[e2e host shim] REFUSED: \$(basename "\$0") \$* — the isolated stack may not act on the host" >&2
exit 1
EOF
  chmod 755 "$1/$2"
}

install_shims() {
  local dir="$1" log="$2" name
  mkdir -p "$dir"
  : > "$log"
  for name in sudo doas systemd-run shutdown reboot poweroff halt pkill killall; do
    write_refuser "$dir" "$name" "$log"
  done
  # systemctl: a reader's verb goes through to the real binary (found with this directory taken
  # out of PATH again, WHEREVER it stands: `uv run` puts the venv in front of it, and a shim that
  # stripped only a prefix found itself and exec'd itself forever, #2138); the rest is refused.
  cat > "$dir/systemctl" <<EOF
#!/usr/bin/env bash
# e2e host shim — read verbs pass through, the rest is refused (scripts/e2e_host_shim.sh).
verb=""
for arg in "\$@"; do
  case "\$arg" in -*) ;; *) verb="\$arg"; break ;; esac
done
case "\$verb" in
  show|status|is-active|is-enabled|is-failed|is-system-running|list-units|list-unit-files|list-timers|cat|show-environment|"")
    rest=""
    IFS=: read -r -a parts <<< "\$PATH"
    for part in "\${parts[@]}"; do
      [ "\$part" = '$dir' ] || rest="\${rest:+\$rest:}\$part"
    done
    real="\$(PATH="\$rest" command -v systemctl || true)"
    [ -n "\$real" ] && [ ! "\$real" -ef "\$0" ] && exec "\$real" "\$@"
    exit 1
    ;;
esac
printf 'REFUSED %s %s\\n' "systemctl" "\$*" >> '$log'
echo "[e2e host shim] REFUSED: systemctl \$* — the isolated stack may not act on the host" >&2
exit 1
EOF
  chmod 755 "$dir/systemctl"
  echo "[e2e host shim] installed in $dir (sudo, doas, systemd-run, systemctl, shutdown, reboot, poweroff, halt, pkill, killall)"
}

check_refusals() {
  local log="$1"
  if [ ! -s "$log" ]; then
    echo "[e2e host shim] no spec asked the isolated stack to act on the host ✓"
    return 0
  fi
  echo
  echo "════════════════════════════════════════════════════════════════════════════════════════"
  echo "[e2e host shim] RED — a spec drove the isolated stack into an action on the HOST."
  echo "  The backend under test runs the real handlers: Restart backend, Apply update and Restore"
  echo "  act on the machine the suite runs on (the live balance.service, a real apply_update.sh),"
  echo "  not on the throwaway stack. The shim refused these:"
  sed 's/^/    /' "$log"
  echo "  If the button itself is what the spec tests, answer the route from the spec"
  echo "  (page.route on /api/v1/system/…) rather than letting the request reach the backend."
  echo "════════════════════════════════════════════════════════════════════════════════════════"
  return 1
}

in_front() {  # $1 shim dir, $2 the backend's port
  local dir="$1" port="$2" pids pid path part shimmed found
  local -a parts
  pids="$(pgrep -f "uvicorn app.main:app --host 127.0.0.1 --port $port( |$)" || true)"
  if [ -z "$pids" ]; then
    echo "[e2e host shim] no backend process on port $port to read the PATH of" >&2
    return 1
  fi
  for pid in $pids; do
    path="$(tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | sed -n 's/^PATH=//p' || true)"
    found=""
    IFS=: read -r -a parts <<< "$path"
    for part in "${parts[@]}"; do
      if [ "$part" = "$dir" ]; then found=1; break; fi
      if [ "${part:0:1}" != / ]; then
        echo "[e2e host shim] pid $pid has a relative entry '$part' ahead of the shim: PATH=$path" >&2
        return 1
      fi
      for shimmed in "$dir"/*; do
        if [ -e "$part/${shimmed##*/}" ]; then
          echo "[e2e host shim] pid $pid finds ${shimmed##*/} in $part ahead of the shim: PATH=$path" >&2
          return 1
        fi
      done
    done
    if [ -z "$found" ]; then
      echo "[e2e host shim] the shim is not in the PATH of pid $pid: PATH=$path" >&2
      return 1
    fi
  done
  echo "[e2e host shim] in front of every process of the backend on port $port (pids" $pids")"
}

case "${1:-}" in
  install)  [ $# -eq 3 ] || usage; install_shims "$2" "$3" ;;
  check)    [ $# -eq 2 ] || usage; check_refusals "$2" ;;
  in-front) [ $# -eq 3 ] || usage; in_front "$2" "$3" ;;
  *) usage ;;
esac
