#!/usr/bin/env python3
"""PreToolUse guard for Balance — block edits to STOP-list paths.

CLAUDE.md forbids changing auth/session/2FA/WebAuthn/crypto, money/FX math,
Enable Banking + sync flows, DB migrations, and the deploy/systemd surface
without explicit approval. This hook denies an Edit/Write/MultiEdit/NotebookEdit
that targets one of those paths and tells the model to ask the human instead.

The last rule is the odd one and is deliberate. Every other rule points at the
backend or at deploy, because that is where the arithmetic lives. But FRONTEND
files also compute on money fields — expressions that sum, divide and filter on
amount, total, monthly_equivalent, safe_to_spend and current_value; how many
files and lines, the generator named below prints on every run — and those sat
outside all three mechanisms at once: outside this guard, outside the design
gates (which check how a number LOOKS and never which number it is), and outside
the backend's traced-figure reconciliation, which ends at the API boundary. A sum that changes there changes silently.

That list is GENERATED and watched: scripts/check_frontend_money_guard.py
recomputes it from source and fails when a file starts computing without being
added, or stops computing without being removed. A hand-kept list ages, and a
stale guard is worse than none because it reads as coverage.

Reads the hook JSON on stdin; emits a PreToolUse deny decision as JSON. Fails
OPEN on any error (a broken guard must never wedge the session).
"""
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# (human-facing label, regex matched against the repo-relative POSIX path)
_RULES = [
    # With them the scripts root runs, or a root-owned copy of them (#1931): where the database
    # lies, the restore of the copy an update took, and the hardened services.
    ("install / update script",
     re.compile(r"(^|/)(install\.sh|apply_update\.sh)$"
                r"|^scripts/(?:database_path|restore_pre_update_snapshot"
                r"|migrate_to_hardened_service)\.sh$")),
    ("systemd unit",
     re.compile(r"(^deploy/systemd/|\.(service|timer|socket)$)")),
    ("sudoers",
     re.compile(r"(^|/)sudoers(\.d)?(/|$)|\.sudoers$")),
    ("DB migration (Alembic)",
     re.compile(r"^backend/alembic/(versions/|env\.py$)")),
    # The password policy and the guessable passwords it refuses joined it by the owner's decision of
    # 5 October 2026 (#1943): a change to either lets a guessable password in (#2027).
    ("auth / session / 2FA / WebAuthn / API-keys / crypto / redaction / password policy",
     re.compile(r"^backend/app/("
                r"core/(security|redaction|password_policy)\.py"
                r"|data/common_passwords\.txt\.gz"
                r"|api/deps\.py"
                r"|services/(auth_service|session_store|webauthn_service|api_key_service"
                r"|notification_channels|password_reset_service)\.py"
                r"|models/(auth|api_key|notification_channel)\.py"
                r"|api/v1/endpoints/(auth|api_keys)\.py)$")),
    ("money / FX math (ADR-0045; ADR-0003 until converted)",
     re.compile(r"^backend/app/(services/(fx|fx_disclosure|money_agg|transfer_matcher|net_worth|cashflow|buffer"
                r"|card_balance|account_balances)"
                r"|api/v1/endpoints/transactions)\.py$")),
    # THE EXACT-MONEY BUILD OF #1811 (#1845, the owner's decision of 30 September 2026), for as long
    # as the build lasts: the money-critical modules that were not on the list. Each computes a
    # figure the conversion must keep to the cent — Safe to spend, the forecast, the envelopes and
    # their rollover, net worth on a past day, the recurring set, the report builder, the
    # dashboard's endpoints — or holds the NaN helpers or the money tolerance. The money core on
    # both sides (`core/money.py`, `lib/money.ts`) is named before it exists, so its first version
    # arrives through a patch like the rest.
    # The build's own modules and the money modules still outside joined it with #1931: the exact
    # figures, the export amounts, the base currency, the money schema and triggers, the sign, the
    # planned budget, the observed months, the Insights years and the price index.
    ("money paths of the exact-money build (#1811, ADR-0045)",
     re.compile(r"^(?:backend/app/(?:services/(?:safe_to_spend|forecast|budget_envelopes|budget_rollover"
                r"|net_worth_history|recurring_expenses|report_planner|money_nan|exact_figures"
                r"|export_amounts|base_currency|budget_planned|observed_months|insights_years"
                r"|price_index)\.py"
                r"|api/v1/endpoints/(?:dashboard|dashboard_reports|dashboard_trends|_dashboard_helpers)\.py"
                r"|core/(?:constants|money|currency_sign)\.py"
                r"|models/money_minor_triggers\.py|schemas/money\.py)"
                r"|frontend/src/lib/money\.ts)$")),
    ("bank client (Enable Banking, SimpleFIN) / cert / sync flow",
     re.compile(r"^backend/app/("
                r"services/(enable_banking|sync_service|sync_extractors|simplefin|simplefin_sync)\.py"
                r"|api/v1/endpoints/(sync|simplefin)\.py"
                r"|models/enable_banking_session\.py)$")),
    # The boundaries #1931 put on the list: the lines of `.env` the frontend's user may read, the
    # request-body gate, the hosts the backend may call out to, and the local TLS the LAN is served on.
    ("the frontend's environment, the body gate, outbound destinations and the local TLS",
     re.compile(r"^(?:backend/app/(?:core/frontend_env|api/body_gate|services/outbound_destination)\.py"
                r"|scripts/local_tls\.sh|frontend/lib/tls-listener\.mjs)$")),
    # THE NINE OF #1370 (the owner's decision of 24 September 2026). Each writes a key, a session,
    # a balance or everything at once, and none was on the list: the key rotation, the authenticator
    # not yet confirmed, which device a session belongs to, the one-time id the PDF renderer fetches
    # a report with (that id IS the access), the crypto wallets' balances, the accounts endpoint's
    # balance writers, the system endpoint's backup crypto, certificate and `.env` writer, the
    # erase script and the encrypted off-site copy. Files that only READ money stay off it. The local
    # database backup joined them with #1931, and with #2106 the rule that `.env` writer follows
    # (`core/env_lines.py`, one line per value, #1739), which #1998 moved out of the system endpoint.
    ("keys / sessions / balances / backup / erase (#1370)",
     re.compile(r"^(?:backend/app/(?:core/(?:key_rotation|pending_totp|env_lines)\.py"
                r"|services/(?:session_device|report_render_session|crypto_service|database_backup)\.py"
                r"|api/v1/endpoints/(?:accounts|system)\.py)"
                r"|backend/scripts/erase_instance\.py"
                r"|scripts/backup_offsite\.sh)$")),
    # TWO MORE, the owner's decisions of 24 September 2026. `same_booking.py` is the one answer
    # to "is this the same booking" that the import, the sync and the duplicate pairs all ask
    # (#1455): a change to it hides or unhides money rows everywhere at once. `check_live_branch.py`
    # is the brake that keeps the live instance off a feature branch (#1362); switching it off from
    # the tree it guards is the one change it exists to stop.
    ("the one same-booking check and the live-branch brake (#1370)",
     re.compile(r"^backend/(?:app/services/same_booking|scripts/check_live_branch)\.py$")),
    ("frontend money arithmetic (outside the guard, the design gates and the traces)",
     re.compile("^(?:" + "|".join(re.escape(p) for p in [
        # BEGIN frontend-money (generated — scripts/check_frontend_money_guard.py)
        # The board's own sums (#1255): group totals in the list, the opening total on the screen.
        "frontend/src/components/budgets/budgets-list.tsx",
        "frontend/src/components/budgets/budgets-screen.tsx",
        # accounts-panel.tsx left this list with #1850: its totals come from the server now.
        "frontend/src/components/dashboard/budget-overview.tsx",
        "frontend/src/components/dashboard/cashflow-waterfall.tsx",
        "frontend/src/components/dashboard/income-sources.tsx",
        "frontend/src/components/dashboard/investments-widget.tsx",
        "frontend/src/components/dashboard/safe-to-spend-card.tsx",
        "frontend/src/components/dashboard/spend-pulse.tsx",
        "frontend/src/components/dashboard/subscriptions-card.tsx",
        "frontend/src/components/dashboard/transaction-split-editor.tsx",
        "frontend/src/components/mobile/mobile-dashboard-cards.tsx",
        "frontend/src/components/mobile/screens/mobile-dashboard.tsx",
        "frontend/src/components/mobile/screens/mobile-reports.tsx",
        # mobile-transactions.tsx left this list with #795: its net comes from the server now.
        "frontend/src/components/reports/builder/report-print-document.tsx",
        # The three report tabs left this list with the Reports page (Insights, 25 Sep 2026).
        # One list for assets, debts and holdings (#1820): its sums moved here, out of the two
        # files that now hold only each kind's rows (`assets.tsx`, `investments.tsx`).
        "frontend/src/components/settings/sections/assets-and-investments.tsx",
        # END frontend-money
        #
        # BY HAND, AND OUTSIDE THE MARKERS ON PURPOSE. `check_frontend_money_guard.py` scans
        # `rglob("*.tsx")` and says so in its own "what it cannot see": a computation moved into a
        # `lib/` module or a hook leaves the list, and the file that now does the arithmetic is
        # watched by nothing. #556 walked straight into that — the three-term account movement had
        # to live somewhere testable, and putting it in the card would have made the designer's
        # busiest surface a STOP path forever.
        #
        # So the module is listed here instead, where regeneration cannot wipe it (the generator
        # only rewrites between BEGIN and END). Widening the scan to `lib/*.ts` was measured and
        # rejected: it catches two files, one of them `utils.ts`, which would drag the formatting
        # module every screen depends on onto the STOP list for one `reduce(`. The movement module
        # itself left with #1850: its three terms come from the server now, only its sorting stayed.
        # Same reason, second occasion (29 aug 2026). Uitgavenpatroon's day window decides which
        # days reach the card's total, and it printed € 44.206 over a period holding € 59.277
        # because the strip's drawing cap also capped the sum. Splitting it out is what made that
        # testable (`spend-pulse-window.test.ts`) — and it also lifted the arithmetic out of a
        # file the generator watches into one it does not. Listed by hand, like the movement
        # module above, so the split does not buy correctness at the cost of the guard.
        "frontend/src/components/dashboard/spend-pulse-window.ts",
        # Third occasion, same reason (30 aug 2026). The month's ROOM — safe now plus what this
        # month cost — is the denominator under the safe-to-spend bar AND under the orb's level,
        # and the two had drifted: the card divided a six-month trimmed mean by itself plus the
        # balance and printed "12% of your month's room used" over a month holding € 3.415. One
        # definition needs one home, and a `.ts` module is a home the generator does not scan.
        "frontend/src/components/dashboard/month-room.ts",
        # Fourth occasion, same reason (10 sep 2026). Whether the card may call a weekday "the
        # busiest day" is a decision about what it CLAIMS, and on a three-day ledger the answer
        # was drawn from one Friday: every weekday average was its own single value and the
        # largest of them won. The floor that stops it — two turns of the cycle, measured on the
        # WEAKEST weekday — lives in its own module so it can have its own cases, and that split,
        # like the three above, moves arithmetic out of a file the generator watches into one it
        # does not. On this list by the owner's decision of 10 September 2026.
        "frontend/src/components/dashboard/spend-pulse-cycle.ts",
        # Fifth occasion, and a .tsx this time (24 sep 2026, #1349). The trend ribbon still adds
        # its months into row, column and year totals, but a month not measured made each sum go
        # through a list of the known values first — `rank`, `rowTotals`, `hoverValues` — and the
        # generator, which recognises a sum by the money field it reads, no longer sees one. The
        # file did not stop computing; the spelling moved out of the scan's reach. Kept by hand.
        "frontend/src/components/dashboard/category-trend-card.tsx",
     ]) + ")$")),
]


def _other_checkout(path):
    """True when `path` lies in ANOTHER Balance checkout — a work clone — rather than this one.

    A path is judged by the checkout it lies in, as the discard rule of the shell guard judges the
    tree a command reaches (#1784). The STOP list names this checkout's files; a clone's copy of
    `install.sh` or a unit file is the clone's, and it reaches this checkout only through a commit
    the commit guard reads. The nearest `.git` above the path decides, and it counts only when its
    tree carries this guard as well: a path in no checkout (a unit or sudoers file under /etc), or
    in some other git tree, is judged by the rules as before. Any error answers False, which keeps
    the old judgement.
    """
    try:
        p = Path(path)
        for parent in (p, *p.parents):
            if (parent / ".git").exists():
                return parent.resolve() != REPO_ROOT and (
                    parent / ".claude" / "hooks" / "guard_protected_paths.py"
                ).is_file()
    except (OSError, ValueError):
        pass
    return False


def _rel(path_str):
    """Return the repo-relative POSIX path; None for a file in another Balance checkout, which
    this checkout's rules do not cover; the raw string for a path outside every checkout."""
    if not path_str:
        return None
    try:
        p = Path(path_str)
        if not p.is_absolute():
            p = REPO_ROOT / p
        p = p.resolve()
        if p != REPO_ROOT and REPO_ROOT not in p.parents and _other_checkout(p):
            return None
        return p.relative_to(REPO_ROOT).as_posix()
    except Exception:
        return str(path_str).replace("\\", "/")


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)  # fail-open

    tool_input = data.get("tool_input") or {}
    target = (
        tool_input.get("file_path")
        or tool_input.get("notebook_path")
        or tool_input.get("path")
    )
    rel = _rel(target)
    if not rel:
        sys.exit(0)

    for label, rx in _RULES:
        if rx.search(rel):
            reason = (
                f"BLOCKED by project guard — `{rel}` is a protected {label} path.\n"
                "CLAUDE.md forbids changing this without explicit approval. Stop and "
                "ask the maintainer: describe the change and why. If approved, the edit "
                "can be made or the guard lifted for the task. Do not work around this hook."
            )
            print(json.dumps({
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }))
            sys.exit(0)

    sys.exit(0)


if __name__ == "__main__":
    main()
