#!/usr/bin/env python3
"""Whether this event needs ci.yml's `backend-postgres` job (#2625): `postgres=true|false`.

The job runs the tests marked `postgres` (backend/tests/postgres_database.py) on a real PostgreSQL:
the setup token's one claim under concurrency and the database guarantees it stands on. The
required check `backend` needs that job and fails when the job did not pass where this script
said `true`, or where the scope job did not succeed (ci.yml, the `backend` job). It runs in the
scope job right after scripts/ci_scope.py and reads that step's `backend` answer.

THE RULES. Fail-closed, as scripts/ci_scope.py:
  1. A draft: false. Its run tests nothing; `backend` itself skips on a draft and runs, with this
     job, once the pull request is marked ready.
  2. Where ci_scope's `backend` answer is `false` (a draft, a push to main whose tree a pull
     request already passed): false. `backend` skips there, and so does all it gates. An answer
     that is not `false` (one that is missing too) reads as `true`.
  3. Any event but a pull request or a merge group (the night, a push to main, a dispatch): true.
  4. A pull request or a merge group whose diff cannot be read, or is empty: true. A merge group
     reads its diff against where HEAD leaves main (ci_scope's MERGE_GROUP_BASE_REF), so its
     head entry answers for every entry before it.
  5. Otherwise true when a changed path can reach what the `postgres` tests prove (RELEVANT,
     RELEVANT_PREFIXES, RELEVANT_NAMES), or is a backend test file that names the marker or the
     helper now or did on the base; false when none does. backend/tests/test_ci_postgres_scope.py
     walks the imports of every `postgres` test, every middleware app.main adds and every module
     that hangs a listener on the ORM at import, and fails when one is a file these rules leave out,
     so the list cannot fall behind the code (a new module the claim imports included).
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterable

# The workflows run this as `python3 -I`, which leaves this directory off sys.path.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import ci_scope  # noqa: E402 — found through the line above under -I

# What the setup's claim, its session and the database under it are made of, and this job itself.
RELEVANT = frozenset({
    # the claim: setup, its confirm, the session it opens, the settings it reads
    "backend/app/api/v1/endpoints/auth.py",
    "backend/app/api/deps.py",
    "backend/app/main.py",
    "backend/app/services/auth_service.py",
    "backend/app/services/session_store.py",
    "backend/app/services/session_device.py",
    "backend/app/services/webauthn_service.py",
    "backend/app/services/password_reset_service.py",
    "backend/app/services/settings_store.py",
    # restore: what replaces the database the claim lives in
    "backend/app/api/v1/endpoints/system.py",
    "backend/app/services/database_backup.py",
    "backend/app/services/restore_checks.py",
    "backend/app/services/backup_cipher.py",
    "backend/app/services/backup_recovery_key.py",
    "backend/app/services/backup_health.py",
    # what the claim's endpoints import on the way: the API keys confirm revokes, the connection
    # status, the waitlist key and the server-side app lock its routes read, the schemas of the
    # bodies, the router mounting it
    "backend/app/services/api_key_service.py",
    "backend/app/services/connection_status.py",
    "backend/app/services/waitlist_key.py",
    "backend/app/services/app_lock.py",
    "backend/app/schemas/auth.py",
    "backend/app/schemas/api_key.py",
    "backend/app/api/v1/router.py",
    # what runs inside every claim request without the claim importing it: the body gate app.main
    # puts in front of /api/v1, and the ORM listeners every session of the app runs (the questions
    # memo's and the rates memo's)
    "backend/app/api/body_gate.py",
    "backend/app/services/questions.py",
    "backend/app/services/fx.py",
    # the JSON readers that run on both databases (#2966: the envelope detail's branch filter, the
    # tag filter, the transfer matcher, the card-payment questions, the net-worth walk's bank figures,
    # the automatic filing's cut, the last successful sync) and every file their test imports
    "backend/app/api/upload_content.py",
    "backend/app/api/v1/endpoints/_dashboard_helpers.py",
    "backend/app/api/v1/endpoints/transactions.py",
    "backend/app/data/shipped_categories.py",
    "backend/app/schemas/account.py",
    "backend/app/schemas/alert.py",
    "backend/app/schemas/base_currency.py",
    "backend/app/schemas/categorization.py",
    "backend/app/schemas/currency.py",
    "backend/app/schemas/dashboard.py",
    "backend/app/schemas/dashboard_trends.py",
    "backend/app/schemas/figure_trace.py",
    "backend/app/schemas/insight_feed.py",
    "backend/app/schemas/money.py",
    "backend/app/schemas/rule.py",
    "backend/app/schemas/task.py",
    "backend/app/schemas/transaction.py",
    "backend/app/services/account_balances.py",
    "backend/app/services/account_rematch.py",
    "backend/app/services/activity_log.py",
    "backend/app/services/automatic_filing.py",
    "backend/app/services/bank_importers.py",
    "backend/app/services/bank_statement_import.py",
    "backend/app/services/base_currency.py",
    "backend/app/services/budget_envelopes.py",
    "backend/app/services/budget_planned.py",
    "backend/app/services/budget_rollover.py",
    "backend/app/services/buffer.py",
    "backend/app/services/business_lexicon.py",
    "backend/app/services/card_balance.py",
    "backend/app/services/categorization.py",
    "backend/app/services/categorization_governance.py",
    "backend/app/services/categorization_ml.py",
    "backend/app/services/category_memory.py",
    "backend/app/services/category_palette.py",
    "backend/app/services/correction_propagation.py",
    "backend/app/services/duplicate_import.py",
    "backend/app/services/duplicate_pairs.py",
    "backend/app/services/duplicate_suspects.py",
    "backend/app/services/enable_banking.py",
    "backend/app/services/exact_figures.py",
    "backend/app/services/export_amounts.py",
    "backend/app/services/financial_health.py",
    "backend/app/services/forecast.py",
    "backend/app/services/fx_health.py",
    "backend/app/services/geocoding.py",
    "backend/app/services/history_health.py",
    "backend/app/services/iban_lookup.py",
    "backend/app/services/import_runs.py",
    "backend/app/services/import_task.py",
    "backend/app/services/merchant_lookup.py",
    "backend/app/services/merchant_seed.py",
    "backend/app/services/model_answers.py",
    "backend/app/services/money_agg.py",
    "backend/app/services/money_nan.py",
    "backend/app/services/net_worth.py",
    "backend/app/services/net_worth_entries.py",
    "backend/app/services/net_worth_history.py",
    "backend/app/services/notification_channels.py",
    "backend/app/services/observed_months.py",
    "backend/app/services/ofx_statement.py",
    "backend/app/services/outbound_destination.py",
    "backend/app/services/own_account_ibans.py",
    "backend/app/services/places_model.py",
    "backend/app/services/pseudonymise.py",
    "backend/app/services/push_notifications.py",
    "backend/app/services/receipt_ocr.py",
    "backend/app/services/receipt_parser.py",
    "backend/app/services/recurring_expenses.py",
    "backend/app/services/recurring_income.py",
    "backend/app/services/regional_categories.py",
    "backend/app/services/report_scope.py",
    "backend/app/services/same_booking.py",
    "backend/app/services/sepa_remittance.py",
    "backend/app/services/shipped_rules.py",
    "backend/app/services/simplefin.py",
    "backend/app/services/soft_hide.py",
    "backend/app/services/source_line.py",
    "backend/app/services/spreadsheet_text.py",
    "backend/app/services/statement_formats.py",
    "backend/app/services/statement_text.py",
    "backend/app/services/sync_extractors.py",
    "backend/app/services/sync_history.py",
    "backend/app/services/sync_service.py",
    "backend/app/services/task_queue.py",
    "backend/app/services/transaction_code.py",
    "backend/app/services/transaction_search.py",
    "backend/app/services/transfer_matcher.py",
    # the database (all of backend/app/core/ and backend/app/models/, below), the tests' frame and
    # the dependencies they run on
    "backend/tests/postgres_database.py",
    "backend/tests/schema_template.py",
    "backend/pyproject.toml",
    "backend/uv.lock",
    "backend/alembic.ini",
    # the job: its workflow, what it installs, what decides it, and this rule's own test
    ".github/workflows/ci.yml",
    ".github/requirements/asyncpg.txt",
    ".github/requirements/uv.txt",
    "scripts/ci_postgres_scope.py",
    "scripts/ci_scope.py",
    "backend/tests/test_ci_postgres_scope.py",
})
# Migrations (a schema change is a database change), the core the engine, the settings, the lock
# budget and the security helpers live in, and every model: a new file there counts too.
RELEVANT_PREFIXES = ("backend/alembic/", "backend/app/core/", "backend/app/models/")
# A package's `__init__.py` runs on every import below it, a `conftest.py` under every test there.
RELEVANT_NAMES = ("__init__.py", "conftest.py")
# A backend test file holding one of these is a `postgres` test (or uses its database).
MARKS = ("mark.postgres", "postgres_database")
TESTS = "backend/tests/"


def _git_show(rev: str, path: str) -> str | None:
    """`path` as `rev` has it, None when it does not exist there."""
    try:
        return subprocess.run(["git", "show", f"{rev}:{path}"], check=True, capture_output=True,
                              text=True, encoding="utf-8", errors="replace").stdout
    except subprocess.CalledProcessError:
        return None


def _a_postgres_test(path: str, read: Callable[[str], Iterable[str | None]]) -> bool:
    """A Python file under backend/tests/ that names the marker or the helper, now or on the base.
    A file neither side holds (a read that failed) counts as one: fail-closed."""
    if not (path.startswith(TESTS) and path.endswith(".py")):
        return False
    texts = list(read(path))
    if all(text is None for text in texts):
        return True
    return any(text is not None and any(mark in text for mark in MARKS) for text in texts)


def relevant(path: str) -> bool:
    """Whether a change to `path` can reach what the `postgres` tests prove (rule 5, first half)."""
    return (path in RELEVANT or path.startswith(RELEVANT_PREFIXES)
            or (path.startswith("backend/") and path.rsplit("/", 1)[-1] in RELEVANT_NAMES))


def decide(*, event: str, changed: list[str] | None, draft: bool,
           read: Callable[[str], Iterable[str | None]], backend: str = "true") -> tuple[bool, str]:
    """The rules above: (whether the job runs, why). `read(path)` yields the path's text at HEAD
    and on the base (None for a side that does not hold it); `backend` is ci_scope's answer."""
    if event == "pull_request" and draft:
        return False, "a draft: the job runs once the pull request is ready for review"
    if backend == "false":
        return False, "`backend` does not run on this event, nor anything it gates"
    if event not in ("pull_request", "merge_group"):
        return True, f"{event or 'an unknown event'} runs it"
    paths = [p for p in changed or [] if p]
    if changed is None or not paths:
        return True, "the diff is unknown"
    for path in paths:
        if relevant(path):
            return True, f"{path} can reach it"
        if _a_postgres_test(path, read):
            return True, f"{path} is a postgres test"
    return False, f"no path of {len(paths)} reaches it"


def main(diff: Callable[[str], tuple[list[str] | None, str | None, str | None]] = ci_scope._diff,
         ) -> int:
    """`diff(event)`: the changed paths, a merge group's base and its tip (ci_scope's own reader)."""
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    draft = os.environ.get("PR_DRAFT", "") == "true"
    changed, group_base, _tip = diff(event)
    base = group_base or "HEAD^1"
    runs, why = decide(event=event, changed=changed, draft=draft,
                       read=lambda path: (_git_show("HEAD", path), _git_show(base, path)),
                       backend=os.environ.get("BACKEND", ""))
    line = f"postgres={str(runs).lower()}"
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    summary = f"**Scope (postgres):** {why}. {line}"
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(summary + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
