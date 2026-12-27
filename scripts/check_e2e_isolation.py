#!/usr/bin/env python3
"""The E2E harness may not leave a feature switched ON with its secret blanked.

WHY THIS EXISTS, and it is one incident rather than a principle someone liked the sound of.

On 7 September 2026 `scripts/e2e_local.sh` started blanking seventeen outbound settings so the
sandbox could not reach the operator's real world (#503). Four of them were the VAPID keys. But
`PUSH_NOTIFICATIONS_ENABLED` defaults to ``True`` and the harness did not set it, so the sandbox
backend read "push is on, no key configured" — the exact state a fresh install is in — and did what
a fresh install needs: it called ``auto_generate_vapid_keys()``, which does not generate into
memory. It rewrites ``backend/.env``, the LIVE one, replacing the operator's three VAPID values in
place. One preflight run destroyed the real keypair; five rows in ``push_subscriptions`` were bound
to the key it replaced, and nothing anywhere reported it.

THE LESSON IS NOT "REMEMBER THE PUSH FLAG". Blanking a secret is not a neutral act: to the backend
an empty value reads as *unconfigured*, and an unconfigured install is one it tries to CONFIGURE.
So the rule this file holds is the general one — every feature that defaults to on must be turned
off by name in the harness, whatever its secret does.

WHAT IT CHECKS, both halves derived from the source rather than transcribed here:

  1. Every ``*_ENABLED: bool = True`` field in ``config.py`` is exported by ``e2e_local.sh``.
     A fourth default-on feature therefore cannot be added without this failing.
  2. Every name ``e2e_local.sh`` exports exists as a ``Settings`` field. A blank on a name that is
     not a setting silences nothing — it just looks as though it does.
  3. Both renderer hops stay inside the sandbox. ``REPORT_PDF_RENDER_URL`` closes the backend's hop
     to the frontend; the template route's own Chromium opens the render page on the frontend
     ``RENDER_SELF_ORIGIN`` names (default: the LIVE :3000), and that page fetches its payload with
     ``API_TOKEN`` as bearer, which the sandbox backend must therefore hold too. Measured 13
     September: the harness closed the first hop and left the second on the live stack.
  4. Every place the backend writes points into the harness's temp tree (#1380):
     ``BALANCE_DATA_DIR`` (the log, the receipts and every default ``core/config.py::data_dir``
     resolves), ``DATABASE_URL``, and every ``Path`` setting in ``config.py``, each exported by
     name because the ``.env`` copy pins it to ``./data/…``, which the backend resolves against
     the live tree.

WHAT IT DOES NOT CHECK, said out loud because a gate that hides its own edges gets believed too
far: it does not know whether a feature that is *off* can still write, it does not read the
backend's startup code, and it cannot see a setting the harness leaves untouched on purpose. It
reads two files and compares two lists. Rule 4 proves what the harness EXPORTS, not what a running
backend writes: a path the backend builds from its own location rather than from a setting or the
data directory is outside it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "backend" / "app" / "core" / "config.py"
HARNESS = REPO / "scripts" / "e2e_local.sh"

#: ``NAME: bool = True`` inside the Settings class — the features that are on unless told otherwise.
_DEFAULT_ON = re.compile(r"^\s{4}([A-Z][A-Z0-9_]*_ENABLED)\s*:\s*bool\s*=\s*True\s*$", re.MULTILINE)

#: Any ``NAME: <type>`` at class-body indentation. Deliberately loose: this is used to answer
#: "is this a setting at all", not to type anything.
_SETTING = re.compile(r"^\s{4}([A-Z][A-Z0-9_]*)\s*:", re.MULTILINE)

#: ``NAME: Path …`` inside the Settings class: the settings that name a place on disk. Every default
#: sits under the data directory, and ``.env.example`` pins each one to ``./data/…``.
_PATH_SETTING = re.compile(r"^\s{4}([A-Z][A-Z0-9_]*)\s*:\s*Path\b", re.MULTILINE)

#: A value that points into the harness's temp dir: ``$E2E_TMP/…`` or ``${E2E_TMP}/…``.
_IN_TEMP_TREE = re.compile(r"\$\{?E2E_TMP\}?/")

#: ``export NAME=value`` at the start of a line. A commented-out export is not an export.
#:
#: THE VALUE IS CAPTURED, and the first version of this file did not capture it. It compared NAME
#: SETS, so `export PUSH_NOTIFICATIONS_ENABLED="true"` satisfied it exactly as `"false"` did — a
#: gate that reported "3 default-on feature(s) switched off by name" over a harness that had
#: switched none of them off. Found by an audit of this session's own claims, hours after the gate
#: shipped, and it is the same shape as the incident that produced the gate: a check agreeing with
#: the thing it was meant to check.
_EXPORT = re.compile(r"""^export\s+([A-Z][A-Z0-9_]*)=(.*)$""", re.MULTILINE)

#: What counts as OFF. `pydantic-settings` parses a bool from these, so the gate must accept the
#: same spellings the runtime does rather than one of them.
_OFF = {"", '""', "''", "0", "false", '"false"', "'false'", "no", "off"}


def main() -> int:
    if not CONFIG.exists() or not HARNESS.exists():
        print(f"[e2e-isolation] cannot read {CONFIG} or {HARNESS}", file=sys.stderr)
        return 1

    config_text = CONFIG.read_text(encoding="utf-8")
    harness_text = HARNESS.read_text(encoding="utf-8")

    default_on = set(_DEFAULT_ON.findall(config_text))
    settings = set(_SETTING.findall(config_text))
    exports = {name: value.strip() for name, value in _EXPORT.findall(harness_text)}
    exported = set(exports)

    failed = False

    missing = sorted(default_on - exported)
    if missing:
        failed = True
        print(
            "[e2e-isolation] FAILED — a feature that defaults to ON is not switched off by the "
            "harness:\n"
            + "\n".join(f"  - {name}" for name in missing)
            + "\n\n  Add `export "
            + missing[0]
            + '="false"` to scripts/e2e_local.sh, beside the other flags.\n'
            "  An enabled feature whose secret is blank reads to the backend as an UNCONFIGURED\n"
            "  install, and an unconfigured install is one it tries to configure — which is how a\n"
            "  preflight run rewrote the operator's live backend/.env on 7 September 2026.",
            file=sys.stderr,
        )

    #: Exported, but not to a value the runtime reads as off.
    still_on = sorted(
        name for name in default_on & exported if exports[name].lower() not in _OFF
    )
    if still_on:
        failed = True
        print(
            "[e2e-isolation] FAILED — a feature that defaults to ON is exported, but not to a "
            "value that turns it off:\n"
            + "\n".join(f"  - {name}={exports[name]}" for name in still_on)
            + "\n\n  Set it to \"false\". Naming the setting is not switching it off, and this gate "
            "used to\n  accept the name alone — which is how a harness could satisfy it while "
            "leaving every\n  feature running.",
            file=sys.stderr,
        )

    frontend_invocation = re.search(
        r"^\(cd frontend && .*?node server\.mjs\)", harness_text, re.MULTILINE | re.DOTALL
    )
    invocation = frontend_invocation.group(0) if frontend_invocation else ""
    if 'RENDER_SELF_ORIGIN="http://127.0.0.1:$FE_PORT"' not in invocation:
        failed = True
        print(
            "[e2e-isolation] FAILED — the sandbox frontend is started without "
            'RENDER_SELF_ORIGIN="http://127.0.0.1:$FE_PORT", so the template render route drives '
            "its Chromium at the LIVE frontend (:3000) for a session id only the sandbox holds.",
            file=sys.stderr,
        )
    if "API_TOKEN" not in exports or exports["API_TOKEN"].lower() in _OFF:
        failed = True
        print(
            "[e2e-isolation] FAILED — the harness exports no throwaway API_TOKEN, so the sandbox "
            "backend runs on the live token and the sandbox frontend's render page sends none "
            "(401 on /reports/render-sessions/{id}).",
            file=sys.stderr,
        )

    # EVERY PLACE THE BACKEND WRITES IS IN THE TEMP TREE (#1380). `BALANCE_DATA_DIR` moves what the
    # backend derives from `data_dir()` (the log, the receipts, the update status), and each `Path`
    # setting is named as well, because the `.env` copy pins it (`.env.example` writes `./data/…`,
    # resolved against the backend's working directory: the live tree) and a pinned value outranks
    # the data directory. The database goes with them.
    path_settings = set(_PATH_SETTING.findall(config_text))
    outside = sorted(
        name
        for name in {"BALANCE_DATA_DIR", "DATABASE_URL", *path_settings}
        if not _IN_TEMP_TREE.search(exports.get(name, "")) or ".." in exports.get(name, "")
    )
    if outside:
        failed = True
        print(
            "[e2e-isolation] FAILED — the harness leaves a place the backend writes outside its "
            "temp tree:\n"
            + "\n".join(f"  - {name}={exports.get(name, '(not exported)')}" for name in outside)
            + "\n\n  Export it under $E2E_TMP in scripts/e2e_local.sh. Without BALANCE_DATA_DIR the "
            "sandbox backend writes the\n  live data/logs/balance.jsonl and data/attachments/; a "
            "path setting left alone follows the .env\n  copy, which names the live backend/data.",
            file=sys.stderr,
        )

    # Names the harness exports that are NOT settings to silence but the harness's own plumbing,
    # each with the reader it feeds. A name here that config.py stops reading is a stale entry,
    # and the check below says so rather than letting it sit.
    plumbing = {
        # core/config.py::env_file_path — where every reader and writer of `.env` looks. The
        # harness names a COPY so `PUT /system/config` in a spec never rewrites the real file.
        "BALANCE_ENV_FILE",
        # core/config.py::data_dir — where the log, the receipts and every data default resolve. The
        # harness names a directory in its temp tree (#1380, the rule above).
        "BALANCE_DATA_DIR",
    }
    stale = sorted(name for name in plumbing if name not in config_text)
    if stale:
        failed = True
        print(
            "[e2e-isolation] FAILED — a name listed as harness plumbing is no longer read by "
            "core/config.py; drop it from `plumbing`:\n" + "\n".join(f"  - {name}" for name in stale),
            file=sys.stderr,
        )
    phantom = sorted(exported - settings - plumbing)
    if phantom:
        failed = True
        print(
            "[e2e-isolation] FAILED — the harness exports a name that is not a Settings field, so "
            "it silences nothing:\n" + "\n".join(f"  - {name}" for name in phantom),
            file=sys.stderr,
        )

    if failed:
        return 1

    print(
        f"[e2e-isolation] OK — {len(default_on)} default-on feature(s) exported AND set to a "
        f"value the runtime reads as off, and all {len(exported)} exported name(s) exist in "
        f"config.py; the data directory, the database and {len(path_settings)} path setting(s) "
        "point into the temp tree."
    )
    print(
        "[e2e-isolation] NOT measured: whether a feature that is off can still write, whether "
        "a setting the harness leaves alone should have been blanked, and whether the backend "
        "writes a path it builds from its own location."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
